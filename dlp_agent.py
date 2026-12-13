"""
Sensitive-Data Email Triage Agent -- same tool-calling loop pattern as
agent.py, different tools and system prompt, aimed squarely at
Matters.AI's actual product category (DSPM / insider risk / DLP)
instead of a generic sales-CRM workflow.

Flow: fetch an email -> Claude decides if it contains sensitive data
(PII, credentials, account numbers) -> if yes, flag it for human review
(really writes to pending_store, which the dashboard reads) -> only
after a human approves in the dashboard would quarantine_email actually
run (that's the whole point of human-in-the-loop: the agent proposes,
a person disposes).

Run directly (Claude):
    export ANTHROPIC_API_KEY=sk-ant-...
    python dlp_agent.py

Run directly (Gemini, free tier):
    export LLM_PROVIDER=gemini
    export GEMINI_API_KEY=...
    python dlp_agent.py

Or triggered by the webhook server's /webhooks/email endpoint.
"""

import os
import sys

from agent_core import run_loop
from dlp_tools import fetch_new_email, flag_for_review, quarantine_email

TOOLS = [
    {
        "name": "fetch_new_email",
        "description": "Fetch the next new/unread email to triage.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "flag_for_review",
        "description": "Flag an email for human review because it appears to contain "
                        "sensitive data (PII, credentials, financial account numbers, "
                        "SSNs, etc). Always call this BEFORE quarantine_email -- a human "
                        "must approve before anything happens to the real email.",
        "input_schema": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "Plain-English description of what was found and why it's risky"},
                "risk_level": {"type": "string", "enum": ["low", "medium", "high"]},
                "source_id": {"type": "string", "description": "The email's id"},
            },
            "required": ["summary", "risk_level", "source_id"],
        },
    },
    {
        "name": "quarantine_email",
        "description": "Quarantine an email. Only call this in this demo after "
                        "flag_for_review -- in the real system this would only ever "
                        "run after a human clicks Approve in the dashboard, never "
                        "automatically.",
        "input_schema": {
            "type": "object",
            "properties": {"email_id": {"type": "string"}},
            "required": ["email_id"],
        },
    },
]

TOOL_IMPL = {
    "fetch_new_email": fetch_new_email,
    "flag_for_review": flag_for_review,
    "quarantine_email": quarantine_email,
}

SYSTEM_PROMPT = (
    "You are a data-loss-prevention triage agent, similar in spirit to what "
    "Matters.AI builds for its customers. Your job: inspect incoming emails "
    "for sensitive data exposure -- PII (SSNs, personal addresses), "
    "financial account/routing numbers, credentials, or other confidential "
    "business data being sent somewhere it shouldn't be. If you find "
    "something risky, flag it for human review with a clear, specific "
    "summary of exactly what was found (never invent details not present "
    "in the email). Do NOT quarantine anything yourself in this demo -- "
    "that is a human decision made in the review dashboard. If the email "
    "is benign, say so and take no action."
)


def run_dlp_agent(user_task: str, max_turns: int = 6):
    return run_loop(SYSTEM_PROMPT, TOOLS, TOOL_IMPL, user_task, max_turns)


if __name__ == "__main__":
    provider = os.environ.get("LLM_PROVIDER", "anthropic").lower()
    key_var = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY"}.get(
        provider, "ANTHROPIC_API_KEY"
    )
    if not os.environ.get(key_var):
        print(f"Set {key_var} first (provider = {provider}).")
        sys.exit(1)
    run_dlp_agent("Fetch the next new email and triage it for sensitive data exposure.")
