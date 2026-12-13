"""
Integration test for the full review pipeline, WITHOUT needing a real
ANTHROPIC_API_KEY/GEMINI_API_KEY: we mock out each agent's run_* function
(the only part that needs a live LLM call) and verify everything
downstream of it -- the webhook, the shared pending_store, the REST API,
and the approve/reject decision flow -- all actually work together
correctly, for both security agents (each with its own dashboard page,
but sharing the same underlying store and API).

This is a legitimate, standard testing pattern: mock the one external/LLM
call at the boundary, test your own pipeline logic for real. Worth
mentioning in the interview as how you'd think about testing agentic code.

Run:
    pip install pytest
    pytest test_dashboard_flow.py -v
"""

from unittest.mock import patch

from fastapi.testclient import TestClient

import webhook_server
import pending_store


def test_full_review_pipeline():
    client = TestClient(webhook_server.app)

    # Start clean for this test run.
    pending_store._actions.clear()

    # 1. No pending actions yet.
    resp = client.get("/api/pending-actions")
    assert resp.status_code == 200
    assert resp.json() == []

    # 2. Simulate the agent (mocked -- no real LLM call) flagging an email.
    def fake_run_dlp_agent(task: str):
        from dlp_tools import flag_for_review
        flag_for_review(
            summary="Email contains a bank account/routing number and an SSN",
            risk_level="high",
            source_id="email_mock_001",
        )

    with patch("webhook_server.run_dlp_agent", side_effect=fake_run_dlp_agent):
        resp = client.post("/webhooks/email")
        assert resp.status_code == 200
        assert resp.json() == {"status": "accepted"}

    # TestClient runs BackgroundTasks synchronously before returning the
    # response in recent FastAPI/Starlette versions, so the action should
    # already be visible here.
    resp = client.get("/api/pending-actions")
    actions = resp.json()
    assert len(actions) == 1
    assert actions[0]["status"] == "pending"
    assert actions[0]["risk_level"] == "high"
    assert actions[0]["agent_source"] == "DLP Email Agent"
    action_id = actions[0]["id"]

    # 3. A human approves it in the dashboard.
    resp = client.post(f"/api/pending-actions/{action_id}/decision", json={"decision": "approved"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "approved"

    # 4. The dashboard would now show it as approved, not pending.
    resp = client.get("/api/pending-actions")
    assert resp.json()[0]["status"] == "approved"

    print("\n[1/2] DLP Email Agent: webhook -> background task -> "
          "pending_store -> REST API -> human decision all work together.")


def test_oversharing_agent_feeds_same_dashboard():
    client = TestClient(webhook_server.app)
    pending_store._actions.clear()

    def fake_run_oversharing_agent(task: str):
        from oversharing_tools import flag_for_review
        flag_for_review(
            summary="Q4_Payroll_Compensation.xlsx is shared 'anyone with the link' and contains salary/bank data",
            risk_level="high",
            source_id="drive_file_771",
        )

    with patch("webhook_server.run_oversharing_agent", side_effect=fake_run_oversharing_agent):
        resp = client.post("/webhooks/drive-share")
        assert resp.status_code == 200

    actions = client.get("/api/pending-actions").json()
    assert len(actions) == 1
    assert actions[0]["agent_source"] == "Oversharing Risk Agent"
    action_id = actions[0]["id"]

    resp = client.post(f"/api/pending-actions/{action_id}/decision", json={"decision": "approved"})
    assert resp.json()["status"] == "approved"

    print("[2/2] Oversharing Risk Agent: same pipeline, different agent, own dashboard page.")
    print("\nBoth agents proven to share one review queue/API correctly.")


if __name__ == "__main__":
    test_full_review_pipeline()
    test_oversharing_agent_feeds_same_dashboard()
    print("OK")
