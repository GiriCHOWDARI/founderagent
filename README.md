# Founder's Office Agent — 3 real, live agents, one shared architecture

Built for the Matters.AI Founder's Office Engineer interview: a real,
deployed, multi-agent backend that watches your own Gmail and Google
Drive and surfaces things worth a human's attention.

**Scope, stated plainly:** exactly 3 agents, nothing else. No Slack
integration, no Salesforce/CRM integration — an earlier prototype
explored that shape but it was never deployed and has been removed
from this codebase entirely.

- **`dlp_agent.py`** — DLP Email Agent: scans your real Gmail inbox
  (read-only) for sensitive data exposure. Own dashboard at
  `/dashboard/dlp/`.
- **`oversharing_agent.py`** — Oversharing Risk Agent: scans your real
  Google Drive sharing settings (read-only) for files shared "anyone
  with the link" that look sensitive. Own dashboard at
  `/dashboard/oversharing/`.
- **`job_tracker_agent.py`** — Job Application Tracker, personal:
  scans your real Gmail (read-only) for job-application status
  updates. Own dashboard at `/dashboard/job-tracker/`. Purely
  informational — never writes back to Gmail, no approval step.

All three share one tool-calling core (`agent_core.py`) and run in one
FastAPI process (`webhook_server.py`), each on its own 10-minute
background timer, in addition to being triggerable on demand.

## What it does

1. **Trigger**: the background scheduler fires each agent on its own
   timer (every 10 minutes for all 3, as of this fix — Job Tracker was
   previously misconfigured at 2 hours, see "Known limitations"), or a
   manual call to its webhook / scan endpoint.
2. A FastAPI `BackgroundTask` does the real work so the HTTP request
   itself returns instantly.
3. The agent calls `run_loop()` (`agent_core.py`) with its own tools
   and system prompt. The model reads real data (an email, a shared
   file) and **decides** — no regex/keyword rules — whether it's worth
   flagging.
4. DLP and Oversharing: a flagged item goes into the shared
   `pending_store` approval queue. The real remediation action
   (`quarantine_email` / `revoke_public_link`) only runs after a human
   clicks Approve on the dashboard — the model never executes it
   directly.
5. Job Tracker: flagged updates are just listed on its dashboard —
   nothing to approve, since nothing is ever changed.

## Architecture

```
                    ┌─────────────────────────────────────────┐
                    │   webhook_server.py  (one FastAPI app)   │
                    │                                           │
   Scheduler ───────┼──▶ DLP Email Agent ─────┐                 │
   (every 10 min,   │                          │                 │
   staggered        ├──▶ Oversharing Agent ────┼──▶ pending_store│
   5s/35s/65s)      │                          │    (shared      │
                    ├──▶ Job Tracker Agent ────┘     approval    │
                    │        (no approval gate)      queue)      │
                    │                                           │
   Manual trigger ──┼──▶ /webhooks/email                        │
   (webhook/scan)   ├──▶ /webhooks/drive-share                   │
                    └──▶ /api/job-tracker/scan                   │
                    └─────────────────────────────────────────┘
                                   │
                    ┌──────────────┼──────────────┐
                    ▼              ▼              ▼
             /dashboard/dlp  /dashboard/      /dashboard/
                             oversharing      job-tracker
             (each: GET /api/pending-actions, filter by
              agent_source; Approve/Reject → POST decision)
```

Every agent is built on the same loop (`agent_core.py`'s `run_loop`):
give the model a system prompt + a list of Python functions as tools;
let it decide which to call; execute and feed the result back; repeat
until it gives a final answer. Only the tools and the prompt differ
per agent — that reusability is the point.

## Code walkthrough

| File | What it is |
|---|---|
| `agent_core.py` | The provider-agnostic tool-calling loop (Groq, with Gemini fallback via `LLM_PROVIDER`). None of the 3 agent files talk to an LLM SDK directly — they only define *what* the agent should do. |
| `dlp_tools.py` / `oversharing_tools.py` / `job_tracker_tools.py` | The "hands" of each agent: real, read-only fetch functions plus the one real-write action each (`quarantine_email`, `revoke_public_link` — Job Tracker has no write action at all). |
| `dlp_agent.py` / `oversharing_agent.py` / `job_tracker_agent.py` | Each agent's own tools + system prompt, run through the shared `agent_core.run_loop`. |
| `gmail_real_client.py` | Real (read-only) Gmail + Drive access via OAuth2. Structurally has no write path for reading — it can't modify your inbox or Drive by mistake. The one write capability, `send_email`, is scoped only to emailing yourself (Job Tracker's optional offer-alert). |
| `pending_store.py` | The shared, in-memory approval queue, tagged with `agent_source` so each dashboard filters to its own agent's rows. **In-memory — resets on every restart/redeploy** (see "Known limitations"). |
| `agent_status.py` | Shared, in-memory run-history tracker for all 3 agents — records every scheduled AND manual run's outcome. Backs `GET /api/scheduler-status` (heartbeat + visible errors). Same in-memory caveat as `pending_store.py`. |
| `webhook_server.py` | The FastAPI app: manual trigger endpoints, the shared REST API (`/api/pending-actions`) all 3 dashboards use, and the background scheduler that runs each agent continuously. Reads `X_ZOHO_CATALYST_LISTEN_PORT` so it runs unchanged locally or on Catalyst AppSail. |
| `static/dlp/`, `static/oversharing/`, `static/job_tracker/` | Three separate no-build React dashboard pages, each polling the shared API every 3 seconds. |
| `app-config.json` | Zoho Catalyst AppSail deployment config — startup command, stack, env vars. |
| `test_dashboard_flow.py` | Integration tests proving webhook → background task → shared store → REST API → approve/reject works, with the LLM call mocked out. |

## Running it locally

```bash
pip install -r requirements.txt
export LLM_PROVIDER=groq
export GROQ_API_KEY=...            # free, instant signup at console.groq.com
export GMAIL_MODE=real             # or "mock" for safe sample data
export OVERSHARE_MODE=real         # or "mock"
export ENABLE_SCHEDULER=true
uvicorn webhook_server:app --reload --port 8000
```

Open:
- `http://localhost:8000/dashboard/dlp/`
- `http://localhost:8000/dashboard/oversharing/`
- `http://localhost:8000/dashboard/job-tracker/`

Force an immediate scan instead of waiting for the scheduler:
```bash
curl -X POST http://localhost:8000/webhooks/email
curl -X POST http://localhost:8000/webhooks/drive-share
curl -X POST http://localhost:8000/api/job-tracker/scan
```

## Real Gmail / Drive setup (optional — mock mode needs none of this)

1. console.cloud.google.com → new project → enable Gmail API + Google
   Drive API.
2. OAuth consent screen → External → add yourself as a test user.
3. Credentials → Create Credentials → OAuth client ID → Desktop app.
4. Download the JSON as `credentials.json` in this folder.
5. First run opens a browser once to approve Gmail read, Drive read,
   and Gmail send scopes together; `token.json` is cached after that.

**PowerShell users:** env vars only last for that terminal session —
re-set `GMAIL_MODE`, `OVERSHARE_MODE`, `LLM_PROVIDER`, `GROQ_API_KEY`
in any new window before running anything.

## Continuous background scanning

| Agent | Interval | Env var |
|---|---|---|
| DLP Email Agent | every 10 minutes | `DLP_POLL_SECONDS` |
| Oversharing Risk Agent | every 10 minutes | `OVERSHARE_POLL_SECONDS` |
| Job Application Tracker | every 10 minutes | `JOB_TRACKER_POLL_SECONDS` |

Set `ENABLE_SCHEDULER=false` for manual-only mode. Each agent's first
run is staggered (5s/35s/65s) so they don't all call the LLM provider
in the same instant. A failed scheduled run is caught, logged, and
retried next interval — never crashes the server or another agent.

## Verified without needing a real API key

```bash
pip install pytest
pytest test_dashboard_flow.py -v
```
Mocks only the LLM call and proves the rest of the pipeline (webhook →
background task → shared store → REST API → approve/reject → action)
genuinely works together.

## Deploying to Zoho Catalyst (AppSail)

```bash
npm install -g zcatalyst-cli
catalyst login
catalyst init
catalyst deploy appsail --name foundersofficeagent -ni
```

- **Use `python3`, not `python`**, in the startup command — Catalyst's
  `python_3_13` runtime only has `python3` on its PATH.
- **Catalyst's Python AppSail does not auto-install from
  `requirements.txt`.** Vendor dependencies into the project folder
  before deploying:
  ```bash
  py -m pip install --platform manylinux2014_x86_64 --only-binary=:all: \
      --python-version 3.13 --target . -r requirements.txt
  ```
- Once linked, `app-config.json`'s `"command"` and `env_variables`
  win on every future deploy, even over CLI flags or Console edits —
  keep real values there, not placeholders, before redeploying.
- If Gemini's free-tier daily cap is exhausted, `app-config.json`'s
  `LLM_PROVIDER=groq` with a real `GROQ_API_KEY` is the safer default
  to keep live.

## Known limitations (say these plainly if asked)

- **`pending_store` and each agent's dedup state are in-memory.** A
  restart or redeploy wipes the approval queue and any
  already-processed-email tracking. Production would be Redis or a
  small Postgres table with a TTL — same pattern already used
  elsewhere, just not wired in here yet.
- **No persistent log/metrics store.** Catalyst's own log API has been
  unreliable for this project when queried over a wide time window;
  logs are real (confirmed via direct `curl` + narrower time windows)
  but not yet piped anywhere durable. `agent_status.py` (below) covers
  the most urgent part of this gap without a new dependency.
- **Credentials are not deployed automatically.** `credentials.json`
  and `token.json` are gitignored on purpose (they're personal OAuth
  secrets) — they must be copied into whatever folder you deploy from,
  every time, or every agent fails every run with a clear
  `credentials.json not found` error (visible at
  `/api/scheduler-status`, see below).

### Fixed this session (previously listed here as limitations)

- **Batching** — DLP and Oversharing previously checked exactly 1
  email/file per run; Job Tracker already checked 5. All three now
  check `AGENT_BATCH_SIZE` (default 5, env-configurable) per run,
  scheduled or manual.
- **Scheduler heartbeat + manual-trigger visibility** — new
  `agent_status.py` records every run's outcome (scheduled or manual),
  and `GET /api/scheduler-status` exposes, per agent: last run time,
  last status, consecutive failures, a `stale` flag (true once a run is
  overdue by more than 2x its expected interval), and the last 10 runs'
  history with error detail. A manual trigger's response now also
  includes `"check_status_at": "/api/scheduler-status"` so a caller
  knows where to check the outcome, since the HTTP response itself
  returns before the real work finishes.

## Next steps to make this fully production-grade

- Swap `pending_store`'s in-memory list and each agent's dedup `set()`
  for Redis with a TTL, so both survive a restart.
- Add tracing (e.g. LangFuse) to measure latency/cost per run.
- Push `/api/scheduler-status`'s `stale` flag to a real alert channel
  (email/Slack/PagerDuty) instead of requiring someone to poll it.
