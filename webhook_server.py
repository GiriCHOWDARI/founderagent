"""
FastAPI webhook + scheduler service for the Founder's Office Agent demo.

Three real, independent agents share one tool-calling core (agent_core.py)
and this one FastAPI process:
  - DLP Email Agent         -- scans real Gmail (read-only) for sensitive data
  - Oversharing Risk Agent  -- scans real Google Drive sharing (read-only)
  - Job Application Tracker -- personal: scans Gmail for application updates

Covers, end to end, the exact backend patterns interviewers probe for:
  - Respond fast, do the real work in a FastAPI BackgroundTask.
  - A human-approval gate before any real action (DLP/Oversharing only --
    the Job Tracker is purely informational, nothing to approve).
  - A continuous background scheduler (see bottom of this file) so each
    agent runs on its own timer, not just when manually triggered.

Run it:
    pip install fastapi uvicorn httpx
    uvicorn webhook_server:app --reload --port 8000
"""

import asyncio
import os

from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from dlp_agent import run_dlp_agent
from oversharing_agent import run_oversharing_agent
from job_tracker_agent import run_job_tracker_agent
import pending_store
import agent_status

# How many emails/files each agent checks per run (scheduled tick, or one
# manual trigger). Previously DLP/Oversharing checked exactly 1 per run --
# Job Tracker already did 5. This brings all 3 in line and meaningfully
# raises throughput without changing the per-item tool-calling shape.
AGENT_BATCH_SIZE = int(os.environ.get("AGENT_BATCH_SIZE", 5))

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


@app.post("/webhooks/email")
async def email_webhook(background_tasks: BackgroundTasks):
    """Simulates a Gmail push notification arriving (a new email came in).

    No signature scheme shown here since this endpoint is a stand-in for
    Gmail's Cloud Pub/Sub push model, which authenticates differently
    (via a signed JWT from Google).
    """
    background_tasks.add_task(_run_tracked, "DLP Email Agent", handle_new_email_event, "manual")
    return {"status": "accepted", "agent": "DLP Email Agent", "check_status_at": "/api/scheduler-status"}


def handle_new_email_event(passes: int = AGENT_BATCH_SIZE):
    print(f"[Background] New email event -- running DLP triage agent ({passes} email(s))")
    for _ in range(passes):
        run_dlp_agent("Fetch the next new email and triage it for sensitive data exposure.")


@app.post("/webhooks/drive-share")
async def drive_share_webhook(background_tasks: BackgroundTasks):
    """Simulates a Google Drive sharing-permission-changed event arriving
    (stand-in for a real Drive push notification channel)."""
    background_tasks.add_task(_run_tracked, "Oversharing Risk Agent", handle_drive_share_event, "manual")
    return {"status": "accepted", "agent": "Oversharing Risk Agent", "check_status_at": "/api/scheduler-status"}


def handle_drive_share_event(passes: int = AGENT_BATCH_SIZE):
    print(f"[Background] Drive sharing event -- running Oversharing Risk agent ({passes} file(s))")
    for _ in range(passes):
        run_oversharing_agent(
            "Check recently shared files for anything shared too broadly given "
            "what it contains, and flag any real risk for human review."
        )


@app.post("/api/job-tracker/scan")
async def job_tracker_scan(background_tasks: BackgroundTasks, passes: int = AGENT_BATCH_SIZE):
    """Personal section of the dashboard: scans several recent real emails
    (read-only) for job-application status updates. Purely informational --
    no approve/reject step, nothing is ever written back to Gmail."""
    background_tasks.add_task(_run_tracked, "Job Tracker Agent", _run_job_tracker_passes, "manual", passes)
    return {"status": "scanning", "passes": passes, "check_status_at": "/api/scheduler-status"}


def _run_job_tracker_passes(passes: int = AGENT_BATCH_SIZE):
    for _ in range(passes):
        run_job_tracker_agent(
            "Check the next recent email for a job-application status "
            "update (offer, next steps, or rejection) and note it if found."
        )


def _run_tracked(agent_name: str, work_fn, trigger: str, *args):
    """Wraps any agent run (scheduled OR manual) so its outcome is always
    recorded -- this is what makes a manual-trigger failure visible at
    GET /api/scheduler-status instead of silently vanishing once the
    webhook's immediate 'accepted' response has already been sent."""
    try:
        work_fn(*args)
        agent_status.record_run(agent_name, "ok", trigger=trigger)
    except Exception as e:
        print(f"[{trigger}] {agent_name} run failed: {e}")
        agent_status.record_run(agent_name, "failed", detail=str(e), trigger=trigger)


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


@app.get("/api/scheduler-status")
def scheduler_status():
    """Heartbeat + visible run history for all 3 agents, scheduled and
    manual runs alike. Fixes two of this project's own documented gaps:
    'no alerting if the scheduler silently stops' (the 'stale' flag) and
    'manual-trigger errors are invisible to the caller' (recent_history
    shows every run's outcome, success or failure, with the error text)."""
    return agent_status.get_status()


# --- Continuous background scanning (no curl / button click needed) -----
#
# Each agent now runs itself on a timer, in addition to still being
# triggerable manually via its webhook or the dashboard's "Scan" button.
# Intervals are env-configurable so you can tune them without touching
# code (e.g. widen them if you're worried about hitting an LLM provider's
# free-tier daily cap again).
DLP_POLL_SECONDS = int(os.environ.get("DLP_POLL_SECONDS", 600))              # 10 min
OVERSHARE_POLL_SECONDS = int(os.environ.get("OVERSHARE_POLL_SECONDS", 600))  # 10 min
# Was 7200s (2 hr) -- too infrequent to visibly demo. At 10 min, it now runs
# on the same cadence as the other two agents.
JOB_TRACKER_POLL_SECONDS = int(os.environ.get("JOB_TRACKER_POLL_SECONDS", 600))  # 10 min
ENABLE_SCHEDULER = os.environ.get("ENABLE_SCHEDULER", "true").lower() == "true"


async def _scheduled_loop(name: str, interval_seconds: int, startup_delay: int, work_fn, *args):
    # Stagger each agent's first run so all three don't call the LLM
    # provider in the same instant and trip a rate limit together.
    await asyncio.sleep(startup_delay)
    while True:
        try:
            print(f"[Scheduler] Running {name} (next run in {interval_seconds}s)")
            work_fn(*args)
            agent_status.record_run(name, "ok", trigger="scheduler")
        except Exception as e:
            # A failed scheduled run (e.g. a transient API error) must
            # never kill the whole scheduler loop -- just log and retry
            # next interval.
            print(f"[Scheduler] {name} run failed, will retry next interval: {e}")
            agent_status.record_run(name, "failed", detail=str(e), trigger="scheduler")
        await asyncio.sleep(interval_seconds)


@app.on_event("startup")
async def _start_background_schedulers():
    agent_status.set_expected_interval("DLP Email Agent", DLP_POLL_SECONDS)
    agent_status.set_expected_interval("Oversharing Risk Agent", OVERSHARE_POLL_SECONDS)
    agent_status.set_expected_interval("Job Tracker Agent", JOB_TRACKER_POLL_SECONDS)

    if not ENABLE_SCHEDULER:
        print("[Scheduler] Disabled (ENABLE_SCHEDULER=false) -- use the manual "
              "webhooks / Scan button instead.")
        return
    print(
        f"[Scheduler] Continuous scanning enabled -- DLP every "
        f"{DLP_POLL_SECONDS}s, Oversharing every {OVERSHARE_POLL_SECONDS}s, "
        f"Job Tracker every {JOB_TRACKER_POLL_SECONDS}s. Batch size: "
        f"{AGENT_BATCH_SIZE} item(s) per run."
    )
    asyncio.create_task(_scheduled_loop("DLP Email Agent", DLP_POLL_SECONDS, 5, handle_new_email_event))
    asyncio.create_task(_scheduled_loop("Oversharing Risk Agent", OVERSHARE_POLL_SECONDS, 35, handle_drive_share_event))
    asyncio.create_task(_scheduled_loop("Job Tracker Agent", JOB_TRACKER_POLL_SECONDS, 65, _run_job_tracker_passes))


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
