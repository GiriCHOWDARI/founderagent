# 🧭 Founder's Office Agent — 3 real, live agents, one shared architecture

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![Deployment](https://img.shields.io/badge/Deployed%20on-Zoho%20Catalyst%20AppSail-00B2A9)
![Scope](https://img.shields.io/badge/Scope-3%20agents%20only-blue)
![Human--in--the--loop](https://img.shields.io/badge/Safety-Human--in--the--loop-orange)

Built for the Matters.AI Founder's Office Engineer interview: a real,
**deployed**, multi-agent backend that watches your own Gmail and Google
Drive and surfaces things worth a human's attention — nothing is ever
changed automatically.

> **Scope, stated plainly:** exactly 3 agents, nothing else. No Slack
> integration, no Salesforce/CRM integration — an earlier prototype
> explored that shape but it was never deployed and has been removed
> from this codebase entirely.

## 📋 Table of contents

- [The 3 agents, at a glance](#-the-3-agents-at-a-glance)
- [What happens, step by step](#-what-happens-step-by-step)
- [Architecture diagram](#-architecture-diagram)
- [How human approval works](#-how-human-approval-works)
- [Every file, explained](#-every-file-explained)
- [Running it locally](#-running-it-locally)
- [Real Gmail / Drive setup](#-real-gmail--drive-setup-optional--mock-mode-needs-none-of-this)
- [Continuous background scanning](#-continuous-background-scanning)
- [Testing](#-verified-without-needing-a-real-api-key)
- [Deploying to Zoho Catalyst](#-deploying-to-zoho-catalyst-appsail)
- [Known limitations](#-known-limitations-say-these-plainly-if-asked)
- [Next steps](#-next-steps-to-make-this-fully-production-grade)

---

## 🤖 The 3 agents, at a glance

| | Agent | Watches | Dashboard | Can it change anything? |
|---|---|---|---|---|
| 🛡️ | **DLP Email Agent** | Gmail inbox (read-only) | `/dashboard/dlp/` | Only after a human clicks **Approve** |
| 📂 | **Oversharing Risk Agent** | Drive sharing settings (read-only) | `/dashboard/oversharing/` | Only after a human clicks **Approve** |
| 📬 | **Job Application Tracker** | Gmail inbox (read-only) | `/dashboard/job-tracker/` | **No** — purely informational, no approval step at all |

All three share **one** tool-calling core (`agent_core.py`) and run inside
**one** FastAPI process (`webhook_server.py`), each on its own 10-minute
background timer, in addition to being triggerable on demand.

## ⚙️ What happens, step by step

1. **Trigger** — the background scheduler fires each agent on its own
   timer (every 10 minutes for all 3), or a manual call to its webhook
   / scan endpoint.
2. A FastAPI `BackgroundTask` does the real work so the HTTP request
   itself returns instantly.
3. The agent calls `run_loop()` (`agent_core.py`) with its own tools
   and system prompt. The model reads real data (an email, a shared
   file) and **decides** — no regex/keyword rules — whether it's worth
   flagging.
4. **DLP and Oversharing:** a flagged item goes into the shared
   `pending_store` approval queue. The real remediation action
   (`quarantine_email` / `revoke_public_link`) only runs after a human
   clicks **Approve** on the dashboard — the model never executes it
   directly.
5. **Job Tracker:** flagged updates are just listed on its dashboard —
   nothing to approve, since nothing is ever changed.

## 🗺️ Architecture diagram

```mermaid
flowchart TD
    subgraph Entry["Entry points — where everything starts"]
        SCHED["⏱️ Background scheduler<br/>fires every 10 min<br/>(staggered 5s / 35s / 65s)"]
        MANUAL["🖱️ Manual trigger<br/>POST /webhooks/email<br/>POST /webhooks/drive-share<br/>POST /api/job-tracker/scan"]
    end

    subgraph Agents["Three agents — one shared core"]
        DLP["🛡️ DLP Email Agent"]
        OVER["📂 Oversharing Risk Agent"]
        JOB["📬 Job Tracker Agent"]
        CORE[["🧠 agent_core.run_loop()<br/>ONE tool-calling loop<br/>Groq primary · Gemini fallback"]]
    end

    GMAIL[("✉️ Real Gmail API<br/>read-only")]
    DRIVE[("📁 Real Drive API<br/>read-only")]
    QUEUE[["🗂️ pending_store<br/>shared, in-memory<br/>approval queue"]]

    DASH["📊 3 dashboards<br/>/dashboard/dlp /oversharing /job-tracker<br/>poll GET /api/pending-actions every 3s"]
    HUMAN{{"🙋 Human clicks<br/>Approve / Reject"}}
    ACTION["✅ Real action runs:<br/>quarantine_email() / revoke_public_link()<br/>(Job Tracker has NO write action)"]

    SCHED --> DLP & OVER & JOB
    MANUAL --> DLP & OVER & JOB
    DLP -.uses.-> CORE
    OVER -.uses.-> CORE
    JOB -.uses.-> CORE
    DLP -- reads --> GMAIL
    JOB -- reads --> GMAIL
    OVER -- reads --> DRIVE
    DLP -- flags if risky --> QUEUE
    OVER -- flags if risky --> QUEUE
    JOB -. "notes (always informational)" .-> DASH
    QUEUE --> DASH
    DASH --> HUMAN
    HUMAN -- "only path that triggers a real action" --> ACTION

    style SCHED fill:#fff4e5,stroke:#b8860b
    style MANUAL fill:#fff4e5,stroke:#b8860b
    style CORE fill:#1b2a4a,stroke:#1b2a4a,color:#fff
    style QUEUE fill:#fdecea,stroke:#b03030
    style ACTION fill:#1f7a3d,stroke:#1f7a3d,color:#fff
    style HUMAN fill:#eafaf1,stroke:#1f7a3d
```

Every agent is built on the same loop (`agent_core.py`'s `run_loop`):
give the model a system prompt + a list of Python functions as tools;
let it decide which to call; execute and feed the result back; repeat
until it gives a final answer. **Only the tools and the prompt differ
per agent — that reusability is the point.**

## 🔒 How human approval works

```mermaid
sequenceDiagram
    participant S as Scheduler / webhook
    participant A as Agent (DLP or Oversharing)
    participant Q as pending_store
    participant D as Dashboard
    participant H as Human

    S->>A: trigger
    A->>A: LLM reads real data, decides
    alt looks risky
        A->>Q: flag_for_review(summary)
        Q-->>D: new row appears (polled every 3s)
        D->>H: shown on screen
        H->>D: clicks Approve
        D->>A: POST /api/pending-actions/{id}/decision
        A->>A: ONLY NOW: quarantine_email() / revoke_public_link() runs
    else looks fine
        A->>A: stops — nothing written anywhere
    end
```

Neither security agent is ever given a tool that can really change your
Gmail or Drive — `quarantine_email()` and `revoke_public_link()` only
print what they would do. A human's click is the **only** path in the
entire codebase that reaches real remediation.

## 📁 Every file, explained

<details open>
<summary><b>Core engine</b> — shared by all 3 agents</summary>

| File | What it is |
|---|---|
| `agent_core.py` | The provider-agnostic tool-calling loop (Groq, with Gemini fallback via `LLM_PROVIDER`). None of the 3 agent files talk to an LLM SDK directly — they only define *what* the agent should do. |
| `webhook_server.py` | The FastAPI app: manual trigger endpoints, the shared REST API (`/api/pending-actions`) all 3 dashboards use, and the background scheduler that runs each agent continuously. Reads `X_ZOHO_CATALYST_LISTEN_PORT` so it runs unchanged locally or on Catalyst AppSail. |
| `pending_store.py` | The shared, in-memory approval queue, tagged with `agent_source` so each dashboard filters to its own agent's rows. **In-memory — resets on every restart/redeploy** (see Known limitations). |
| `agent_status.py` | Shared, in-memory run-history tracker for all 3 agents — records every scheduled **and** manual run's outcome. Backs `GET /api/scheduler-status` (heartbeat + visible errors). Same in-memory caveat as `pending_store.py`. |
| `gmail_real_client.py` | Real (read-only) Gmail + Drive access via OAuth2. Structurally has no write path for reading — it can't modify your inbox or Drive by mistake. The one write capability, `send_email`, is scoped only to emailing yourself (Job Tracker's optional offer-alert). |

</details>

<details open>
<summary><b>🛡️ DLP Email Agent</b></summary>

| File | What it is |
|---|---|
| `dlp_agent.py` | This agent's system prompt + its 3 tools, run through the shared `agent_core.run_loop`. |
| `dlp_tools.py` | The "hands": `fetch_new_email` (real or mock, via `GMAIL_MODE`), `flag_for_review` (really writes to `pending_store`), `quarantine_email` (always simulated — print only, by design). |

</details>

<details open>
<summary><b>📂 Oversharing Risk Agent</b></summary>

| File | What it is |
|---|---|
| `oversharing_agent.py` | This agent's system prompt + its 3 tools. |
| `oversharing_tools.py` | `fetch_shared_files` (real Drive sharing metadata — file names + who it's shared with, **never** file contents), `flag_for_review` (writes into the **same** `pending_store` as DLP), `revoke_public_link` (simulated — print only). |

</details>

<details open>
<summary><b>📬 Job Application Tracker</b></summary>

| File | What it is |
|---|---|
| `job_tracker_agent.py` | This agent's system prompt + its 2 tools. No "take a real action" tool exists here at all. |
| `job_tracker_tools.py` | `fetch_recent_job_emails` (real Gmail, read-only, wider 3-day window), `note_job_update` (writes straight to its own dashboard — **not** the approval queue, since there's nothing to approve). |

</details>

<details>
<summary><b>Frontend, config & tests</b></summary>

| File | What it is |
|---|---|
| `static/dlp/`, `static/oversharing/`, `static/job_tracker/` | Three separate no-build React dashboard pages, each polling the shared API every 3 seconds. |
| `app-config.json` | Zoho Catalyst AppSail deployment config — startup command, stack, env vars. |
| `test_dashboard_flow.py` | Integration tests proving webhook → background task → shared store → REST API → approve/reject works, with the LLM call mocked out. |

</details>

## 🏃 Running it locally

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

## 🔑 Real Gmail / Drive setup (optional — mock mode needs none of this)

1. console.cloud.google.com → new project → enable Gmail API + Google
   Drive API.
2. OAuth consent screen → External → add yourself as a test user.
3. Credentials → Create Credentials → OAuth client ID → Desktop app.
4. Download the JSON as `credentials.json` in this folder.
5. First run opens a browser once to approve Gmail read, Drive read,
   and Gmail send scopes together; `token.json` is cached after that.

> **PowerShell users:** env vars only last for that terminal session —
> re-set `GMAIL_MODE`, `OVERSHARE_MODE`, `LLM_PROVIDER`, `GROQ_API_KEY`
> in any new window before running anything.

> ⚠️ **Do this in a separate copy of the folder if you also deploy from
> here.** Running `pip install --target .` on Windows to fix a local
> dependency problem downloads **Windows** binaries — if that same
> folder then gets deployed to Catalyst's Linux server, the server
> crashes with import errors that look like code bugs but aren't. See
> the ⚠️ note under "Deploying to Zoho Catalyst" below.

## ⏰ Continuous background scanning

| Agent | Interval | Env var |
|---|---|---|
| 🛡️ DLP Email Agent | every 10 minutes | `DLP_POLL_SECONDS` |
| 📂 Oversharing Risk Agent | every 10 minutes | `OVERSHARE_POLL_SECONDS` |
| 📬 Job Application Tracker | every 10 minutes | `JOB_TRACKER_POLL_SECONDS` |

Set `ENABLE_SCHEDULER=false` for manual-only mode. Each agent's first
run is staggered (5s/35s/65s) so they don't all call the LLM provider
in the same instant. A failed scheduled run is caught, logged, and
retried next interval — never crashes the server or another agent.

## ✅ Verified without needing a real API key

```bash
pip install pytest
pytest test_dashboard_flow.py -v
```
Mocks only the LLM call and proves the rest of the pipeline (webhook →
background task → shared store → REST API → approve/reject → action)
genuinely works together.

## ☁️ Deploying to Zoho Catalyst (AppSail)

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
  before deploying — and critically, target **Linux wheels**, even
  from a Windows machine:
  ```bash
  py -m pip install --target . -r requirements.txt --upgrade --no-cache-dir \
      --platform manylinux2014_x86_64 --only-binary=:all: \
      --python-version 3.13 --implementation cp --abi cp313
  ```
  > ⚠️ **This flag set is not optional on Windows.** A plain
  > `pip install --target .` (no `--platform`/`--only-binary` flags)
  > downloads **Windows**-compiled binaries for packages like
  > `pydantic_core`, `cryptography`, and `jiter`. Deploying that folder
  > as-is crashes the live Catalyst service with errors like
  > `ImportError: cannot import name 'ArgsKwargs' from
  > 'pydantic_core._pydantic_core'` — which looks like a dependency
  > version conflict but is actually a Windows-binary-on-Linux
  > mismatch. If you ever need to run something locally on Windows in
  > this same folder (e.g. regenerating `token.json`), do it in a
  > **separate copy** of the folder, never the one you deploy from.
- Once linked, `app-config.json`'s `"command"` and `env_variables`
  win on every future deploy, even over CLI flags or Console edits —
  keep real values there, not placeholders, before redeploying.
- If Gemini's free-tier daily cap is exhausted, `app-config.json`'s
  `LLM_PROVIDER=groq` with a real `GROQ_API_KEY` is the safer default
  to keep live.

## ⚠️ Known limitations (say these plainly if asked)

- **`pending_store` and each agent's dedup state are in-memory.** A
  restart or redeploy wipes the approval queue and any
  already-processed-email tracking. Production would be Redis or a
  small Postgres table with a TTL — same pattern already used
  elsewhere, just not wired in here yet.
- **No persistent log/metrics store.** Catalyst's own log API has been
  unreliable for this project when queried over a wide time window;
  logs are real (confirmed via direct `curl` + narrower time windows)
  but not yet piped anywhere durable. `agent_status.py` covers the
  most urgent part of this gap without a new dependency.
- **Credentials are not deployed automatically.** `credentials.json`
  and `token.json` are gitignored on purpose (they're personal OAuth
  secrets) — they must be copied into whatever folder you deploy from,
  every time, or every agent fails every run with a clear
  `credentials.json not found` error (visible at
  `/api/scheduler-status`).
- **Local dependency fixes can silently break the deployed build**, as
  described above — Windows wheels vendored for a local run will crash
  the Linux server if that same folder is deployed without re-running
  the `--platform manylinux2014_x86_64` install first.

<details>
<summary><b>Fixed this session (previously listed here as limitations)</b></summary>

- **Batching** — DLP and Oversharing previously checked exactly 1
  email/file per run; Job Tracker already checked 5. All three now
  check `AGENT_BATCH_SIZE` (default 5, env-configurable) per run,
  scheduled or manual.
- **Scheduler heartbeat + manual-trigger visibility** — `agent_status.py`
  records every run's outcome (scheduled or manual), and
  `GET /api/scheduler-status` exposes, per agent: last run time, last
  status, consecutive failures, a `stale` flag (true once a run is
  overdue by more than 2x its expected interval), and the last 10 runs'
  history with error detail. A manual trigger's response now also
  includes `"check_status_at": "/api/scheduler-status"` so a caller
  knows where to check the outcome, since the HTTP response itself
  returns before the real work finishes.

</details>

## 🚀 Next steps to make this fully production-grade

- Swap `pending_store`'s in-memory list and each agent's dedup `set()`
  for Redis with a TTL, so both survive a restart.
- Add tracing (e.g. LangFuse) to measure latency/cost per run.
- Push `/api/scheduler-status`'s `stale` flag to a real alert channel
  (email/Slack/PagerDuty) instead of requiring someone to poll it.
