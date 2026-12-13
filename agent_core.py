"""
Shared, provider-agnostic agent loop.

Why this file exists: agent.py and dlp_agent.py each define WHAT the agent
should do (system prompt + tools). This file is the part that is the same
no matter which model answers: send the system prompt + tools + conversation
so far -> if the model wants to call a tool, run it and feed the real result
back -> repeat until the model gives a final text answer or max_turns is hit.

Three backends are supported, picked with the LLM_PROVIDER env var:
  LLM_PROVIDER=anthropic (default) -> Claude's native tool-calling API
  LLM_PROVIDER=gemini              -> Gemini's function-calling API (free tier,
                                       but capped at 20 requests/day/project)
  LLM_PROVIDER=groq                -> Groq's OpenAI-compatible function-calling
                                       API (free tier, much higher daily limit --
                                       good fallback once Gemini's cap is hit)

This matters for the interview: the JD mentions Claude AND OpenAI APIs,
and a founder's-office engineer should be comfortable swapping the model
underneath an agent without rewriting the agent's actual logic. This file
is that swap point.
"""

import json
import os

PROVIDER = os.environ.get("LLM_PROVIDER", "anthropic").lower()


def run_loop(system_prompt: str, tools: list[dict], tool_impl: dict, user_task: str, max_turns: int = 6):
    """Runs the agent loop and returns the final text answer (or None if it
    hit max_turns without finishing)."""
    if PROVIDER == "gemini":
        return _run_gemini(system_prompt, tools, tool_impl, user_task, max_turns)
    if PROVIDER == "groq":
        return _run_groq(system_prompt, tools, tool_impl, user_task, max_turns)
    return _run_anthropic(system_prompt, tools, tool_impl, user_task, max_turns)


# ------------------------------------------------------------------------
# Anthropic backend (Claude's native tool-calling)
# ------------------------------------------------------------------------
def _run_anthropic(system_prompt, tools, tool_impl, user_task, max_turns):
    from anthropic import Anthropic

    client = Anthropic()  # reads ANTHROPIC_API_KEY from env
    model = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")
    messages = [{"role": "user", "content": user_task}]

    for turn in range(max_turns):
        response = client.messages.create(
            model=model, max_tokens=1024, system=system_prompt,
            tools=tools, messages=messages,
        )
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            text = "".join(b.text for b in response.content if b.type == "text")
            print("\n=== AGENT FINAL ANSWER ===\n" + text)
            return text

        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            print(f"\n[TURN {turn}] Agent is calling tool: {block.name}({block.input})")
            result = tool_impl[block.name](**block.input)
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": json.dumps(result),
            })
        messages.append({"role": "user", "content": tool_results})

    print("Stopped: hit max_turns without the agent finishing -- a runaway-loop guardrail.")
    return None


# ------------------------------------------------------------------------
# Gemini backend (Google's free-tier function-calling)
# ------------------------------------------------------------------------
def _run_gemini(system_prompt, tools, tool_impl, user_task, max_turns):
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    model = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")

    gemini_tool = types.Tool(function_declarations=[
        _anthropic_schema_to_gemini_decl(t) for t in tools
    ])
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        tools=[gemini_tool],
    )

    contents = [types.Content(role="user", parts=[types.Part(text=user_task)])]

    for turn in range(max_turns):
        response = client.models.generate_content(
            model=model, contents=contents, config=config,
        )
        candidate_content = response.candidates[0].content
        contents.append(candidate_content)

        calls = [p.function_call for p in candidate_content.parts if p.function_call]

        if not calls:
            text = "".join(p.text for p in candidate_content.parts if p.text)
            print("\n=== AGENT FINAL ANSWER ===\n" + text)
            return text

        response_parts = []
        for call in calls:
            args = dict(call.args) if call.args else {}
            print(f"\n[TURN {turn}] Agent is calling tool: {call.name}({args})")
            result = tool_impl[call.name](**args)
            response_parts.append(types.Part.from_function_response(
                name=call.name, response={"result": result},
            ))
        contents.append(types.Content(role="user", parts=response_parts))

    print("Stopped: hit max_turns without the agent finishing -- a runaway-loop guardrail.")
    return None


def _anthropic_schema_to_gemini_decl(tool: dict):
    """Convert one Anthropic-style tool schema ({name, description,
    input_schema}) into a Gemini FunctionDeclaration. The two schema
    formats are close enough (both JSON-Schema-ish) that we only need to
    rename the field and drop a couple of keys Gemini doesn't want."""
    from google.genai import types

    schema = tool["input_schema"]
    parameters = None
    if schema.get("properties"):
        parameters = types.Schema(
            type="OBJECT",
            properties={
                key: types.Schema(type=_json_type_to_gemini(val.get("type", "string")),
                                   description=val.get("description", ""),
                                   enum=val.get("enum"))
                for key, val in schema["properties"].items()
            },
            required=schema.get("required", []),
        )
    return types.FunctionDeclaration(
        name=tool["name"], description=tool["description"], parameters=parameters,
    )


def _json_type_to_gemini(json_type: str) -> str:
    return {
        "string": "STRING", "number": "NUMBER", "integer": "INTEGER",
        "boolean": "BOOLEAN", "object": "OBJECT", "array": "ARRAY",
    }.get(json_type, "STRING")


# ------------------------------------------------------------------------
# Groq backend (OpenAI-compatible function-calling, free tier)
# ------------------------------------------------------------------------
def _run_groq(system_prompt, tools, tool_impl, user_task, max_turns):
    from openai import OpenAI

    client = OpenAI(
        api_key=os.environ["GROQ_API_KEY"],
        base_url="https://api.groq.com/openai/v1",
    )
    # llama-3.3-70b-versatile was retired by Groq on 2026-08-16; their
    # recommended, currently-active replacement is openai/gpt-oss-120b.
    model = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")

    openai_tools = [_anthropic_schema_to_openai_tool(t) for t in tools]
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_task},
    ]

    for turn in range(max_turns):
        response = client.chat.completions.create(
            model=model, messages=messages, tools=openai_tools,
        )
        message = response.choices[0].message
        messages.append(message.model_dump(exclude_none=True))

        if not message.tool_calls:
            text = message.content or ""
            print("\n=== AGENT FINAL ANSWER ===\n" + text)
            return text

        for call in message.tool_calls:
            args = json.loads(call.function.arguments or "{}")
            print(f"\n[TURN {turn}] Agent is calling tool: {call.function.name}({args})")
            result = tool_impl[call.function.name](**args)
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": json.dumps(result),
            })

    print("Stopped: hit max_turns without the agent finishing -- a runaway-loop guardrail.")
    return None


def _anthropic_schema_to_openai_tool(tool: dict):
    """Convert one Anthropic-style tool schema into an OpenAI-style
    function-tool dict -- Groq's API follows the OpenAI format."""
    return {
        "type": "function",
        "function": {
            "name": tool["name"],
            "description": tool["description"],
            "parameters": tool["input_schema"],
        },
    }
