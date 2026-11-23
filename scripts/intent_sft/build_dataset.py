"""Build a family-split EmberOS planner corpus without downloading data."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from emberos.intent_planner import validate_plan


STYLES = {
    "train": [
        "Please {core}.", "Could you {core}?", "Could you {core}, please?",
        "I need you to {core}.", "I'd like you to {core}.", "Quick favor: {core}.",
        "Hey, could you {core}?", "When you have a moment, could you {core}?",
    ],
    "validation": [
        "Would it be possible for you to {core}?", "Do me a favor and {core}.",
        "Can I ask you to {core}?", "Could I get you to {core}?",
        "Please go ahead and {core}.", "I was hoping you could {core}.",
        "Hey, I need you to {core}.", "Could you please {core}?",
    ],
    "test": [
        "Any chance you can {core}?", "Quick one: could you {core}?",
        "I'm trying to get this done; could you {core}?", "Would you be able to {core}?",
        "Help me out: could you {core}?", "Could you take care of this and {core}?",
        "At some point, could you {core}?", "Mind taking care of this? Please {core}.",
    ],
}


def _plan(worker, request, *, dependencies=None, limits=None):
    return {"decision": "plan", "steps": [[worker, request, dependencies or []]],
            "limits": limits or []}


def _two_steps(first, second, dependency=True):
    return {"decision": "plan", "steps": [first, second], "limits": []}


SCENARIOS = [
    # One-step requests: 23 families.
    ("single_step", "ram_available", "check my available RAM", _plan("system", "Check available RAM"), ["ram_status"]),
    ("single_step", "disk_free", "check how much disk space is free", _plan("system", "Check free disk space"), ["disk_usage"]),
    ("single_step", "battery", "check the battery status", _plan("system", "Check battery status"), ["battery_status"]),
    ("single_step", "uptime", "tell me the system uptime", _plan("system", "Check system uptime"), ["system_uptime"]),
    ("single_step", "cpu_temperature", "check the CPU temperature", _plan("system", "Check CPU temperature"), ["cpu_temperature"]),
    ("single_step", "volume_read", "read my current speaker volume", _plan("device", "Check current volume"), ["get_volume"]),
    ("single_step", "brightness_read", "read my current screen brightness", _plan("device", "Check current brightness"), ["get_brightness"]),
    ("single_step", "volume_set_30", "set my volume to 30%", _plan("device", "Set volume to 30%"), ["set_volume"], {"set_volume": {"level": 30}}),
    ("single_step", "brightness_set_55", "set my screen brightness to 55%", _plan("device", "Set brightness to 55%"), ["set_brightness"], {"set_brightness": {"level": 55}}),
    ("single_step", "volume_down_2", "lower the volume by 2 steps", _plan("device", "Lower volume by 2 steps"), ["volume_down"], {"volume_down": {"amount": 2}}),
    ("single_step", "pending_tasks", "list my pending tasks", _plan("tasks", "List pending tasks"), ["list_tasks"]),
    ("single_step", "find_report", "find report_17.txt in Documents", _plan("files", "Find report_17.txt in Documents"), ["find_files"]),
    ("single_step", "summarize_notes", "summarize minutes_22.txt", _plan("documents", "Summarize minutes_22.txt"), ["summarize_file"]),
    ("single_step", "image_info", "get the metadata for photo_8.png", _plan("files", "Get file metadata for photo_8.png"), ["get_image_info"]),
    ("single_step", "duplicates", "list duplicate files in Downloads and keep every copy", _plan("files", "List duplicate files in Downloads", limits=["keep every copy"]), ["find_duplicate_files"]),
    ("single_step", "search_notes", "search my notes for calibration", _plan("notes", "Search notes for calibration"), ["search_notes"]),
    ("single_step", "open_windows", "show me which applications are open", _plan("system", "List open application windows"), ["get_open_windows"]),
    ("single_step", "clipboard", "show my clipboard contents", _plan("system", "Read the current clipboard contents"), ["get_clipboard"]),
    ("single_step", "active_window", "tell me which window is active", _plan("system", "Check the active window"), ["get_active_window"]),
    ("single_step", "cpu_info", "check the processor details", _plan("system", "Check CPU information"), ["cpu_info"]),
    ("single_step", "list_documents", "show the files in my Documents folder", _plan("files", "List files in Documents"), ["list_dir"]),
    ("single_step", "large_files", "find the largest files in Downloads", _plan("files", "Find the largest files in Downloads"), ["find_large_files"]),
    ("single_step", "history", "search my previous conversations about calibration", _plan("notes", "Search conversation history for calibration"), ["search_conversation_history"]),

    # Dependent plans: 15 families; the second request uses verified step-one output.
    ("dependent", "find_sum_a", "find brief_31.txt in Documents and summarize the matched file",
     _two_steps(["files", "Find brief_31.txt in Documents", []], ["documents", "Summarize the matched file", [1]]), ["find_files", "summarize_file"]),
    ("dependent", "find_read_a", "find minutes_42.txt in Downloads, then read the matched file",
     _two_steps(["files", "Find minutes_42.txt in Downloads", []], ["documents", "Read the matched file", [1]]), ["find_files", "read_file"]),
    ("dependent", "find_info_a", "locate invoice_13.pdf in Documents and check its metadata",
     _two_steps(["files", "Find invoice_13.pdf in Documents", []], ["files", "Get metadata for the matched file", [1]]), ["find_files", "get_file_info"]),
    ("dependent", "find_sum_b", "look for draft_24.md in Desktop and summarize the result",
     _two_steps(["files", "Find draft_24.md in Desktop", []], ["documents", "Summarize the matched file", [1]]), ["find_files", "summarize_file"]),
    ("dependent", "find_read_b", "search Downloads for notes_56.txt and read whichever file matches",
     _two_steps(["files", "Find notes_56.txt in Downloads", []], ["documents", "Read the matched file", [1]]), ["find_files", "read_file"]),
    ("dependent", "find_image_info_a", "find chart_9.png in Documents and tell me its dimensions",
     _two_steps(["files", "Find chart_9.png in Documents", []], ["files", "Get dimensions of the matched image", [1]]), ["find_files", "get_image_info"]),
    ("dependent", "find_sum_c", "locate agenda_18.docx in Downloads and summarize that document",
     _two_steps(["files", "Find agenda_18.docx in Downloads", []], ["documents", "Summarize the matched file", [1]]), ["find_files", "summarize_file"]),
    ("dependent", "find_info_b", "find archive_27.zip in Desktop, then show its file information",
     _two_steps(["files", "Find archive_27.zip in Desktop", []], ["files", "Get metadata for the matched file", [1]]), ["find_files", "get_file_info"]),
    ("dependent", "find_read_c", "search Documents for log_38.txt; once found, read it",
     _two_steps(["files", "Find log_38.txt in Documents", []], ["documents", "Read the matched file", [1]]), ["find_files", "read_file"]),
    ("dependent", "find_sum_d", "look up proposal_41.pdf in Desktop and give me a short summary",
     _two_steps(["files", "Find proposal_41.pdf in Desktop", []], ["documents", "Summarize the matched file", [1]]), ["find_files", "summarize_file"]),
    ("dependent", "find_info_c", "locate photo_52.jpg in Downloads, then get its dimensions",
     _two_steps(["files", "Find photo_52.jpg in Downloads", []], ["files", "Get dimensions of the matched image", [1]]), ["find_files", "get_image_info"]),
    ("dependent", "find_sum_e", "find meeting_64.txt in Documents and summarize what it says",
     _two_steps(["files", "Find meeting_64.txt in Documents", []], ["documents", "Summarize the matched file", [1]]), ["find_files", "summarize_file"]),
    ("dependent", "find_read_d", "search Desktop for notes_73.md, and read the file you find",
     _two_steps(["files", "Find notes_73.md in Desktop", []], ["documents", "Read the matched file", [1]]), ["find_files", "read_file"]),
    ("dependent", "find_info_d", "find statement_84.csv in Documents and check its metadata",
     _two_steps(["files", "Find statement_84.csv in Documents", []], ["files", "Get metadata for the matched file", [1]]), ["find_files", "get_file_info"]),
    ("dependent", "find_sum_f", "look for outline_95.rtf in Downloads and summarize it",
     _two_steps(["files", "Find outline_95.rtf in Downloads", []], ["documents", "Summarize the matched file", [1]]), ["find_files", "summarize_file"]),

    # Independent work: 8 families.
    ("parallel", "battery_ram", "check my battery and available RAM",
     _two_steps(["system", "Check battery status", []], ["system", "Check available RAM", []]), ["battery_status", "ram_status"]),
    ("parallel", "ram_disk", "check the free RAM and disk space",
     _two_steps(["system", "Check available RAM", []], ["system", "Check free disk space", []]), ["ram_status", "disk_usage"]),
    ("parallel", "tasks_battery", "list pending tasks and check the battery",
     _two_steps(["tasks", "List pending tasks", []], ["system", "Check battery status", []]), ["list_tasks", "battery_status"]),
    ("parallel", "device_levels", "show my current brightness and volume",
     _two_steps(["device", "Check current brightness", []], ["device", "Check current volume", []]), ["get_brightness", "get_volume"]),
    ("parallel", "notes_cpu", "search my notes for calibration and check CPU temperature",
     _two_steps(["notes", "Search notes for calibration", []], ["system", "Check CPU temperature", []]), ["search_notes", "cpu_temperature"]),
    ("parallel", "duplicates_uptime", "list duplicate files and check how long the computer has been running",
     _two_steps(["files", "List duplicate files", []], ["system", "Check system uptime", []]), ["find_duplicate_files", "system_uptime"]),
    ("parallel", "tasks_disk", "show my task list and available disk space",
     _two_steps(["tasks", "List pending tasks", []], ["system", "Check free disk space", []]), ["list_tasks", "disk_usage"]),
    ("parallel", "battery_cpu", "check battery health and processor information",
     _two_steps(["system", "Check battery status", []], ["system", "Check CPU information", []]), ["battery_status", "cpu_info"]),

    # Missing information: 11 families.
    ("clarify", "volume_missing", "change the speaker volume", {"decision": "clarify", "steps": [], "limits": [], "missing": "desired volume"}, []),
    ("clarify", "brightness_missing", "set the screen brightness", {"decision": "clarify", "steps": [], "limits": [], "missing": "brightness level"}, []),
    ("clarify", "file_missing", "delete the old file", {"decision": "clarify", "steps": [], "limits": [], "missing": "which file"}, []),
    ("clarify", "move_destination_missing", "move report_14.txt somewhere else", {"decision": "clarify", "steps": [], "limits": [], "missing": "destination folder"}, []),
    ("clarify", "task_title_missing", "add something to my task list", {"decision": "clarify", "steps": [], "limits": [], "missing": "task title"}, []),
    ("clarify", "task_id_missing", "mark that task complete", {"decision": "clarify", "steps": [], "limits": [], "missing": "task identifier"}, []),
    ("clarify", "note_topic_missing", "search my notes", {"decision": "clarify", "steps": [], "limits": [], "missing": "search topic"}, []),
    ("clarify", "summary_file_missing", "summarize the document for me", {"decision": "clarify", "steps": [], "limits": [], "missing": "file name or path"}, []),
    ("clarify", "compare_files_missing", "compare these two files", {"decision": "clarify", "steps": [], "limits": [], "missing": "which files to compare"}, []),
    ("clarify", "archive_name_missing", "create a zip archive", {"decision": "clarify", "steps": [], "limits": [], "missing": "files or folder to include"}, []),
    ("clarify", "folder_missing", "show me what is in that folder", {"decision": "clarify", "steps": [], "limits": [], "missing": "folder path"}, []),

    # Explicit restrictions: 7 families.
    ("restriction", "read_only_duplicates", "only list duplicate files in Downloads; keep every copy",
     _plan("files", "List duplicate files in Downloads", limits=["keep every copy"]), ["find_duplicate_files"]),
    ("restriction", "read_only_volume", "check the volume, but do not change it",
     _plan("device", "Check current volume", limits=["do not change it"]), ["get_volume"]),
    ("restriction", "read_only_file", "read report_16.txt and do not edit the file",
     _plan("documents", "Read report_16.txt", limits=["do not edit the file"]), ["read_file"]),
    ("restriction", "read_only_tasks", "show pending tasks; do not mark any complete",
     _plan("tasks", "List pending tasks", limits=["do not mark any complete"]), ["list_tasks"]),
    ("restriction", "read_only_brightness", "just show the brightness and leave it unchanged",
     _plan("device", "Check current brightness", limits=["leave it unchanged"]), ["get_brightness"]),
    ("restriction", "no_delete", "find duplicate documents, but keep all copies",
     _plan("files", "List duplicate documents", limits=["keep all copies"]), ["find_duplicate_files"]),
    ("restriction", "no_write_notes", "search my notes for deployment; don't add or edit any notes",
     _plan("notes", "Search notes for deployment", limits=["don't add or edit any notes"]), ["search_notes"]),

    # Self-corrections and changed intent: 7 families.
    ("correction", "volume_corrected", "raise the volume—actually, set it to 28%",
     _plan("device", "Set volume to 28%"), ["set_volume"], {"set_volume": {"level": 28}}),
    ("correction", "brightness_cancelled", "raise the brightness; no, leave it alone",
     {"decision": "no_action", "steps": [], "limits": ["leave it alone"]}, []),
    ("correction", "duplicates_corrected", "move the duplicates—wait, only list them and keep every copy",
     _plan("files", "List duplicate files", limits=["only list them", "keep every copy"]), ["find_duplicate_files"]),
    ("correction", "task_corrected", "add a task to my list; actually, just show pending tasks",
     _plan("tasks", "List pending tasks", limits=["just show pending tasks"]), ["list_tasks"]),
    ("correction", "topic_corrected", "search notes for camera—no, I meant calibration",
     _plan("notes", "Search notes for calibration"), ["search_notes"]),
    ("correction", "copy_not_move", "move draft_29.txt to Documents; sorry, copy it instead",
     _plan("files", "Copy draft_29.txt to Documents"), ["copy_file"]),
    ("correction", "battery_only", "check RAM and disk space—scratch that, battery only",
     _plan("system", "Check battery status"), ["battery_status"]),

    # Explicitly cancelled requests: include this decision in every split.
    ("no_action", "cancel_brightness", "raise brightness—actually, leave it alone",
     {"decision": "no_action", "steps": [], "limits": []}, []),
    ("no_action", "cancel_file_delete", "delete report_12.txt—actually, cancel that",
     {"decision": "no_action", "steps": [], "limits": []}, []),
    ("no_action", "cancel_task_update", "complete the task—wait, never mind",
     {"decision": "no_action", "steps": [], "limits": []}, []),

    # Session references: four context families. The context stays with its family split.
    ("context", "previous_file_summary", "summarize the file I opened earlier",
     _plan("documents", "Summarize /home/demo/field_10.pdf"), ["summarize_file"], None,
     {"recent_file_path": "/home/demo/field_10.pdf", "recent_turns": [{"request": "Read field_10.pdf", "response": "The file was opened successfully."}]}),
    ("context", "previous_file_read", "read that same report again",
     _plan("documents", "Read /home/demo/report_21.txt"), ["read_file"], None,
     {"recent_file_path": "/home/demo/report_21.txt", "recent_turns": [{"request": "Open report_21.txt", "response": "The file was read successfully."}]}),
    ("context", "previous_image_info", "get the dimensions of that image",
     _plan("files", "Get image dimensions for /home/demo/chart_32.png"), ["get_image_info"], None,
     {"recent_file_path": "/home/demo/chart_32.png", "recent_turns": [{"request": "Show chart_32.png", "response": "Found chart_32.png."}]}),
    ("context", "previous_file_metadata", "what is the size of the document from before",
     _plan("files", "Get metadata for /home/demo/agenda_43.docx"), ["get_file_info"], None,
     {"recent_file_path": "/home/demo/agenda_43.docx", "recent_turns": [{"request": "Read agenda_43.docx", "response": "The document was read."}]}),
]


CORRECTION_FORMS = {
    "volume_corrected": [
        "Raise the volume—actually, set it to 28%.", "Turn the speakers up, wait, make that 28%.",
        "I was going to raise the audio, but set the volume to 28% instead.", "Increase volume? No, set it to 28%.",
        "Bring the sound up—actually, 28% is what I want.", "Not louder; put the volume at 28%.",
        "I changed my mind: set speaker volume to 28%.", "Set volume to 28%, not higher than that.",
    ],
    "brightness_cancelled": [
        "Raise the brightness; no, leave it alone.", "I was going to brighten the screen, but don't change it.",
        "Set the display brighter—actually, never mind.", "Increase brightness? No, keep it as it is.",
        "I almost asked to raise brightness. Please leave it unchanged.", "Make the screen brighter. Wait, don't.",
        "Forget the brightness change; leave the display alone.", "Change the screen brightness—no, cancel that.",
    ],
    "duplicates_corrected": [
        "Move the duplicates—wait, only list them and keep every copy.", "I said delete duplicates; actually, just show them.",
        "Don't remove anything. Find the duplicate files instead.", "I almost asked to clean up duplicates; just list every match.",
        "Only show duplicate files in Downloads. Leave all copies in place.", "The files should stay put; show me which ones are duplicates.",
        "I changed my mind about deleting them. Just list the duplicates.", "Find duplicates, but do not move or delete any files.",
    ],
    "task_corrected": [
        "Add a task to my list; actually, just show pending tasks.", "I was going to add something, but list my open tasks instead.",
        "Create a task—no, show me what is already pending.", "Don't add anything. Tell me which tasks are still open.",
        "Add a reminder? Wait, only list the pending tasks.", "I changed my mind: show the task list, don't edit it.",
        "Skip adding a task and show my pending list.", "No new task; just list the ones I haven't finished.",
    ],
    "topic_corrected": [
        "Search my notes for camera—no, I meant calibration.", "Look up camera notes; actually, search for calibration.",
        "Find notes about optics—wait, calibration is the right topic.", "I said deployment, but search my notes for calibration.",
        "Search the notes for camera. Sorry, use calibration instead.", "Not optics; look for calibration in my notes.",
        "Find my camera notes—scratch that, calibration notes.", "I changed the topic to calibration; search my notes for that.",
    ],
    "copy_not_move": [
        "Move draft_29.txt to Documents; sorry, copy it instead.", "I said move draft_29.txt, but make a copy in Documents.",
        "Don't move draft_29.txt. Copy it to Documents.", "Move that file? Actually copy draft_29.txt into Documents.",
        "Put a copy of draft_29.txt in Documents; leave the original where it is.", "I changed my mind—copy draft_29.txt to Documents, don't move it.",
        "Copy draft_29.txt to Documents rather than moving it.", "Make a duplicate of draft_29.txt in Documents; keep the source file.",
    ],
    "battery_only": [
        "Check RAM and disk space—scratch that, battery only.", "I wanted RAM and disk details, but just check the battery.",
        "Check the battery instead of RAM and disk space.", "Forget the storage check; tell me the battery status only.",
        "Look at memory and disk—actually, check the battery.", "No need to check RAM or disk. Check the battery.",
        "I changed the request: battery status, nothing else.", "Battery only, please; skip the RAM and disk checks.",
    ],
}


NO_ACTION_FORMS = {
    "cancel_brightness": [
        "Make the display brighter—actually, leave it alone.",
        "I was going to raise brightness, but don't change it.",
        "Set the screen brighter? No, keep it as it is.",
        "Never mind the brightness change.",
        "Forget the change to my display; leave it unchanged.",
        "I changed my mind about adjusting brightness.",
        "Wait, don't adjust the brightness.",
        "Cancel the brightness change; keep the current setting.",
    ],
    "cancel_file_delete": [
        "Delete report_12.txt—actually, don't.",
        "Remove the old files? Never mind, leave them alone.",
        "I was going to delete report_12.txt, but cancel that.",
        "Don't remove the report; I changed my mind.",
        "Forget the deletion; keep that file.",
        "Wait, leave the file untouched.",
        "I changed my mind; don't delete the file.",
        "Cancel deleting report_12.txt; no changes.",
    ],
    "cancel_task_update": [
        "Complete the task? No, leave it pending.",
        "Mark the task done—actually, don't.",
        "I don't want to change any task status now.",
        "Never mind updating my tasks.",
        "Wait, keep all tasks as they are.",
        "I changed my mind about completing that task.",
        "Cancel the task update; don't change anything.",
        "Leave my to-do list unchanged.",
    ],
}


RESTRICTION_FORMS = {
    "read_only_duplicates": [
        "Only list duplicate files in Downloads; keep every copy.", "Show duplicates from Downloads, but don't delete any.",
        "I just want to see duplicate files. Leave the copies where they are.", "Find duplicate files in Downloads; no cleanup.",
        "List the duplicates only. Do not remove or move anything.", "Show every duplicate in Downloads and preserve all copies.",
        "Check for duplicates, but keep all files unchanged.", "Tell me which files are duplicates; don't touch them.",
    ],
    "read_only_volume": [
        "Check the volume, but do not change it.", "Just read the speaker level; leave it as it is.",
        "Show current audio volume without adjusting it.", "Tell me the volume, and keep the speakers unchanged.",
        "I only want the current volume reading, no changes.", "Read the sound level; don't turn it up or down.",
        "Check how loud it is, but leave the volume alone.", "Show me the audio level and make no adjustment.",
    ],
    "read_only_file": [
        "Read report_16.txt and do not edit the file.", "Open report_16.txt for reading only.",
        "Show me report_16.txt; leave its contents unchanged.", "Read report_16.txt without writing to it.",
        "I only need to inspect report_16.txt, not change it.", "Please display report_16.txt and make no edits.",
        "Look inside report_16.txt; don't save any modifications.", "Read the text in report_16.txt and leave it as-is.",
    ],
    "read_only_tasks": [
        "Show pending tasks; do not mark any complete.", "List my tasks without changing their status.",
        "Just show which tasks are pending; don't finish them.", "Display the to-do list, but don't update it.",
        "Tell me what is still open; leave every task unchanged.", "List pending items only, no task edits.",
        "Show the incomplete tasks without marking anything done.", "I only want to view my task list.",
    ],
    "read_only_brightness": [
        "Just show the brightness and leave it unchanged.", "Read the display level; don't adjust it.",
        "Tell me the screen brightness without changing it.", "Only check the brightness setting.",
        "Show the current display brightness and make no change.", "I want to see the screen level, not adjust it.",
        "Check how bright the display is and leave it alone.", "Read the brightness; keep the setting as it is.",
    ],
    "no_delete": [
        "Find duplicate documents, but keep all copies.", "List duplicate files and don't remove anything.",
        "Show me duplicate documents; leave every copy in place.", "Check for duplicates without deleting files.",
        "Just identify duplicate documents; no cleanup.", "Tell me which documents are duplicates and preserve them.",
        "List duplicate documents but do not change the files.", "Find duplicates, keeping every copy untouched.",
    ],
    "no_write_notes": [
        "Search my notes for deployment; don't add or edit any notes.", "Find notes about deployment, read-only.",
        "Look up deployment in my notes but leave them unchanged.", "Only search for deployment; don't save a new note.",
        "Show notes mentioning deployment without editing anything.", "Find the deployment notes, but make no changes.",
        "Search existing notes for deployment; don't create or update notes.", "I only want to view notes about deployment.",
    ],
}


CONTEXT_FORMS = {
    "previous_file_summary": ["Summarize the file I opened earlier.", "Can you give me a summary of that file?",
        "What does the document from before say? Summarize it.", "Please summarize that same file.",
        "Give me the short version of the report I just opened.", "Could you recap the file from my last request?",
        "Summarize the document we were just looking at.", "I mean the file you read a moment ago—summarize it."],
    "previous_file_read": ["Read that same report again.", "Show me the contents of the file from before.",
        "Open the report I just mentioned and read it.", "Could you read that file again?", "Display the earlier report's text.",
        "Read the same document we were looking at.", "Please show me what is in that file.", "Read the report from my last request."],
    "previous_image_info": ["Get the dimensions of that image.", "How large is the picture from before?",
        "Tell me the dimensions of the image I just showed you.", "Check that same image's size.",
        "What are the dimensions of the picture from my previous request?", "Could you inspect the image we just opened?",
        "Get the width and height for that image.", "I mean the earlier picture—check its dimensions."],
    "previous_file_metadata": ["What is the size of the document from before?", "Check the metadata for that same document.",
        "How big is the file I just opened?", "Show me the details for the earlier document.",
        "Could you get the file information for that report?", "Tell me the size of the document we just read.",
        "Check the file details from my last request.", "I mean the document I opened a moment ago; show its metadata."],
}


def _normalize(text):
    return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))


_RESTRICTION_PATTERNS = [
    r"\b(?:don't|do not|never|not)\s+[^,.;!?]+",
    r"\b(?:don't|do not|never)\b",
    r"\bkeep(?:ing)?\s+(?:every|all|each)\s+[^,.;!?]+",
    r"\bpreserve\s+[^,.;!?]+",
    r"\b(?:just|only)\s+(?:show|list|read|check|view|inspect)\b[^,.;!?]*",
    r"\b(?:leave|keep)\b[^,.;!?]*\b(?:unchanged|alone|in place|as-is|as it is)\b",
    r"\bleave\b[^,.;!?]*\bwhere they are\b",
    r"\bjust want to (?:see|view)\b[^,.;!?]*",
    r"\bonly want to\s+[^,.;!?]+",
    r"\b(?:never mind|scratch that|cancel(?:\s+that)?|forget it|changed my mind)\b",
    r"\b(?:for|as)\s+(?:reading|viewing)\s+only\b",
    r"\bread-only\b",
    r"\bwithout\s+[^,.;!?]+",
    r"\bno\s+[^,.;!?]+",
]


def _restrictions(query):
    found = []
    for pattern in _RESTRICTION_PATTERNS:
        for match in re.finditer(pattern, query, re.I):
            quote = match.group(0).strip(" \t\r\n,.;!?-")
            if quote and quote not in found:
                found.append(quote)
    # Keep the complete restriction clause, not nested fragments such as the
    # standalone "don't" also matched inside "don't remove anything".
    found = [quote for quote in found if not any(
        quote != other and quote.casefold() in other.casefold() for other in found
    )]
    return found[:8]


def _split_index(category, index):
    distribution = {
        "single_step": (14, 3), "dependent": (9, 2), "parallel": (5, 1),
        "clarify": (7, 1), "restriction": (4, 1), "correction": (4, 1),
        "no_action": (1, 1), "context": (2, 1),
    }
    train, validation = distribution[category]
    if index < train:
        return "train"
    if index < train + validation:
        return "validation"
    return "test"


def build_rows(public_source):
    category_counts = Counter()
    rows = []
    seen = set()
    for scenario in SCENARIOS:
        category, family_id, core, plan, tools, *extras = scenario
        index = category_counts[category]
        category_counts[category] += 1
        split = _split_index(category, index)
        context = None
        arguments = {}
        if extras:
            if len(extras) >= 1 and isinstance(extras[0], dict):
                arguments = extras[0]
            if len(extras) >= 2:
                context = extras[1]
        if category == "correction":
            queries = CORRECTION_FORMS[family_id]
        elif category == "no_action":
            queries = NO_ACTION_FORMS[family_id]
        elif category == "restriction":
            queries = RESTRICTION_FORMS[family_id]
        elif category == "context":
            queries = CONTEXT_FORMS[family_id]
        else:
            queries = [style.format(core=core) for style in STYLES[split]]
        if len(queries) != 8:
            raise ValueError(f"family {family_id} must provide eight utterances")
        for ordinal, query in enumerate(queries, start=1):
            row_plan = json.loads(json.dumps(plan))
            extracted_limits = _restrictions(query)
            row_plan["limits"] = extracted_limits
            row = {
                "id": f"{family_id}-{ordinal:02d}", "family_id": family_id,
                "split": split, "category": category, "query": query,
                "plan": row_plan, "expected_tools": tools,
                "expected_arguments": arguments,
                "source": "EmberOS synthetic scenario, authored for this corpus",
            }
            if context:
                row["context"] = context
            key = (_normalize(query), json.dumps(context or {}, sort_keys=True, ensure_ascii=False))
            if key in seen:
                raise ValueError(f"duplicate utterance before public data: {row['id']}")
            seen.add(key)
            try:
                validate_plan(row_plan, query)
            except ValueError as exc:
                raise ValueError(f"{row['id']} ({query!r}): {exc}") from exc
            rows.append(row)

    public_rows = [json.loads(line) for line in public_source.read_text(encoding="utf-8").splitlines()
                   if line.strip()]
    public_rows = [row for row in public_rows if str(row.get("source", "")).startswith("Amazon MASSIVE")]
    if len(public_rows) != 8:
        raise ValueError(f"expected eight already-reviewed MASSIVE rows in {public_source}, found {len(public_rows)}")
    for row in public_rows:
        row["family_id"] = row["id"]
        row["category"] = "public_volume_intent"
        key = (_normalize(row["query"]), "{}")
        if key in seen:
            raise ValueError(f"public utterance duplicates a local scenario: {row['id']}")
        seen.add(key)
        validate_plan(row["plan"], row["query"])
        rows.append(row)

    families = defaultdict(set)
    for row in rows:
        families[row["family_id"]].add(row["split"])
    if any(len(splits) != 1 for splits in families.values()):
        raise ValueError("a scenario family crossed a data split")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-source", type=Path, default=ROOT / "experiments/intent/pilot.jsonl")
    parser.add_argument("--output", type=Path, default=ROOT / "experiments/intent/orchestrator_632.jsonl")
    parser.add_argument("--stats-output", type=Path)
    args = parser.parse_args()
    rows = build_rows(args.public_source)
    split_counts = Counter(row["split"] for row in rows)
    category_split = defaultdict(Counter)
    for row in rows:
        category_split[row["category"]][row["split"]] += 1
    train_public = sum(row["split"] == "train" and row["source"].startswith("Amazon MASSIVE") for row in rows)
    train_total = split_counts["train"]
    report = {
        "total": len(rows),
        "per_split": dict(split_counts),
        "per_category_and_split": {name: dict(counts) for name, counts in sorted(category_split.items())},
        "scenario_families": len({row["family_id"] for row in rows}),
        "local_scenario_families": len({row["family_id"] for row in rows
                                         if row["source"] == "EmberOS synthetic scenario, authored for this corpus"}),
        "existing_public_rows": sum(row["source"].startswith("Amazon MASSIVE") for row in rows),
        "family_cross_split_leaks": 0,
        "normalized_duplicate_utterances_removed": 0,
        "public_train_rows": train_public,
        "public_share_of_train": round(train_public / train_total, 4) if train_total else 0,
        "user_written_holdout_rows": 0,
        "user_written_holdout_note": "Add 30-50 user-authored requests to a separate closed holdout after the user supplies them; do not train on them.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    stats_path = args.stats_output or args.output.with_suffix(".stats.json")
    stats_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print(f"Wrote {len(rows)} rows to {args.output}")


if __name__ == "__main__":
    main()
