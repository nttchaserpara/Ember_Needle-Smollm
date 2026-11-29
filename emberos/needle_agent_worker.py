"""One-shot Needle role runner used to isolate simultaneous agent inference."""

import json
import sys


MEMORY_AGENT_SYSTEM = (
    "You are EmberOS's Memory Agent. Choose one permitted saved-information search tool. "
    "Never answer the user, inspect live device state, or invent a search topic. "
    "Copy the supplied topic and session scope exactly into the selected tool call."
)
DEVICE_AGENT_SYSTEM = (
    "You are EmberOS's Device Agent. Choose one permitted read-only system-status tool. "
    "Never choose a write/action tool, use historical values as current values, or answer the user. "
    "The selected tool must match the requested current device fact and take no arguments."
)

MEMORY_TOOLS = [
    {
        "name": "search_notes",
        "description": "Search saved notes by title, text, or tag. Use only for an explicit notes request.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "The exact topic supplied by the user"},
        }, "required": ["query"]},
    },
    {
        "name": "search_conversation_history",
        "description": "Search saved past conversations by topic and session scope. Use only for an explicit history request.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "The exact topic supplied by the user"},
            "scope": {"type": "string", "enum": ["all", "current_session", "previous_session"]},
        }, "required": ["query", "scope"]},
    },
]

DEVICE_TOOLS = [
    {"name": "disk_usage", "description": "Read current disk space and usage.", "parameters": {"type": "object", "properties": {}}},
    {"name": "ram_status", "description": "Read current RAM usage and available memory.", "parameters": {"type": "object", "properties": {}}},
    {"name": "cpu_info", "description": "Read current CPU model, cores, frequency, and usage.", "parameters": {"type": "object", "properties": {}}},
    {"name": "cpu_temperature", "description": "Read current CPU temperature.", "parameters": {"type": "object", "properties": {}}},
    {"name": "system_uptime", "description": "Read current system uptime.", "parameters": {"type": "object", "properties": {}}},
    {"name": "battery_status", "description": "Read current battery level and charging status.", "parameters": {"type": "object", "properties": {}}},
]


def _run(request):
    import needle

    role = request.get("role")
    if role == "memory":
        source = request.get("source")
        query = request.get("query")
        scope = request.get("scope")
        if source not in {"notes", "conversation_history"} or not isinstance(query, str) or not isinstance(scope, str):
            raise ValueError("invalid memory-agent request")
        prompt = (
            f"Requested saved source: {source}. Topic: {query}. Session scope: {scope}. "
            "Choose the matching search tool from the two available. Preserve the topic and scope exactly. "
            "Do not search the device or write an answer."
        )
        tools, system = MEMORY_TOOLS, MEMORY_AGENT_SYSTEM
    elif role == "device":
        fact = request.get("fact")
        if not isinstance(fact, str) or not fact:
            raise ValueError("invalid device-agent request")
        prompt = (
            f"Read current device fact: {fact}. "
            "Choose the one read-only tool that measures that fact from the six available. "
            "Use an empty argument object; do not compare historical information or answer the user."
        )
        tools, system = DEVICE_TOOLS, DEVICE_AGENT_SYSTEM
    else:
        raise ValueError("unknown agent role")

    agent = needle.Needle(tools=tools, system=system)
    try:
        result = agent.complete(prompt)
    finally:
        close = getattr(agent, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
    if not isinstance(result, dict):
        return {"success": False, "error": "invalid_result"}
    return {
        "success": result.get("success") is True,
        "error": result.get("error"),
        "confidence": result.get("confidence"),
        "validation": result.get("validation") or {},
        "function_calls": result.get("function_calls"),
    }


def main():
    try:
        request = json.loads(sys.stdin.read())
        result = _run(request)
    except Exception as exc:
        result = {"success": False, "error": type(exc).__name__}
    print("EMBER_NEEDLE_RESULT:" + json.dumps(result, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
