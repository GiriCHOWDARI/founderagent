"""
Tools for the Oversharing Risk Agent -- covers a second core DSPM
scenario: not just "what's in a message" (that's dlp_tools.py) but
"where is sensitive data exposed because of how it's shared."

fetch_shared_files supports two modes via the OVERSHARE_MODE env var:
  - "mock" (default): realistic sample Drive-sharing data, no account needed.
  - "real": real read-only Google Drive metadata (file names + sharing
    settings only -- never file contents) via gmail_real_client.list_shared_files.

flag_for_review is NOT mocked -- it really writes into the same
pending_store the DLP agent uses, tagged with this agent's name.
"""

import os

from pending_store import add_pending_action

AGENT_NAME = "Oversharing Risk Agent"

OVERSHARE_MODE = os.environ.get("OVERSHARE_MODE", "mock")


def fetch_shared_files() -> list[dict]:
    """Fetch files and their sharing settings.

    mock mode: realistic sample data, no account needed.
    real mode: your real Drive files' names + sharing settings (read-only,
    file contents are never read) via the Drive API.
    """
    if OVERSHARE_MODE == "real":
        from gmail_real_client import list_shared_files
        return list_shared_files()

    # --- MOCK DATA ---
    return [
        {
            "file_id": "drive_file_771",
            "name": "Q4_Payroll_Compensation.xlsx",
            "owner": "finance-lead@company.com",
            "sharing": "anyone_with_link",
            "contains": "employee salaries and bank details",
        },
        {
            "file_id": "drive_file_409",
            "name": "Team_Lunch_Photos.zip",
            "owner": "hr@company.com",
            "sharing": "anyone_with_link",
            "contains": "casual team photos, nothing sensitive",
        },
    ]


def flag_for_review(summary: str, risk_level: str, source_id: str) -> dict:
    """Write a REAL pending action into the shared store so the React
    dashboard can display it and a human can approve/reject -- same
    store the DLP email agent writes to, tagged separately."""
    action_id = add_pending_action(summary=summary, risk_level=risk_level,
                                    source_id=source_id, agent_source=AGENT_NAME)
    print(f"[Oversharing] Flagged action #{action_id} ({risk_level}) for human review: {summary}")
    return {"status": "flagged", "action_id": action_id}


def revoke_public_link(file_id: str) -> dict:
    """Pretend to remove the "anyone with the link" permission once a
    human has approved the action in the dashboard.

    Real version: Drive API `permissions.delete` for the "anyone" permission.
    """
    print(f"[Drive] Would revoke public link sharing on {file_id}")
    return {"status": "revoked", "file_id": file_id}
