"""Run one safe combined request for the parallel-agent resource benchmark."""

import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    os.environ.setdefault("NEEDLE_TELEMETRY", "0")
    with TemporaryDirectory(prefix="ember-parallel-agent-data-") as temporary:
        os.environ["EMBER_DATA_DIR"] = temporary

        from emberos.memory import ConversationMemory
        from emberos.tools import ToolRegistry
        from needle_router import route_and_execute

        memory = ConversationMemory(Path(temporary) / "conversation.sqlite3")
        memory.record(
            "Review the backup plan",
            "The saved plan recommends a weekly external copy.",
            {"route": "tool_call", "tool": "search_notes", "arguments": {},
             "success": True, "status": "success"},
        )
        registry = ToolRegistry(memory=memory)
        result = route_and_execute(
            "Search my conversation history for backup plan and check current RAM.",
            registry,
        )
        trace = result.get("trace", [])
        calls = [call.get("name") for call in result.get("calls", [])]
        parallel_agents = [
            item.get("agent") for item in trace
            if item.get("execution") == "parallel"
        ]
        report = {
            "route": result.get("route"),
            "status": result.get("status"),
            "success": result.get("success"),
            "calls": calls,
            "parallel_agents": parallel_agents,
            "needle_confidences": [
                item.get("confidence") for item in trace
                if item.get("execution") == "parallel"
            ],
        }
        print(json.dumps(report, indent=2))
        if (result.get("route") != "multi_agent"
                or result.get("success") is not True
                or calls != ["search_conversation_history", "ram_status"]
                or parallel_agents != ["Memory Agent", "Device Agent"]):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
