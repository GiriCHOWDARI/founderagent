"""
A realistic OAuth2 client for Salesforce (or any OAuth2-based CRM/SaaS API:
Google Workspace, Slack, Notion, LinkedIn all follow the same shape).

This implements the Authorization Code flow's TOKEN side (exchange +
refresh) with real structure: token caching, expiry tracking, and
auto-refresh. The actual HTTP calls to Salesforce are stubbed with
clear markers for where live credentials would go -- the logic around
them (when to refresh, how to cache, how to fail safely) is real and
is exactly what an interviewer will probe on.
"""

import time
import httpx


class SalesforceOAuthClient:
    """Handles the token lifecycle for a single connected Salesforce org.

    In production: client_id/client_secret/refresh_token come from your
    secrets manager / env vars, never hardcoded or logged.
    """

    TOKEN_URL = "https://login.salesforce.com/services/oauth2/token"

    def __init__(self, client_id: str, client_secret: str, refresh_token: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self._access_token: str | None = None
        self._expires_at: float = 0.0  # unix timestamp

    def _is_token_valid(self) -> bool:
        # 60s safety buffer so we never use a token that's about to expire
        # mid-request.
        return self._access_token is not None and time.time() < self._expires_at - 60

    def get_access_token(self) -> str:
        """Return a valid access token, refreshing it first if needed.

        This is the method every API call in the app should go through --
        never read self._access_token directly from outside this class.
        """
        if self._is_token_valid():
            return self._access_token
        return self._refresh_access_token()

    def _refresh_access_token(self) -> str:
        # --- MOCK: replace with a real call when you have Salesforce creds ---
        #
        # Real version:
        # resp = httpx.post(self.TOKEN_URL, data={
        #     "grant_type": "refresh_token",
        #     "client_id": self.client_id,
        #     "client_secret": self.client_secret,
        #     "refresh_token": self.refresh_token,
        # })
        # resp.raise_for_status()
        # data = resp.json()
        # self._access_token = data["access_token"]
        # self._expires_at = time.time() + int(data.get("expires_in", 3600))
        # return self._access_token

        print("[OAuth] Refreshing Salesforce access token (mocked)")
        self._access_token = "mock_access_token_abc123"
        self._expires_at = time.time() + 3600  # pretend it's valid for 1 hour
        return self._access_token

    def create_lead(self, name: str, email: str, notes: str) -> dict:
        """Create a Lead record via Salesforce's REST API.

        Real version:
          POST {instance_url}/services/data/v60.0/sobjects/Lead
          Headers: Authorization: Bearer <access_token>
          Body: {"LastName": name, "Email": email, "Description": notes, "Company": "Unknown"}
        """
        token = self.get_access_token()  # ensures a fresh token before every call
        # --- MOCK HTTP call; swap for a real httpx.post(...) once connected ---
        print(f"[Salesforce] POST /sobjects/Lead  (Authorization: Bearer {token[:12]}...)")
        print(f"             LastName={name!r} Email={email!r} Description={notes!r}")
        return {"id": "00Q_mock_lead_789", "success": True}
