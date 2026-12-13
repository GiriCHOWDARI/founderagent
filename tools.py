"""
Mock implementations of the external-system tools this agent can call.

In a real Founder's Office setup, each of these would call the real
Slack / Notion / Salesforce REST API using an OAuth2 access token
(see the OAuth2 section of your backend study guide). Keeping them
mocked here lets the agent loop itself be demoed and tested without
needing real credentials -- swap the body of each function for a
real API call when you're ready.
"""

from datetime import datetime


def fetch_unread_slack_messages(channel: str) -> list[dict]:
    """Pretend to fetch unread messages from a Slack channel.

    Real version: GET https://slack.com/api/conversations.history
    with a Bearer bot token, filter by `oldest` timestamp of last run.
    """
    # --- MOCK DATA: replace with a real Slack API call ---
    return [
        {
            "user": "priya.sales",
            "text": "New lead from the TechConf booth: Arjun Mehta, "
                    "arjun@brightsoft.io, interested in enterprise plan, "
                    "wants a demo next week.",
            "ts": datetime.utcnow().isoformat(),
        },
        {
            "user": "priya.sales",
            "text": "Reminder: following up with Globex Corp about the "
                    "renewal, no action needed from agent.",
            "ts": datetime.utcnow().isoformat(),
        },
    ]


def create_crm_lead(name: str, email: str, notes: str) -> dict:
    """Pretend to create a lead record in Salesforce (or any CRM).

    Real version: POST to Salesforce's REST API
    /services/data/vXX.X/sobjects/Lead with an OAuth2 access token.
    """
    # --- MOCK: replace with a real Salesforce/CRM API call ---
    print(f"[CRM] Would create lead: {name} <{email}> | notes: {notes}")
    return {"status": "created", "lead_id": "00Q_mock_12345", "name": name}


def notify_human_for_approval(summary: str) -> dict:
    """Pretend to post a pending action to an internal review queue /
    Slack channel for a human to approve before anything real happens.

    This is the 'review UI' pattern the JD explicitly asks for --
    never let the agent silently take an external, irreversible action.
    """
    print(f"[REVIEW QUEUE] Pending action awaiting human approval:\n  {summary}")
    return {"status": "pending_review"}
