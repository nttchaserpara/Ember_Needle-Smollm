"""Bounded multi-source retrieval plus live read-only system checks."""

from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import platform
import re
import subprocess
import sys
import threading
from types import MappingProxyType
from uuid import uuid4

from emberos.config import ROOT_DIR
from emberos.undo import READ_ONLY_TOOLS


MAX_QUERY_CHARS = 512
MAX_TOPIC_CHARS = 120
MAX_LIVE_RESULT_CHARS = 1200
MAX_HANDOFFS = 3
HANDOFF_SECONDS = 30
_AGENT_CONFIDENCE_THRESHOLD = 0.27 if platform.machine() in {"aarch64", "armv7l", "armv6l"} else 0.5

LIVE_READS = {
    "disk_usage": "disk space",
    "ram_status": "RAM",
    "cpu_info": "CPU information",
    "cpu_temperature": "CPU temperature",
    "system_uptime": "system uptime",
    "battery_status": "battery status",
}
# Express each supported measurement in ordinary language. The native selector
# sees the question and all six schemas, and must independently choose the tool.
_LIVE_QUESTIONS = {
    "ram_status": "How much RAM is in use and how much memory is available?",
    "disk_usage": "How much free disk space is left?",
    "cpu_info": "What processor model and how many CPU cores does this machine have?",
    "cpu_temperature": "What is the current CPU temperature?",
    "system_uptime": "What is the system uptime since boot?",
    "battery_status": "What is the current battery level and charging status?",
}
_LIVE_ALIASES = {
    "disk_usage": {"disk", "disk space", "free disk space", "storage", "free storage"},
    "ram_status": {"ram", "memory", "memory usage", "available memory", "available ram", "ram usage"},
    "cpu_info": {"cpu", "processor", "cpu information", "processor information"},
    "cpu_temperature": {"cpu temperature", "cpu temp", "processor temperature"},
    "system_uptime": {"uptime", "system uptime"},
    "battery_status": {"battery", "battery status"},
}
_COMPOSITE_PREFIX = re.compile(
    r"^\s*(?:(?:please\s+)?(?:do\s+not|don't|never)\s+)?(?:please\s+)?"
    r"(?:search|find|look\s+up)\s+"
    r"(?:(?:my|our|saved|previous|current|the)\s+)?"
    r"(?:notes?|conversation\s+history|conversations?|chats?|messages?)\b.*\b(?:and|then)\b",
    re.IGNORECASE,
)
_NEGATED_COMPOSITE = re.compile(
    r"^\s*(?:(?:please\s+)?(?:do\s+not|don't|never)\s+)"
    r"(?:search|find|look\s+up)\b",
    re.IGNORECASE,
)
_MIXED_REQUEST = re.compile(
    r"^\s*(?:please\s+)?(?:search|find|look\s+up)\s+"
    r"(?P<source>(?:(?:my|our|saved|previous|current|the)\s+)?"
    r"(?:notes?|conversation\s+history|conversations?|chats?|messages?))\s+"
    r"(?:for|about)\s+(?P<topic>.+?)\s+(?:and(?:\s+then)?|then)\s+"
    r"(?:check|show|get|read)\s+(?:(?:my|the)\s+)?(?:current|live)\s+"
    r"(?P<fact>[^.!?\n]+?)"
    r"(?:\s*,?\s*(?:and\s+|then\s+)?summari[sz]e(?:\s+(?:it|the\s+results|what\s+you\s+found))?)?"
    r"\s*[?.!]*\s*$",
    re.IGNORECASE,
)
_SCOPE_SUFFIXES = (
    (re.compile(r"\s+(?:in|from)\s+(?:the\s+)?previous\s+session$", re.I), "previous_session"),
    (re.compile(r"\s+(?:in|from)\s+(?:the\s+)?last\s+session$", re.I), "previous_session"),
    (re.compile(r"\s+last\s+time$", re.I), "previous_session"),
    (re.compile(r"\s+in\s+this\s+session$", re.I), "current_session"),
)


@dataclass(frozen=True)
class MultiAgentPlan:
    source: str
    query: str
    scope: str
    state_fact: str
    steps: tuple[str, ...] = ("memory_agent", "device_agent")
    max_handoffs: int = MAX_HANDOFFS

    def __post_init__(self):
        if self.source not in {"notes", "conversation_history"}:
            raise ValueError("invalid retrieval source")
        if not isinstance(self.query, str) or not 1 <= len(self.query) <= MAX_TOPIC_CHARS:
            raise ValueError("invalid retrieval query")
        if self.scope not in {"all", "current_session", "previous_session"}:
            raise ValueError("invalid retrieval scope")
        state_tool = _state_tool(self.state_fact) if isinstance(self.state_fact, str) else None
        if (not isinstance(self.state_fact, str)
                or not 1 <= len(self.state_fact) <= MAX_TOPIC_CHARS
                or state_tool not in LIVE_READS or state_tool not in READ_ONLY_TOOLS):
            raise ValueError("invalid live-state tool")
        if self.steps != ("memory_agent", "device_agent") or self.max_handoffs != MAX_HANDOFFS:
            raise ValueError("invalid multi-agent plan")

    @property
    def state_tool(self):
        return _state_tool(self.state_fact)

    @property
    def state_label(self):
        return LIVE_READS[self.state_tool]


@dataclass(frozen=True)
class RetrievedEvidence:
    source: str
    record_id: int
    title: str
    timestamp: str
    snippet: str
    score: float
    rank: int
    record_status: str = ""


@dataclass(frozen=True)
class LiveReading:
    tool: str
    success: bool
    status: str
    text: str


_TASK_FIELDS = {
    "planner": frozenset({"query"}),
    "retrieval": frozenset({"source", "query", "scope"}),
    "os_action": frozenset({"fact"}),
    "verifier": frozenset({"plan", "evidence", "live", "retrieval_status", "retrieval_reason"}),
}
_RESULT_STATUSES = {
    "planner": frozenset({"planned", "not_applicable", "unresolved", "cancelled"}),
    "retrieval": frozenset({"found", "no_evidence", "unavailable"}),
    "os_action": frozenset({"proposed", "unavailable"}),
    "verifier": frozenset({"verified", "partial", "unavailable"}),
}


@dataclass(frozen=True)
class AgentTask:
    role: str
    task_id: str
    payload: dict
    parent_task_id: str | None = None

    def __post_init__(self):
        if self.role not in _TASK_FIELDS or not isinstance(self.task_id, str) or not self.task_id:
            raise ValueError("invalid agent task identity")
        if self.parent_task_id is not None and (not isinstance(self.parent_task_id, str) or not self.parent_task_id):
            raise ValueError("invalid parent task identity")
        if type(self.payload) is not dict or set(self.payload) != _TASK_FIELDS[self.role]:
            raise ValueError("invalid agent task fields")
        if self.role == "planner" and (not isinstance(self.payload["query"], str)
                                        or len(self.payload["query"]) > MAX_QUERY_CHARS):
            raise ValueError("invalid planner query")
        if self.role == "retrieval":
            if (self.payload["source"] not in {"notes", "conversation_history"}
                    or not isinstance(self.payload["query"], str)
                    or not 1 <= len(self.payload["query"]) <= MAX_TOPIC_CHARS
                    or self.payload["scope"] not in {"all", "current_session", "previous_session"}):
                raise ValueError("invalid retrieval task")
        if self.role == "os_action":
            fact = self.payload["fact"]
            state_tool = _state_tool(fact) if isinstance(fact, str) else None
            if (not isinstance(fact, str) or not 1 <= len(fact) <= MAX_TOPIC_CHARS
                    or state_tool not in READ_ONLY_TOOLS):
                raise ValueError("invalid live-state task")
        if self.role == "verifier" and (not isinstance(self.payload["plan"], MultiAgentPlan)
                                         or self.payload["evidence"] is not None
                                         and not isinstance(self.payload["evidence"], RetrievedEvidence)
                                         or not isinstance(self.payload["live"], LiveReading)
                                         or self.payload["retrieval_status"] not in {"found", "no_evidence", "unavailable"}
                                         or self.payload["retrieval_reason"] is not None
                                         and not isinstance(self.payload["retrieval_reason"], str)):
            raise ValueError("invalid verifier task")
        object.__setattr__(self, "payload", MappingProxyType(dict(self.payload)))


@dataclass(frozen=True)
class AgentResult:
    role: str
    task_id: str
    status: str
    output: object = None
    source_id: int | None = None
    reason: str | None = None
    confidence: float | None = None

    def __post_init__(self):
        if (self.role not in _RESULT_STATUSES or not isinstance(self.task_id, str) or not self.task_id
                or self.status not in _RESULT_STATUSES[self.role]):
            raise ValueError("invalid agent result")
        if self.source_id is not None and (type(self.source_id) is not int or self.source_id < 1):
            raise ValueError("invalid agent source ID")
        if self.reason is not None and (not isinstance(self.reason, str) or len(self.reason) > 128):
            raise ValueError("invalid agent result reason")
        if (self.confidence is not None
                and (isinstance(self.confidence, bool) or not isinstance(self.confidence, (int, float))
                     or not math.isfinite(self.confidence) or not 0 <= self.confidence <= 1)):
            raise ValueError("invalid agent confidence")
        if self.role == "planner" and self.status == "planned" and not isinstance(self.output, MultiAgentPlan):
            raise ValueError("planner must return a bounded plan")
        if self.role == "retrieval" and self.status == "found":
            if not isinstance(self.output, RetrievedEvidence) or self.source_id != self.output.record_id:
                raise ValueError("retrieval must return evidence with its source ID")
        if self.role == "os_action" and self.status == "proposed":
            if (type(self.output) is not dict or set(self.output) != {"name", "arguments"}
                    or not isinstance(self.output.get("name"), str)
                    or self.output.get("arguments") != {}):
                raise ValueError("Device Agent must return one empty-argument proposal")
        if self.role == "verifier" and self.status in {"verified", "partial"} and not isinstance(self.output, str):
            raise ValueError("verifier must return a response")


def _new_task(role, payload, parent_task_id=None):
    return AgentTask(role, uuid4().hex, payload, parent_task_id)


def _task_matches(task, result):
    return isinstance(result, AgentResult) and result.role == task.role and result.task_id == task.task_id


def _state_tool(fact):
    key = " ".join(fact.casefold().split())
    for tool, aliases in _LIVE_ALIASES.items():
        if key in aliases:
            return tool
    return None


def _build_plan(query):
    match = _MIXED_REQUEST.fullmatch(query)
    if not match:
        return None
    source_text = " ".join(match["source"].casefold().split())
    source = "notes" if "note" in source_text else "conversation_history"
    scope = "all"
    topic = " ".join(match["topic"].split()).strip(" \t\r\n\"'")
    for suffix, value in _SCOPE_SUFFIXES:
        if suffix.search(topic):
            topic = suffix.sub("", topic).strip()
            scope = value
            break
    if source_text.startswith("previous "):
        scope = "previous_session"
    elif source_text.startswith("current "):
        scope = "current_session"
    if source == "notes" and scope != "all":
        return None
    state_fact = " ".join(match["fact"].split()).strip()
    if not topic or len(topic) > MAX_TOPIC_CHARS or _state_tool(state_fact) is None:
        return None
    if any(ord(character) < 32 for character in topic):
        return None
    return MultiAgentPlan(source, topic, scope, state_fact)


def plan_request(task):
    """Deterministic coordinator: accept only explicit retrieval + live-read phrasing."""
    if task.role != "planner":
        raise ValueError("planner received a task for another role")
    query = task.payload["query"]
    if not _COMPOSITE_PREFIX.search(query):
        return AgentResult("planner", task.task_id, "not_applicable")
    if _NEGATED_COMPOSITE.match(query):
        return AgentResult("planner", task.task_id, "cancelled", reason="negated_request")
    plan = _build_plan(query)
    if plan is None:
        return AgentResult("planner", task.task_id, "unresolved", reason="unsupported_or_ambiguous_plan")
    return AgentResult("planner", task.task_id, "planned", plan)


def retrieve_evidence(task, execute):
    """Let the Memory Agent choose a search, execute it, and validate its evidence."""
    if task.role != "retrieval":
        raise ValueError("retrieval agent received a task for another role")
    source, query, scope = (task.payload[name] for name in ("source", "query", "scope"))
    allowed_calls = {
        "search_notes": {"query": query},
        "search_conversation_history": {"query": query, "scope": scope},
    }
    proposal, confidence, reason = _select_agent_call(
        "memory", {"source": source, "query": query, "scope": scope}, allowed_calls)
    if proposal is None:
        return AgentResult("retrieval", task.task_id, "unavailable", reason=reason,
                           confidence=confidence)
    name, arguments = proposal["name"], proposal["arguments"]
    expected_name = "search_notes" if source == "notes" else "search_conversation_history"
    if name != expected_name:
        return AgentResult("retrieval", task.task_id, "unavailable", reason="memory_source_mismatch",
                           confidence=confidence)
    if name == "search_conversation_history":
        arguments = {**arguments, "source_tool": ""}
    result = execute(name, arguments)
    if result is None:
        return AgentResult("retrieval", task.task_id, "unavailable", reason="empty_tool_result",
                           confidence=confidence)
    data = getattr(result, "data", None)
    if not isinstance(data, dict):
        return AgentResult("retrieval", task.task_id, "unavailable", reason="missing_retrieval_metadata",
                           confidence=confidence)
    expected_data_fields = {"source", "query", "scope", "status", "retrieval", "results"}
    if source == "conversation_history":
        expected_data_fields.add("turn_ids")
    if set(data) != expected_data_fields:
        return AgentResult("retrieval", task.task_id, "no_evidence", reason="invalid_retrieval_metadata",
                           confidence=confidence)
    if (data.get("source") != source or data.get("query") != query or data.get("scope") != scope
            or data.get("retrieval") != data.get("status")):
        return AgentResult("retrieval", task.task_id, "no_evidence", reason="source_or_scope_mismatch",
                           confidence=confidence)
    if data.get("status") == "no_matches" and data.get("results") == []:
        return AgentResult("retrieval", task.task_id, "no_evidence", reason="no_matching_evidence",
                           confidence=confidence)
    hits = data.get("results")
    if (getattr(result, "success", False) is not True or data.get("status") != "matches"
            or not isinstance(hits, list) or not 1 <= len(hits) <= 5):
        return AgentResult("retrieval", task.task_id, "unavailable", reason="invalid_retrieval_result",
                           confidence=confidence)
    expected_hit_fields = {"source", "record_id", "title", "timestamp", "snippet", "score", "rank", "status"}
    if source == "conversation_history":
        expected_hit_fields.add("record_status")
    for rank, hit in enumerate(hits, start=1):
        score = hit.get("score") if isinstance(hit, dict) else None
        if (not isinstance(hit, dict) or set(hit) != expected_hit_fields
                or hit.get("source") != source or type(hit.get("record_id")) is not int
                or hit["record_id"] < 1 or type(hit.get("rank")) is not int or hit["rank"] != rank
                or hit.get("status") != "matched" or not isinstance(hit.get("title"), str)
                or len(hit["title"]) > 200 or not isinstance(hit.get("timestamp"), str)
                or len(hit["timestamp"]) > 64 or not isinstance(hit.get("snippet"), str)
                or len(hit["snippet"]) > 240 or isinstance(score, bool)
                or not isinstance(score, (int, float)) or not math.isfinite(score) or score < 0
                or source == "conversation_history" and (not isinstance(hit.get("record_status"), str)
                                                           or len(hit["record_status"]) > 64)):
            return AgentResult("retrieval", task.task_id, "no_evidence", reason="invalid_evidence_envelope",
                               confidence=confidence)
    hit = hits[0]
    if source == "conversation_history":
        ids = data.get("turn_ids")
        if not isinstance(ids, list) or ids != [item["record_id"] for item in hits]:
            return AgentResult("retrieval", task.task_id, "no_evidence", reason="source_id_mismatch",
                               confidence=confidence)
    evidence = RetrievedEvidence(
        source, hit["record_id"], hit["title"], hit["timestamp"], hit["snippet"],
        float(hit["score"]), 1, hit.get("record_status", ""),
    )
    return AgentResult("retrieval", task.task_id, "found", evidence, source_id=evidence.record_id,
                       confidence=confidence)


def propose_live_read(task):
    """Let the Device Agent select exactly one suitable read-only status tool."""
    if task.role != "os_action":
        raise ValueError("OS Action Agent received a task for another role")
    fact = task.payload["fact"]
    expected_tool = _state_tool(fact)
    allowed_calls = {name: {} for name in LIVE_READS}
    proposal, confidence, reason = _select_agent_call(
        "device", {"question": _LIVE_QUESTIONS[expected_tool]}, allowed_calls)
    if proposal is None:
        return AgentResult("os_action", task.task_id, "unavailable", reason=reason,
                           confidence=confidence)
    if proposal["name"] != expected_tool or proposal["arguments"] != {}:
        return AgentResult("os_action", task.task_id, "unavailable", reason="device_tool_mismatch",
                           confidence=confidence)
    return AgentResult("os_action", task.task_id, "proposed", proposal, confidence=confidence)


def _invoke_needle_agent(agent_role, payload, timeout):
    """Run one Needle role in its own process so two native runtimes can overlap safely."""
    env = os.environ.copy()
    env.setdefault("NEEDLE_TELEMETRY", "0")
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "emberos.needle_agent_worker"],
            input=json.dumps({"role": agent_role, **payload}),
            text=True, capture_output=True, timeout=max(0.1, timeout),
            cwd=str(ROOT_DIR), env=env, check=False,
        )
    except subprocess.TimeoutExpired:
        return None, "agent_timeout"
    except OSError:
        return None, "agent_process_unavailable"
    marker = "EMBER_NEEDLE_RESULT:"
    output_line = next((line[len(marker):] for line in reversed(completed.stdout.splitlines())
                        if line.startswith(marker)), None)
    if completed.returncode != 0 or output_line is None:
        return None, "agent_inference_failed"
    try:
        result = json.loads(output_line)
    except (TypeError, ValueError):
        return None, "invalid_agent_response"
    if not isinstance(result, dict):
        return None, "invalid_agent_response"
    return result, ""


def _select_agent_call(agent_role, payload, allowed_calls):
    timeout = max(0.1, HANDOFF_SECONDS)
    result, reason = _invoke_needle_agent(agent_role, payload, timeout)
    if result is None:
        return None, None, reason
    if result.get("success") is not True or result.get("error"):
        return None, None, "agent_rejected_task"
    validation = result.get("validation") or {}
    if not isinstance(validation, dict) or validation.get("negation") or validation.get("ungrounded"):
        return None, None, "agent_validation_failed"
    confidence = result.get("confidence")
    if (isinstance(confidence, bool) or not isinstance(confidence, (int, float))
            or not math.isfinite(confidence)):
        return None, None, "agent_low_confidence"
    if confidence < _AGENT_CONFIDENCE_THRESHOLD:
        return None, float(confidence), "agent_low_confidence"
    calls = result.get("function_calls")
    if not isinstance(calls, list) or len(calls) != 1:
        return None, None, "agent_did_not_select_one_tool"
    call = calls[0]
    if (not isinstance(call, dict) or set(call) != {"name", "arguments"}
            or call.get("name") not in allowed_calls
            or call.get("arguments") != allowed_calls.get(call.get("name"))):
        return None, None, "agent_proposal_mismatch"
    proposal = {"name": call["name"], "arguments": dict(allowed_calls[call["name"]])}
    return proposal, float(confidence), ""


def _run_live_read(task, execute):
    action = propose_live_read(task)
    expected_tool = _state_tool(task.payload["fact"])
    if (not _task_matches(task, action) or action.status != "proposed"
            or action.output != {"name": expected_tool, "arguments": {}}):
        return action, LiveReading(expected_tool, False, action.reason or "tool_proposal_rejected", "")
    try:
        live_result = execute(expected_tool, {})
    except (TypeError, ValueError):
        live_result = None
    if live_result is None:
        live = LiveReading(expected_tool, False, "invalid_arguments", "")
    else:
        raw = getattr(live_result, "result", None)
        text = raw if isinstance(raw, str) else "" if raw is None else str(raw)
        live = LiveReading(expected_tool, getattr(live_result, "success", False) is True,
                           str(getattr(live_result, "status", "error"))[:64],
                           text[:MAX_LIVE_RESULT_CHARS])
    return action, live


def verify_and_respond(task):
    """Verifier independently checks both branch results and labels their sources."""
    if task.role != "verifier":
        raise ValueError("verifier received a task for another role")
    plan = task.payload["plan"]
    evidence = task.payload["evidence"]
    live = task.payload["live"]
    retrieval_status = task.payload["retrieval_status"]
    retrieval_reason = task.payload["retrieval_reason"]
    if ((evidence is not None and evidence.source != plan.source)
            or live.tool != plan.state_tool):
        return AgentResult("verifier", task.task_id, "unavailable",
                           source_id=evidence.record_id if evidence else None,
                           reason="source_or_tool_mismatch")
    parts = []
    if evidence is None:
        if retrieval_status == "no_evidence" and retrieval_reason == "no_matching_evidence":
            if plan.source == "notes":
                parts.append(f"No matching notes were found for '{plan.query}'.")
            else:
                parts.append(f"No matching conversation history was found for '{plan.query}'.")
        else:
            parts.append(f"I couldn't verify the requested saved information ({retrieval_reason or 'search unavailable'}).")
    else:
        source_label = "Saved note" if evidence.source == "notes" else "Historical conversation"
        parts.append(f"{source_label} #{evidence.record_id}: {evidence.title} "
                     f"({evidence.timestamp or 'time unavailable'}).\nSaved excerpt: {evidence.snippet}")
    if live.success and live.text:
        parts.append(f"Current {plan.state_label} ({plan.state_tool}):\n{live.text}")
    else:
        parts.append(f"I couldn't verify current {plan.state_label} ({plan.state_tool}: {live.status}).")
    verified = evidence is not None and live.success and bool(live.text)
    reason = None if verified else retrieval_reason or ("live_state_unavailable" if not live.success else "no_retrieved_evidence")
    return AgentResult("verifier", task.task_id, "verified" if verified else "partial",
                       "\n\n".join(parts), source_id=evidence.record_id if evidence else None,
                       reason=reason)


def _trace(task, result, **extra):
    item = {"role": task.role, "task_id": task.task_id,
            "parent_task_id": task.parent_task_id, "status": result.status,
            "reason": result.reason, "source_id": result.source_id,
            "confidence": result.confidence}
    item.update(extra)
    return item


def orchestrate_if_requested(query, registry):
    """Fan out Memory and Device agents, execute their read-only tools, then verify both."""
    if not isinstance(query, str) or len(query) > MAX_QUERY_CHARS or not _COMPOSITE_PREFIX.search(query):
        return None
    planner_task = _new_task("planner", {"query": query})
    planner = plan_request(planner_task)
    if planner.status == "not_applicable":
        return None
    trace = [_trace(planner_task, planner,
                    planned_roles=list(planner.output.steps) if planner.status == "planned" else [])]
    if planner.status == "cancelled":
        return {"route": "multi_agent", "success": False, "status": "cancelled",
                "reason": "negated_request", "response": "No action taken.", "trace": trace, "calls": []}
    if planner.status != "planned":
        return {"route": "multi_agent", "success": False,
                "status": "clarification_required", "reason": planner.reason,
                "response": ("I couldn't safely plan that combined request. Use one clear saved-source "
                             "search and one current read-only check (RAM, disk, CPU, uptime, or battery). "
                             "No tools were called."), "trace": trace, "calls": []}

    plan = planner.output
    if plan.max_handoffs != MAX_HANDOFFS or len(plan.steps) > MAX_HANDOFFS:
        return {"route": "multi_agent", "success": False,
                "status": "unresolved", "reason": "handoff_limit_exceeded",
                "response": "I couldn't safely plan that combined request. No tools were called.",
                "trace": trace, "calls": []}
    calls_by_role = {"retrieval": [], "os_action": []}
    calls_lock = threading.Lock()

    def execute_for(role):
        def execute(name, arguments):
            if name not in READ_ONLY_TOOLS:
                raise ValueError("tool is outside the multi-agent read-only allowlist")
            if role == "retrieval" and name == "search_notes":
                allowed_arguments = {"query": plan.query}
            elif role == "retrieval" and name == "search_conversation_history":
                allowed_arguments = {"query": plan.query, "scope": plan.scope, "source_tool": ""}
            elif role == "os_action" and name == plan.state_tool:
                allowed_arguments = {}
            else:
                raise ValueError("tool is outside this agent's read-only allowlist")
            if arguments != allowed_arguments:
                raise ValueError("tool arguments do not match the bounded plan")
            registry.validate_arguments(name, arguments)
            with calls_lock:
                calls_by_role[role].append({"name": name, "arguments": dict(arguments)})
            return registry.execute_tool(name, arguments)
        return execute

    retrieval_task = _new_task("retrieval", {"source": plan.source, "query": plan.query,
                                              "scope": plan.scope}, planner_task.task_id)
    action_task = _new_task("os_action", {"fact": plan.state_fact}, planner_task.task_id)

    def retrieve_branch():
        try:
            return retrieve_evidence(retrieval_task, execute_for("retrieval"))
        except Exception:
            return AgentResult("retrieval", retrieval_task.task_id,
                               "unavailable", reason="retrieval_agent_failed")

    def device_branch():
        try:
            return _run_live_read(action_task, execute_for("os_action"))
        except Exception:
            return (AgentResult("os_action", action_task.task_id,
                                "unavailable", reason="device_agent_failed"),
                    LiveReading(plan.state_tool, False, "device_agent_failed", ""))

    # These tasks are siblings: each Needle role runs in its own subprocess,
    # and each bounded read can proceed without the other branch's result.
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="ember-agent") as executor:
        retrieval_future = executor.submit(retrieve_branch)
        device_future = executor.submit(device_branch)
        retrieval_result = retrieval_future.result()
        action, live = device_future.result()

    source_conflict = (
        isinstance(retrieval_result, AgentResult)
        and retrieval_result.status == "found"
        and (not isinstance(retrieval_result.output, RetrievedEvidence)
             or retrieval_result.source_id != retrieval_result.output.record_id
             or retrieval_result.output.source != plan.source
             or type(retrieval_result.output.record_id) is not int
             or retrieval_result.output.record_id < 1)
    )
    if not _task_matches(retrieval_task, retrieval_result):
        retrieval_result = AgentResult("retrieval", retrieval_task.task_id,
                                       "unavailable", reason="contract_violation")
    elif source_conflict:
        retrieval_result = AgentResult("retrieval", retrieval_task.task_id,
                                       "unavailable", reason="source_id_mismatch")
    trace.append(_trace(retrieval_task, retrieval_result, source=plan.source, scope=plan.scope,
                        agent="Memory Agent", backend="Needle", execution="parallel",
                        parallel_group=planner_task.task_id))
    evidence = retrieval_result.output if retrieval_result.status == "found" else None

    if not _task_matches(action_task, action):
        action = AgentResult("os_action", action_task.task_id,
                             "unavailable", reason="contract_violation")
        live = LiveReading(plan.state_tool, False, "contract_violation", "")
    elif action.status == "proposed" and (
            not isinstance(action.output, dict)
            or action.output != {"name": plan.state_tool, "arguments": {}}):
        action = AgentResult("os_action", action_task.task_id,
                             "unavailable", reason="tool_proposal_rejected",
                             confidence=action.confidence)
        live = LiveReading(plan.state_tool, False, "tool_proposal_rejected", "")
    trace.append(_trace(action_task, action, agent="Device Agent", backend="Needle",
                        tool=plan.state_tool, arguments={},
                        decision="accepted" if action.status == "proposed" else "rejected",
                        live_status=live.status, execution="parallel",
                        parallel_group=planner_task.task_id))

    verifier_task = _new_task("verifier", {
        "plan": plan, "evidence": evidence, "live": live,
        "retrieval_status": retrieval_result.status,
        "retrieval_reason": retrieval_result.reason,
    }, planner_task.task_id)
    verification = verify_and_respond(verifier_task)
    if not _task_matches(verifier_task, verification):
        verification = AgentResult("verifier", verifier_task.task_id,
                                   "unavailable", source_id=evidence.record_id if evidence else None,
                                   reason="contract_violation")
    trace.append(_trace(verifier_task, verification,
                        joined_task_ids=[retrieval_task.task_id, action_task.task_id],
                        component="deterministic_source_validator"))
    calls = calls_by_role["retrieval"] + calls_by_role["os_action"]
    return {"route": "multi_agent", "success": verification.status == "verified",
            "status": "success" if verification.status == "verified" else "partial",
            "reason": verification.reason,
            "response": verification.output or "I couldn't verify both sources.",
            "trace": trace, "calls": calls,
            "source": ({"type": evidence.source, "id": evidence.record_id,
                        "title": evidence.title, "timestamp": evidence.timestamp}
                       if evidence else None),
            "evidence": ({"type": evidence.source, "id": evidence.record_id,
                          "title": evidence.title, "timestamp": evidence.timestamp,
                          "snippet": evidence.snippet}
                         if evidence else None),
            "live": {"tool": live.tool, "label": LIVE_READS[live.tool],
                     "success": live.success, "status": live.status, "text": live.text}}
