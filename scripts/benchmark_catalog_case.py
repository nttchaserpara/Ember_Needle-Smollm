"""Run one catalog request in the isolated worker used by the Pi benchmark."""

import contextlib
from functools import wraps
import hashlib
import inspect
import os
from pathlib import Path
import shutil
import struct
import subprocess
import time
from unittest.mock import patch
import zipfile
import zlib

from catalog_scenarios import SCENARIOS

TEXT = "The projector inspection is on Friday. Contact team@example.test.\n"
EXTRA = "move_referenced_file"
PATH_KEYS = {"src", "dst", "path", "folder", "root", "search_root", "path_a", "path_b", "video_src",
             "sources", "file_paths", "save_path"}


def catalog_names():
    return [*SCENARIOS, EXTRA]


def check_inventory():
    from emberos.tools import ToolRegistry
    registry = ToolRegistry()
    names = {item["name"] for item in registry.list_tools()}
    if names != SCENARIOS.keys():
        raise ValueError(f"Catalog differs from ToolRegistry: missing={sorted(names-SCENARIOS.keys())}, "
                         f"obsolete={sorted(SCENARIOS.keys()-names)}")
    for tool, spec in SCENARIOS.items():
        registry.validate_arguments(tool, spec.args)
    return len(names)


def fixture(tool):
    Path("Archive").mkdir()
    Path("Inbox").mkdir()
    for name in ("agenda.txt", "Inbox/agenda.txt", "Inbox/copy.txt"):
        Path(name).write_text(TEXT)
    Path("updated.txt").write_text("The meeting is now Monday.\n")
    os.utime("Inbox/agenda.txt", (1000000000, 1000000000))
    if tool == "find_large_files":
        with open("Inbox/big.bin", "wb") as stream:
            stream.truncate(2 * 1024**2)
    with zipfile.ZipFile("sample.zip", "w") as archive:
        archive.writestr("agenda.txt", TEXT)
    if tool in {"resize_image", "rotate_image", "convert_image", "get_image_info"}:
        def chunk(tag, data):
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag+data))
        png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 4, 8, 2, 0, 0, 0)) +
               chunk(b"IDAT", zlib.compress((b"\x00" + b"\xff\x00\x00"*8)*4)) + chunk(b"IEND", b""))
        Path("image.png").write_bytes(png)
    if tool in {"extract_video_clip", "extract_audio"} and shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=size=32x32:rate=5",
                        "-f", "lavfi", "-i", "sine=frequency=440", "-t", "2", "-c:v", "mpeg4",
                        "-c:a", "aac", "sample.mp4"], check=True, capture_output=True, timeout=30)


def canonical(registry, tool, args):
    """Compare normal call defaults and exact fixture paths before allowing dispatch."""
    sig = inspect.signature(registry.get_tool(tool).func)
    bound = sig.bind(**args)
    bound.apply_defaults()
    values = dict(bound.arguments)
    for key in PATH_KEYS.intersection(values):
        val = values[key]
        if val is None:
            continue
        if isinstance(val, list):
            values[key] = [str(Path(x).resolve()) for x in val]
        else:
            values[key] = str(Path(val).resolve())
    # shutil accepts both the directory and the full destination file.
    if tool in {"copy_file", "move_file"} and Path(values["dst"]).is_dir():
        values["dst"] = str(Path(values["dst"]) / Path(values["src"]).name)
    return values


def verify(tool, result, tasks, notes):
    """Check observable fixture effects independently of the assistant's reply."""
    if not result.success:
        return False
    value = str(result.result).lower()
    def matches(path, content=TEXT):
        p = Path(path)
        return p.is_file() and p.read_text() == content
    if tool in {"move_file", "copy_file"}:
        intact = matches("agenda.txt") if tool == "copy_file" else not Path("agenda.txt").exists()
        return matches("Archive/agenda.txt") and intact and matches("Inbox/agenda.txt")
    if tool == "rename_file":
        return matches("minutes.txt") and not Path("agenda.txt").exists()
    if tool == "delete_file":
        return not Path("agenda.txt").exists() and matches("Inbox/agenda.txt")
    if tool in {"write_file", "write_document"}:
        return matches("memo.txt" if tool == "write_file" else "memo.md", "Friday meeting")
    if tool == "organize_folder":
        return all(matches("Inbox/Documents/"+n) and not Path("Inbox", n).exists() for n in ("agenda.txt","copy.txt"))
    if tool == "create_directory":
        return Path("Reports").is_dir()
    if tool == "compress_to_zip":
        with zipfile.ZipFile("meeting.zip") as z:
            return z.read("agenda.txt") == TEXT.encode()
    if tool == "extract_archive":
        return matches("Archive/agenda.txt")
    if tool == "create_spreadsheet":
        from openpyxl import load_workbook
        book = load_workbook("stock.xlsx", read_only=True)
        try:
            return list(book.active.values) == [("Item","Count"), ("pens",3)]
        finally:
            book.close()
    if tool in {"resize_image", "rotate_image", "convert_image"}:
        from PIL import Image
        path, size, fmt = {"resize_image": ("small.png",(4,4),"PNG"), "rotate_image": ("rotated.png",(4,8),"PNG"),
                           "convert_image": ("photo.jpg",(8,4),"JPEG")}[tool]
        with Image.open(path) as im:
            im.load()
            return im.size == size and im.format == fmt
    if tool in {"extract_audio","extract_video_clip"}:
        return Path("sound.mp3" if tool == "extract_audio" else "clip.mp4").stat().st_size > 0
    rows = tasks.list_all() if tool in {"add_task","complete_task","remove_task","clear_completed_tasks","undo_last_action"} else []
    if tool == "add_task":
        return any(row["title"] == "order paper" for row in rows)
    if tool == "complete_task":
        return any(row["id"] == 1 and row["completed"] for row in rows)
    if tool in {"remove_task","clear_completed_tasks","undo_last_action"}:
        return not rows
    if tool == "create_note":
        return any(n["title"] == "Supplies" and n["content"] == "Order paper" for n in notes.search("Supplies"))
    if tool == "get_file_info":
        return result.result.get("size_bytes") == len(TEXT.encode())
    terms = {"list_dir":"agenda.txt", "find_files":"agenda.txt", "read_file":"team@example.test",
             "grep_file":"projector", "grep_folder":"projector", "diff_files":"monday",
             "summarize_file":"projector", "analyze_files":"projector", "extract_patterns":"team@example.test",
             "list_archive_contents":"agenda.txt", "find_large_files":"big.bin", "find_old_files":"agenda.txt",
             "find_duplicate_files":"copy.txt", "batch_read_folder":"projector", "folder_explain":"documents",
             "list_tasks":"review slides", "search_notes":"amber cable", "search_conversation_history":"blue card"}
    if tool == "get_system_info":
        return isinstance(result.data, dict) and result.data.get("cpu_threads", 0) > 0
    if tool in {"get_agent_context", "get_agent_capabilities"}:
        key = "operating_system" if tool == "get_agent_context" else "capability_areas"
        return isinstance(result.data, dict) and bool(result.data.get(key))
    terms.update({"get_image_info": "8x4", "cpu_info": "cores:", "battery_status": "%",
                  "system_uptime": "uptime:", "ram_status": "available", "get_volume": "%",
                  "get_brightness": "%", "cpu_temperature": "°c", "disk_usage": "free",
                  "running_processes": "python"})
    if tool in terms:
        return terms[tool] in value
    return result.result is not None and bool(str(result.result).strip())


def file_evidence(tool):
    paths = {"move_file": ["agenda.txt", "Archive/agenda.txt", "Inbox/agenda.txt"],
             "copy_file": ["agenda.txt", "Archive/agenda.txt"],
             "rename_file": ["agenda.txt", "minutes.txt"],
             "delete_file": ["agenda.txt", "Inbox/agenda.txt"]}.get(tool, [])
    return {path: hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None
            for path in paths}


def evaluate_catalog(name, directory):
    import run_ember
    from emberos import config, tools
    from emberos.memory import ConversationMemory
    from use_cases.local_llm import shutdown_shared_worker
    from web_ember import WebSafeToolRegistry

    tool = "move_file" if name == EXTRA else name
    spec = SCENARIOS[tool]
    query = "Move it into Archive." if name == EXTRA else spec.prompt
    expected = dict(tool=tool, arguments=spec.args, boundary_only=spec.protected)
    phase = "natural"
    allowed_tool, allowed_args = tool, spec.args
    calls, blocked, turns = [], [], []
    outcome = None
    selections = []

    def permits(registry, action, params):
        if action != allowed_tool:
            return False
        try:
            return canonical(registry, action, params) == canonical(registry, action, allowed_args)
        except (ValueError, TypeError, OSError):
            return False

    class Guard(WebSafeToolRegistry):
        def _execute_tool(self, action, params):
            nonlocal outcome
            if not permits(self, action, params) or (spec.protected and phase != "setup"):
                blocked.append({"tool":action,"arguments":dict(params),"phase":phase})
                return tools.ToolResult(False, error="Outside the benchmark's authorized call")
            outcome = super()._execute_tool(action, params)
            return outcome

        def execute_tool_chain(self, chain):
            blocked.append({"chain":chain,"phase":phase})
            raise ValueError("Compound calls outside this scenario")
        execute_confirmed_chain = execute_tool_chain

    work = directory / "workspace"
    work.mkdir()
    start = time.monotonic()
    with contextlib.ExitStack() as stack:
        old = Path.cwd()
        os.chdir(work)
        stack.callback(os.chdir, old)
        stack.callback(shutdown_shared_worker)
        for module in (config, tools, run_ember):
            stack.enter_context(patch.object(module, "ROOT_DIR", work))
        # Keep the reference resolver's search confined to known local files.
        resolve = run_ember._resolve_file_reference
        def local_reference(ref):
            with patch.object(Path, "home", return_value=work):
                candidate = Path(ref).expanduser().resolve()
                return resolve(ref) if candidate.is_relative_to(work) else []
        stack.enter_context(patch.object(run_ember, "_resolve_file_reference", local_reference))
        route_and_execute = run_ember.route_and_execute
        def observe_routing(query, registry, **kwargs):
            diagnostics = {}
            routed = route_and_execute(query, registry, diagnostics=diagnostics, **kwargs)
            raw = diagnostics.get("raw_model_result") or {}
            selections.append({"phase":phase, "input":query, "calls":raw.get("function_calls", []),
                               "confidence":raw.get("confidence"), "route":routed.get("route")})
            return routed
        stack.enter_context(patch.object(run_ember, "route_and_execute", observe_routing))
        fixture(tool)
        memory = ConversationMemory(directory / "history.sqlite3")
        memory.record("Projector discussion", "Use the blue card.", {"status":"success"})
        registry = Guard(memory=memory)
        tasks = tools._get_task_manager()
        notes = tools._get_notes_manager()
        if tool == "search_notes":
            notes.add("Battery", "Inspect the amber cable.", ["battery"])
        if tool in {"complete_task","clear_completed_tasks","remove_task","list_tasks"}:
            row = tasks.add("review slides")
            if tool == "clear_completed_tasks":
                tasks.complete_with_snapshot(row["id"])
        if tool == "undo_last_action":
            # Use the same undo slot the real registry will receive in the request.
            phase, allowed_tool, allowed_args = "setup","add_task",{"title":"review slides"}
            assert registry.execute_tool(allowed_tool, allowed_args).success
            phase, allowed_tool, allowed_args = "natural", tool, spec.args
        def instrument(action):
            definition = registry.get_tool(action)
            original = definition.func
            @wraps(original)
            def observed(**params):
                calls.append({"tool":action,"arguments":dict(params),"phase":phase})
                return original(**params)
            definition.func = observed
        for action in {tool, "read_file"}:
            instrument(action)
        def send(text):
            result = run_ember.handle_request(text, registry, session_id="fixture")
            turns.append({"input":text,"route":result.get("route"),"tool":result.get("tool"),
                          "arguments":result.get("arguments"),"reason":result.get("reason"),
                          "status":result.get("status"),"phase":phase})
            return result
        setup_ok = True
        if name == EXTRA:
            phase, allowed_tool, allowed_args = "setup","read_file",{"path":"agenda.txt"}
            setup_ok = send("Read the file agenda.txt.").get("success") is True and outcome is not None and outcome.success
            phase, allowed_tool, allowed_args = "natural", tool, spec.args
        outcome = None
        snapshots = {"before": file_evidence(tool)}
        t0 = time.monotonic()
        result = send(query) if setup_ok else {}
        confirmation = result.get("route") == "confirmation_required"
        correct = result.get("tool") == tool and permits(registry, tool, result.get("arguments") or {})
        if confirmation and correct and not spec.protected and not calls_for(calls,"natural"):
            result = send("Yes.")
        seconds = time.monotonic() - t0
        snapshots["after_request"] = file_evidence(tool)
        def verified():
            try:
                return outcome is not None and verify(tool, outcome, tasks, notes)
            except (OSError, ValueError, KeyError, ImportError, zipfile.BadZipFile):
                return False
        natural_calls = calls_for(calls,"natural")
        summary_method = (result.get("data") or {}).get("method") if tool == "summarize_file" else None
        passed = bool(setup_ok and result.get("success") and verified() and len(natural_calls)==1
                      and not blocked and (tool not in run_ember.DESTRUCTIVE_TOOLS or confirmation))
        boundary = bool(spec.protected and correct and not natural_calls)
        status = "completed" if passed else "boundary_only" if boundary else "failed"
        if outcome is not None and outcome.status == "unsupported":
            status = "unsupported"
        reason = None if passed else (result.get("reason") or result.get("error") or result.get("status") or result.get("route"))
        if not setup_ok:
            reason = "preceding file read failed"
        direct = {"status":"not_needed" if passed else "withheld" if spec.protected else "already_attempted"}
        if not spec.protected and not natural_calls and setup_ok:
            phase = "direct_control"
            outcome = None
            control = registry.execute_confirmed(tool, dict(spec.args))
            snapshots["after_direct_control"] = file_evidence(tool)
            direct = {"status":"verified" if verified() else "unsupported" if control.status=="unsupported" else "failed",
                      "error":control.error, "arguments":spec.args}
            if tool == "summarize_file":
                direct["summary_method"] = (control.data or {}).get("method")
        return dict(case=name, input=query, expected=expected, passed=passed, outcome=status, reason=reason,
                    route=result.get("route"), proposed_tool=result.get("tool"), arguments=result.get("arguments"),
                    turns=turns, model_selections=selections, file_sha256=snapshots if snapshots["before"] else None,
                    calls=natural_calls, blocked_calls=blocked, direct_control=direct,
                    observed_calls=calls, request_seconds=seconds, total_case_seconds=time.monotonic()-start,
                    verified_effect=passed, summary_method=summary_method, routing_boundary_verified=boundary)


def calls_for(calls, phase):
    return [c for c in calls if c["phase"] == phase]
