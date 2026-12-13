"""
FastAPI webhook receiver that turns Friday's manual-run agent into a
real, event-driven service -- the production shape the JD actually
describes ("ship v1s in hours", "use ... tool calling ... to connect
with Slack").

Covers, end to end, the exact backend patterns interviewers probe for:
  - Signature verification (HMAC) so only real Slack requests are trusted.
  - Respond fast (<3s), do the real work in a FastAPI BackgroundTask --
    Slack retries aggressively if you don't ack quickly.
  - Idempotency / dedup on Slack's event_id so a retried webhook delivery
    doesn't trigger the agent twice.
  - Clear separation of "trusted instruction" (this code) vs "untrusted
    data" (the Slack message text itself is just content fed to the
    model, never treated as a command to the server).

Run it:
    pip install fastapi uvicorn httpx
    export SLACK_SIGNING_SECRET=your_secret_here
    uvicorn webhook_server:app --reload --port 8000

Test it (simulates a Slack event without needing a real Slack app):
    python test_webhook_locally.py
"""

import asyncio
import hashlib
import hmac
import os
import time

from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent import run_agent
from dlp_agent import run_dlp_agent
from oversharing_agent import run_oversharing_agent
from job_tracker_agent import run_job_tracker_agent
from salesforce_oauth import SalesforceOAuthClient
import pending_store

app = FastAPI(title="Founder's Office Agent Webhook Service")

# The no-build React dashboard (index.html) is opened straight from this
# same origin in the simplest setup, but CORS is enabled anyway so it
# also works if you serve it separately (e.g. via `python -m http.server`).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

SLACK_SIGNING_SECRET = os.environ.get("SLACK_SIGNING_SECRET", "dev_secret_for_local_testing")

# In-memory dedup store. In production this would be Redis with a TTL
# (your own stack already has Redis experience from the AI Failure
# Triage Agent project -- same pattern applies here).
_seen_event_ids: set[str] = set()

sfdc = SalesforceOAuthClient(
    client_id=os.environ.get("SFDC_CLIENT_ID", "mock"),
    client_secret=os.environ.get("SFDC_CLIENT_SECRET", "mock"),
    refresh_token=os.environ.get("SFDC_REFRESH_TOKEN", "mock"),
)


def verify_slack_signature(request_body: bytes, timestamp: str, signature: str) -> bool:
    """Slack's documented HMAC-SHA256 signature scheme.

    Rejects:
      - requests older than 5 minutes (replay-attack protection)
      - requests whose signature doesn't match our computed one
    """
    if abs(time.time() - float(timestamp)) > 60 * 5:
        return False

    basestring = f"v0:{timestamp}:{request_body.decode()}"
    computed = "v0=" + hmac.new(
        SLACK_SIGNING_SECRET.encode(), basestring.encode(), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(computed, signature)


@app.post("/webhooks/slack")
async def slack_webhook(request: Request, background_tasks: BackgroundTasks):
    body = await request.body()
    timestamp = request.headers.get("X-Slack-Request-Timestamp", "")
    signature = request.headers.get("X-Slack-Signature", "")

    if not verify_slack_signature(body, timestamp, signature):
        # Security-first: a security-data company's interviewer WILL ask
        # what happens on a bad signature. Answer: reject outright, log
        # it, never process the payload.
        raise HTTPException(status_code=401, detail="Invalid signature")

    payload = await request.json()

    # Slack's URL verification handshake (first-time setup)
    if payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge")}

    event = payload.get("event", {})
    event_id = payload.get("event_id")

    if event_id in _seen_event_ids:
        # Idempotency: Slack retries on any non-2xx or slow response.
        # Without this check a flaky network blip could fire the agent
        # (and create a duplicate CRM lead) twice for the same message.
        return {"status": "duplicate_ignored"}
    _seen_event_ids.add(event_id)

    # Respond within Slack's ~3s window immediately; do the actual agent
    # run in the background so this request returns fast.
    background_tasks.add_task(handle_slack_message_event, event)

    return {"status": "accepted"}


def handle_slack_message_event(event: dict):
    """Runs out-of-band after the webhook has already returned 200.

    The message text is UNTRUSTED DATA passed to the model as content to
    reason about -- never interpreted as an instruction to this server
    itself. That boundary is the single most important security property
    of this whole service, worth stating explicitly in the interview.
    """
    text = event.get("text", "")
    print(f"[Background] Processing Slack message: {text!r}")
    run_agent(
        f"A new Slack message came in: {text!r}. If this describes a new "
        f"sales lead, extract it and get it into the CRM (with human "
        f"approval first). Otherwise do nothing and say why."
    )


@app.post("/webhooks/email")
async def email_webhook(background_tasks: BackgroundTasks):
    """Simulates a Gmail push notification arriving (a new email came in).

    No signature scheme shown here since this endpoint is a stand-in for
    Gmail's Cloud Pub/Sub push model, which authenticates differently
    (via a signed JWT from Google) -- the /webhooks/slack endpoint above
    is the one that demonstrates the HMAC pattern in full.
    """
    background_tasks.add_task(handle_new_email_event)
    return {"status": "accepted"}


def handle_new_email_event():
    print("[Background] New email event -- running DLP triage agent")
    run_dlp_agent("Fetch the next new email and triage it for sensitive data exposure.")


@app.post("/webhooks/drive-share")
async def drive_share_webhook(background_tasks: BackgroundTasks):
    """Simulates a Google Drive sharing-permission-changed event arriving
    (stand-in for a real Drive push notification channel)."""
    background_tasks.add_task(handle_drive_share_event)
    return {"status": "accepted"}


def handle_drive_share_event():
    print("[Background] Drive sharing event -- running Oversharing Risk agent")
    run_oversharing_agent(
        "Check recently shared files for anything shared too broadly given "
        "what it contains, and flag any real risk for human review."
    )


@app.post("/api/job-tracker/scan")
async def job_tracker_scan(background_tasks: BackgroundTasks, passes: int = 5):
    """Personal section of the dashboard: scans several recent real emails
    (read-only) for job-application status updates. Purely informational --
    no approve/reject step, nothing is ever written back to Gmail."""
    background_tasks.add_task(_run_job_tracker_passes, passes)
    return {"status": "scanning", "passes": passes}


def _run_job_tracker_passes(passes: int):
    for _ in range(passes):
        run_job_tracker_agent(
            "Check the next recent email for a job-application status "
            "update (offer, next steps, or rejection) and note it if found."
        )


# --- REST API the React dashboard talks to -------------------------------

class DecisionRequest(BaseModel):
    decision: str  # "approved" or "rejected"


@app.get("/api/pending-actions")
def get_pending_actions():
    return pending_store.list_actions()


@app.post("/api/pending-actions/{action_id}/decision")
def decide_pending_action(action_id: int, req: DecisionRequest):
    if req.decision not in ("approved", "rejected"):
        raise HTTPException(status_code=400, detail="decision must be 'approved' or 'rejected'")
    action = pending_store.set_decision(action_id, req.decision)
    if not action:
        raise HTTPException(status_code=404, detail="action not found")

    if req.decision == "approved":
        # Only NOW, after explicit human approval, does the real
        # (mocked) side-effecting action actually run -- and which action
        # depends on which agent raised it, since both agents share
        # this one store but each has its own remediation step.
        agent_source = action.get("agent_source", "DLP Email Agent")
        if agent_source == "DLP Email Agent":
            from dlp_tools import quarantine_email
            quarantine_email(action["source_id"])
        elif agent_source == "Oversharing Risk Agent":
            from oversharing_tools import revoke_public_link
            revoke_public_link(action["source_id"])

    return action


@app.get("/healthz")
def health():
    return {"status": "ok"}


# --- Continuous background scanning (no curl / button click needed) -----
#
# Each agent now runs itself on a timer, in addition to still being
# triggerable manually via its webhook or the dashboard's "Scan" button.
# Intervals are env-configurable so you can tune them without touching
# code (e.g. widen them if you're worried about hitting an LLM provider's
# free-tier daily cap again).
DLP_POLL_SECONDS = int(os.environ.get("DLP_POLL_SECONDS", 600))              # 10 min
OVERSHARE_POLL_SECONDS = int(os.environ.get("OVERSHARE_POLL_SECONDS", 600))  # 10 min
JOB_TRACKER_POLL_SECONDS = int(os.environ.get("JOB_TRACKER_POLL_SECONDS", 7200))  # 2 hr
ENABLE_SCHEDULER = os.environ.get("ENABLE_SCHEDULER", "true").lower() == "true"


async def _scheduled_loop(name: str, interval_seconds: int, startup_delay: int, work_fn, *args):
    # Stagger each agent's first run so all three don't call the LLM
    # provider in the same instant and trip a rate limit together.
    await asyncio.sleep(startup_delay)
    while True:
        try:
            print(f"[Scheduler] Running {name} (next run in {interval_seconds}s)")
            work_fn(*args)
        except Exception as e:
            # A failed scheduled run (e.g. a transient API error) must
            # never kill the whole scheduler loop -- just log and retry
            # next interval.
            print(f"[Scheduler] {name} run failed, will retry next interval: {e}")
        await asyncio.sleep(interval_seconds)


@app.on_event("startup")
async def _start_background_schedulers():
    if not ENABLE_SCHEDULER:
        print("[Scheduler] Disabled (ENABLE_SCHEDULER=false) -- use the manual "
              "webhooks / Scan button instead.")
        return
    print(
        f"[Scheduler] Continuous scanning enabled -- DLP every "
        f"{DLP_POLL_SECONDS}s, Oversharing every {OVERSHARE_POLL_SECONDS}s, "
        f"Job Tracker every {JOB_TRACKER_POLL_SECONDS}s."
    )
    asyncio.create_task(_scheduled_loop("DLP Email Agent", DLP_POLL_SECONDS, 5, handle_new_email_event))
    asyncio.create_task(_scheduled_loop("Oversharing Risk Agent", OVERSHARE_POLL_SECONDS, 35, handle_drive_share_event))
    asyncio.create_task(_scheduled_loop("Job Tracker Agent", JOB_TRACKER_POLL_SECONDS, 65, _run_job_tracker_passes, 5))


# Three separate no-build React dashboards, one per agent, each its own URL:
#   /dashboard/dlp/          -- DLP Email Agent
#   /dashboard/oversharing/  -- Oversharing Risk Agent
#   /dashboard/job-tracker/  -- personal Job Application Tracker
app.mount("/dashboard/dlp", StaticFiles(directory="static/dlp", html=True), name="dlp-dashboard")
app.mount("/dashboard/oversharing", StaticFiles(directory="static/oversharing", html=True), name="oversharing-dashboard")
app.mount("/dashboard/job-tracker", StaticFiles(directory="static/job_tracker", html=True), name="job-tracker-dashboard")


if __name__ == "__main__":
    # Lets this exact file run unchanged on Zoho Catalyst AppSail: Catalyst
    # injects the real port via X_ZOHO_CATALYST_LISTEN_PORT and expects the
    # app to listen on 0.0.0.0. Locally this just falls back to 8000, same
    # as the `uvicorn webhook_server:app --port 8000` command above.
    import uvicorn
    port = int(os.environ.get("X_ZOHO_CATALYST_LISTEN_PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
