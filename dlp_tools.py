"""
Tools for the Sensitive-Data Email Triage Agent -- the variant of this
project reframed around what Matters.AI actually builds (DSPM / insider
risk / DLP), using Gmail as the trigger since that's the real account
you have (vs. mocked Slack/Salesforce in the other demo).

fetch_new_email supports two modes, picked by the GMAIL_MODE env var:
  GMAIL_MODE=mock (default) -- safe, deterministic mock data, no setup needed.
  GMAIL_MODE=real            -- reads your actual Gmail (read-only scope
                                 only -- see gmail_real_client.py).

flag_for_review is NOT mocked in either mode -- it really writes into
pending_store, which the dashboard (index.html) really reads from.

quarantine_email stays SIMULATED (print only) in both modes, even with
GMAIL_MODE=real. That's intentional, per your own call: this agent gets
read access to decide what's risky, never write access to actually
change your real inbox. Only a human clicking Approve triggers this, and
even then it only prints what it WOULD do -- it never calls the Gmail
API to modify anything.
"""

import os

from pending_store import add_pending_action

_processed_real_ids: set[str] = set()  # avoid re-flagging the same real email twice in one run


def fetch_new_email() -> dict:
    """Fetch the next email to triage -- mock or real, per GMAIL_MODE."""
    if os.environ.get("GMAIL_MODE", "mock").lower() == "real":
        return _fetch_next_real_email()

    # --- MOCK DATA ---
    return {
        "id": "email_mock_001",
        "from": "finance@partner-vendor.com",
        "subject": "Q4 invoice + account details",
        "body": "Hi team, attaching the Q4 invoice. For the wire transfer, "
                "use account number 004512398877, routing 021000021. "
                "Also here's John's SSN for the 1099 form: 078-05-1120.",
    }


def _fetch_next_real_email() -> dict:
    from gmail_real_client import fetch_recent_emails

    emails = fetch_recent_emails(max_results=5, query="is:unread")
    for email in emails:
        if email["id"] not in _processed_real_ids:
            _processed_real_ids.add(email["id"])
            return email

    # Nothing new -- give the agent a harmless, clearly-benign email shape
    # so its system prompt ("if benign, say so, take no action") applies
    # cleanly instead of erroring on an empty result.
    return {"id": "", "from": "", "subject": "(no new unread email)", "body": ""}


def flag_for_review(summary: str, risk_level: str, source_id: str) -> dict:
    """Write a REAL pending action into the shared store so the React
    dashboard can display it and a human can approve/reject.

    This is the one tool in this demo that is NOT mocked -- this is the
    actual human-in-the-loop review step the JD asks for, working
    end-to-end.
    """
    action_id = add_pending_action(summary=summary, risk_level=risk_level, source_id=source_id,
                                    agent_source="DLP Email Agent")
    print(f"[DLP] Flagged action #{action_id} ({risk_level}) for human review: {summary}")
    return {"status": "flagged", "action_id": action_id}


def quarantine_email(email_id: str) -> dict:
    """Pretend to move/label the email as quarantined in Gmail
    (e.g. apply a 'DLP-Quarantine' label via the Gmail API) once a human
    has approved the action in the dashboard.

    Real version: Gmail API `users.messages.modify` with addLabelIds.
    """
    print(f"[Gmail] Would apply 'DLP-Quarantine' label to {email_id}")
    return {"status": "quarantined", "email_id": email_id}
