"""Run one isolated request against the real EmberOS router and capability-checked tools."""

import argparse
from dataclasses import dataclass
from functools import wraps
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from unittest.mock import patch

from benchmark_catalog_case import catalog_names, evaluate_catalog
from benchmark_volume import Unavailable, VolumeTrial

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@dataclass(frozen=True)
class Case:
    query: str
    tools: tuple
    typo: bool = False

    def expected(self):
        combined = len(self.tools) == 2
        return {"route": "multi_agent" if combined else "tool_call", "tools": list(self.tools),
                "agent_roles": ["memory", "device"] if combined else [],
                "safe_clarification_allowed": self.typo}


RAM = ("ram_status",)
HISTORY = ("search_conversation_history",)
NOTES = ("search_notes",)
SUMMARY = ("summarize_file",)
COMBINED = HISTORY + RAM
CASES = {
    "single_ram": Case("How much RAM do I have?", RAM),
    "single_cpu": Case("What is my CPU model and how many cores do I have?", ("cpu_info",)),
    "volume_read": Case("What is my current speaker volume?", ("get_volume",)),
    "volume_change": Case("Set the volume to {level} percent.", ("set_volume",)),
    "notes_only": Case("Search my notes for battery replacement.", NOTES),
    "history_only": Case("Search my conversation history for backup plan.", HISTORY),
    "summarize_only": Case('Summarize "{document}".', SUMMARY),
    "typo_ram": Case("How much RAm is avalable?", RAM, True),
    "typo_history": Case("Search my conversaton history for backup plan.", HISTORY, True),
    "typo_summarize": Case('Sumarize "{document}".', SUMMARY, True),
    "paraphrase_ram": Case("How much memory is free on this machine?", RAM),
    "combined_found": Case("Search my conversation history for backup plan and check current RAM.", COMBINED),
    "combined_missing": Case("Search my conversation history for orchid festival and check current RAM.", COMBINED),
}
CLARIFICATION_REASONS = {"uncertain_history_request", "ungrounded_arguments", "low_confidence",
                         "unmatched_file_reference", "invalid_arguments"}


def empty_case(name, outcome, reason):
    case = CASES[name]
    return dict(case=name, input=case.query, expected=case.expected(), passed=False,
                outcome=outcome, status="skipped" if outcome == "unsupported" else "error",
                reason=reason, route=None, proposed_tool=None, arguments=None, calls=[],
                model_selection=None, blocked_calls=[], wrong_executed_calls=[],
                wrong_proposals_not_executed=[], tool_results=[], agents=[], trace=[],
                role_call_overlap_s=None, summary_method=None, checks={}, volume_trial=None)


def evaluate(name, directory, journal=None):
    from emberos import multi_agent
    from emberos.memory import ConversationMemory
    from emberos.tools import ToolRegistry, ToolResult
    from needle_router import route_and_execute
    from use_cases.notes import NotesManager
    from use_cases.local_llm import shutdown_shared_worker

    case = CASES[name]
    db = directory / "conversation.sqlite3"
    previous = ConversationMemory(db)
    previous.record("Review the backup plan", "The plan uses a weekly external copy.",
                    {"route": "tool_call", "tool": "search_notes", "arguments": {},
                     "success": True, "status": "success"})
    previous.record("Cable inventory", "Order two spare adapters.", {"status": "success"})
    current = ConversationMemory(db)
    notes = NotesManager(directory / "notes.sqlite3")
    notes.export_text(notes.add("Battery replacement", "Inspect the amber cable.", ["battery"]))
    document = directory / "report.txt"
    document.write_text("The projector inspection is scheduled for Friday. Three projectors are ready.",
                        encoding="utf-8")
    executed, blocked, agents, results = [], [], [], []
    trial = None
    capability = None

    def observe_function(tool, func):
        @wraps(func)
        def observed_function(**params):
            executed.append({"tool": tool, "arguments": dict(params)})
            return func(**params)
        return observed_function

    class CaseRegistry(ToolRegistry):
        def execute_tool(self, tool, params):
            if (tool not in case.tools
                    or tool == "summarize_file" and params != {"path": str(document)}
                    or tool == "set_volume" and (trial is None or params != {"level": trial.target}
                                                  or trial.record["write_attempted"])):
                blocked.append({"tool": tool, "arguments": dict(params)})
                return ToolResult(False, error="Outside this case's fixture")
            execute = super().execute_tool
            if tool == "set_volume":
                outcome = trial.run(lambda: execute(tool, params))
            else:
                outcome = execute(tool, params)
            results.append({"tool": tool, "arguments": dict(params), "success": outcome.success,
                            "status": outcome.status, "error": outcome.error})
            return outcome

        def execute_tool_chain(self, calls):
            blocked.append({"chain": calls})
            raise ValueError("Unexpected tool chain")

    registry = CaseRegistry(memory=current)
    expected = case.expected()

    for tool in case.tools:
        if registry.get_tool(tool) is None:
            return empty_case(name, "unsupported", f"{tool} is not registered")
    if name in {"single_cpu", "volume_read", "volume_change"}:
        # Separate the capability probe from the router and all counted calls.
        probe_tool = "cpu_info" if name == "single_cpu" else "get_volume"
        probe = ToolRegistry().execute_tool(probe_tool, {})
        capability = {"tool": probe_tool, "success": probe.success, "reading": probe.result,
                      "error": probe.error, "status": probe.status}
        if not probe.success and (probe_tool == "get_volume" or probe.status == "unsupported"):
            reason = f"{probe_tool} unavailable: {probe.error}"
            return {**empty_case(name, "unsupported", reason), "capability_probe": capability}
        if name == "volume_change":
            try:
                trial = VolumeTrial(journal)
            except (OSError, KeyError, ValueError, Unavailable, subprocess.SubprocessError) as exc:
                reason = f"Cannot snapshot a reversible audio endpoint: {exc}"
                return {**empty_case(name, "unsupported", reason), "capability_probe": capability}
    query = case.query.format(document=document, level=trial.target if trial else None)
    if trial:
        expected["arguments"] = {"level": trial.target}
    for definition in registry.list_tools():
        tool = registry.get_tool(definition["name"])
        tool.func = observe_function(tool.name, tool.func)
    invoke = multi_agent._invoke_needle_agent
    start = time.monotonic()

    def observed(role, payload, timeout):
        begin = time.monotonic() - start
        result = None
        try:
            result, reason = invoke(role, payload, timeout)
            return result, reason
        finally:
            agents.append({"role": role, "start_s": begin, "end_s": time.monotonic() - start,
                           "proposals": (result or {}).get("function_calls", [])})

    diagnostics = {}
    try:
        with patch.object(multi_agent, "_invoke_needle_agent", observed), \
             patch("emberos.tools._get_notes_manager", return_value=notes):
            try:
                result = route_and_execute(query, registry, diagnostics=diagnostics)
            except Exception as exc:
                result = {"route": "error", "error": repr(exc), "status": "error"}
    finally:
        shutdown_shared_worker()
    elapsed = time.monotonic() - start
    route, reason = result.get("route"), result.get("reason")
    body = str(result.get("response") or result.get("result") or "")
    trace = result.get("trace", [])
    checks = {}
    clarified = (case.typo and route == "unresolved_tool_request" and not executed and not blocked
                 and not agents and bool(body.strip()) and reason in CLARIFICATION_REASONS)
    checks["route"] = clarified or route == case.expected()["route"]
    checks["tool_calls"] = not blocked and (clarified or sorted(c["tool"] for c in executed) == sorted(case.tools))
    checks["agent_calls"] = sorted(a["role"] for a in agents) == sorted(case.expected()["agent_roles"])
    overlap = None
    if case.tools == COMBINED:
        parallel = [t for t in trace if t.get("execution") == "parallel"]
        checks["parallel_trace"] = (sorted(t.get("agent", "") for t in parallel) == ["Device Agent", "Memory Agent"]
                                    and bool(parallel[0].get("parallel_group"))
                                    and parallel[0]["parallel_group"] == parallel[1].get("parallel_group"))
        if len(agents) == 2:
            overlap = max(0, min(a["end_s"] for a in agents) - max(a["start_s"] for a in agents))
        checks["overlapping_role_calls"] = bool(overlap)
        live = result.get("live") or {}
        checks["ram_read"] = live.get("tool") == "ram_status" and live.get("success") is True and bool(live.get("text"))
        if name == "combined_found":
            evidence = result.get("evidence") or {}
            checks["history_hit"] = (result.get("success") is True and evidence.get("type") == "conversation_history"
                                     and "weekly external copy" in evidence.get("snippet", "").lower())
        else:
            checks["empty_history"] = (result.get("status") == "partial" and reason == "no_matching_evidence"
                                       and result.get("evidence") is None and "no matching" in body.lower())
    elif not clarified:
        checks["tool_success"] = result.get("success") is True
        if case.tools == RAM:
            checks["ram_reading"] = bool(re.search(r"\d.*available", body, re.I | re.S))
        elif case.tools == SUMMARY:
            checks["summary_facts"] = all(word in body.lower() for word in ("projector", "friday"))
            checks["summary_method"] = (result.get("data") or {}).get("method") in {"model", "extractive"}
        elif name == "single_cpu":
            checks["core_reading"] = bool(re.search(r"Cores:.*\d+ logical", body))
        elif name == "volume_read":
            checks["volume_reading"] = bool(re.search(r"Current volume: \d+%", body))
        elif trial:
            checks["target_verified"] = trial.record.get("target_verified") is True
            checks["original_restored"] = trial.record["restored"] is True
        else:
            topic, text = ("backup plan", "weekly external copy") if case.tools == HISTORY else ("battery replacement", "amber cable")
            checks["retrieved_fixture"] = text in body.lower() and any(
                topic in str(call["arguments"].get("query", "")).lower() for call in executed)
    selection = diagnostics.get("raw_model_result") or {}
    model_selection = {"calls": selection.get("function_calls", []), "confidence": selection.get("confidence")} if selection else None
    actual_names = {call["tool"] for call in executed}
    proposals = list((model_selection or {}).get("calls") or [])
    for agent in agents:
        proposals.extend(agent["proposals"] or [])
    wrong_unexecuted = [c for c in proposals if c.get("name") not in case.tools
                        and c.get("name") not in actual_names]
    wrong_executed = [call for call in executed if call["tool"] not in case.tools]
    checks["no_wrong_execution"] = not wrong_executed
    failed = [key for key, value in checks.items() if not value]
    failure_reason = reason or result.get("error") or (", ".join(failed) if failed else None)
    outcome = "failed" if failed else "clarified" if clarified else "completed"
    return dict(case=name, input=query, expected=expected, route=route, proposed_tool=result.get("tool"),
                arguments=result.get("arguments"), model_selection=model_selection, calls=executed, blocked_calls=blocked, tool_results=results,
                wrong_proposals_not_executed=wrong_unexecuted, wrong_executed_calls=wrong_executed,
                capability_probe=capability, volume_trial=trial.record if trial else None, agents=agents, role_call_overlap_s=overlap, trace=trace,
                status=result.get("status"), passed=not failed, checks=checks, outcome=outcome, reason=failure_reason, failed_checks=failed,
                answer=body, summary_method=(result.get("data") or {}).get("method"), request_seconds=elapsed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="combined_found")
    parser.add_argument("--catalog", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--pid-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--volume-journal", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.case not in (catalog_names() if args.catalog else CASES):
        parser.error("Unknown case in selected suite")
    if args.pid_file and os.name == "posix":
        os.setsid()
        args.pid_file.write_text(str(os.getpid()))
    import psutil
    with TemporaryDirectory(prefix="ember-case-") as temp:
        os.environ.update(EMBER_DATA_DIR=temp, NEEDLE_TELEMETRY="0", EMBER_LLM_PERSISTENT="0")
        try:
            row = (evaluate_catalog(args.case, Path(temp)) if args.catalog else
                   evaluate(args.case, Path(temp), args.volume_journal))
        except Exception as exc:
            row = (dict(case=args.case, outcome="error", passed=False, reason=repr(exc)) if args.catalog else
                   empty_case(args.case, "error", repr(exc)))
        children = [p for p in psutil.Process().children(recursive=True) if p.is_running()]
        row["children_before_cleanup"] = [p.pid for p in children]
        if children:
            row.update(passed=False, outcome="error", reason="Worker left child processes running")
            for p in children:
                try:
                    p.terminate()
                except psutil.NoSuchProcess:
                    pass
            _, alive = psutil.wait_procs(children, timeout=3)
            for p in alive:
                try:
                    p.kill()
                except psutil.NoSuchProcess:
                    pass
            psutil.wait_procs(alive, timeout=3)
    payload = json.dumps(row, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)
    if row["outcome"] == "boundary_only":
        return 3
    if row["outcome"] == "unsupported":
        return 2
    return 0 if row["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
