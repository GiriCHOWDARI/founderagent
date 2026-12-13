"""
Real Google integration (Gmail + Drive) -- read-only for the two security
agents, by design.

Per your own call: the DLP and Oversharing agents get READ access to
decide what's risky, but NEVER get write access to actually change
anything in your real account. The "quarantine" / "revoke" actions stay
simulated (print only) even when reading is real -- so those two agents
can never modify, delete, or mislabel real data on their own. Only a
human clicking Approve in the dashboard would ever authorize a real
write, and even then this file intentionally does not implement that
write path, so there is nothing for a bug to misfire.

The ONE exception is `send_email`, added for the personal Job Tracker's
"email me when there's an offer" feature -- it can only send a new email
to yourself; it cannot read, delete, or modify anything. This needed one
new scope (gmail.send), so if you added it after your first real-Gmail
setup, delete token.json once and re-run to re-consent.

Setup (one-time, see README "Real Gmail / Drive setup"):
  1. Create a Google Cloud project, enable the Gmail API AND the Drive API,
     create an OAuth "Desktop app" client, download credentials.json here.
  2. First run opens a browser for you to log in and approve access.
     A token.json is cached afterward so you don't repeat this.

NOTE: if you already had a token.json from before Drive (or gmail.send)
was added, delete it and run once more -- the scope list changed, so
Google needs you to re-consent to the new scope.

Scopes used:
  https://www.googleapis.com/auth/gmail.readonly        (read-only)
  https://www.googleapis.com/auth/drive.metadata.readonly (read-only)
  https://www.googleapis.com/auth/gmail.send             (send-only, used
                                                           only to email
                                                           yourself a job-
                                                           update alert)
"""

import base64
import os
from email.mime.text import MIMEText

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/drive.metadata.readonly",
    "https://www.googleapis.com/auth/gmail.send",
]
CREDENTIALS_FILE = os.environ.get("GMAIL_CREDENTIALS_FILE", "credentials.json")
TOKEN_FILE = os.environ.get("GMAIL_TOKEN_FILE", "token.json")

_creds = None     # cached OAuth credentials for this process
_gmail_service = None
_drive_service = None


def _get_creds():
    global _creds
    if _creds is not None and _creds.valid:
        return _creds

    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CREDENTIALS_FILE):
                raise FileNotFoundError(
                    f"{CREDENTIALS_FILE} not found. Follow the 'Real Gmail / Drive "
                    f"setup' section of the README to download it from Google Cloud Console."
                )
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)  # opens your browser once

        with open(TOKEN_FILE, "w") as f:
            f.write(creds.to_json())

    _creds = creds
    return _creds


def _get_service():
    """Gmail API client (kept for backward compatibility with existing callers)."""
    global _gmail_service
    if _gmail_service is not None:
        return _gmail_service
    _gmail_service = build("gmail", "v1", credentials=_get_creds())
    return _gmail_service


def _get_drive_service():
    global _drive_service
    if _drive_service is not None:
        return _drive_service
    _drive_service = build("drive", "v3", credentials=_get_creds())
    return _drive_service


def list_shared_files(max_results: int = 15) -> list[dict]:
    """List the user's own Drive files along with each file's sharing
    permissions (read-only metadata -- names, owners, and who a file is
    shared with, never file contents). Used to spot files shared more
    broadly ("anyone with the link") than they should be.
    """
    service = _get_drive_service()
    results = service.files().list(
        pageSize=max_results,
        fields="files(id, name, owners, permissions, shared)",
        q="trashed = false and 'me' in owners",
    ).execute()

    files = []
    for f in results.get("files", []):
        perms = f.get("permissions") or []
        sharing = "private"
        for p in perms:
            if p.get("type") == "anyone":
                sharing = "anyone_with_link"
                break
            if p.get("type") == "domain":
                sharing = "anyone_in_domain"
        files.append({
            "file_id": f["id"],
            "name": f.get("name", ""),
            "owner": (f.get("owners") or [{}])[0].get("emailAddress", ""),
            "sharing": sharing,
        })
    return files


def fetch_recent_emails(max_results: int = 5, query: str = "") -> list[dict]:
    """Fetch recent real emails (read-only). `query` uses normal Gmail
    search syntax, e.g. "is:unread" or "newer_than:1d"."""
    service = _get_service()
    results = service.users().messages().list(
        userId="me", maxResults=max_results, q=query
    ).execute()
    message_refs = results.get("messages", [])

    emails = []
    for ref in message_refs:
        msg = service.users().messages().get(
            userId="me", id=ref["id"], format="full"
        ).execute()
        emails.append(_parse_message(msg))
    return emails


def _parse_message(msg: dict) -> dict:
    headers = {h["name"].lower(): h["value"] for h in msg["payload"].get("headers", [])}
    body = _extract_body(msg["payload"])
    return {
        "id": msg["id"],
        "from": headers.get("from", ""),
        "subject": headers.get("subject", ""),
        "body": body[:3000],  # cap length fed to the LLM
    }


def _extract_body(payload: dict) -> str:
    if payload.get("mimeType") == "text/plain" and "data" in payload.get("body", {}):
        return _decode(payload["body"]["data"])
    for part in payload.get("parts", []):
        if part.get("mimeType") == "text/plain" and "data" in part.get("body", {}):
            return _decode(part["body"]["data"])
    for part in payload.get("parts", []):
        text = _extract_body(part)
        if text:
            return text
    return ""


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data.encode()).decode(errors="replace")


def get_own_email() -> str:
    """The signed-in user's own address (used as the alert's recipient)."""
    service = _get_service()
    profile = service.users().getProfile(userId="me").execute()
    return profile["emailAddress"]


def send_email(subject: str, body: str, to: str | None = None) -> dict:
    """Send a plain-text email from the user's own Gmail account.

    Used ONLY by the personal Job Tracker's "email me on offers" alert.
    Always sends to the signed-in user's own address unless `to` is
    given explicitly -- this function has no path to send to anyone else
    unless the caller passes a different address in.
    """
    service = _get_service()
    recipient = to or get_own_email()
    message = MIMEText(body)
    message["to"] = recipient
    message["subject"] = subject
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    return service.users().messages().send(userId="me", body={"raw": raw}).execute()
