"""
Tools for your personal Job Application Tracker agent.

Read-only Gmail access for scanning, same as the interview demo's DLP
agent. This agent never writes anything back to the emails it reads --
it only surfaces findings on its own dashboard, and (optionally) sends
you one new alert email of its own when it finds an offer. There's no
"approve this" step because there's no destructive action waiting to
happen; it's purely informational.
"""

import os

from pending_store import add_pending_action

ENABLE_EMAIL_ALERTS = os.environ.get("ENABLE_EMAIL_ALERTS", "false").lower() == "true"

_processed_ids: set[str] = set()


def fetch_recent_job_emails() -> dict:
    """Fetch the next unprocessed recent email (real Gmail, read-only)."""
    from gmail_real_client import fetch_recent_emails

    # Looser query than the DLP agent's -- scans a wider recent window
    # since job-related emails don't arrive as frequently as all mail.
    emails = fetch_recent_emails(max_results=15, query="newer_than:3d")
    for email in emails:
        if email["id"] not in _processed_ids:
            _processed_ids.add(email["id"])
            return email

    return {"id": "", "from": "", "subject": "(no new email)", "body": ""}


def note_job_update(summary: str, priority: str, source_id: str) -> dict:
    """Record a job-application status update on the dashboard.

    priority: "high" (offer/congratulations -- respond fast),
              "medium" (next steps / scheduling),
              "low" (rejection -- acknowledge, no action needed).
    """
    action_id = add_pending_action(summary=summary, risk_level=priority, source_id=source_id,
                                    agent_source="Job Tracker Agent")
    print(f"[Job Tracker] Noted update #{action_id} ({priority}): {summary}")

    if priority == "high" and ENABLE_EMAIL_ALERTS and os.environ.get("GMAIL_MODE") == "real":
        try:
            from gmail_real_client import send_email
            send_email(
                subject="Job update found: possible offer/congratulations",
                body=f"Your Job Application Tracker found this:\n\n{summary}\n\n"
                     f"(Read-only scan -- this is just an alert, nothing was changed in your inbox.)",
            )
            print(f"[Job Tracker] Sent email alert for update #{action_id}")
        except Exception as e:
            # Never let an alert-email failure break the tracker itself.
            print(f"[Job Tracker] Could not send email alert (continuing anyway): {e}")

    return {"status": "noted", "action_id": action_id}
