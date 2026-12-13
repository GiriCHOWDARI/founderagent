"""
Hits the running webhook_server with a correctly-signed fake Slack event,
so you can demo the whole pipeline (signature verify -> dedup -> background
agent run) without a real Slack app. Run webhook_server first:

    uvicorn webhook_server:app --reload --port 8000

Then in another terminal:

    python test_webhook_locally.py
"""

import hashlib
import hmac
import json
import os
import time

import httpx

SECRET = os.environ.get("SLACK_SIGNING_SECRET", "dev_secret_for_local_testing")
URL = "http://localhost:8000/webhooks/slack"


def sign(body: bytes, timestamp: str) -> str:
    basestring = f"v0:{timestamp}:{body.decode()}"
    return "v0=" + hmac.new(SECRET.encode(), basestring.encode(), hashlib.sha256).hexdigest()


def send_event(event_id: str, text: str):
    payload = {
        "event_id": event_id,
        "event": {"type": "message", "text": text, "channel": "#sales"},
    }
    body = json.dumps(payload).encode()
    timestamp = str(int(time.time()))
    headers = {
        "X-Slack-Request-Timestamp": timestamp,
        "X-Slack-Signature": sign(body, timestamp),
        "Content-Type": "application/json",
    }
    resp = httpx.post(URL, content=body, headers=headers)
    print(f"event_id={event_id} -> {resp.status_code} {resp.json()}")


if __name__ == "__main__":
    # First delivery: should be accepted and trigger the agent in the background.
    send_event("Ev_001", "New lead from TechConf booth: Arjun Mehta, arjun@brightsoft.io, wants a demo.")
    # Simulated Slack retry of the SAME event: should be ignored as a duplicate.
    send_event("Ev_001", "New lead from TechConf booth: Arjun Mehta, arjun@brightsoft.io, wants a demo.")
    # A different, unrelated message: accepted, agent should decide to do nothing.
    send_event("Ev_002", "Reminder: standup moved to 11am today.")
