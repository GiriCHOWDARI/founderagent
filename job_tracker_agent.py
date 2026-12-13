"""
Personal Job Application Tracker agent -- same tool-calling loop pattern
as the interview demo's agents (see agent_core.py), different tools and
system prompt, pointed at your own inbox for your own benefit.

Flow: fetch a recent real email -> Claude decides if it's a job-application
status update (offer, next-steps, rejection) -> if yes, note it on the
dashboard with a priority. No write-back to Gmail ever happens.

Run directly (Gemini, free tier):
    export LLM_PROVIDER=gemini
    export GEMINI_API_KEY=...
    python job_tracker_agent.py
"""

import os
import sys

from agent_core import run_loop
from job_tracker_tools import fetch_recent_job_emails, note_job_update

TOOLS = [
    {
        "name": "fetch_recent_job_emails",
        "description": "Fetch the next unprocessed recent email to check for "
                        "job-application status updates.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "note_job_update",
        "description": "Record a job-application status update you found, so "
                        "it shows up on the personal dashboard.",
        "input_schema": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "Plain-English summary: which company, what the update is"},
                "priority": {"type": "string", "enum": ["high", "medium", "low"],
                             "description": "high=offer/congratulations, medium=next steps/scheduling, low=rejection"},
                "source_id": {"type": "string", "description": "The email's id"},
            },
            "required": ["summary", "priority", "source_id"],
        },
    },
]

TOOL_IMPL = {
    "fetch_recent_job_emails": fetch_recent_job_emails,
    "note_job_update": note_job_update,
}

SYSTEM_PROMPT = (
    "You are a personal job-application tracking assistant. Your job: "
    "inspect a recent email and decide if it's related to a job "
    "application the user submitted -- specifically an offer or "
    "'congratulations' message, a 'next steps' / interview-scheduling "
    "message, or a rejection. If it is, call note_job_update with a clear "
    "summary (which company, what the update says) and the right "
    "priority: high for offers/congratulations, medium for next steps, "
    "low for rejections. If the email is unrelated to a job application "
    "(spam, newsletters, unrelated personal/work email), say so and take "
    "no action. Never invent details not present in the email."
)


def run_job_tracker_agent(user_task: str, max_turns: int = 6):
    return run_loop(SYSTEM_PROMPT, TOOLS, TOOL_IMPL, user_task, max_turns)


if __name__ == "__main__":
    provider = os.environ.get("LLM_PROVIDER", "anthropic").lower()
    key_var = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY"}.get(
        provider, "ANTHROPIC_API_KEY"
    )
    if not os.environ.get(key_var):
        print(f"Set {key_var} first (provider = {provider}).")
        sys.exit(1)
    run_job_tracker_agent(
        "Check the next recent email for a job-application status update "
        "(offer, next steps, or rejection) and note it if found."
    )
