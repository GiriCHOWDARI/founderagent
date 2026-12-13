"""
Founder's Office style workflow-automation agent -- built from scratch,
no LangChain / LangGraph / CrewAI. Just native tool-calling (function-
calling) and a plain Python loop (see agent_core.py for the loop itself;
this file just defines WHAT the agent should do).

What it demonstrates, mapped straight to the JD:
  - "identify manual, repetitive workflows ... replace with agentic
     systems" -> reads unread Slack messages, finds the one that is an
     actual lead, extracts structured info itself (no regex/rules).
  - "tool calling ... connect with Salesforce / Slack" -> two tools:
     fetch_unread_slack_messages, create_crm_lead.
  - "review UIs so teams can ... approve actions with confidence" ->
     a third tool, notify_human_for_approval, is called BEFORE the
     CRM write actually happens. The agent never silently writes to
     a real system without a human-approval step.
  - "measure impact ruthlessly" -> every tool call and the final
     summary are printed/logged so you can see exactly what the agent
     did and why (a minimal stand-in for LangFuse-style tracing).

Usage (Claude):
    export ANTHROPIC_API_KEY=sk-ant-...
    python agent.py

Usage (Gemini, free tier):
    export LLM_PROVIDER=gemini
    export GEMINI_API_KEY=...
    python agent.py

Requires: pip install anthropic   OR   pip install google-genai
"""

import os
import sys

from agent_core import run_loop
from tools import (
    fetch_unread_slack_messages,
    create_crm_lead,
    notify_human_for_approval,
)

# --- 1. Define the tools the model is allowed to call ---------------------
TOOLS = [
    {
        "name": "fetch_unread_slack_messages",
        "description": "Fetch unread messages from a given Slack channel so "
                        "they can be triaged for action.",
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "string", "description": "Slack channel name, e.g. #sales"},
            },
            "required": ["channel"],
        },
    },
    {
        "name": "create_crm_lead",
        "description": "Create a new lead record in the CRM. Only call this "
                        "AFTER notify_human_for_approval has been called for "
                        "the same lead and you are proceeding on the assumption "
                        "of approval in this demo.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "email": {"type": "string"},
                "notes": {"type": "string"},
            },
            "required": ["name", "email", "notes"],
        },
    },
    {
        "name": "notify_human_for_approval",
        "description": "Surface a pending action to a human reviewer before "
                        "it is executed for real. Always call this before any "
                        "action that writes to an external system.",
        "input_schema": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "Plain-English summary of the action awaiting approval"},
            },
            "required": ["summary"],
        },
    },
]

# Dispatch table: tool name -> real Python function
TOOL_IMPL = {
    "fetch_unread_slack_messages": fetch_unread_slack_messages,
    "create_crm_lead": create_crm_lead,
    "notify_human_for_approval": notify_human_for_approval,
}

SYSTEM_PROMPT = (
    "You are an internal automation agent for a startup's Founder's Office. "
    "Your job: scan unread Slack messages in the #sales channel, find any "
    "message that describes a genuine new sales lead, extract the lead's "
    "name/email/context, flag the action for human approval, and then "
    "create the CRM lead. Ignore messages that are not actual new leads "
    "(e.g. reminders, FYIs). Be concise. When you are done, give a one-line "
    "summary of what you did and how much manual work it saved."
)


def run_agent(user_task: str, max_turns: int = 6):
    return run_loop(SYSTEM_PROMPT, TOOLS, TOOL_IMPL, user_task, max_turns)


if __name__ == "__main__":
    provider = os.environ.get("LLM_PROVIDER", "anthropic").lower()
    key_var = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY"}.get(
        provider, "ANTHROPIC_API_KEY"
    )
    if not os.environ.get(key_var):
        print(f"Set {key_var} first (provider = {provider}).")
        sys.exit(1)

    run_agent(
        "Check #sales for any unread messages that describe a new lead, "
        "and if you find one, get it into the CRM (with human approval first)."
    )
