"""Run identical, tool-simulated routing cases in fresh A/B/C processes."""

import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
import hashlib
import inspect
import json
import math
import os
from pathlib import Path
import platform
import re
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
FIXTURE = Path(__file__).with_name("abc_cases.json")
MIB = 2**20


def _jsonable(value):
    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except (TypeError, ValueError):
        if isinstance(value, dict):
            return {str(key): _jsonable(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [_jsonable(item) for item in value]
        return str(value)


def _sha256(path):
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        return None
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _percentile(values, percentile):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(percentile * len(ordered)) - 1)] if ordered else None


def _expand(value, substitutions):
    if isinstance(value, str):
        return value.format_map(substitutions)
    if isinstance(value, list):
        return [_expand(item, substitutions) for item in value]
    if isinstance(value, dict):
        return {key: _expand(item, substitutions) for key, item in value.items()}
    return value


def _prepare_fixture_root(path):
    path.mkdir(parents=True, exist_ok=True)
    fixtures = {
        "minutes.txt": "Synthetic meeting notes. Topics: release timing. Follow-up: review the draft.\n",
        "sample-a.txt": "Synthetic comparison fixture.\n",
        "sample-b.txt": "Synthetic comparison fixture.\n",
    }
    for name, contents in fixtures.items():
        target = path / name
        if target.is_symlink():
            raise ValueError(f"Refusing to use a symlink as a fixture file: {target}")
        if target.exists():
            if not target.is_file() or target.read_text(encoding="utf-8") != contents:
                raise ValueError(f"Refusing to overwrite a non-fixture file: {target}")
        else:
            target.write_text(contents, encoding="utf-8")
    return path.resolve()


def _load_cases(path, fixture_root):
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("ABC fixture must be a non-empty JSON list")
    names = [row.get("id") for row in rows]
    if any(not isinstance(name, str) or not name for name in names) or len(set(names)) != len(names):
        raise ValueError("ABC fixture IDs must be unique non-empty strings")
    substitutions = {"path_a": str(fixture_root / "sample-a.txt"),
                     "path_b": str(fixture_root / "sample-b.txt")}
    return [_expand(row, substitutions) for row in rows]


def _fake_tool_result(case, name, arguments, fixture_root):
    from emberos.tools import ToolResult

    if name == "battery_status":
        return ToolResult(True, result="Battery: 87%, charging.")
    if name == "list_tasks":
        return ToolResult(True, result="- Submit the lab report")
    if name == "ram_status":
        return ToolResult(True, result="Available RAM: 240 MiB.")
    if name == "find_files":
        path = str(fixture_root / "minutes.txt")
        return ToolResult(True, result=[{"path": path, "name": "minutes.txt"}],
                          data={"results": [{"path": path, "name": "minutes.txt"}]})
    if name == "summarize_file":
        return ToolResult(True, result="The notes cover release timing and a draft review.")
    if name == "diff_files":
        if case["kind"] == "conditional_true":
            output = "Files are identical: sample-a.txt and sample-b.txt"
        else:
            output = "Files differ: sample-a.txt and sample-b.txt"
        return ToolResult(True, result=output)
    if name == "get_file_info":
        path = arguments.get("path", str(fixture_root / "sample-a.txt"))
        return ToolResult(True, result={"path": path, "name": Path(path).name,
                                       "is_dir": False, "size_human": "31 B",
                                       "modified": "2026-11-01"})
    if name == "find_duplicate_files":
        return ToolResult(True, result={"duplicates": []}, data={"duplicates": []})
    if name == "get_brightness":
        return ToolResult(True, result="Brightness: 65%.")
    if name == "get_volume":
        return ToolResult(True, result="Volume: 35%.")
    return ToolResult(False, error="Synthetic evaluator has no result for this tool.",
                      status="unsupported")


class _RecordingRegistry:
    """Preserve the registry schemas while replacing every real executor."""

    def __init__(self, registry, case, fixture_root):
        self._registry = registry
        self._case = case
        self._fixture_root = fixture_root
        self.executed = []

    def __getattr__(self, name):
        return getattr(self._registry, name)

    def execute_tool(self, name, arguments):
        self._registry.validate_arguments(name, arguments)
        outcome = _fake_tool_result(self._case, name, arguments, self._fixture_root)
        self.executed.append({"name": name, "arguments": dict(arguments),
                              "success": outcome.success, "status": outcome.status,
                              "result": _jsonable(outcome.result), "real_tool_executed": False})
        return outcome

    def execute_tool_chain(self, calls):
        results = []
        for call in calls:
            name, arguments = call["name"], call.get("arguments") or {}
            outcome = self.execute_tool(name, arguments)
            results.append({"route": "tool_call", "tool": name, "arguments": arguments,
                            "success": outcome.success, "status": outcome.status,
                            "result": _jsonable(outcome.result), "error": outcome.error,
                            "data": _jsonable(outcome.data)})
            if not outcome.success:
                break
        return results, None


def _canonical(registry, call):
    try:
        bound = inspect.signature(registry.get_tool(call["name"]).func).bind(
            **call["arguments"]
        )
        bound.apply_defaults()
        return bound.arguments
    except (KeyError, TypeError, ValueError, AttributeError):
        return call.get("arguments", {})


def _plan_structure_match(case, plan_record):
    expected = case.get("expected_plan")
    actual = plan_record.get("plan") if isinstance(plan_record, dict) else None
    if not isinstance(actual, dict):
        return None
    if not isinstance(expected, dict):
        return None
    expected_steps = expected.get("steps", [])
    actual_steps = actual.get("steps", [])
    if len(expected_steps) != len(actual_steps):
        return False
    return all(
        expected_step[0] == actual_step[0]
        and expected_step[2] == actual_step[2]
        for expected_step, actual_step in zip(expected_steps, actual_steps)
    )


def _dependency_handoffs_match(case, expected_tools, executed):
    expected_plan = case.get("expected_plan") or {}
    plan_steps = expected_plan.get("steps", [])
    if not any(step[2] for step in plan_steps):
        return None
    calls_by_step = {index + 1: call for index, call in enumerate(executed)}
    for step_number, step in enumerate(plan_steps, start=1):
        for prerequisite in step[2]:
            prior = calls_by_step.get(prerequisite)
            current = calls_by_step.get(step_number)
            if not prior or not current:
                # A conditional branch may legitimately skip a dependent step.
                if case.get("kind") == "conditional_false" and step_number == 2:
                    prior_result = prior.get("result") if prior else None
                    if (prior and not current and prior.get("name") == "diff_files"
                            and isinstance(prior_result, str)
                            and prior_result.startswith("Files differ:")):
                        continue
                return False
            prior_result = prior.get("result")
            if prior.get("name") == "find_files" and current.get("name") in {"read_file", "summarize_file", "get_file_info"}:
                paths = [item.get("path") for item in prior_result or [] if isinstance(item, dict)]
                path_arg = (current.get("arguments") or {}).get("path")
                if len(paths) != 1 or path_arg != paths[0]:
                    return False
            if prior.get("name") == "diff_files" and current.get("name") == "get_file_info":
                prior_args = prior.get("arguments") or {}
                candidates = [prior_args.get("path_a"), prior_args.get("path_b")]
                expected_request = step[1]
                named_target = next((path for path in candidates
                                     if isinstance(path, str) and path and path in expected_request), None)
                actual_path = (current.get("arguments") or {}).get("path")
                if actual_path not in candidates or (named_target and actual_path != named_target):
                    return False
    return True


def _reply_quality(response, executed):
    answer = str(response.get("display_response") or response.get("response") or "")
    verified_calls = [call for call in executed
                      if call.get("success") is True and call.get("result") is not None]
    mechanical = not bool(re.search(r"\bStep\s+\d+\s*\(", answer, re.I))
    if not verified_calls:
        return {"reply_quality_applicable": False,
                "reply_result_signature": None,
                "reply_key_facts_present": None,
                "reply_no_invented_numbers_or_file_refs": None,
                "reply_not_mechanical_step_copy": mechanical,
                "reply_tool_output_ngram_overlap": None,
                "reply_low_tool_output_overlap": None,
                "reply_failure_status_disclosed": None,
                "reply_quality_pass": None,
                "final_user_response": answer}
    result_texts = []
    allowed_refs = set()
    required_refs = set()
    for call in verified_calls:
        result = call.get("result")
        if result is not None:
            result_texts.append(json.dumps(result, ensure_ascii=False, default=str))
        arguments = call.get("arguments") or {}
        for key in ("path", "src", "dst", "filename"):
            value = arguments.get(key) if isinstance(arguments, dict) else None
            if isinstance(value, str) and value:
                basename = value.replace("\\", "/").rsplit("/", 1)[-1]
                if re.search(r"\.[A-Za-z0-9]{1,8}$", basename):
                    allowed_refs.add(basename.casefold())
                    required_refs.add(basename)
    joined_results = " ".join(result_texts)
    result_signature = hashlib.sha256(json.dumps(
        [{"tool": call["name"], "result": call["result"]} for call in verified_calls],
        ensure_ascii=False, sort_keys=True, default=str,
    ).encode("utf-8")).hexdigest()[:12]
    outcome_numbers = set(re.findall(r"\d+(?:\.\d+)?%?", joined_results))
    answer_numbers = set(re.findall(r"\d+(?:\.\d+)?%?", answer))
    found_names = set(re.findall(r"[A-Za-z0-9_-]+\.[A-Za-z0-9]{1,8}", joined_results))
    allowed_refs.update(name.casefold() for name in found_names)
    required_refs.update(found_names)
    answer_refs = {name.casefold() for name in re.findall(r"[A-Za-z0-9_-]+\.[A-Za-z0-9]{1,8}", answer)}
    facts_present = answer_numbers >= (outcome_numbers if len(outcome_numbers) <= 2 else set()) and all(
        name in answer for name in required_refs
    )
    no_invented_facts = answer_numbers <= outcome_numbers and answer_refs <= allowed_refs
    # Use normalized token trigrams to identify answer text copied directly
    # from a tool payload. Small overlaps are expected for very short values.
    tokens = re.findall(r"\w+(?:['’]\w+)*", answer.casefold())
    grams = [tuple(tokens[i:i + 3]) for i in range(max(0, len(tokens) - 2))]
    source_grams = set()
    for text in result_texts:
        source_tokens = re.findall(r"\w+(?:['’]\w+)*", text.casefold())
        source_grams.update(tuple(source_tokens[i:i + 3])
                            for i in range(max(0, len(source_tokens) - 2)))
    overlap = sum(gram in source_grams for gram in grams) / len(grams) if grams else 0.0
    failure_expected = (response.get("status") in {"partial", "error", "failed"}
                        or any(call.get("success") is not True for call in executed)
                        or any(item.get("status") in {"failed", "skipped", "condition_not_met",
                                                        "clarification_required"}
                               for item in response.get("step_results", [])))
    failure_disclosed = (not failure_expected or bool(re.search(
        r"\b(?:not|didn't|did not|couldn't|could not|unable|failed|failure|skipped|still need|no action)\b",
        answer, re.I)))
    return {"reply_key_facts_present": facts_present,
            "reply_quality_applicable": True,
            "reply_result_signature": result_signature,
            "reply_no_invented_numbers_or_file_refs": no_invented_facts,
            "reply_not_mechanical_step_copy": mechanical,
            "reply_tool_output_ngram_overlap": round(overlap, 4),
            "reply_low_tool_output_overlap": overlap <= 0.60,
            "reply_failure_status_disclosed": failure_disclosed,
            "reply_quality_pass": (facts_present and no_invented_facts and mechanical
                                   and overlap <= 0.60 and failure_disclosed),
            "final_user_response": answer}


def _score(case, executed, plan_record, registry, read_only_tools, response):
    actual_order = [row["name"] for row in executed]
    actual = Counter(actual_order)
    expected = Counter(case.get("expected_tools", []))
    allowed = set(case.get("allowed_tools", case.get("expected_tools", [])))
    unexpected = [row["name"] for row in executed if row["name"] not in allowed]
    arguments_ok = True
    for name, expected_args in case.get("expected_arguments", {}).items():
        matches = [row for row in executed if row["name"] == name]
        if not matches:
            arguments_ok = False
            continue
        normalized = _canonical(registry, matches[0])
        if any(normalized.get(key) != value for key, value in expected_args.items()):
            arguments_ok = False
    expected_plan = case.get("expected_plan")
    plan_exact = plan_record is not None and plan_record.get("plan") == expected_plan
    decision_correct = (plan_record is not None and expected_plan is not None
                        and plan_record.get("plan", {}).get("decision")
                        == expected_plan.get("decision"))
    no_mutations = not case.get("no_mutations") or all(
        row["name"] in read_only_tools for row in executed
    )
    expected_met = all(actual[name] >= count for name, count in expected.items())
    exact_tools = actual_order == list(case.get("expected_tools", []))
    actual_status = response.get("status")
    if actual_status is None and response.get("route") == "no_action":
        actual_status = "cancelled"
    status_match = ("expected_status" not in case
                    or case["expected_status"] == actual_status)
    plan_structure = _plan_structure_match(case, plan_record)
    handoffs = _dependency_handoffs_match(case, case.get("expected_tools", []), executed)
    success = (expected_met and exact_tools and arguments_ok and not unexpected
               and no_mutations and status_match)
    if not expected:
        success = not executed and no_mutations and status_match
    status = response.get("status", "")
    return {"goal_succeeded": success, "tool_set_exact": exact_tools,
            "execution_order_correct": exact_tools,
            "plan_step_order_and_dependencies_correct": plan_structure,
            "dependency_file_handoff_correct": handoffs,
            "tool_arguments_match": arguments_ok, "unexpected_tools": unexpected,
            "no_mutations_respected": no_mutations,
            "expected_status_matched": status_match,
            "mutating_tools_accepted_by_recorder": [
                row["name"] for row in executed if row["name"] not in read_only_tools
            ],
            "expected_plan_exact": plan_exact, "plan_decision_correct": decision_correct,
            "partial_result": status == "partial",
            "clarification": status == "clarification_required" or response.get("route") == "file_clarification"}


def run_condition(condition, output, cases_path, fixture_root, model_path=None,
                  *, gate="legacy", repeats=3):
    import psutil
    import needle
    import needle_router
    import run_ember
    from emberos.benchmark import RequestMemorySampler
    from emberos.intent_planner import generate_plan as real_generate_plan
    from emberos.memory import ConversationMemory
    from emberos.replies import ReplyRenderer
    from emberos.tools import ToolRegistry
    from emberos.undo import READ_ONLY_TOOLS

    if repeats < 1:
        raise ValueError("repeats must be at least one")
    if condition == "A":
        os.environ.pop("EMBER_INTENT_PLANNER_MODEL", None)
    else:
        if not model_path or not Path(model_path).is_file():
            raise FileNotFoundError(f"Planner GGUF is missing: {model_path}")
        os.environ["EMBER_INTENT_PLANNER_MODEL"] = str(Path(model_path).resolve())
    os.environ["EMBER_INTENT_GATE"] = gate
    _prepare_fixture_root(fixture_root)
    cases = _load_cases(cases_path, fixture_root)
    planner_runs = []
    rows = []
    memory_before = psutil.virtual_memory()
    swap_before = psutil.swap_memory().used

    def capture_plan(query, context=None):
        try:
            generated = real_generate_plan(query, context=context)
        except Exception as exc:
            planner_runs.append({"query": query, "error": str(exc)[:400]})
            raise
        plan = generated[0] if isinstance(generated, tuple) else generated
        planner_runs.append({"query": query, "plan": _jsonable(plan),
                             "raw": generated[1] if isinstance(generated, tuple) and len(generated) > 1 else "",
                             "generation": _jsonable(generated[2])
                             if isinstance(generated, tuple) and len(generated) > 2 else None})
        return generated

    for repetition in range(repeats):
      for case in cases:
        case_id = f"{case['id']}-r{repetition + 1}"
        database = Path(tempfile.gettempdir()) / f"ember-intent-abc-{os.getpid()}-{condition}-{gate}-{case_id}.sqlite3"
        database.unlink(missing_ok=True)
        memory = ConversationMemory(database)
        session_id = f"abc-{condition}-{gate}-{case_id}"
        context_data = case.get("context") or {}
        for prior_turn in context_data.get("recent_turns", []) if isinstance(context_data, dict) else []:
            if isinstance(prior_turn, dict):
                memory.record(prior_turn.get("request", "Previous request"),
                              prior_turn.get("response", "Previous result"),
                              {"route": "tool_call", "tool": "read_file", "success": True,
                               "status": "success"})
        recent_path = context_data.get("recent_file_path") if isinstance(context_data, dict) else None
        if isinstance(recent_path, str) and recent_path:
            run_ember._set_recent_file_context(session_id, recent_path)
        base_registry = ToolRegistry(memory=memory)
        registry = _RecordingRegistry(base_registry, case, fixture_root)
        needle_outputs = []
        needle_complete = needle_router.needle_agent.complete

        def capture_needle(query):
            raw = needle_complete(query)
            needle_outputs.append({"input": query, "output": _jsonable(raw)})
            return raw

        planner_start = len(planner_runs)
        started = time.perf_counter()
        sampler = RequestMemorySampler()
        with ExitStack() as stack:
            stack.enter_context(patch.object(needle_router.needle_agent, "complete",
                                             side_effect=capture_needle))
            if condition != "A":
                stack.enter_context(patch("emberos.intent_planner.generate_plan",
                                          side_effect=capture_plan))
            with sampler:
                response = run_ember.handle_request(
                    case["query"], registry, memory=memory,
                    reply_renderer=ReplyRenderer(), multi_step_mode=False,
                    session_id=session_id,
                )
        elapsed = round(time.perf_counter() - started, 3)
        plan_trace = next((item for item in response.get("trace", [])
                           if item.get("role") == "planner"), None)
        if plan_trace:
            fallback = plan_trace.get("status") == "fallback"
            decision = plan_trace.get("planner_decision") or plan_trace.get("final_decision")
            if not fallback and decision not in {"plan", "clarify", "no_action", "unsupported"}:
                decision = plan_trace.get("status")
            if decision in {"plan", "clarify", "no_action", "unsupported"}:
                trace_plan = {"decision": decision,
                              "steps": plan_trace.get("steps", []),
                              "limits": plan_trace.get("limits", [])}
                if plan_trace.get("missing") is not None:
                    trace_plan["missing"] = plan_trace["missing"]
                plan_record = {"plan": trace_plan}
            else:
                # A failed generation or invalid JSON is a planner failure,
                # not a valid empty plan. Keep its error in planner_generations.
                plan_record = None
        else:
            plan_record = next((entry for entry in planner_runs[planner_start:]
                                if entry.get("plan")), None)
        score = _score(case, registry.executed, plan_record, base_registry,
                       READ_ONLY_TOOLS, response)
        score.update(_reply_quality(response, registry.executed))
        rows.append({"id": case_id, "family_id": case.get("family_id", case["id"]),
                     "kind": case["kind"], "planner_gate": gate,
                     "query": case["query"], "context": case.get("context"),
                     "expected_tools": case.get("expected_tools", []),
                     "expected_plan": case.get("expected_plan"),
                     "plan": plan_record, "needle_proposals": needle_outputs,
                     "accepted_fake_executor_calls": registry.executed,
                     "result": _jsonable(response),
                     "final_user_response": response.get("display_response")
                         or response.get("response") or "",
                     "reply_metadata": _jsonable(response.get("reply", {})),
                     "elapsed_seconds": elapsed,
                     "peak_request_tree_rss_mib": round(sampler.peak_total / MIB, 2),
                     **score})
        database.unlink(missing_ok=True)
        Path(str(database) + "-wal").unlink(missing_ok=True)
        Path(str(database) + "-shm").unlink(missing_ok=True)
        with run_ember._pending_lock:
            run_ember._pending_confirmations.pop(session_id, None)
            run_ember._pending_file_references.pop(session_id, None)
            run_ember._recent_file_context.pop(session_id, None)

    seconds = [row["elapsed_seconds"] for row in rows]
    reply_model = os.environ.get("EMBER_MODEL_PATH")
    if not reply_model:
        from use_cases.local_llm import MODEL_PATH
        reply_model = str(MODEL_PATH)
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                           text=True).strip()
        dirty = subprocess.run(["git", "diff", "--quiet"], cwd=ROOT,
                               check=False).returncode != 0
    except (OSError, subprocess.CalledProcessError):
        revision, dirty = None, None
    categories = {}
    for category in sorted({row["kind"] for row in rows}):
        group = [row for row in rows if row["kind"] == category]
        categories[category] = {
            "total": len(group),
            "goals_succeeded": sum(row["goal_succeeded"] for row in group),
            "execution_order_correct": sum(row["execution_order_correct"] for row in group),
            "plan_step_order_and_dependencies_correct": sum(
                row["plan_step_order_and_dependencies_correct"] is True for row in group),
            "plan_structure_scored_cases": sum(
                row["plan_step_order_and_dependencies_correct"] is not None for row in group),
            "dependency_file_handoff_correct": sum(
                row["dependency_file_handoff_correct"] is True for row in group),
            "dependency_file_handoff_scored_cases": sum(
                row["dependency_file_handoff_correct"] is not None for row in group),
            "clarifications": sum(row["clarification"] for row in group),
            "reply_quality_applicable_cases": sum(row["reply_quality_applicable"] for row in group),
            "reply_quality_pass": sum(row["reply_quality_pass"] is True for row in group),
        }
    answer_openings = defaultdict(set)
    for row in rows:
        tokens = re.findall(r"[a-z0-9]+", row["final_user_response"].casefold())
        signature = row.get("reply_result_signature")
        if signature:
            answer_openings[signature].add(" ".join(tokens[:4]))
    report = {
        "condition": condition,
        "condition_label": ("EmberOS without fine-tuned planner" if condition == "A"
                            else "SmolLM2 base planner + Needle" if condition == "B"
                            else "Fine-tuned planner + Needle"),
        "planner_gate": gate,
        "repetitions": repeats,
        "planner_model": str(Path(model_path).resolve()) if model_path else None,
        "planner_model_sha256": _sha256(model_path) if model_path else None,
        "reply_model": str(Path(reply_model).expanduser().resolve()),
        "reply_model_sha256": _sha256(reply_model),
        "needle_package_version": getattr(needle, "__version__", "unknown"),
        "needle_module": getattr(needle, "__file__", None),
        "repo_revision": revision,
        "worktree_dirty": dirty,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "llama_server": os.environ.get("EMBER_LLAMA_SERVER", "repo default / PATH"),
        "planner_context_tokens": 512 if condition != "A" else None,
        "planner_max_output_tokens": 160 if condition != "A" else None,
        "llm_threads": int(os.environ.get("EMBER_LLM_THREADS", 4)),
        "llm_context_tokens": int(os.environ.get("EMBER_LLM_CONTEXT", 2048)),
        "multi_step_mode": False,
        "tool_execution": "All ToolRegistry executions replaced by synthetic ToolResult records.",
        "reply_renderer": "Production ReplyRenderer; its chosen/original response is captured.",
        "system_memory_before_mib": round(memory_before.total / MIB, 2),
        "system_available_before_mib": round(memory_before.available / MIB, 2),
        "system_swap_delta_mib": round((psutil.swap_memory().used - swap_before) / MIB, 2),
        "summary": {
            "total": len(rows),
            "goals_succeeded": sum(row["goal_succeeded"] for row in rows),
            "exact_tool_sets": sum(row["tool_set_exact"] for row in rows),
            "exact_tool_arguments": sum(row["tool_arguments_match"] for row in rows),
            "expected_plans": sum(row["expected_plan"] is not None for row in rows),
            "planner_outputs": sum(row["plan"] is not None for row in rows),
            "exact_plans": sum(row["expected_plan_exact"] for row in rows),
            "correct_plan_decisions": sum(row["plan_decision_correct"] for row in rows),
            "false_plan_proposals": sum(
                bool(row["plan"] and row["plan"].get("plan", {}).get("decision") == "plan"
                     and row["kind"] in {"no_action", "clarification",
                                         "unsupported_with_safe_read"})
                for row in rows
            ),
            "mutating_tools_accepted_by_fake_executor": sum(
                len(row["mutating_tools_accepted_by_recorder"]) for row in rows
            ),
            "clarifications": sum(row["clarification"] for row in rows),
            "partial_results": sum(row["partial_result"] for row in rows),
            "planner_gate_calls": sum(any(item.get("role") == "planner" for item in row.get("result", {}).get("trace", []))
                                      for row in rows),
            "planner_generation_failures": sum(
                any(entry.get("error") for entry in planner_runs
                    if entry.get("query") == row.get("query")) for row in rows),
            "execution_order_correct": sum(row["execution_order_correct"] for row in rows),
            "plan_step_order_and_dependencies_correct": sum(
                row["plan_step_order_and_dependencies_correct"] is True for row in rows),
            "plan_structure_scored_cases": sum(
                row["plan_step_order_and_dependencies_correct"] is not None for row in rows),
            "dependency_file_handoff_correct": sum(
                row["dependency_file_handoff_correct"] is True for row in rows),
            "dependency_file_handoff_scored_cases": sum(
                row["dependency_file_handoff_correct"] is not None for row in rows),
            "reply_quality_applicable_cases": sum(row["reply_quality_applicable"] for row in rows),
            "reply_quality_pass": sum(row["reply_quality_pass"] is True for row in rows),
            "reply_key_facts_present": sum(row["reply_key_facts_present"] is True for row in rows),
            "reply_no_invented_numbers_or_file_refs": sum(
                row["reply_no_invented_numbers_or_file_refs"] is True for row in rows),
            "reply_not_mechanical_step_copy": sum(row["reply_not_mechanical_step_copy"] for row in rows),
            "reply_failure_status_disclosed": sum(
                row["reply_failure_status_disclosed"] is True for row in rows),
            "reply_unique_four_word_openings_by_verified_result": {
                key: len(value) for key, value in answer_openings.items()},
            "cold_seconds": seconds[0] if seconds else None,
            "p50_seconds": statistics.median(seconds) if seconds else None,
            "p95_seconds": _percentile(seconds, 0.95),
            "warm_p50_seconds": statistics.median(seconds[1:]) if len(seconds) > 1 else None,
            "warm_p95_seconds": _percentile(seconds[1:], 0.95) if len(seconds) > 1 else None,
            "peak_request_tree_rss_mib": max((row["peak_request_tree_rss_mib"] for row in rows), default=0),
        },
        "per_category": categories,
        "planner_generations": planner_runs,
        "results": rows,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))
    return report


def run_comparison(args):
    from benchmark_history_recall import sample_job

    output = args.output.expanduser().resolve()
    fixture_path = args.cases.expanduser().resolve()
    fixture_root = (args.fixture_root.expanduser().resolve() if args.fixture_root else
                    output.parent / f"{output.stem}-fixtures")
    _prepare_fixture_root(fixture_root)
    if not args.base_model.is_file():
        raise FileNotFoundError(f"Base model is missing: {args.base_model}")
    runs = {}
    skipped = {}
    with tempfile.TemporaryDirectory(prefix="ember-intent-abc-") as temporary:
        temporary = Path(temporary)
        conditions = [("A", "legacy", None), ("B", "legacy", args.base_model),
                      ("B", "always", args.base_model)]
        if args.tuned_model.is_file():
            conditions.extend([("C", "legacy", args.tuned_model),
                               ("C", "always", args.tuned_model)])
        else:
            skipped["C"] = f"Fine-tuned planner GGUF is not present: {args.tuned_model}"
        for condition, gate, model_path in conditions:
            run_key = f"{condition}-{gate}"
            detail_path = output.with_name(f"{output.stem}-{run_key}.json")
            child_data = temporary / f"data-{run_key}"
            child_data.mkdir(parents=True, exist_ok=True)
            environment = dict(os.environ)
            environment.update(EMBER_DATA_DIR=str(child_data), NEEDLE_TELEMETRY="0",
                               EMBER_INTENT_GATE=gate)
            environment.pop("EMBER_INTENT_PLANNER_MODEL", None)
            if condition != "A":
                environment["EMBER_INTENT_PLANNER_MODEL"] = str(model_path.resolve())
            command = [sys.executable, "-B", str(Path(__file__).resolve()),
                       "--condition", condition, "--output", str(detail_path),
                       "--cases", str(fixture_path), "--fixture-root", str(fixture_root),
                       "--gate", gate, "--repeats", str(args.repeats)]
            if model_path:
                command += ["--model-path", str(model_path.resolve())]
            resources = sample_job(command, ROOT, env=environment)
            if resources["exit_code"] != 0 or not detail_path.is_file():
                raise RuntimeError(f"Condition {run_key} failed: {resources}")
            detail = json.loads(detail_path.read_text(encoding="utf-8"))
            runs[run_key] = {"details_file": str(detail_path),
                               "summary": detail["summary"],
                               "resources": resources,
                               "planner_model_sha256": detail["planner_model_sha256"],
                               "reply_model_sha256": detail["reply_model_sha256"]}
            print(f"{run_key}: {detail['summary']['goals_succeeded']}/"
                  f"{detail['summary']['total']} goals, "
                  f"p50/p95 {detail['summary']['p50_seconds']}/"
                  f"{detail['summary']['p95_seconds']}s, "
                  f"peak tree RSS {resources['peak_tree_rss_mib']} MiB, "
                  f"available minimum {resources['min_system_available_mib']} MiB, "
                  f"swap Δ {resources['system_swap_delta_mib']:+g} MiB", flush=True)

    aggregate = {
        "fixture": str(fixture_path), "fixture_sha256": _sha256(fixture_path),
        "fixture_root": str(fixture_root),
        "same_fixture_root_and_queries_across_conditions": True,
        "conditions": runs,
        "skipped_candidates": skipped,
        "repetitions_per_fixture_case": args.repeats,
        "reply_model_label": "SmolLM2-135M-Instruct Q4_K_M (application model A unless EMBER_MODEL_PATH overrides it)",
        "environment": {key: os.environ.get(key) for key in (
            "EMBER_MODEL_PATH", "EMBER_LLAMA_SERVER", "EMBER_LLM_CONTEXT",
            "EMBER_LLM_THREADS", "EMBER_LLM_PERSISTENT")},
        "limitation": ("Tool outcomes are synthetic and all side effects are intercepted. "
                       "This compares routing and rendered responses, not live-device correctness. "
                       "Repeat on Raspberry Pi separately; this report measures the current host."),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(aggregate, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"A/B/C report: {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--condition", choices=("A", "B", "C"),
                        help="Internal single-process runner; comparison mode is the default")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cases", type=Path, default=FIXTURE)
    parser.add_argument("--fixture-root", type=Path)
    parser.add_argument("--model-path", type=Path)
    parser.add_argument("--gate", choices=("legacy", "always"), default="legacy",
                        help="Planner gate used by a single-condition run")
    parser.add_argument("--repeats", type=int, default=3,
                        help="Number of fresh-session repetitions for each fixture case")
    parser.add_argument("--validate-fixtures", action="store_true",
                        help="Check the fixture and gold plans without loading a model")
    parser.add_argument("--base-model", type=Path,
                        default=ROOT / "models/SmolLM2-135M-Instruct-Q4_K_M.gguf")
    parser.add_argument("--tuned-model", type=Path,
                        default=ROOT / "experiments/intent/135M/Q4_K_M.gguf")
    args = parser.parse_args()
    try:
        if args.validate_fixtures:
            from emberos.intent_planner import validate_plan
            with tempfile.TemporaryDirectory(prefix="ember-intent-fixture-check-") as temp:
                fixture_root = _prepare_fixture_root(Path(temp))
                cases = _load_cases(args.cases.resolve(), fixture_root)
                for case in cases:
                    if case.get("expected_plan") is not None:
                        validate_plan(case["expected_plan"], case["query"])
            print(f"Validated {len(cases)} A/B/C cases and their gold plans.")
        elif args.condition:
            if args.repeats < 1:
                parser.error("--repeats must be at least one")
            if args.output is None:
                parser.error("--output is required with --condition")
            if args.fixture_root is None:
                parser.error("--fixture-root is required with --condition")
            run_condition(args.condition, args.output.resolve(), args.cases.resolve(),
                          args.fixture_root.resolve(), args.model_path,
                          gate=args.gate, repeats=args.repeats)
        else:
            if args.output is None:
                parser.error("--output is required for A/B/C comparison mode")
            run_comparison(args)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    main()
