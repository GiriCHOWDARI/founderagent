"""
Oversharing Risk Agent -- same tool-calling loop pattern as dlp_agent.py
and agent.py (see agent_core.py), different tools and system prompt.

Flow: fetch recently shared files -> Claude decides which ones are
risky given WHO they're shared with and WHAT they contain -> if risky,
flag for human review (really writes to pending_store, shared with the
other agents) -> only after a human approves in the dashboard would
revoke_public_link actually run.

Run directly (Claude):
    export ANTHROPIC_API_KEY=sk-ant-...
    python oversharing_agent.py

Run directly (Gemini, free tier):
    export LLM_PROVIDER=gemini
    export GEMINI_API_KEY=...
    python oversharing_agent.py

Or triggered by the webhook server's /webhooks/drive-share endpoint.
"""

import os
import sys

from agent_core import run_loop
from oversharing_tools import fetch_shared_files, flag_for_review, revoke_public_link

TOOLS = [
    {
        "name": "fetch_shared_files",
        "description": "Fetch files whose sharing permissions changed recently, so "
                        "they can be checked for risky public sharing.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "flag_for_review",
        "description": "Flag a file for human review because it appears to be "
                        "sensitive data shared too broadly (e.g. 'anyone with the "
                        "link' on a file containing confidential data). Always "
                        "call this BEFORE revoke_public_link -- a human must "
                        "approve before any real sharing change happens.",
        "input_schema": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "Plain-English description of what was found and why it's risky"},
                "risk_level": {"type": "string", "enum": ["low", "medium", "high"]},
                "source_id": {"type": "string", "description": "The file's id"},
            },
            "required": ["summary", "risk_level", "source_id"],
        },
    },
    {
        "name": "revoke_public_link",
        "description": "Revoke public link sharing on a file. Only call this in "
                        "this demo after flag_for_review -- in the real system "
                        "this would only ever run after a human clicks Approve "
                        "in the dashboard, never automatically.",
        "input_schema": {
            "type": "object",
            "properties": {"file_id": {"type": "string"}},
            "required": ["file_id"],
        },
    },
]

TOOL_IMPL = {
    "fetch_shared_files": fetch_shared_files,
    "flag_for_review": flag_for_review,
    "revoke_public_link": revoke_public_link,
}

SYSTEM_PROMPT = (
    "You are a data-security posture agent, similar in spirit to what "
    "Matters.AI builds for its customers. Your job: inspect files and "
    "decide which ones represent real risk -- a file is risky if it is "
    "shared as 'anyone with the link' (or 'anyone in domain') AND its "
    "contents are likely sensitive. Some files include a 'contains' field "
    "describing their content directly -- use that when present. When it "
    "is not present (real Drive data only exposes file name, owner and "
    "sharing settings, never file contents, for privacy), judge likely "
    "sensitivity from the file name and type instead (e.g. 'Payroll', "
    "'Salary', 'SSN', 'Passwords', 'Confidential', financial-looking "
    "spreadsheets) -- a generically-named file (photos, notes) shared "
    "broadly is NOT risky; say so and take no action. For each risky "
    "file, flag it for human review with a clear, specific summary of "
    "exactly what was found. Do NOT revoke any sharing yourself in this "
    "demo -- that is a human decision made in the review dashboard."
)


def run_oversharing_agent(user_task: str, max_turns: int = 6):
    return run_loop(SYSTEM_PROMPT, TOOLS, TOOL_IMPL, user_task, max_turns)


if __name__ == "__main__":
    provider = os.environ.get("LLM_PROVIDER", "anthropic").lower()
    key_var = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY"}.get(
        provider, "ANTHROPIC_API_KEY"
    )
    if not os.environ.get(key_var):
        print(f"Set {key_var} first (provider = {provider}).")
        sys.exit(1)
    run_oversharing_agent(
        "Check recently shared files for anything shared too broadly given "
        "what it contains, and flag any real risk for human review."
    )
