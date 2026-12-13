# Founder's Office Agent Demos — four use cases, one shared architecture

Demonstrates the exact pattern in Matters.AI's Founder's Office Engineer JD:

> "Identify manual, repetitive workflows ... and replace them with agentic
> systems ... use LLM APIs, tool calling, and MCP to connect with our
> stack — including Salesforce, Slack, Notion..."

- **`agent.py`** — the core agent loop, run manually (Level 1): sales-lead
  triage from Slack → CRM.
- **`webhook_server.py`** — the same agent, now triggered automatically by
  a real, signed Slack webhook, with idempotency and a Salesforce OAuth2
  client (Level 2 — "production shape").
- **Level 3, the one to lead with — a mini DSPM review platform, reusing
  the exact same architecture, mapped to two real data-security
  scenarios, each with its OWN dashboard page, plus a personal add-on:**
  - `dlp_agent.py` — sensitive data **in transit**: scans your REAL Gmail
    inbox (read-only) for PII/account numbers/SSNs. Own dashboard at
    `/dashboard/dlp/`.
  - `oversharing_agent.py` — sensitive data **exposed via sharing**: scans
    your REAL Google Drive files' sharing settings (read-only metadata —
    file names and sharing state, never contents) for things like "anyone
    with the link" on a sensitive-sounding file. Own dashboard at
    `/dashboard/oversharing/`.
  - `job_tracker_agent.py` — a personal add-on, not part of the DSPM
    pitch: scans your real Gmail (read-only) for job-application status
    updates (offers, next steps, rejections). Own dashboard at
    `/dashboard/job-tracker/`.

  Each agent is independent and gets its own dashboard page (useful to
  demo one at a time), but all of them write into the same
  `pending_store` and the same REST API, so the underlying architecture
  is still proven to be shared, not duplicated per agent.

  (There was originally a third security agent, "Shadow SaaS" — checking
  which third-party apps have OAuth access to your account. It's been
  dropped: Google only exposes an API to list third-party OAuth grants
  for Workspace *admins* managing a whole company domain, not for an
  individual personal Gmail account, so there was no way to make it real
  tonight. `dlp_agent.py` and `oversharing_agent.py` are both fully real.)

**Why four use cases matter more than one:** building agents 2–4 took a
fraction of the time of the first one, because the architecture (webhook
→ background task → tool-calling agent → human-approval gate → action)
never changes — only the tools and system prompt do. `agent_core.py` is
the one file that talks to an LLM at all; every agent just plugs its own
tools into it. That reusability is the actual leverage a Founder's
Office engineer is hired to create, and demonstrating it across several
different use cases is a stronger signal than any one demo alone.

## What it does

1. **Trigger**: either you run `agent.py` manually, or a Slack event hits
   `POST /webhooks/slack` on the FastAPI server in real time.
2. The webhook server verifies the request is really from Slack (HMAC
   signature check), dedupes it (so a retried delivery doesn't double-fire),
   acknowledges Slack within milliseconds, then hands off to the agent in
   a background task.
3. Uses Claude's native tool-calling to **decide** which message is an
   actual new sales lead vs. noise (no regex/keyword rules — the model
   reasons about it).
4. Before writing anything to the CRM, it calls `notify_human_for_approval`
   — a stand-in for the "review UI" the JD asks for, so an agent never
   silently takes an external, irreversible action.
5. Creates the lead in Salesforce via `salesforce_oauth.py`'s OAuth2 client
   (auto-refreshing the access token) and reports what it did.

## Architecture (Level 2)

```
Slack event ──▶ POST /webhooks/slack (FastAPI)
                    │
                    ├─ verify HMAC signature  ──✗── 401, drop
                    ├─ dedup on event_id      ──✗── "duplicate_ignored", drop
                    ├─ return 200 immediately (Slack needs this in ~3s)
                    │
                    └─▶ BackgroundTask: run_agent(message text)
                              │
                              ├─ tool_use: fetch_unread_slack_messages (mock)
                              ├─ tool_use: notify_human_for_approval   (mock)
                              └─ tool_use: create_crm_lead
                                      │
                                      └─▶ SalesforceOAuthClient.create_lead()
                                              ├─ get_access_token() — reuse if valid,
                                              │   else refresh via refresh_token
                                              └─ POST /sobjects/Lead (mock HTTP call)
```

## Why each piece of technology, specifically (your talking points tonight)

- **FastAPI, not Flask/Django, for the webhook layer** — webhooks are I/O-bound
  (wait on Slack, wait on Salesforce, wait on Claude); FastAPI's native
  `async def` + `BackgroundTasks` let the server ack Slack in milliseconds
  while the real work happens after the response is sent. Flask can do this
  too but needs an extra task queue (Celery/RQ) to get the same effect —
  more moving parts than a 3-day prototype needs.
- **HMAC-SHA256 signature verification** — this is Slack's (and most
  providers') standard webhook-auth scheme. Rejecting anything that doesn't
  verify stops a spoofed request before it ever reaches the agent — the
  single most important check in the whole file, and extra-relevant at a
  data-security company.
- **In-memory `set()` for dedup (not a database)** — intentionally simple
  for a prototype; the comment in the code calls out that production would
  use Redis with a TTL instead, which is exactly the Redis experience you
  already have from the AI Failure Triage Agent project.
- **A dedicated `SalesforceOAuthClient` class, not inline token logic** —
  isolating token refresh/caching behind one method (`get_access_token()`)
  means every API call automatically gets a valid token and the rest of
  the codebase never has to think about OAuth expiry at all.
- **BackgroundTasks over a full queue (Celery/SQS) for this prototype** —
  right-sized for a single-process v1 you can ship "in hours." The README
  explicitly flags the queue upgrade path for when volume grows — showing
  you know the next step without over-engineering the first one.

## Why it's built this way (worth saying out loud in the interview)

- **No agent framework** — the JD lists LangGraph/CrewAI/n8n under "good
  to have," which is a signal they want to see you understand the raw
  tool-calling loop itself, not just that you can wire up a no-code tool.
  This is ~120 lines of plain Python + the Anthropic SDK.
- **Human-in-the-loop by design** — every write to an external system is
  preceded by an approval step. This is the single most important
  pattern for an agent operating on real company data (sales, CRM, etc.),
  and doubly so at a company whose product *is* data security.
- **Mocked external tools, real agent loop** — `tools.py` has mock Slack/CRM
  calls so this can be demoed/tested without real credentials. Swapping a
  mock for the real Salesforce/Slack REST call (with OAuth2) is a small,
  isolated change — the agent loop itself doesn't need to know the
  difference.
- **Guardrail against runaway loops** — `max_turns` caps how many
  tool-calling turns the agent can take, so a bug can't spin forever
  burning API calls.

## Running it — Level 1 (manual agent)

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...   # your own key
python agent.py
```

Or with Gemini's free tier instead (no Anthropic billing needed):
```bash
export LLM_PROVIDER=gemini
export GEMINI_API_KEY=...
python agent.py
```

Or with Groq's free tier (higher daily limit than Gemini's free tier —
good fallback if you hit Gemini's 20-requests/day cap, which is easy to
do while testing):
```bash
export LLM_PROVIDER=groq
export GROQ_API_KEY=...   # free, instant signup at console.groq.com
python agent.py
```

Expected output: the agent reads two mock Slack messages, correctly
identifies the Arjun Mehta message as a real lead (and ignores the Globex
renewal reminder), calls `notify_human_for_approval`, then calls
`create_crm_lead`, and prints a one-line summary.

### Why it's swappable between Claude, Gemini, and Groq

`agent_core.py` is the only file that talks to a model. It exposes one
function, `run_loop(system_prompt, tools, tool_impl, user_task)`, and
internally picks between three private functions — `_run_anthropic`,
`_run_gemini`, and `_run_groq` — based on the `LLM_PROVIDER` env var. All
three implement the exact same loop shape (send tools + history → if the
model wants a tool, run it and feed the real result back → repeat), just
in each provider's own request/response format (Groq's is OpenAI-
compatible, which is a separate conversion from Anthropic's and Gemini's).
`agent.py` and `dlp_agent.py` never touch any SDK directly — they only
define *what* the agent should do (the tools and the system prompt), not
*which model* answers. That's the
actual point worth saying out loud in the interview: the JD mentions both
Claude and OpenAI APIs, and this is what "not locked to one vendor" looks
like in code, not just in a sentence on a resume.

## Running it — Level 2 (webhook-triggered, production shape)

Terminal 1 — start the server:
```bash
export ANTHROPIC_API_KEY=sk-ant-...        # or: export LLM_PROVIDER=gemini / GEMINI_API_KEY=...
export SLACK_SIGNING_SECRET=dev_secret_for_local_testing
uvicorn webhook_server:app --reload --port 8000
```

Terminal 2 — simulate Slack sending events (no real Slack app needed):
```bash
export SLACK_SIGNING_SECRET=dev_secret_for_local_testing
python test_webhook_locally.py
```

Expected: the first event is `accepted`, an identical retry of the same
`event_id` is `duplicate_ignored`, and a second unrelated message is
`accepted` but the agent decides to take no action. Check the server's
terminal to watch the background agent run in real time.

This has been run and verified locally — signature verification and
idempotency both behave exactly as described above.

## Real Gmail / Drive setup (optional — mock mode needs none of this)

The DLP Email Agent can read your ACTUAL Gmail, and the Oversharing Risk
Agent can read your ACTUAL Drive files' sharing settings, instead of mock
data. Read-only, by design, for both — the code has no path to ever
modify your real inbox or Drive; `quarantine_email` and
`revoke_public_link` stay print statements even in real mode, so there's
nothing for a bug to misfire. The one exception is `send_email` in
`gmail_real_client.py` — used only by the personal Job Tracker's "email
me on offers" alert (see "Continuous background scanning" below); it can
only send a new email to yourself, never read, delete, or modify anything.

One-time setup:
1. Go to console.cloud.google.com → create a new project.
2. APIs & Services → Library → search "Gmail API" → Enable. Then search
   "Google Drive API" → Enable (needed for the Oversharing agent too).
3. APIs & Services → OAuth consent screen → External → fill in an app
   name and your email → **add yourself as a Test user** (under
   "Audience" / "Test users") so Google doesn't block your own sign-in
   with an "unverified app" error → save through the remaining steps.
4. APIs & Services → Credentials → Create Credentials → OAuth client ID
   → Application type: **Desktop app** → Create.
5. Download the JSON, rename it `credentials.json`, put it in this folder
   (next to `agent.py`).

Then run with real Gmail + Drive:
```bash
export GMAIL_MODE=real
export OVERSHARE_MODE=real
export LLM_PROVIDER=gemini
export GEMINI_API_KEY=your_real_key
python dlp_agent.py
```
(First run opens a browser once to approve the Gmail read, Drive read,
and Gmail send scopes together — approve once, `token.json` is cached
after that. If you already had a `token.json` from before Drive or
gmail.send was added, delete it first so Google re-prompts for the new
scopes.)

**Important (PowerShell users):** `$env:VAR="value"` only lasts for that
one terminal window/session — if you close it or open a new one, you
must set all the env vars again before running anything. This is the
single most common "it broke!" moment: before running `webhook_server.py`
or any agent script in a *new* window, always re-set `GMAIL_MODE`,
`OVERSHARE_MODE`, `LLM_PROVIDER`, and `GEMINI_API_KEY` first.

First run opens your browser once to approve read-only access; after
that a `token.json` is cached so it won't ask again. **To go back to the
safe mock version instantly** (e.g. if anything about the real-mode setup
misbehaves before the interview), just unset `GMAIL_MODE` or set it to
`mock` — nothing else changes.

## Continuous background scanning (no button click / curl needed)

As of this version, each agent also runs itself automatically, on a
timer, from the moment `webhook_server.py` starts — you don't have to
click "Scan" or run a `curl` command for it to do anything:

| Agent | Default interval | Env var to change it |
|---|---|---|
| DLP Email Agent | every 10 minutes | `DLP_POLL_SECONDS` (seconds) |
| Oversharing Risk Agent | every 10 minutes | `OVERSHARE_POLL_SECONDS` (seconds) |
| Job Application Tracker | every 2 hours | `JOB_TRACKER_POLL_SECONDS` (seconds) |

Set `ENABLE_SCHEDULER=false` to turn this off entirely and go back to
manual-only (webhook / "Scan" button). Each agent's first automatic run
is staggered a few seconds apart on startup so all three don't call the
LLM provider at the same instant. A failed scheduled run (e.g. a
transient API hiccup) is caught, logged, and retried on the next
interval — it never crashes the server.

**Email alert on offers:** set `ENABLE_EMAIL_ALERTS=true` (with
`GMAIL_MODE=real`) and the Job Tracker will, in addition to logging the
update on its dashboard, send you one new email to your own address
whenever it finds a `high`-priority update (an offer/congratulations
message) — using the new `gmail.send`-scoped `send_email` function
described above. This is additive: the dashboard row still always
appears either way; the email is just a heads-up so you don't have to
have the dashboard open to notice it.

**Current scope, stated plainly:** this is a simple one-way alert email
(plain text, sent to yourself, no reply/thread handling) — it is not a
notification system with templates, digesting, or multi-channel delivery.
That's intentional for this prototype; "add HTML formatting / Slack
delivery / digest batching" would be a natural, low-effort next step, not
a redesign.

## Running it — Level 3 (two security agents, each its own dashboard, plus a job tracker)

Terminal 1 — start the server (one server, serving all three dashboard pages, and now scanning continuously on its own):
```bash
export LLM_PROVIDER=gemini
export GEMINI_API_KEY=...
export GMAIL_MODE=real          # or "mock" for safe sample data
export OVERSHARE_MODE=real      # or "mock" for safe sample data
export ENABLE_EMAIL_ALERTS=true # optional: email yourself on job offers found
python webhook_server.py
```

Open each agent's own dashboard page — they're separate URLs, so you can
demo one at a time:
- **http://localhost:8000/dashboard/dlp/** — DLP Email Agent (real Gmail)
- **http://localhost:8000/dashboard/oversharing/** — Oversharing Risk Agent (real Drive)
- **http://localhost:8000/dashboard/job-tracker/** — Job Application Tracker (real Gmail, personal)

Each page is a real, working React page (table/stats, live state,
Approve/Reject where relevant), polling your own backend every 3 seconds.
A small nav bar at the top of each page links to the other two.

Each agent now scans on its own timer automatically (see "Continuous
background scanning" above), so you don't have to do anything else —
but you can still force an immediate scan instead of waiting:

Terminal 2 — trigger either security agent right now:
```bash
curl -X POST http://localhost:8000/webhooks/email          # DLP Email Agent
curl -X POST http://localhost:8000/webhooks/drive-share     # Oversharing Risk Agent
```
(The Job Tracker's own dashboard still has its own "Scan recent emails"
button for an immediate on-demand check too — it's personal, not part of
the security-agent review flow.)

Watch the relevant dashboard: within a few seconds of each call, a new
row appears — e.g. "Email to finance@partner-vendor.com contains a bank
account/routing number and an SSN in plain text" (DLP, HIGH), or
"Q4_Payroll_Compensation.xlsx is shared 'anyone with the link'"
(Oversharing, HIGH). Click **Approve** on any row and watch it flip to
**approved** in real time — check the server terminal and you'll see the
*correct* simulated remediation print for that specific agent
(`[Gmail] Would apply 'DLP-Quarantine' label...` or `[Drive] Would revoke
public link...`), proving each agent's action only runs *after* your
click, never before.

## Verified without needing a real API key

`test_dashboard_flow.py` is a real integration test that mocks out only
the LLM call (the one piece that needs a live ANTHROPIC_API_KEY) and
proves everything else — webhook → background task → shared store →
REST API → approve/reject decision → post-approval action — genuinely
works together:

```bash
pip install pytest
pytest test_dashboard_flow.py -v
```

This has been run and passes. Mentioning this test in the interview is a
good signal on its own: it shows you think about testing agentic
pipelines by isolating the non-deterministic LLM call from the
deterministic plumbing around it, rather than either skipping tests
entirely or trying to assert on exact model output.

## Running it with Docker

```bash
docker build -t founders-office-agent .
docker run -p 8000:8000 \
  -e ANTHROPIC_API_KEY=sk-ant-... \
  -e SLACK_SIGNING_SECRET=your_secret \
  founders-office-agent
```

## Code walkthrough — what each file does (read this before explaining the project out loud)

| File | What it is |
|---|---|
| `tools.py` / `dlp_tools.py` / `oversharing_tools.py` / `job_tracker_tools.py` | The "hands" of each agent — mocked or real external actions (fetch Slack/email/shared-files, write CRM lead, flag for review, quarantine/revoke). These are the only files you'd change to make any demo "real". |
| `agent.py` / `dlp_agent.py` / `oversharing_agent.py` / `job_tracker_agent.py` | Defines WHAT each agent does: which tools it can call and its system prompt. Nearly identical structure across all four files on purpose — proves the pattern is reusable. |
| `agent_core.py` | The provider-agnostic loop itself — the turn-by-turn tool-calling cycle, implemented once for Claude and once for Gemini, picked at runtime by `LLM_PROVIDER`. None of the agent files import an SDK directly. |
| `gmail_real_client.py` | Real (read-only) Gmail + Drive access via OAuth2 — used by `dlp_tools.py` (when `GMAIL_MODE=real`), `oversharing_tools.py` (when `OVERSHARE_MODE=real`), and `job_tracker_tools.py`. Structurally has no write path, so it can't modify your inbox or Drive even by mistake. |
| `pending_store.py` | The shared, thread-safe "database" of actions/updates, tagged with `agent_source` so each dashboard page can filter to just its own agent's rows while still proving the underlying store/API is shared. In-memory for this demo; swap for Postgres/SQLite to survive a restart. |
| `salesforce_oauth.py` | A standalone OAuth2 token lifecycle manager — caching + auto-refresh — used by the Slack/CRM demo (Level 1/2). Not connected to the Level 3 security agents. |
| `webhook_server.py` | The FastAPI app tying everything together: the Slack/email/drive-share webhooks, the job-tracker scan endpoint, and the plain REST API (`/api/pending-actions`) all three dashboards talk to — including dispatching the *correct* remediation action per agent on approval. Reads `X_ZOHO_CATALYST_LISTEN_PORT` so the same file runs locally or on Catalyst AppSail unchanged. |
| `static/dlp/index.html`, `static/oversharing/index.html`, `static/job_tracker/index.html` | Three separate React dashboard pages — genuine React (hooks: `useState`/`useEffect`/`useCallback`), no npm build step. Each is its own standalone page with a small nav linking to the other two. |
| `app-config.json` | Zoho Catalyst AppSail deployment config — startup command, Python stack version, env vars. See "Deploying to Zoho Catalyst" below. |
| `test_dashboard_flow.py` | Integration tests proving the whole pipeline works for both security agents, with each agent's LLM call mocked out. |
| `test_webhook_locally.py` | A script that sends correctly-signed fake Slack events to prove signature verification + idempotency. |

If asked to extend this live in the interview, the easiest, most
impressive small addition is: add a `risk_level == "high"` auto-escalation
(e.g. also log a warning) in `flag_for_review`, since it only takes a
couple of lines and ties directly back into "measure impact ruthlessly."

## Deploying to Zoho Catalyst (AppSail)

This runs as a persistent Python server, so it deploys as a Catalyst
**AppSail** (not a Function — AppSail is for long-running processes,
Functions are for stateless per-request handlers). `webhook_server.py`
already reads `X_ZOHO_CATALYST_LISTEN_PORT` so the exact same file works
locally and on Catalyst, no code fork needed.

**Order matters for the real-Gmail part**: the Google OAuth login has to
happen on your own machine first (it opens a browser), not on the
Catalyst server (no browser there):

1. Locally: `GMAIL_MODE=real python dlp_agent.py` once — approves access,
   writes `token.json` into this folder.
2. Then deploy — `credentials.json` and `token.json` go up with the rest
   of the code, so the deployed server reuses the already-approved token
   (refreshing silently) and never needs a browser itself.

```bash
npm install -g zcatalyst-cli
catalyst login                      # one-time, opens your browser
catalyst init                       # interactive: pick org, create/select project
catalyst deploy appsail --name founders-office-agent \
  --build-path "/absolute/path/to/agent_project" \
  --stack python_3_13 \
  --command "python3 webhook_server.py" -ni
```

**Important: use `python3`, not `python`, in the command.** Catalyst's
`python_3_13` managed runtime only has a `python3` binary on its PATH —
`python webhook_server.py` fails at startup with `No such file or
directory (os error 2)`, which then surfaces on the AppSail URL as
`{"status":"failure","data":{"message":"Execution failed. Please check
the startup command or port."}}`.

**Important: Catalyst's Python AppSail does NOT auto-install from
`requirements.txt`.** Unlike some other PaaS platforms, there is no build
step that runs `pip install` for you — if you skip this, the deployed
server crashes immediately with `ModuleNotFoundError: No module named
'fastapi'` (or whichever package it hits first), because the libraries
simply aren't there. You have to vendor them into the project folder
yourself before deploying, and since you're deploying from Windows to a
Linux server, you must force Linux-compatible wheels regardless of your
own OS:
```bash
py -m pip install --platform manylinux2014_x86_64 --only-binary=:all: --python-version 3.13 --target . -r requirements.txt
```
This downloads every dependency as a folder directly inside
`agent_project` (alongside the `.py` files) — that's expected, not a
mistake, and it's exactly why `catalyst deploy appsail`'s `--build-path`
zips and uploads this whole folder. Re-run this command (and redeploy)
any time you add a new entry to `requirements.txt`.

**Once the app is linked (after the first `catalyst init` + deploy),
`app-config.json`'s `"command"` field wins on every future deploy, even
over a different `--command` flag passed on the CLI** — so make sure
`app-config.json` says `"python3 webhook_server.py"` too (it already
does in this repo) before redeploying, or a stale `--command` flag will
silently be ignored.

Before deploying, put your real API key into `app-config.json`'s
`env_variables` (placeholder values are there now) — on a *linked*
AppSail service, `app-config.json` is the only source of truth for env
vars on every deploy; values set only in the Console get wiped on the
next CLI deploy.

**If Gemini's free-tier daily cap (20 requests/day) is exhausted** (easy
to hit while testing), keep `app-config.json`'s `LLM_PROVIDER` set to
`"groq"` with a real `GROQ_API_KEY` from console.groq.com — Groq's free
tier has a much higher daily limit, so it's the safer default to have
live during the interview
itself.

`catalyst_auth: false` in `app-config.json` is intentional — this app
handles its own thing (no destructive write-back ever happens without
human approval in the dashboard), so it doesn't need Catalyst's own SSO
layer wrapping it.

After deploying, Catalyst prints a URL like
`https://founders-office-agent-<ZAID>.development.catalystappsail.com` —
open `/dashboard/dlp/`, `/dashboard/oversharing/`, or `/dashboard/job-tracker/`
on it for the live versions.

## Next steps to make this fully "real"

- Replace `tools.py`'s mock Slack fetch and `salesforce_oauth.py`'s mock
  HTTP calls with real ones — the structure (signature verify, token
  refresh, idempotency) doesn't change, only the bodies of a few functions do.
- Swap the in-memory dedup `set()` for Redis with a TTL once this runs
  beyond a single process / needs to survive restarts.
- Replace `print()`-based "approval" with a real review UI (a small
  React/Next.js table of pending actions with Approve/Reject buttons —
  exactly the other half of this JD).
- Add tracing (e.g. LangFuse) to measure latency/cost per run and track
  "hours saved" the way the JD's "measure impact ruthlessly" line asks for.
