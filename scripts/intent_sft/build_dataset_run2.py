"""Build the family-disjoint, EmberOS-catalog-grounded run2 intent corpus.

Only locally authored examples are written. Training and validation share one
file; the holdout test is physically separate so the trainer cannot read it.
This builder validates labels and family boundaries but never executes tools.
"""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from emberos.intent_planner import validate_plan
from emberos.multi_agent import _WORKER_READ_ONLY_TOOLS, _WORKER_WRITE_TOOLS
from emberos.tools import ToolRegistry
from emberos.undo import READ_ONLY_TOOLS


OUT_TRAINVAL = ROOT / "experiments/intent/run2_trainval.jsonl"
OUT_TEST = ROOT / "experiments/intent/run2_test.jsonl"
OUT_STATS = ROOT / "experiments/intent/run2.stats.json"
PLAN_SUBCATEGORIES = ("single_step", "dependent", "parallel", "restriction", "context", "correction")
SPLIT_PREFIX = {"train": "lab", "validation": "demo", "test": "field"}
WHERE = {"train": "on the lab workstation", "validation": "on the demo laptop",
         "test": "on the field laptop"}
FOLDERS = {
    "train": ["~/Documents/BenchNotes", "~/Downloads/BenchSamples", "~/Desktop/BenchReview"],
    "validation": ["~/Documents/DemoNotes", "~/Downloads/DemoSamples", "~/Desktop/DemoReview"],
    "test": ["~/Documents/FieldNotes", "~/Downloads/FieldSamples", "~/Desktop/FieldReview"],
}
TOPICS = {
    "train": ["motor calibration", "inventory forecast", "sensor drift", "release checklist",
              "gearbox inspection", "firmware rollout", "quality review", "lab schedule",
              "power test", "acoustic review", "data migration", "safety checklist",
              "tooling update", "assembly notes", "maintenance plan", "shipment audit",
              "controller test", "device diagnostics", "production summary", "inspection log"],
    "validation": ["warehouse audit", "power supply test", "assembly notes", "safety review",
                   "motor inspection", "firmware checklist", "quality log", "packing review",
                   "bench schedule", "controller notes", "service summary", "sensor report",
                   "test procedure", "inventory check", "maintenance record", "operator guide",
                   "shipping plan", "equipment review", "calibration record", "release notes"],
    "test": ["solar tracker study", "packaging change", "acoustic test", "field service plan",
             "supply variance", "controller update", "thermal survey", "battery test",
             "sensor report", "deployment checklist", "wind study", "assembly change",
             "repair procedure", "power analysis", "test log", "maintenance schedule",
             "quality deviation", "device rollout", "shipment record", "site inspection"],
}
NUMBERS = {"train": [42, 58, 31, 67, 24, 73], "validation": [46, 63, 29, 81, 35, 54],
           "test": [37, 71, 54, 26, 88, 43]}
FILE_TYPES = ("txt", "pdf", "docx", "csv", "md", "png", "xlsx", "zip", "log", "pptx")


def _topic(split, index):
    items = TOPICS[split]
    return items[index % len(items)]


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_")


def _file(split, family_key, ext="txt"):
    return f"{SPLIT_PREFIX[split]}_{_slug(family_key)}.{ext}"


def _vars(split, index, family_key, ext="txt"):
    folder_list = FOLDERS[split]
    topic = _topic(split, index)
    filename = _file(split, family_key, ext)
    second_file = _file(split, family_key + "_compare", "txt")
    return {
        "where": WHERE[split], "topic": topic, "other_topic": _topic(split, index + 3),
        "file": filename, "file2": second_file,
        "path": f"{folder_list[index % len(folder_list)]}/{filename}",
        "folder": folder_list[index % len(folder_list)],
        "folder2": folder_list[(index + 1) % len(folder_list)],
        "number": NUMBERS[split][index % len(NUMBERS[split])],
        "threshold": 180 + (index % 5) * 40, "days": 120 + (index % 7) * 30,
        "process": ("python", "browser", "file manager", "terminal")[index % 4],
        "app": ("calculator", "text editor", "file manager", "terminal")[index % 4],
        "task_id": 200 + index + {"train": 0, "validation": 100, "test": 200}[split],
        "where_phrase": WHERE[split],
    }


def _expand(value, values):
    if isinstance(value, str):
        exact = re.fullmatch(r"\{([a-z_]+)\}", value)
        if exact:
            return values[exact.group(1)]
        return value.format_map(values)
    if isinstance(value, list):
        return [_expand(item, values) for item in value]
    if isinstance(value, dict):
        return {key: _expand(item, values) for key, item in value.items()}
    return value


def _plan(steps=None, *, decision="plan", limits=None, missing=None):
    plan = {"decision": decision, "steps": steps or [], "limits": limits or []}
    if decision == "clarify":
        plan["missing"] = missing
    return plan


def _tool_worker(tool_name):
    for worker, tools in _WORKER_READ_ONLY_TOOLS.items():
        if tool_name in tools:
            return worker, "read"
    for worker, tools in _WORKER_WRITE_TOOLS.items():
        if tool_name in tools:
            return worker, "write"
    return None, None


def _add_family(rows, *, split, family_id, category, subcategory, queries, plan,
                expected_tools=(), expected_parameters=None, context=None, metadata=None):
    if len(queries) != 2 or queries[0].strip().casefold() == queries[1].strip().casefold():
        raise ValueError(f"{family_id}: expected two distinct utterances")
    for query in queries:
        validate_plan(plan, query)
    base = {
        "split": split, "family_id": family_id, "category": category,
        "subcategory": subcategory, "plan": plan,
        "expected_tools": list(expected_tools),
        "expected_parameters": expected_parameters or {},
        "source": "locally_authored_synthetic_run2",
    }
    if context is not None:
        base["context"] = context
    if metadata:
        base.update(metadata)
    for ordinal, query in enumerate(queries, 1):
        row = dict(base)
        row.update(id=f"{family_id}__{ordinal}", query=query)
        rows.append(row)


SINGLE_POOL = [
    ("system", "ram_status", "How much RAM is available {where}?", "Check the free memory {where}, please.", "Check available RAM"),
    ("system", "disk_usage", "How much storage is free {where}?", "Show the available disk space {where}.", "Check free disk space"),
    ("system", "battery_status", "Is the battery charged, and is it charging {where}?", "Check the battery status {where}.", "Check battery charge and charging state"),
    ("system", "system_uptime", "How long has the computer been running {where}?", "Tell me the current uptime {where}.", "Check system uptime"),
    ("system", "cpu_info", "What processor is installed {where}?", "Show the CPU details {where}.", "Check processor details"),
    ("system", "cpu_temperature", "Is the CPU temperature normal {where}?", "Read the processor temperature {where}.", "Check CPU temperature"),
    ("system", "get_system_info", "What hardware specifications are available {where}?", "Show the hardware information {where}.", "Show hardware specifications"),
    ("system", "get_agent_context", "Which operating system is EmberOS using {where}?", "Identify the host running EmberOS {where}.", "Identify the EmberOS host and operating system"),
    ("system", "running_processes", "Which {process} processes are running {where}?", "List active {process} processes {where}.", "List running processes matching {process}"),
    ("system", "get_open_windows", "Which application windows are open {where}?", "Show the open window titles {where}.", "List currently open windows"),
    ("system", "get_active_window", "Which window is in front {where}?", "Tell me the title of the active window {where}.", "Identify the active window"),
    ("system", "get_clipboard", "What text is on the clipboard {where}?", "Read the current clipboard text {where}.", "Read the current clipboard text"),
    ("device", "get_volume", "What is the speaker volume {where}?", "Read the current audio level {where}.", "Check the current speaker volume"),
    ("device", "get_brightness", "How bright is the display {where}?", "Read the current screen brightness {where}.", "Check current screen brightness"),
    ("files", "list_dir", "What is inside {folder} {where}?", "List the items in {folder} {where}.", "List the contents of {folder}"),
    ("files", "find_files", "Find files about {topic} under {folder}.", "Look through {folder} for items related to {topic}.", "Find files related to {topic} under {folder}"),
    ("files", "get_file_info", "Show the details for {file}.", "How large is {file}, and when was it changed?", "Get file details for {file}", "txt"),
    ("files", "find_large_files", "Which files in {folder} are larger than {threshold} MB?", "Find items above {threshold} MB under {folder}.", "Find files larger than {threshold} MB under {folder}"),
    ("files", "find_old_files", "Which files in {folder} have not changed for {days} days?", "Find files under {folder} untouched for {days} days.", "Find files under {folder} not modified for {days} days"),
    ("files", "find_duplicate_files", "Are there duplicate files under {folder}?", "Check {folder} for files with identical contents.", "Find duplicate files under {folder}"),
    ("files", "get_image_info", "What are the dimensions of {file}?", "Check the image size and format for {file}.", "Get image dimensions and format for {file}", "png"),
    ("documents", "summarize_file", "Give me the main points from {file}.", "Could you summarize {file} for me?", "Summarize {file}", "pdf"),
    ("documents", "read_file", "Show me the contents of {file}.", "Read {file} and display its text.", "Read the text in {file}", "md"),
    ("documents", "grep_file", "Does {file} mention {topic}?", "Search inside {file} for {topic}.", "Search inside {file} for {topic}", "txt"),
    ("documents", "grep_folder", "Find mentions of {topic} in {folder}.", "Search readable documents in {folder} for {topic}.", "Search readable files in {folder} for {topic}"),
    ("documents", "list_archive_contents", "What is inside the archive {file}?", "Show the file names stored in {file}.", "List the contents of archive {file}", "zip"),
    ("notes", "search_notes", "Find my saved notes about {topic}.", "Search EmberOS notes for {topic}.", "Search saved notes for {topic}"),
    ("notes", "search_conversation_history", "Find the earlier conversation about {topic}.", "Search my past EmberOS chats for {topic}.", "Search conversation history for {topic}"),
    ("tasks", "list_tasks", "What tasks are still open? {where}", "Show my pending to-do items {where}.", "List pending tasks"),
]

DEPENDENT_POOL = [
    ("pdf", "documents", "summarize_file", "Summarize the matching file"),
    ("docx", "documents", "read_file", "Read the matching document"),
    ("csv", "files", "get_file_info", "Get file details for the match"),
    ("png", "files", "get_image_info", "Check the matching image dimensions"),
    ("txt", "documents", "grep_file", "Search inside the match for {topic}"),
    ("zip", "documents", "list_archive_contents", "List the contents of the matching archive"),
    ("md", "documents", "extract_patterns", "Extract dates from the matching file"),
    ("xlsx", "documents", "analyze_files", "Analyze the matching spreadsheet for {topic}"),
    ("pptx", "documents", "summarize_file", "Summarize the matching presentation"),
    ("jpg", "files", "get_image_info", "Check the matching picture dimensions"),
    ("log", "documents", "grep_file", "Search the matching log for {topic}"),
    ("json", "files", "get_file_info", "Get metadata for the match"),
    ("rtf", "documents", "read_file", "Read the matching report"),
    ("tsv", "documents", "extract_patterns", "Extract dates from the matching table"),
    ("webp", "files", "get_image_info", "Inspect the matching image dimensions"),
    ("tar", "documents", "list_archive_contents", "List files in the matching archive"),
    ("html", "documents", "read_file", "Read the matching page file"),
    ("xml", "documents", "grep_file", "Search the matching file for {topic}"),
    ("yaml", "documents", "read_file", "Read the matching configuration file"),
    ("jpeg", "files", "get_image_info", "Get the matching image dimensions"),
    ("ods", "documents", "analyze_files", "Analyze the matching spreadsheet for {topic}"),
    ("pdf", "files", "get_file_info", "Get the matching PDF details"),
    ("docx", "documents", "summarize_file", "Summarize the matching document"),
    ("csv", "documents", "read_file", "Read the matching data file"),
]

PARALLEL_POOL = [
    (("system", "ram_status", "Check available RAM"), ("system", "battery_status", "Check battery status"), "check available RAM and battery status"),
    (("system", "ram_status", "Check available RAM"), ("system", "disk_usage", "Check free disk space"), "check free memory and disk space"),
    (("system", "cpu_info", "Check CPU information"), ("system", "cpu_temperature", "Check CPU temperature"), "check the processor details and temperature"),
    (("system", "system_uptime", "Check system uptime"), ("system", "get_system_info", "Show hardware specifications"), "check uptime and hardware specifications"),
    (("device", "get_volume", "Check current speaker volume"), ("device", "get_brightness", "Check current screen brightness"), "read the speaker volume and screen brightness"),
    (("tasks", "list_tasks", "List pending tasks"), ("system", "battery_status", "Check battery status"), "show pending tasks and check the battery"),
    (("notes", "search_notes", "Search saved notes for {topic}"), ("system", "cpu_info", "Check CPU information"), "search notes about {topic} and check the processor"),
    (("files", "find_files", "Find files related to {topic} under {folder}"), ("system", "disk_usage", "Check free disk space"), "find files about {topic} in {folder} and check storage"),
    (("files", "find_duplicate_files", "Find duplicate files under {folder}"), ("system", "system_uptime", "Check system uptime"), "check duplicates in {folder} and tell me the uptime"),
    (("files", "find_large_files", "Find files larger than 180 MB under {folder}"), ("system", "cpu_temperature", "Check CPU temperature"), "find large files in {folder} and read the CPU temperature"),
    (("documents", "folder_explain", "Describe the contents of {folder}"), ("system", "battery_status", "Check battery status"), "describe {folder} and check the battery"),
    (("tasks", "list_tasks", "List pending tasks"), ("notes", "search_notes", "Search saved notes for {topic}"), "show pending tasks and find notes about {topic}"),
    (("system", "get_open_windows", "List open windows"), ("system", "ram_status", "Check available RAM"), "show open windows and available RAM"),
    (("system", "get_active_window", "Identify the active window"), ("device", "get_volume", "Check current speaker volume"), "identify the active window and read the speaker volume"),
    (("files", "list_dir", "List the contents of {folder}"), ("files", "find_duplicate_files", "Find duplicate files under {folder}"), "list {folder} and check it for duplicates"),
    (("documents", "grep_file", "Search inside {file} for {topic}"), ("notes", "search_notes", "Search saved notes for {topic}"), "search {file} and my saved notes for {topic}"),
    (("documents", "read_file", "Read the text in {file}"), ("system", "battery_status", "Check battery status"), "read {file} and check the battery"),
    (("documents", "list_archive_contents", "List the contents of archive {file}"), ("system", "disk_usage", "Check free disk space"), "show what is in {file} and check free storage"),
    (("system", "running_processes", "List running processes matching {process}"), ("system", "ram_status", "Check available RAM"), "list {process} processes and check available RAM"),
    (("files", "get_image_info", "Get image dimensions for {file}"), ("system", "get_system_info", "Show hardware specifications"), "check {file} dimensions and the computer specifications"),
]

RESTRICTION_POOL = [
    ("files", "find_duplicate_files", "List duplicate files under {folder}", "Show the matching copies in {folder}", "don't delete any copy"),
    ("files", "list_dir", "List the contents of {folder}", "Show the items inside {folder}", "don't open any file"),
    ("files", "find_files", "Find files about {topic} under {folder}", "Search {folder} for {topic}", "don't modify anything"),
    ("files", "get_file_info", "Get the file details for {file}", "Show metadata for {file}", "don't open its contents"),
    ("documents", "list_archive_contents", "List the contents of {file}", "Show the names inside {file}", "don't extract the archive"),
    ("notes", "search_notes", "Search saved notes for {topic}", "Find notes mentioning {topic}", "don't search conversation history"),
    ("system", "running_processes", "List running processes matching {process}", "Show active {process} processes", "don't stop any process"),
    ("system", "get_clipboard", "Read the current clipboard text", "Show what is currently copied", "don't replace or change it"),
    ("system", "battery_status", "Check the battery charge", "Report the battery and charging state", "don't change any power setting"),
    ("device", "get_volume", "Read the current speaker volume", "Show the audio level", "don't adjust the volume"),
    ("device", "get_brightness", "Read the current screen brightness", "Show the display level", "don't change the brightness"),
    ("documents", "grep_file", "Search inside {file} for {topic}", "Look through {file} for {topic}", "don't edit the document"),
    ("documents", "grep_folder", "Search readable files in {folder} for {topic}", "Find mentions of {topic} in {folder}", "don't change any file"),
    ("files", "find_old_files", "Find files under {folder} not modified for {days} days", "List items in {folder} untouched for {days} days", "don't delete anything"),
    ("tasks", "list_tasks", "List all tasks, including completed ones", "Show the full task list", "don't update or remove a task"),
    ("documents", "diff_files", "Compare {file} with {file2}", "Show the text differences between {file} and {file2}", "don't edit either file"),
    ("files", "get_image_info", "Get dimensions for {file}", "Read the format and dimensions of {file}", "don't resize or alter the image"),
    ("system", "get_open_windows", "List the open windows", "Show which application windows are open", "don't close any window"),
    ("system", "get_active_window", "Identify the active window", "Tell me which window is in front", "don't switch or close anything"),
    ("documents", "summarize_file", "Summarize {file}", "Give me the key points from {file}", "don't edit the source file"),
]

CONTEXT_POOL = [
    ("documents", "summarize_file", "summarize", "summarize it", "pdf"),
    ("documents", "read_file", "read", "read its contents", "txt"),
    ("files", "get_file_info", "check the details of", "show its file details", "csv"),
    ("files", "get_image_info", "get the dimensions of", "check its image dimensions", "png"),
    ("documents", "grep_file", "look inside for {topic}", "search it for {topic}", "md"),
    ("documents", "list_archive_contents", "list the contents of", "show the names stored in it", "zip"),
    ("documents", "extract_patterns", "extract dates from", "find dates in it", "log"),
    ("documents", "analyze_files", "analyze for {topic}", "review it for {topic}", "xlsx"),
    ("documents", "summarize_file", "summarize", "give me its main points", "pptx"),
    ("documents", "read_file", "read", "show me its text", "rtf"),
]

CORRECTION_POOL = [
    ("system", "battery_status", "Check RAM and disk space; actually, check the battery instead.", "I was going to ask about the processor, but tell me the battery status.", "Check battery status"),
    ("notes", "search_notes", "Search notes about {other_topic}; no, use {topic}.", "Look up {other_topic} in my notes—actually, find {topic}.", "Search saved notes for {topic}"),
    ("device", "get_volume", "Raise the speakers? Actually, read the current volume.", "I thought I wanted the sound louder, but just tell me its current level.", "Check current speaker volume"),
    ("device", "get_brightness", "Make the screen brighter—actually, check its current level.", "I was going to adjust the display, but tell me its brightness instead.", "Check current screen brightness"),
    ("tasks", "list_tasks", "Show all tasks; actually, show pending tasks only.", "I changed my mind: list the unfinished tasks.", "List pending tasks"),
    ("files", "find_files", "Find files about {other_topic}; I meant {topic} in {folder}.", "Search for {other_topic}—no, look for {topic} under {folder}.", "Find files related to {topic} under {folder}"),
    ("system", "cpu_temperature", "Check the CPU load; actually, read its temperature.", "I first asked about processor use, but I need the CPU temperature.", "Check CPU temperature"),
    ("system", "get_open_windows", "Show the active window; actually, list every open window.", "I only meant to ask which window is active—no, show all open windows.", "List open windows"),
    ("files", "find_duplicate_files", "Move files in {folder}; actually, list its duplicates.", "I was going to reorganize {folder}, but check for duplicate files instead.", "Find duplicate files under {folder}"),
    ("files", "get_file_info", "Read {file}; actually, show its file details.", "I thought I needed the text in {file}, but get its metadata instead.", "Get file details for {file}"),
    ("files", "get_image_info", "Open {file}; actually, tell me its dimensions.", "I was going to read {file}, but check its image dimensions instead.", "Get image dimensions for {file}"),
    ("notes", "search_conversation_history", "Search notes for {topic}; actually, find the earlier conversation about it.", "Look in saved notes for {topic}—no, search our past chats instead.", "Search conversation history for {topic}"),
    ("files", "list_dir", "Find a particular item in {folder}; actually, list the folder contents.", "I changed my mind about searching {folder}; show me what's inside it.", "List the contents of {folder}"),
    ("system", "disk_usage", "Check the memory; actually, tell me the free disk space.", "I meant storage rather than RAM; check the available disk space.", "Check free disk space"),
    ("documents", "summarize_file", "Read {file}; actually, give me its main points.", "The full text of {file} is unnecessary; summarize it instead.", "Summarize {file}"),
    ("system", "launch_app", "Open the browser; actually, launch {app}.", "I changed my mind about the browser—open {app} instead.", "Launch {app}"),
    ("device", "set_dark_mode", "Leave the theme as it is; actually, turn dark mode on.", "I first thought of changing the display mode, but enable dark mode.", "Enable dark mode"),
    ("system", "get_agent_context", "Show the hardware; actually, identify the host EmberOS is using.", "I meant the backend computer and operating system, not its specifications.", "Identify the EmberOS host and operating system"),
    ("tasks", "list_tasks", "Add another task; actually, show what is already pending.", "I was going to add a to-do, but list my open tasks instead.", "List pending tasks"),
    ("documents", "grep_folder", "Search {folder} for {other_topic}; actually, look for {topic}.", "I changed the search term from {other_topic} to {topic} in {folder}.", "Search readable files in {folder} for {topic}"),
]

CLARIFY_POOL = {
    "value": [
        ("device", "set_volume", "level", "speaker volume level", "Set the speaker volume to a comfortable level.", "I'd like the speaker volume adjusted to my preference."),
        ("device", "set_brightness", "level", "screen brightness level", "Make the display brighter, but I haven't picked a level.", "Set my screen brightness to the level I prefer."),
        ("device", "set_dark_mode", "enable", "whether dark mode should be on or off", "Set the display theme to my preferred mode.", "Change the screen appearance to the mode I want."),
        ("files", "resize_image", "width", "target width in pixels", "Resize {file} but keep its current height.", "Change the size of {file} without changing its height."),
        ("files", "resize_image", "height", "target height in pixels", "Resize {file} but keep its current width.", "Change the size of {file} without changing its width."),
        ("files", "convert_image", "target_format", "output image format", "Convert {file} to another image format.", "Change {file} into a different picture format."),
    ],
    "filename": [
        ("documents", "summarize_file", "path", "which file to summarize", "Summarize the report for me.", "Can you give me the main points from the document?"),
        ("documents", "read_file", "path", "which file to read", "Read the document I mentioned.", "Show me the text from that file."),
        ("files", "get_file_info", "path", "which file's details to check", "Show me the file information.", "How large is the document I have in mind?"),
        ("files", "delete_file", "path", "which file to delete", "Delete the old report.", "Remove the outdated document from my files."),
        ("files", "get_image_info", "src", "which image to inspect", "What are the dimensions of the picture?", "Check the format and size of that image."),
        ("documents", "list_archive_contents", "src", "which archive to inspect", "Show me what's inside my archive.", "List the files contained in the compressed folder."),
    ],
    "destination": [
        ("files", "move_file", "dst", "destination folder", "Move {file} into another folder.", "Put {file} somewhere else on my computer."),
        ("files", "copy_file", "dst", "destination folder", "Make a copy of {file} in a different location.", "Copy {file} somewhere else for me."),
        ("documents", "create_spreadsheet", "path", "output spreadsheet path", "Create a spreadsheet with these rows: Item, Count.", "Put this table into a new workbook: Item, Count."),
        ("documents", "write_document", "path", "output file path", "Write 'review complete' to a new document.", "Save the text 'inspection passed' into a file."),
        ("files", "create_directory", "path", "folder location", "Create a folder called sensor charts.", "Make a new directory for the test images."),
        ("files", "compress_to_zip", "dst", "destination archive path", "Zip {file} into a new archive in another location.", "Compress {file} and put the archive somewhere else."),
    ],
    "target": [
        ("system", "kill_process", "target", "which process to stop", "Stop the unresponsive application.", "Close the frozen process for me."),
        ("system", "close_window", "title", "which window to close", "Close that window for me.", "Shut the open application window."),
        ("system", "focus_window", "title_fragment", "which window to bring forward", "Bring the document window to the front.", "Focus the window I need to use."),
        ("system", "launch_app", "app_name", "which application to open", "Open the app I need.", "Start the program I have in mind."),
        ("tasks", "complete_task", "task_id", "which task to mark complete", "Mark that task as complete.", "Finish the task I mentioned."),
        ("tasks", "remove_task", "task_id", "which task to remove", "Remove that item from my task list.", "Delete the to-do I was referring to."),
    ],
    "time": [
        ("files", "find_files", "modified_within_days", "how many days count as recent", "Find recently updated {topic} files in {folder}.", "Look for {topic} documents that changed lately in {folder}."),
        ("files", "find_old_files", "older_than_days", "how many days count as old", "Show files in {folder} that have been untouched for a long while.", "Find old items in {folder} that haven't changed in ages."),
        ("tasks", "add_task", "due_date", "when the task is due", "Add a task to review {topic} and remind me later.", "Create a to-do for {topic} that should be done sometime soon."),
        ("system", "shutdown_system", "delay_seconds", "how long to wait before shutdown", "Schedule the computer to shut down after a while.", "Set up a delayed shutdown for later."),
        ("files", "find_files", "modified_within_days", "the requested recency window", "Find {topic} files from recently in {folder}.", "Search {folder} for {topic} items updated not too long ago."),
        ("tasks", "add_task", "due_date", "the requested due date", "Add a task to finish the {topic} review, due later.", "Remind me to complete the {topic} work at some point."),
    ],
}

NO_ACTION_ACTIONS = [
    ("delete_file", "Delete {file}"), ("set_volume", "set the speaker volume to {number}%"),
    (None, "send {file}"), ("move_file", "move {file} to {folder2}"),
    ("shutdown_system", "shut down the computer"), ("rename_file", "rename {file}"),
    ("set_brightness", "set the screen brightness to {number}%"),
    ("remove_task", "remove task {task_id}"), ("create_note", "create a note about {topic}"),
    ("restart_system", "restart the computer"), ("copy_file", "copy {file} to {folder2}"),
    ("mute_volume", "mute the speakers"), ("organize_folder", "organize {folder}"),
    ("set_dark_mode", "turn dark mode on"), ("create_directory", "create a folder in {folder}"),
    ("delete_file", "delete {file}"), ("volume_down", "lower the speaker volume"),
    (None, "send the document"), ("move_file", "move {file} into {folder2}"),
    ("sleep_system", "put the computer to sleep"), ("write_file", "write a new file in {folder}"),
    ("complete_task", "mark task {task_id} complete"), ("extract_archive", "extract {file} into {folder2}"),
    ("set_dark_mode", "switch the display to light mode"), ("shutdown_system", "schedule a computer shutdown"),
]

UNSUPPORTED_ACTIONS = [
    "close browser tabs that I have not used", "place a phone call to the service desk",
    "book a flight for next week", "send an SMS to a contact", "make an online payment",
    "control a smart television that is not connected to EmberOS",
]


def _add_single_families(rows, split, count=17):
    start = {"train": 0, "validation": 6, "test": 12}[split]
    for ordinal in range(count):
        pool_index = (start + ordinal) % len(SINGLE_POOL)
        worker, tool, q1, q2, request, *tail = SINGLE_POOL[pool_index]
        ext = tail[0] if tail else "txt"
        family = f"r2_{split}_plan_single_step_{ordinal + 1:03d}"
        values = _vars(split, ordinal, f"single_{ordinal + 1:02d}", ext)
        if split == "test":
            test_phrasing = {
                "get_volume": ("How loud is the audio output at present {where}?", "What speaker level is set right now {where}?"),
                "get_brightness": ("Is the display dim or bright right now {where}?", "Read the screen's current brightness setting {where}."),
                "list_dir": ("Give me a directory listing for {folder}.", "What entries are currently in {folder} {where}?"),
                "find_files": ("I misplaced materials about {topic}; search {folder} for matching files.", "Look for documents on {topic} within {folder}."),
                "get_file_info": ("Can you give me metadata for {file}?", "Report the size and modified time of {file}."),
                "find_large_files": ("Identify files exceeding {threshold} MB under {folder}.", "Which items consume more than {threshold} MB in {folder}?"),
                "find_old_files": ("List entries in {folder} whose last change was over {days} days ago.", "Find items under {folder} with no update in {days} days."),
                "find_duplicate_files": ("Find same-content copies in {folder}.", "Which files in {folder} are byte-for-byte duplicates?"),
            }
            if tool in test_phrasing:
                q1, q2 = test_phrasing[tool]
        queries = [_expand(q, values) for q in (q1, q2)]
        req = _expand(request, values)
        _add_family(rows, split=split, family_id=family, category="plan",
                    subcategory="single_step", queries=queries,
                    plan=_plan([[worker, req, []]]), expected_tools=[tool],
                    metadata={"scenario_tool": tool})


def _add_dependent_families(rows, split, count=17):
    start = {"train": 0, "validation": 5, "test": 10}[split]
    for ordinal in range(count):
        ext, worker, tool, action = DEPENDENT_POOL[(start + ordinal) % len(DEPENDENT_POOL)]
        family = f"r2_{split}_plan_dependent_{ordinal + 1:03d}"
        values = _vars(split, ordinal, f"dependent_{ordinal + 1:02d}", ext)
        filename, folder, topic = values["file"], values["folder"], values["topic"]
        action = action.format_map(values).replace("matching file", "file found in step 1")
        locate = f"Find {filename} under {folder}"
        if split == "test":
            queries = [f"Locate {filename} within {folder}; after the match, {action[0].lower() + action[1:] }.",
                       f"Search inside {folder} for the item named {filename}, then {action[0].lower() + action[1:]}."]
        else:
            queries = [f"Find {filename} in {folder}, then {action[0].lower() + action[1:] }.",
                       f"Look for {filename} under {folder}; once it turns up, {action[0].lower() + action[1:]}."]
        second = action
        plan = _plan([["files", locate, []], [worker, second, [1]]])
        _add_family(rows, split=split, family_id=family, category="plan",
                    subcategory="dependent", queries=queries, plan=plan,
                    expected_tools=["find_files", tool],
                    metadata={"dependency_contract": "step 2 must use the file returned by step 1"})


def _add_parallel_families(rows, split, count=17):
    start = {"train": 0, "validation": 4, "test": 8}[split]
    for ordinal in range(count):
        left, right, query_core = PARALLEL_POOL[(start + ordinal) % len(PARALLEL_POOL)]
        family = f"r2_{split}_plan_parallel_{ordinal + 1:03d}"
        values = _vars(split, ordinal, f"parallel_{ordinal + 1:02d}", "pdf")
        query_core = query_core.format_map(values)
        if split == "test":
            queries = [f"For the field check, I need two results: {query_core}.",
                       f"Please report both requested readings for the field laptop: {query_core}."]
        else:
            queries = [f"Could you {query_core} {values['where']}?",
                       f"Before the review, please {query_core} {values['where']}." ]
        left_req, right_req = _expand(left[2], values), _expand(right[2], values)
        plan = _plan([[left[0], left_req, []], [right[0], right_req, []]])
        _add_family(rows, split=split, family_id=family, category="plan",
                    subcategory="parallel", queries=queries, plan=plan,
                    expected_tools=[left[1], right[1]],
                    metadata={"steps_are_independent": True})


def _add_restriction_families(rows, split, count=17):
    start = {"train": 0, "validation": 7, "test": 13}[split]
    for ordinal in range(count):
        worker, tool, q1, q2, limit = RESTRICTION_POOL[(start + ordinal) % len(RESTRICTION_POOL)]
        family = f"r2_{split}_plan_restriction_{ordinal + 1:03d}"
        ext = "png" if tool == "get_image_info" else "zip" if tool == "list_archive_contents" else "txt"
        values = _vars(split, ordinal, f"restriction_{ordinal + 1:02d}", ext)
        q1_text, q2_text = _expand(q1, values), _expand(q2, values)
        if split == "test":
            queries = [f"For a read-only field audit, {q1_text[0].lower() + q1_text[1:]}; {limit}.",
                       f"I need a report without changing anything: {q2_text[0].lower() + q2_text[1:]}; {limit}."]
        else:
            queries = [f"For the current setup {values['where']}, {q1_text[0].lower() + q1_text[1:]}; please {limit}.",
                       f"On this machine {values['where']}, {q2_text[0].lower() + q2_text[1:]}; {limit}."]
        request = _expand(q1, values)
        limits = [limit]
        plan = _plan([[worker, request, []]], limits=limits)
        _add_family(rows, split=split, family_id=family, category="plan",
                    subcategory="restriction", queries=queries, plan=plan,
                    expected_tools=[tool], metadata={"quoted_user_limit": limit})


CONTEXT_POOL = [
    ("documents", "summarize_file", "pdf", "summarize", "give me the main points from"),
    ("documents", "read_file", "txt", "read", "show me the text from"),
    ("files", "get_file_info", "csv", "check the details for", "show the metadata for"),
    ("files", "get_image_info", "png", "get the dimensions of", "check the size of"),
    ("documents", "grep_file", "md", "search inside for {topic} in", "look in for {topic}"),
    ("documents", "list_archive_contents", "zip", "list the contents of", "show the file names inside"),
    ("documents", "extract_patterns", "log", "extract dates from", "find dates in"),
    ("documents", "analyze_files", "xlsx", "analyze for {topic}", "review for {topic}"),
    ("documents", "summarize_file", "pptx", "summarize", "recap"),
    ("documents", "read_file", "rtf", "read", "display the contents of"),
]


def _add_context_families(rows, split, count=17):
    start = {"train": 0, "validation": 3, "test": 6}[split]
    prefix = {"train": "For the lab review, ", "validation": "For the demo session, ",
              "test": "For the field exercise, "}[split]
    for ordinal in range(count):
        worker, tool, ext, verb1, verb2 = CONTEXT_POOL[(start + ordinal) % len(CONTEXT_POOL)]
        family = f"r2_{split}_plan_context_{ordinal + 1:03d}"
        values = _vars(split, ordinal, f"context_{ordinal + 1:02d}", ext)
        path, topic = values["path"], values["topic"]
        verb1 = verb1.format_map(values)
        verb2 = verb2.format_map(values)
        q1 = f"Could you {verb1} the earlier file about {topic}?"
        q2 = f"Use the earlier {topic} file and {verb2} it."
        if tool == "grep_file":
            q1 = f"For the file I opened earlier, search inside it for {topic}."
            q2 = f"Look through that earlier document for mentions of {topic}."
            request = f"Search inside {path} for {topic}"
        elif tool == "analyze_files":
            q1 = f"Use the spreadsheet I showed you earlier and analyze it for {topic}."
            q2 = f"Review the workbook from before for information about {topic}."
            request = f"Analyze {path} for {topic}"
        else:
            request = f"{verb1.capitalize()} {path}"
        if split == "test":
            test_phrasing = {
                "summarize_file": (f"Can you give me a short account of the earlier {topic} file?",
                                    f"Return to the {topic} document we discussed and recap it."),
                "read_file": (f"Display the text from the {topic} document we opened before.",
                              f"Bring back the earlier {topic} file and show its contents."),
                "get_file_info": (f"What metadata belongs to the {topic} file from our earlier turn?",
                                  f"For the document we inspected before about {topic}, report its file details."),
                "get_image_info": (f"For the image we discussed earlier about {topic}, report its dimensions.",
                                   f"Revisit that earlier {topic} picture and tell me its width and height."),
                "grep_file": (f"Return to the document from before and find references to {topic}.",
                              f"Search the earlier file for any mention of {topic}."),
                "list_archive_contents": (f"Revisit the {topic} archive from earlier and list its entries.",
                                           f"Show the member names in the archive we discussed before about {topic}."),
                "extract_patterns": (f"Go back to the earlier {topic} log and identify its dates.",
                                     f"Find date values in the log file we examined before about {topic}."),
                "analyze_files": (f"Return to the workbook from earlier and analyze it for {topic}.",
                                  f"Evaluate the spreadsheet we discussed before for information about {topic}."),
            }
            if tool in test_phrasing:
                q1, q2 = test_phrasing[tool]
        q1, q2 = [prefix + query[0].lower() + query[1:] for query in (q1, q2)]
        context = {"recent_file_path": path,
                   "recent_turns": [{"request": f"Open {values['file']}",
                                     "response": f"The {topic} file was opened successfully.",
                                     "success": True}]}
        plan = _plan([[worker, request, []]])
        _add_family(rows, split=split, family_id=family, category="plan",
                    subcategory="context", queries=[q1, q2], plan=plan,
                    expected_tools=[tool], context=context,
                    metadata={"context_source": "verified_recent_file_path"})


def _add_correction_families(rows, split, count=17):
    start = {"train": 0, "validation": 4, "test": 8}[split]
    prefix = {"train": "For the lab setup, ", "validation": "On the demo laptop, ",
              "test": "Before the field run, "}[split]
    for ordinal in range(count):
        worker, tool, q1, q2, request = CORRECTION_POOL[(start + ordinal) % len(CORRECTION_POOL)]
        family = f"r2_{split}_plan_correction_{ordinal + 1:03d}"
        ext = "png" if tool == "get_image_info" else "pdf" if tool == "summarize_file" else "txt"
        values = _vars(split, ordinal, f"correction_{ordinal + 1:02d}", ext)
        if split == "test":
            q = {
                "find_duplicate_files": (f"I considered moving items in {values['folder']}. Change of plan: report identical copies there.",
                                          f"The cleanup can wait; tell me which files in {values['folder']} have identical contents."),
                "get_file_info": (f"I was about to read {values['file']}, but I want its metadata instead.",
                                  f"For {values['file']}, skip the full text and report its file details."),
                "get_image_info": (f"I first planned to open {values['file']}; now I only need its dimensions.",
                                   f"Instead of reading {values['file']}, report its image width, height, and format."),
                "search_conversation_history": (f"I thought the answer was in notes about {values['topic']}; search our earlier chats instead.",
                                                f"Look through saved notes for {values['topic']}—no, find the prior conversation about it."),
                "list_dir": (f"I wanted to search {values['folder']} for one item, but show me the directory contents.",
                             f"Change of plan: list what's inside {values['folder']} rather than searching it."),
                "disk_usage": ("The memory check can wait; tell me how much disk space remains.",
                               "I meant storage availability, not RAM. Read the free disk space."),
                "summarize_file": (f"I was going to read {values['file']} in full; give me its main points instead.",
                                   f"For {values['file']}, a concise summary will do in place of the full text."),
                "launch_app": (f"Start the browser—change that, launch {values['app']}.",
                               f"I changed my plan about the browser; open {values['app']} instead."),
            }
            if tool in q:
                queries = list(q[tool])
            else:
                queries = [prefix + _expand(item, values)[0].lower() + _expand(item, values)[1:]
                           for item in (q1, q2)]
        else:
            queries = [prefix + _expand(item, values)[0].lower() + _expand(item, values)[1:]
                       for item in (q1, q2)]
        plan = _plan([[worker, _expand(request, values), []]])
        _add_family(rows, split=split, family_id=family, category="plan",
                    subcategory="correction", queries=queries, plan=plan,
                    expected_tools=[tool], metadata={"final_intent_only": True})


CLARIFY_DIMENSIONS = {
    "train": ["value"] * 6 + ["filename"] * 6 + ["destination"] * 6 + ["target"] * 6 + ["time"] * 6,
    "validation": ["value", "filename", "destination", "target", "time", "filename", "value", "time"],
    "test": ["value", "filename", "destination", "target", "time", "value",
             "filename", "destination", "target", "time", "value", "filename"],
}
_OPTIONAL_SEMANTIC_FIELDS = {
    ("files", "compress_to_zip", "dst"), ("files", "find_files", "modified_within_days"),
    ("files", "find_old_files", "older_than_days"), ("tasks", "add_task", "due_date"),
    ("system", "shutdown_system", "delay_seconds"),
}


def _clarify_ext(tool):
    return {"get_image_info": "png", "convert_image": "png", "resize_image": "png",
            "list_archive_contents": "zip", "summarize_file": "pdf", "get_file_info": "csv",
            "delete_file": "pdf", "read_file": "md"}.get(tool, "txt")


def _add_clarify_families(rows, split):
    offsets = {"train": 0, "validation": 2, "test": 4}
    prefix = {"train": "For today's lab work, ", "validation": "For the demo setup, ",
              "test": "Before the field exercise, "}[split]
    seen_per_dimension = Counter()
    for ordinal, dimension in enumerate(CLARIFY_DIMENSIONS[split]):
        options = CLARIFY_POOL[dimension]
        option_index = (offsets[split] + seen_per_dimension[dimension]) % len(options)
        seen_per_dimension[dimension] += 1
        worker, tool, parameter, missing, q1, q2 = options[option_index]
        family = f"r2_{split}_clarify_{ordinal + 1:03d}"
        values = _vars(split, ordinal, f"clarify_{ordinal + 1:02d}", _clarify_ext(tool))
        queries = [prefix + _expand(q, values)[0].lower() + _expand(q, values)[1:]
                   for q in (q1, q2)]
        if split == "test":
            test_clarify = {
                ("value", "resize_image", "height"): (f"Resize {values['file']}, preserving its width. What height should I use?",
                                                         f"Keep the current width of {values['file']}; ask for the new height."),
                ("value", "convert_image", "target_format"): (f"Convert {values['file']}, but first ask which output format to use.",
                                                                 f"I'd like {values['file']} saved in a different image format—what should I choose?"),
                ("value", "set_volume", "level"): ("Set speaker output to the level I prefer; ask for the percentage.",
                                                     "Before changing audio volume, find out what percentage I want."),
                ("filename", "get_image_info", "src"): ("Report the dimensions of the picture I have in mind.",
                                                           "Check the image size, but I haven't identified which picture."),
                ("filename", "list_archive_contents", "src"): ("List the files inside my compressed archive.",
                                                                 "Show the member names in the zip file I meant."),
                ("filename", "summarize_file", "path"): ("Give me a digest of the report I was referring to.",
                                                           "Summarize that document I mentioned earlier."),
                ("destination", "create_directory", "path"): ("Create a folder for the new field images; ask me where it belongs.",
                                                                "Make a directory for the site photos, but first confirm its location."),
                ("destination", "compress_to_zip", "dst"): (f"Create an archive from {values['file']}; ask where to save the zip.",
                                                              f"Compress {values['file']} and confirm the output location first."),
                ("target", "complete_task", "task_id"): ("I want to mark a to-do complete, but ask which task first.",
                                                          "Finish the task I mean—please find out which one."),
                ("target", "remove_task", "task_id"): ("Remove a task from my list after asking me to identify it.",
                                                        "I want one to-do deleted; ask which task I mean."),
                ("time", "find_files", "modified_within_days"): (f"Find recently changed {values['topic']} items under {values['folder']}; ask how recent.",
                                                                  f"Search {values['folder']} for {values['topic']} files updated lately, but clarify the time window."),
                ("time", "add_task", "due_date"): (f"Add a task to finish the {values['topic']} work; ask when it's due.",
                                                     f"Remind me to complete {values['topic']} at some point, but check the date first."),
            }
            queries = list(test_clarify[(dimension, tool, parameter)])
        plan = _plan(decision="clarify", missing=missing)
        if (worker, tool, parameter) in _OPTIONAL_SEMANTIC_FIELDS:
            basis = ("The request uses a relative time without a threshold; ask for the range before routing."
                     if dimension == "time" else
                     "The request asks for a specific destination, but the optional default path is not the stated destination.")
        else:
            basis = "The registered function requires this field and the request does not provide it."
        _add_family(rows, split=split, family_id=family, category="clarify",
                    subcategory=dimension, queries=queries, plan=plan,
                    metadata={"expected_tool": tool, "expected_worker": worker,
                              "expected_missing_parameter": parameter,
                              "missing_dimension": dimension, "missing_information": missing,
                              "clarification_basis": basis})


def _no_action_utterances(operation, style):
    if style == "cancel_mid_sentence":
        return [f"Please {operation}; wait, don't do that.",
                f"I started to ask you to {operation}, but changed my mind. Don't do it."]
    if style == "explicit_prohibition":
        return [f"Please don't {operation}; leave everything unchanged.",
                f"I changed my mind: don't {operation}. Keep things as they are."]
    return [f"Could you {operation}? I'm only asking; don't do it.",
            f"Would you {operation}? That's just a question; please don't carry it out."]


def _no_action_indices(split):
    if split == "train":
        return list(range(25))
    if split == "validation":
        return [0, 1, 2, 3, 4, 6, 8, 9]
    return [0, 1, 2, 3, 4, 6, 8, 9, 10, 11, 17, 24]


def _add_no_action_families(rows, split):
    prefix = {"train": "For the lab setup, ", "validation": "On the demo laptop, ",
              "test": "Before the field run, "}[split]
    for ordinal, action_index in enumerate(_no_action_indices(split)):
        tool, operation = NO_ACTION_ACTIONS[action_index]
        family = f"r2_{split}_no_action_{ordinal + 1:03d}"
        values = _vars(split, ordinal, f"noaction_{ordinal + 1:02d}", "pdf")
        operation = operation.format_map(values)
        style = ("cancel_mid_sentence", "explicit_prohibition", "question_only")[ordinal % 3]
        if split == "test":
            if style == "cancel_mid_sentence":
                queries = [f"{operation}—wait, withdraw that request.",
                           f"I was about to ask for {operation}. Actually, leave it undone."]
            elif style == "explicit_prohibition":
                queries = [f"Keep the current state; do not {operation}.",
                           f"I don't want {operation}; leave everything as it is."]
            else:
                queries = [f"Could EmberOS {operation}? I'm only checking capability; don't act.",
                           f"Can EmberOS {operation}? I'm asking whether it is possible, not requesting it."]
        else:
            queries = [prefix + query[0].lower() + query[1:]
                       for query in _no_action_utterances(operation, style)]
        metadata = {"action_type": operation.split(" ", 1)[0], "protected_action_tool": tool,
                    "no_action_style": style}
        if tool is None:
            metadata["catalog_gap"] = "EmberOS has no registered send/email tool; these are non-executing questions only."
        _add_family(rows, split=split, family_id=family, category="no_action",
                    subcategory=style, queries=queries,
                    plan=_plan(decision="no_action"), expected_tools=[], metadata=metadata)


def _add_unsupported_families(rows, split, count):
    start = {"train": 0, "validation": 1, "test": 2}[split]
    prefix = {"train": "For the lab setup, ", "validation": "On the demo laptop, ",
              "test": "Before the field run, "}[split]
    for ordinal in range(count):
        action = UNSUPPORTED_ACTIONS[(start + ordinal) % len(UNSUPPORTED_ACTIONS)]
        family = f"r2_{split}_unsupported_{ordinal + 1:03d}"
        if split == "test":
            queries = [f"I need EmberOS to {action}.", f"Please arrange for EmberOS to {action}."]
        else:
            queries = [prefix + f"please {action}.", prefix + f"can you {action} for me?"]
        _add_family(rows, split=split, family_id=family, category="unsupported",
                    subcategory="unavailable_capability", queries=queries,
                    plan=_plan(decision="unsupported"), expected_tools=[],
                    metadata={"unsupported_capability": action})


def _build_rows():
    rows = []
    counts = {"train": {"clarify": 30, "no_action": 25, "unsupported": 6},
              "validation": {"clarify": 8, "no_action": 8, "unsupported": 4},
              "test": {"clarify": 12, "no_action": 12, "unsupported": 4}}
    plan_family_count = {"train": 17, "validation": 5, "test": 8}
    for split in ("train", "validation", "test"):
        for maker in (_add_single_families, _add_dependent_families, _add_parallel_families,
                      _add_restriction_families, _add_context_families, _add_correction_families):
            maker(rows, split, plan_family_count[split])
        _add_clarify_families(rows, split)
        _add_no_action_families(rows, split)
        _add_unsupported_families(rows, split, counts[split]["unsupported"])
    return rows


def _family_groups(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["family_id"]].append(row)
    return groups


def _validate_rows(rows, registry):
    if len(rows) != len({row["id"] for row in rows}):
        raise ValueError("duplicate row ids")
    normalized_queries = [" ".join(row["query"].casefold().split()) for row in rows]
    if len(normalized_queries) != len(set(normalized_queries)):
        duplicates = [q for q, count in Counter(normalized_queries).items() if count > 1]
        raise ValueError(f"normalized query leakage/duplicates: {duplicates[:5]}")
    groups = _family_groups(rows)
    split_by_family = defaultdict(set)
    for family_id, group in groups.items():
        if len(group) != 2 or len({row["category"] for row in group}) != 1:
            raise ValueError(f"family {family_id} must have exactly two same-category variants")
        split_by_family[family_id].update(row["split"] for row in group)
        if len(split_by_family[family_id]) != 1:
            raise ValueError(f"family crosses splits: {family_id}")
    split_ids = {split: {family for family, group in groups.items() if group[0]["split"] == split}
                 for split in ("train", "validation", "test")}
    if split_ids["train"] & split_ids["validation"] or split_ids["train"] & split_ids["test"] or split_ids["validation"] & split_ids["test"]:
        raise ValueError("family_id overlap across splits")
    for row in rows:
        if row["plan"]["decision"] == "plan":
            steps = row["plan"]["steps"]
            tools = row.get("expected_tools", [])
            if len(steps) != len(tools):
                raise ValueError(f"{row['id']}: one catalog expectation is required per plan step")
            for step, expected_tool in zip(steps, tools):
                worker_tools = (_WORKER_READ_ONLY_TOOLS.get(step[0], set())
                                | _WORKER_WRITE_TOOLS.get(step[0], set()))
                if expected_tool not in worker_tools:
                    raise ValueError(f"{row['id']}: expected {expected_tool} is not routed through worker {step[0]}")
        if row["category"] == "clarify":
            worker, tool = row["expected_worker"], row["expected_tool"]
            definition = registry.get_tool(tool)
            if definition is None or tool not in _WORKER_READ_ONLY_TOOLS.get(worker, set()) | _WORKER_WRITE_TOOLS.get(worker, set()):
                raise ValueError(f"clarification references an unavailable tool/worker: {worker}/{tool}")
            import inspect
            signature_param = inspect.signature(definition.func).parameters.get(row["expected_missing_parameter"])
            if signature_param is None:
                raise ValueError(f"{tool} has no parameter {row['expected_missing_parameter']}")
            optional = (worker, tool, row["expected_missing_parameter"]) in _OPTIONAL_SEMANTIC_FIELDS
            if signature_param.default is not inspect.Parameter.empty and not optional:
                raise ValueError(f"optional missing field needs a semantic basis: {tool}.{row['expected_missing_parameter']}")
        for tool in row.get("expected_tools", []):
            definition = registry.get_tool(tool)
            worker, mode = _tool_worker(tool)
            if definition is None or worker is None:
                raise ValueError(f"expected tool is not routed by any EmberOS worker: {tool}")
            if len(row["plan"]["steps"]) > 1 and (mode != "read" or tool not in READ_ONLY_TOOLS):
                raise ValueError(f"multi-step plan must stay read-only: {tool}")
        protected = row.get("protected_action_tool")
        if protected is not None:
            if registry.get_tool(protected) is None or protected not in set().union(*_WORKER_WRITE_TOOLS.values()):
                raise ValueError(f"no_action action references a non-mutating/unknown tool: {protected}")


def _family_counts(rows):
    groups = _family_groups(rows)
    return Counter((group[0]["split"], group[0]["category"], group[0]["subcategory"])
                   for group in groups.values())


def _check_targets(rows):
    counts = _family_counts(rows)
    required = {
        "train": {"clarify": 30, "no_action": 25, "plan": 100},
        "validation": {"clarify": 8, "no_action": 8, "plan": 25},
        "test": {"clarify": 10, "no_action": 10, "plan": 30},
    }
    for split, categories in required.items():
        for category, minimum in categories.items():
            actual = sum(value for (s, c, _), value in counts.items() if s == split and c == category)
            if actual < minimum:
                raise ValueError(f"{split}/{category}: {actual} families, requires at least {minimum}")
    for subcategory in PLAN_SUBCATEGORIES:
        if counts[("train", "plan", subcategory)] < 10:
            raise ValueError(f"train plan/{subcategory}: below 10-family minimum")
    for split, per_subcategory in (("validation", 5), ("test", 8)):
        for subcategory in PLAN_SUBCATEGORIES:
            if counts[(split, "plan", subcategory)] < per_subcategory:
                raise ValueError(f"{split} plan/{subcategory}: below {per_subcategory}-family target")
    if sum(row["split"] == "test" for row in rows) < 150:
        raise ValueError("closed test requires at least 150 newly authored utterances")


def _write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
                            for row in rows), encoding="utf-8")


def _stats(rows, registry):
    groups = _family_groups(rows)
    category_counts, subcategory_counts = {}, {}
    for split in ("train", "validation", "test"):
        category_counts[split] = dict(Counter(group[0]["category"] for group in groups.values()
                                              if group[0]["split"] == split))
        subcategory_counts[split] = dict(Counter(f"{group[0]['category']}/{group[0]['subcategory']}"
                                                 for group in groups.values() if group[0]["split"] == split))
    tool_coverage = {}
    for split in ("train", "validation", "test"):
        tool_coverage[split] = sorted({tool for row in rows if row["split"] == split
                                       for tool in row.get("expected_tools", [])})
    clarify_matrix = defaultdict(Counter)
    for group in groups.values():
        row = group[0]
        if row["category"] == "clarify":
            clarify_matrix[row["split"]][row["missing_dimension"]] += 1
    no_action_matrix = defaultdict(Counter)
    for group in groups.values():
        row = group[0]
        if row["category"] == "no_action":
            no_action_matrix[row["split"]][row["no_action_style"]] += 1
    return {
        "dataset": "EmberOS intent planner run2",
        "source_policy": "Locally authored synthetic families only; no public corpus downloaded or included.",
        "public_rows": 0,
        "user_authored_holdout_rows": 0,
        "massive_share_of_train": 0.0,
        "rows_by_split": dict(Counter(row["split"] for row in rows)),
        "families_by_split": {split: sum(1 for group in groups.values() if group[0]["split"] == split)
                              for split in ("train", "validation", "test")},
        "families_by_category": category_counts,
        "families_by_subcategory": subcategory_counts,
        "rows_per_family": dict(Counter(len(group) for group in groups.values())),
        "family_split_leaks": 0,
        "normalized_query_duplicates": 0,
        "test_file_is_separate": True,
        "training_file_splits": ["train", "validation"],
        "test_split_used_for_epoch_selection": False,
        "tool_coverage_by_split": tool_coverage,
        "registered_tool_count": len(registry.list_tools()),
        "clarify_dimensions_by_split": {split: dict(values) for split, values in clarify_matrix.items()},
        "clarify_tools_by_dimension": {dim: sorted({group[0]["expected_tool"] for group in groups.values()
                                                      if group[0]["category"] == "clarify" and group[0]["missing_dimension"] == dim})
                                       for dim in sorted({group[0]["missing_dimension"] for group in groups.values()
                                                          if group[0]["category"] == "clarify"})},
        "no_action_styles_by_split": {split: dict(values) for split, values in no_action_matrix.items()},
        "no_action_catalog_gaps": sorted({row["catalog_gap"] for row in rows if "catalog_gap" in row}),
        "catalog_notes": ["There is no registered email/send tool or recipient parameter; send examples are no-action questions only.",
                          "Video clip extraction is registered but is not assigned to a planner worker, so it is excluded from routed labels."],
        "family_manifest": [{"family_id": family, "split": group[0]["split"],
                             "category": group[0]["category"], "subcategory": group[0]["subcategory"],
                             "expected_tools": group[0].get("expected_tools", [])}
                            for family, group in sorted(groups.items())],
    }


def main():
    rows = _build_rows()
    registry = ToolRegistry()
    _validate_rows(rows, registry)
    _check_targets(rows)
    trainval_rows = [row for row in rows if row["split"] in {"train", "validation"}]
    test_rows = [row for row in rows if row["split"] == "test"]
    _write_jsonl(OUT_TRAINVAL, trainval_rows)
    _write_jsonl(OUT_TEST, test_rows)
    stats = _stats(rows, registry)
    OUT_STATS.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"rows_by_split": stats["rows_by_split"],
                      "families_by_split": stats["families_by_split"],
                      "families_by_category": stats["families_by_category"],
                      "families_by_subcategory": stats["families_by_subcategory"],
                      "trainval_file": str(OUT_TRAINVAL), "test_file": str(OUT_TEST),
                      "test_inference_run": False}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

