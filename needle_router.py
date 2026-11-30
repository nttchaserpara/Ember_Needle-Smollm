"""
needle_router.py

Modul inti: skema tool buat Needle (di-mirror dari tools.py
ToolRegistry._register_builtins) + route_and_execute() buat mutusin
tool call mana yang match dan eksekusi lewat ToolRegistry asli EmberOS.

Nama & parameter tiap tool di sini HARUS persis sama kayak tools.py --
bukan penamaan lama router.py (mis. "screenshot" vs "take_screenshot").

Fungsi-fungsi @needle.tool di bawah badannya kosong (pass) -- Needle cuma
butuh signature + docstring buat bangun skema matching, gak menjalankan
fungsi ini. Eksekusi beneran lewat ToolRegistry.execute_tool() di
route_and_execute().

Default-value params harus sama dengan implementasi di ToolRegistry.

Dipakai dari luar: import route_and_execute, panggil dengan (query, registry).
Buat contoh pemakaian/test, lihat scripts/test_directory_listing.py.
"""

import json
import os
import re
from datetime import date
from pathlib import Path
import platform
import threading

import needle

from emberos.undo import READ_ONLY_TOOLS
from emberos.config import data_dir
from emberos.disk_comparison import compare_if_requested
from emberos.multi_agent import orchestrate_if_requested

# ── Core file/system tools ──────────────────────────────────────────
@needle.tool
def run_shell(cmd: str):
    "Run a shell command and return stdout/stderr"
    pass

@needle.tool
def read_file(path: str):
    "Read a file's content"
    pass

@needle.tool
def write_file(path: str, content: str):
    "Write content to a file"
    pass

@needle.tool
def list_dir(path: str):
    """List the files and subfolders in a directory.

    Use for requests such as "list files in Downloads" or "show the
    contents of my Documents folder". The path must be the folder to list.
    """
    pass

@needle.tool
def get_clipboard():
    "Read the current clipboard text"
    pass

@needle.tool
def set_clipboard(text: str):
    "Write text to the clipboard"
    pass

@needle.tool
def open_file(path: str):
    "Open an existing filesystem file by path. Never use this for an app name such as File Explorer."
    pass

@needle.tool
def search_web(url: str):
    """Open a specific URL the user explicitly stated in their message.

    Only use when the user's message contains an actual web address
    (e.g. "open github.com", "go to youtube.com/watch?v=..."). Never invent
    or guess a URL for an app or product name the user did not give a URL
    for -- use launch_app for that instead.
    """
    pass

@needle.tool
def get_active_window():
    "Get the title of the currently active window"
    pass

@needle.tool
def close_window(title: str):
    "Close a window by its title"
    pass

@needle.tool
def get_system_info():
    "Return hardware profile information"
    pass

@needle.tool
def kill_process(target: str):
    "Kill a process by name or PID"
    pass

# ── File operation tools ─────────────────────────────────────────────
@needle.tool
def find_files(query: str = "", search_root: str = None, file_type: str = None,
               modified_within_days: int = None):
    "Find files by name or type with optional date filter"
    pass

@needle.tool
def organize_folder(folder: str, preview_only: bool = True):
    "Organize a folder by file type into subfolders (PDFs, Images, Documents, etc.)"
    pass

@needle.tool
def move_file(src: str, dst: str):
    "Move a file or directory to a new location"
    pass

@needle.tool
def copy_file(src: str, dst: str):
    "Copy a file or directory to a new location"
    pass

@needle.tool
def rename_file(path: str, new_name: str):
    "Rename a file or directory"
    pass

@needle.tool
def delete_file(path: str):
    "Delete a file or directory (snapshot backup created first)"
    pass

@needle.tool
def get_file_info(path: str):
    "Get file details: size, type, permissions, modification time"
    pass

@needle.tool
def create_directory(path: str):
    "Create a new directory including parents"
    pass

# ── System query tools ───────────────────────────────────────────────
@needle.tool
def disk_usage():
    "Get disk usage for all drives (size, used, free)"
    pass

@needle.tool
def ram_status():
    "Get current RAM usage and available memory"
    pass

@needle.tool
def running_processes(filter_name: str = None):
    "List running processes, optionally filtered by name"
    pass

@needle.tool
def system_uptime():
    "Get how long the system has been running"
    pass

@needle.tool
def cpu_info():
    "Get CPU name, cores, frequency, and current usage"
    pass

@needle.tool
def cpu_temperature():
    "Get CPU temperature if available"
    pass

# ── App launcher ──────────────────────────────────────────────────────
@needle.tool
def launch_app(app_name: str):
    """Launch or open a desktop or Start Menu application by name.

    Use this whenever the request is "open <app name>" or "launch <app name>"
    and app_name is a program (File Explorer, calculator, browser, vscode, terminal,
    notepad, spotify, netflix, sticky notes, etc.), NOT a specific file path and NOT a
    web URL. If app_name is not an installed program, do not invent a URL for it.
    """
    pass

# ── Document analysis tools ────────────────────────────────────────────
@needle.tool
def summarize_file(path: str):
    "Read and summarize any supported file (PDF, DOCX, XLSX, PPTX, TXT, CSV, etc.)"
    pass

@needle.tool
def analyze_files(file_paths: list, user_message: str):
    "Analyze one or more attached files and answer a question about them"
    pass

@needle.tool
def grep_file(path: str, pattern: str, context_lines: int = 2, case_sensitive: bool = False):
    "Search for a regex pattern inside a text file and return matching lines with context"
    pass

@needle.tool
def grep_folder(folder: str, pattern: str, extensions: list = None, case_sensitive: bool = False):
    "Search for a text pattern or regex inside all readable files in a folder (PDFs, DOCX, TXT, etc.)"
    pass

@needle.tool
def diff_files(path_a: str, path_b: str):
    "Show a unified diff between two text files"
    pass

@needle.tool
def extract_patterns(path: str, pattern_types: list = None):
    "Extract emails, URLs, phone numbers, dates, and IPs from a file"
    pass

# ── Archive tools ────────────────────────────────────────────────────
@needle.tool
def compress_to_zip(sources: list, dst: str = None):
    "Compress files or folders into a zip archive"
    pass

@needle.tool
def extract_archive(src: str, dst: str = None):
    "Extract a zip or tar archive"
    pass

@needle.tool
def list_archive_contents(src: str):
    "List files inside a zip or tar archive without extracting"
    pass

# ── File discovery tools ─────────────────────────────────────────────
@needle.tool
def find_large_files(root: str = None, min_mb: float = 100, limit: int = 20):
    "Find files larger than a size threshold"
    pass

@needle.tool
def find_old_files(root: str = None, older_than_days: int = 365, limit: int = 20):
    "Find files not modified for a long time"
    pass

@needle.tool
def find_duplicate_files(root: str = None, limit: int = 50):
    "Find duplicate files (same content) using MD5 hashing"
    pass

# ── Media / image tools ──────────────────────────────────────────────
@needle.tool
def take_screenshot(save_path: str = None):
    "Capture a full-screen screenshot and save it"
    pass

@needle.tool
def resize_image(src: str, width: int, height: int, dst: str = None):
    "Resize an image to specified dimensions"
    pass

@needle.tool
def convert_image(src: str, target_format: str, dst: str = None):
    "Convert an image to a different format (PNG, JPEG, BMP, etc.)"
    pass

@needle.tool
def rotate_image(src: str, degrees: float, dst: str = None):
    "Rotate an image by a given number of degrees"
    pass

@needle.tool
def get_image_info(src: str):
    "Get dimensions, mode, format, and size of an image"
    pass

@needle.tool
def extract_audio(video_src: str, dst: str = None):
    "Extract audio track from a video file (requires FFmpeg)"
    pass

@needle.tool
def extract_video_clip(src: str, start: str, duration: str, dst: str = None):
    "Extract a time-range clip from a video file (requires FFmpeg)"
    pass

# ── System control tools ─────────────────────────────────────────────
@needle.tool
def battery_status():
    """Read the computer's remaining battery charge and charging state.

    Use for battery level, battery percentage, remaining battery power, or
    whether the computer is charging. Never use for screen brightness.
    """
    pass

@needle.tool
def lock_screen():
    "Lock the Windows screen"
    pass

@needle.tool
def sleep_system():
    "Put the computer to sleep"
    pass

@needle.tool
def shutdown_system(delay_seconds: int = 0):
    "Shut down the computer"
    pass

@needle.tool
def restart_system(delay_seconds: int = 0):
    "Restart the computer"
    pass

@needle.tool
def cancel_shutdown():
    "Cancel a pending scheduled shutdown or restart"
    pass

@needle.tool
def volume_up(steps: int = 2):
    "Increase audio volume from its current level by a number of steps"
    pass

@needle.tool
def volume_down(steps: int = 2):
    "Decrease audio volume from its current level by a number of steps"
    pass

@needle.tool
def mute_volume():
    "Toggle mute on system volume"
    pass

@needle.tool
def get_volume():
    "Get the current system volume level"
    pass

@needle.tool
def set_volume(level: int):
    """Set the system audio speaker volume to an absolute percentage from 0 to 100.

    Use for 'change my volume to 44' or 'set volume to 44 percent'.
    Use volume_up or volume_down for relative changes by a number of steps.
    """
    pass

@needle.tool
def get_brightness():
    """Read the display backlight brightness percentage.

    Use only when the user explicitly asks about screen, display, monitor, or
    brightness. Never use for battery charge or remaining power.
    """
    pass

@needle.tool
def set_brightness(level: int):
    "Set the screen brightness (0-100)"
    pass

@needle.tool
def toggle_dark_mode():
    "Toggle Windows dark/light mode"
    pass

@needle.tool
def set_dark_mode(enable: bool):
    "Enable or disable Windows dark mode explicitly"
    pass

# ── Window management tools ──────────────────────────────────────────
@needle.tool
def get_open_windows():
    "List all currently open windows"
    pass

@needle.tool
def minimize_all_windows():
    "Minimize all windows and show the desktop"
    pass

@needle.tool
def focus_window(title_fragment: str):
    "Bring a window to the foreground by title"
    pass

# ── Task management tools ────────────────────────────────────────────
@needle.tool
def add_task(title: str, due_date: str = "", priority: str = "normal"):
    """Add a new to-do task with a title. due_date and priority are optional.
    Use for requests like "add task X", "remind me to X", "create a task for X".
    due_date is optional -- omit it when no date is mentioned.
    priority is optional -- defaults to normal when not specified.
    Only title is required.
    """
    pass

@needle.tool
def list_tasks(show_all: bool = False):
    "List pending or all tasks"
    pass

@needle.tool
def complete_task(task_id: int):
    "Mark a task as completed by its ID"
    pass

@needle.tool
def remove_task(task_id: int):
    "Delete a task by its ID"
    pass

@needle.tool
def clear_completed_tasks():
    "Remove all completed tasks from the list"
    pass

# ── Notes tools ────────────────────────────────────────────────────
@needle.tool
def create_note(title: str, content: str, tags: list = None):
    """Save a new note as a TXT file and open it in Notepad.

    Use for requests like "make a note", "add a note", "remember that...",
    "write a note in Notepad", or "buat catatan di Notepad".
    Keep a searchable copy with optional tags. Use add_task for to-do tasks
    and write_document for documents with an explicit output path or format.
    """
    pass

@needle.tool
def search_notes(query: str):
    """Search previously saved notes by title, content, or tag.

    Use for "find my note about...", "what did I note about...", or
    "search my notes for...".
    """
    pass

@needle.tool
def search_conversation_history(query: str = "", scope: str = "all"):
    """Search saved conversation history for previous user messages and Ember responses.

    Retrieve past discussions, requests, and reported outcomes across sessions.
    query contains topic words; empty query lists recent conversations.
    Returns up to five historical conversation excerpts.
    """
    pass

# ── Multi-document / synthesis tools ─────────────────────────────────
@needle.tool
def create_spreadsheet(path: str, rows: list, sheet_name: str = "Sheet1", open_after: bool = True):
    """Create an Excel XLSX workbook from rows and open it in the spreadsheet app.

    Use for "create an Excel spreadsheet" or "buat tabel Excel".
    rows is a list of lists, e.g. [["Item", "Quantity"], ["Milk", 2]].
    path is a new .xlsx file; sheet_name defaults to Sheet1.
    """
    pass

@needle.tool
def create_google_doc(title: str, content: str, open_after: bool = True):
    """Create a Google Docs document online, insert content, and open its browser link.

    Use for "create a Google Docs document" or "buat dokumen di Google Docs".
    Requires a previously connected Google account. title is the document title,
    content is its text body. Use write_document for a local Word DOCX file.
    """
    pass

@needle.tool
def batch_read_folder(folder: str, extensions: list = None, max_chars_per_file: int = 4000):
    "Read all readable documents in a folder (PDF, DOCX, XLSX, PPTX, TXT, CSV, Markdown, etc.) and return their combined text content"
    pass

@needle.tool
def folder_explain(folder: str):
    "Return a structured description of what a folder contains: file counts by type, total size, and the five largest files"
    pass

@needle.tool
def write_document(path: str, content: str, fmt: str = None):
    "Write text content to a local file. Supports TXT, Markdown (.md), PDF, DOCX, and XLSX (content as comma-separated CSV rows). Use create_google_doc for online Google Docs."
    pass


@needle.tool
def undo_last_action(target: str = ""):
    """Undo, revert or reverse the last action. Go back to the previous state or put it back as it was. Undo a volume or brightness change, the last task action, or a deleted regular file.

    Args:
        target: The explicitly named target: volume, brightness, task, or file. Omit when no target is named.
    """
    pass


ALL_TOOLS = [
    run_shell, read_file, write_file, list_dir, get_clipboard, set_clipboard,
    open_file, search_web, get_active_window, close_window, get_system_info,
    kill_process, find_files, organize_folder, move_file, copy_file, rename_file,
    delete_file, get_file_info, create_directory, disk_usage, ram_status,
    running_processes, system_uptime, cpu_info, cpu_temperature, launch_app,
    summarize_file, analyze_files, grep_file, grep_folder, diff_files,
    extract_patterns, compress_to_zip, extract_archive, list_archive_contents,
    find_large_files, find_old_files, find_duplicate_files, take_screenshot,
    resize_image, convert_image, rotate_image, get_image_info, extract_audio,
    extract_video_clip, battery_status, lock_screen, sleep_system,
    shutdown_system, restart_system, cancel_shutdown, volume_up, volume_down,
    mute_volume, get_volume, set_volume, get_brightness, set_brightness, toggle_dark_mode,
    set_dark_mode, get_open_windows, minimize_all_windows, focus_window,
    add_task, list_tasks, complete_task, remove_task, clear_completed_tasks,
    create_note, search_notes, search_conversation_history,
    batch_read_folder, folder_explain, write_document, create_spreadsheet, create_google_doc,
    undo_last_action,
]

class _LazyNeedleAgent:
    """Load the general router model only when a request needs that route."""

    def __init__(self):
        self._agent = None
        self._lock = threading.Lock()

    def _get(self):
        if self._agent is None:
            with self._lock:
                if self._agent is None:
                    self._agent = needle.Needle(
                        tools=ALL_TOOLS, tool_index_path=str(data_dir() / "tools.idx")
                    )
        return self._agent

    def __getattr__(self, name):
        return getattr(self._get(), name)


needle_agent = _LazyNeedleAgent()

_LOW_CONFIDENCE_PLATFORMS = {"aarch64", "armv7l", "armv6l"}

CONFIDENCE_THRESHOLD = (
    0.27 if platform.machine() in _LOW_CONFIDENCE_PLATFORMS else 0.5
)
# ARM/Pi native inference binary scores confidence systematically lower than
# x86 for the SAME correct match (confirmed empirically 10 Sep 2026):
# summarize_file query scored 0.2782 on Pi vs 0.67 on Windows, identical
# function_call output. 0.27 recovers 3 known-correct low-confidence Pi
# cases (summarize x2, list_tasks) without affecting the x86 threshold or
# two unrelated false-positive cases (cpu_temperature misfires at 0.67/0.85,
# already above any threshold considered here -- separate bug, not fixed here.

# Multi-step mode allowlist. All of READ_ONLY_TOOLS (trivially safe to
# combine) plus a hand-picked set of write tools that either (a) already have
# proven undo snapshot/restore -- so a chain-undo can genuinely reach them --
# or (b) are simple one-way, low-blast-radius actions with no destructive
# failure mode even without undo. summarize_file is explicitly REMOVED from
# READ_ONLY_TOOLS here: its path comes from a regex fast-path tied to the
# whole raw query, which multi-step deliberately skips -- Needle alone
# extracting a path from a compound sentence is unverified and not worth the
# risk of a wrong-file summary. Excluded entirely (not a time constraint --
# an architectural one): delete_file (still requires single-action confirmation),
# move_file, rename_file, organize_folder,
# clear_completed_tasks (irreversible or currently un-backed-up), run_shell,
# kill_process, shutdown_system, restart_system (system-level, irreversible),
# undo_last_action (nonsensical inside its own chain), summarize_file,
# create_note, create_google_doc, create_spreadsheet, write_document (all
# need long free-text/quoted-content args Needle handles unreliably without
# the pre-Needle regex parser, which only fires for single, standalone
# commands).
MULTISTEP_MODE_ALLOWED = (READ_ONLY_TOOLS - {"summarize_file"}) | {
    "set_volume", "volume_up", "volume_down", "mute_volume",
    "set_brightness", "toggle_dark_mode", "set_dark_mode",
    "add_task", "complete_task", "remove_task",
    "take_screenshot", "resize_image", "convert_image", "rotate_image",
    "minimize_all_windows", "focus_window", "close_window",
    "launch_app", "open_file", "lock_screen", "sleep_system", "cancel_shutdown",
    "copy_file", "create_directory", "compress_to_zip", "extract_archive",
}


def _user_folder_path(folder_name: str) -> str:
    """Resolve Windows' configured known folder, with a portable fallback."""
    registry_values = {
        "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
        "Documents": "Personal",
        "Desktop": "Desktop",
    }
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                value, _ = winreg.QueryValueEx(key, registry_values[folder_name])
            return os.path.expandvars(value)
        except (FileNotFoundError, OSError):
            pass
    return str(Path.home() / folder_name)


def _known_directory_listing_call(query: str) -> dict | None:
    """Resolve clear, single-folder listing requests without model arguments.

    Listing names is read-only. Restrict this shortcut to affirmative,
    single-action phrasings and known user folders so questions about how to
    list files, negated commands, and compound requests still use the router.
    """
    text = " ".join(str(query or "").replace("’", "'").split())
    target = (
        r"(?P<target>(?:(?:my|the)\s+)?"
        r"(?:home(?:\s+(?:directory|folder))?|"
        r"downloads?(?:\s+(?:folder|directory))?|"
        r"documents?(?:\s+(?:folder|directory))?|"
        r"desktop(?:\s+(?:folder|directory))?))"
    )
    endings = r"[?.!]*"
    patterns = (
        rf"(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?"
        rf"(?:list|show|display)(?:\s+me)?\s+"
        rf"(?:(?:all\s+)?(?:the\s+)?"
        rf"(?:files?(?:\s+and\s+folders?)?|folders?|contents?|items?)\s+)?"
        rf"(?:in|inside|within|of)\s+{target}{endings}",
        rf"what(?:'s|\s+is|\s+are)\s+(?:in|inside|within)\s+{target}{endings}",
        rf"(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?"
        rf"(?:show|display)(?:\s+me)?\s+what(?:'s|\s+is|\s+are)\s+"
        rf"(?:in|inside|within)\s+{target}{endings}",
    )
    match = None
    for pattern in patterns:
        match = re.fullmatch(pattern, text, re.IGNORECASE)
        if match:
            break
    if not match:
        return None

    words = set(match.group("target").casefold().split())
    if "home" in words:
        path = str(Path.home())
    else:
        folder_name = next(
            (name for name in ("Downloads", "Documents", "Desktop")
             if name.casefold() in words),
            None,
        )
        if folder_name is None:
            return None
        path = _user_folder_path(folder_name)
    return {"name": "list_dir", "arguments": {"path": path}}


def _document_intent_call(query: str) -> dict | None:
    """Preserve explicit quoted content and JSON rows that Needle can misparse.

    Only complete, affirmative creation commands match. Free-form requests
    continue through Needle; this parser does not guess missing content.
    """
    quoted = r'''(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')'''

    def unquote(value: str) -> str:
        if value.startswith('"'):
            try:
                return json.loads(value)
            except ValueError:
                pass
        return value[1:-1]

    note_prefix = (
        r"(?:create (?:a )?note(?: in notepad)? (?:titled|called)|"
        r"buat catatan(?: di notepad)? (?:dengan judul|berjudul))"
    )
    google_prefix = (
        r"(?:create (?:a )?google docs document (?:titled|called)|"
        r"buat dokumen (?:di )?google docs (?:dengan judul|berjudul))"
    )
    for name, prefix, suffix in (
        ("create_note", note_prefix, r"(?: in notepad)?"),
        ("create_google_doc", google_prefix, ""),
    ):
        match = re.fullmatch(
            rf"{prefix}\s+(?P<title>{quoted})\s+(?:with content|dan isi|dengan isi)\s+"
            rf"(?P<content>{quoted}){suffix}\s*[.!]?",
            query.strip(), re.IGNORECASE | re.DOTALL,
        )
        if match:
            return {"name": name, "arguments": {
                "title": unquote(match["title"]), "content": unquote(match["content"])
            }}

    spreadsheet = re.fullmatch(
        rf"(?:create (?:an? )?(?:excel )?spreadsheet|buat (?:tabel|spreadsheet|file) excel)\s+"
        rf"(?:at|di)\s+(?P<path>{quoted})\s+(?:with rows|dengan (?:baris|data))\s+"
        r"(?P<rows>\[.*\])\s*[.]?",
        query.strip(), re.IGNORECASE | re.DOTALL,
    )
    if spreadsheet:
        # A quoted Windows path is not a JSON string: backslashes stay literal.
        path = spreadsheet["path"][1:-1]
        if Path(path).suffix.lower() == ".xlsx":
            rows = json.loads(spreadsheet["rows"])
            return {"name": "create_spreadsheet", "arguments": {"path": path, "rows": rows}}
    return None


def _known_file_reference_call(query: str) -> dict | None:
    """Extract a file target from a clear, single-action request.

    This is a narrow recovery path for requests such as ``read file robot
    report`` where Needle often recognizes the tool but marks the partial
    filename as ungrounded. The ordinary router still chooses and validates
    the action; this helper only preserves the user's explicit verb and
    target text for the bounded file-reference resolver.
    """
    match = re.fullmatch(
        r"\s*(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?"
        r"(?P<verb>read|summari[sz]e|delete|remove)\s+"
        r"(?:(?:the|a|an|my)\s+)?(?:(?:file|document)\s+)?"
        r"(?P<reference>.+?)"
        r"(?:\s+(?:to|for)\s+me)?\s*[.!?]?\s*",
        query,
        re.IGNORECASE,
    )
    if not match:
        return None
    reference = match.group("reference").strip().strip("\\\"'")
    reference = re.sub(r"\s+please$", "", reference, flags=re.IGNORECASE).strip()
    # Pronouns refer to conversational context, not a filename. run_ember
    # resolves them only against the file just read in this session; allowing
    # them through here would trigger a broad home-folder search for "it".
    if reference.casefold() in {
        "it", "this", "that", "file", "this file", "that file",
        "same file", "last one", "previous one",
    }:
        return None
    # Exact and directory-qualified paths retain the existing model-validation
    # flow. This recovery is only for human-readable partial filenames.
    if re.match(r"^[A-Za-z]:[\\/]|[/\\]", reference) or "/" in reference or "\\" in reference:
        return None
    if not re.search(r"[a-z0-9]{2,}", reference, re.IGNORECASE):
        return None
    action = match.group("verb").casefold()
    tool = "read_file" if action == "read" else (
        "summarize_file" if action.startswith("summari") else "delete_file"
    )
    return {"name": tool, "arguments": {"path": reference}}


_TASK_WEEKDAY_PATTERN = r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
_TASK_DATE_BASE_PATTERN = (
    r"(?:\d{4}-\d{2}-\d{2}|today|tomorrow|"
    rf"(?:next|this)\s+(?:{_TASK_WEEKDAY_PATTERN}|week|weekend|month)|"
    rf"{_TASK_WEEKDAY_PATTERN}|"
    r"in\s+(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:days?|weeks?|months?)|"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"\s+\d{1,2}(?:st|nd|rd|th)?(?:,\s*\d{4})?)"
)
_TASK_DATE_VALUE_PATTERN = (
    _TASK_DATE_BASE_PATTERN
    + r"(?:\s+(?:at\s+(?:noon|midnight|morning|afternoon|evening|"
    r"\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?))|morning|afternoon|evening))?"
)


def _known_intent_call(query: str) -> dict | None:
    """Handle explicit document commands and narrow OS phrases Needle confuses.

    Document commands must include their content; other shortcuts resolve
    read-only requests. General tool selection still goes through Needle.
    """
    document_call = _document_intent_call(query)
    if document_call:
        return document_call
    directory_listing_call = _known_directory_listing_call(query)
    if directory_listing_call:
        return directory_listing_call
    file_reference_call = _known_file_reference_call(query)
    if file_reference_call:
        return file_reference_call

    normalized = " ".join(query.lower().split())

    # A path plus an explicit "summarize" verb is already a complete,
    # unambiguous local-file request. Needle's small router model scores this
    # combination poorly (especially with spaces in the path), so preserve
    # the exact path for aliasing. Execution still requires model validation.
    # Handles both a quoted path ("...") and a bare absolute Windows path
    # (unambiguous on its own since it starts with a drive letter).
    summary_match = re.search(
        r"\b(?:summari[sz](?:e|ing|ed)?|summary|ringkas|rangkum)\b",
        query,
        re.IGNORECASE,
    )

    # Include legacy Word references so the reader can report the actual
    # format limitation without asking the model to regenerate a long path.
    _DOC_EXT = r"pdf|docx|doc|xlsx|pptx|txt|md|csv"

    quoted_path_match = re.search(
        rf'''["']([^"']+\.(?:{_DOC_EXT}))["']''',
        query,
        re.IGNORECASE,
    )

    bare_path_match = re.search(
        rf'([A-Za-z]:\\[^"\n]+?\.(?:{_DOC_EXT}))(?=\s|$|[.,!?])',
        query,
        re.IGNORECASE,
    )

    path_match = quoted_path_match or bare_path_match

    if summary_match and path_match:
        return {
            "name": "summarize_file",
            "arguments": {
                "path": path_match.group(1).strip()
            },
        }

    if re.search(r"\bbattery\b", normalized) and re.search(
        r"\b(level|percentage|percent|charge|charged|charging|status|power)\b",
        normalized,
    ):
        return {"name": "battery_status", "arguments": {}}

    if re.search(r"\b(show|list)\b.*\b(tasks?|to-?dos?)\b", normalized):
        return {"name": "list_tasks", "arguments": {"show_all": False}}

    add_task_match = re.search(
        r"\b(?:add|create|new|make)\b.*?\btask\b(?:\s+(?:titled|called|named)\s+|[:\s]+)(.+)"
        r"|\btask\s+(?:(?:titled|called|named)\s+|[:\s]+)(.+)"
        r"|\bremind\s+me\s+to\s+(.+)"
        r"|\bremember\s+to\s+(.+)",
        query.strip(),
        re.IGNORECASE,
    )
    if add_task_match:
        title = next(g for g in add_task_match.groups() if g is not None).strip()
        priority = "normal"
        priority_match = re.search(
            r"\bwith\s+priority\s+(high|normal|low)\b"
            r"|\bpriority[:\s]+(high|normal|low)\b",
            title,
            re.IGNORECASE,
        )
        if priority_match:
            priority = next(g for g in priority_match.groups() if g is not None).lower()
            title = re.sub(
                r"\s*(?:with\s+)?priority[:\s]+(?:high|normal|low)\b",
                "",
                title,
                flags=re.IGNORECASE,
            ).strip()
        due_date = ""
        due_match = re.search(
            rf"\s+\b(?:due(?:\s+on)?|by|on)\s+(?P<date>{_TASK_DATE_VALUE_PATTERN})"
            r"\s*[.!?]*$",
            title,
            re.IGNORECASE,
        )
        if due_match:
            due_date = due_match.group("date").strip()
            title = title[:due_match.start()].strip()
        title = re.sub(r"^to\s+", "", title, flags=re.IGNORECASE)
        if len(title) >= 2 and title[0] == title[-1] and title[0] in {"'", '"'}:
            title = title[1:-1]
        title = title.strip().rstrip(".!?").strip()
        if title:
            return {"name": "add_task", "arguments": {"title": title, "due_date": due_date, "priority": priority}}

    if re.search(
        r"\b(?:ram|memory)\b.*?\b(?:status|usage|used|available|free)\b"
        r"|\b(?:how\s+much\s+(?:ram|memory))\b"
        r"|\b(?:check|show|what'?s?)\b.*?\b(?:ram|memory)\b"
        r"|\b(?:ram|memory)\b.*?\bstatus\b",
        normalized,
    ) and not re.search(r"\b(?:installed|hardware|system\s+info|specs?)\b", normalized):
        return {"name": "ram_status", "arguments": {}}

    if re.search(r"\bcpu\s*(?:info|information|specs?)\b", normalized) and re.search(
        r"\b(?:uptime|system\s+uptime)\b", normalized
    ):
        return {"name": "cpu_info", "arguments": {}}
        # Fix: "volume up/down" → volume_up/volume_down dengan default steps
    if re.search(r"\bvolume\s+up\b|\bincrease\s+volume\b|\bturn\s+up\s+(?:the\s+)?volume\b", normalized):
        return {"name": "volume_up", "arguments": {"steps": 2}}
    if re.search(r"\bvolume\s+down\b|\bdecrease\s+volume\b|\bturn\s+down\s+(?:the\s+)?volume\b", normalized):
        return {"name": "volume_down", "arguments": {"steps": 2}}

    # Fix: "complete task N" / "mark task N done" → complete_task
    complete_match = re.search(
        r"\b(?:complete|finish|done|mark(?:\s+as)?(?:\s+done|\s+complete)?)\b.*?\btask\b"
        r"\s+(?:(?:number|no\.?)\s*|#\s*)?(\d+)"
        r"|\btask\b\s+(?:(?:number|no\.?)\s*|#\s*)?(\d+).*?\b(?:complete|finish|done)\b",
        normalized,
    )
    if complete_match:
        task_id = next(g for g in complete_match.groups() if g is not None)
        return {"name": "complete_task", "arguments": {"task_id": int(task_id)}}

    # Fix: "remove/delete task N" → remove_task
    remove_match = re.search(
        r"\b(?:remove|delete)\b.*?\btask\b\s+(?:(?:number|no\.?)\s*|#\s*)?(\d+)"
        r"|\btask\b\s+(?:(?:number|no\.?)\s*|#\s*)?(\d+).*?\b(?:remove|delete)\b",
        normalized,
    )
    if remove_match:
        task_id = next(g for g in remove_match.groups() if g is not None)
        return {"name": "remove_task", "arguments": {"task_id": int(task_id)}}

    # Fix: "delete file <path>" -> delete_file. Keep the supplied path
    # intact so relative paths can be resolved by the file operation layer.
    delete_match = re.search(
        r"\bdelete\s+file\s+([^\s].+?)\.(\w+)\s*$",
        query.strip(), re.IGNORECASE,
    )
    if delete_match:
        full_path = delete_match.group(1) + "." + delete_match.group(2)
        return {"name": "delete_file", "arguments": {"path": full_path}}

    # Fix: "show/check system uptime" → system_uptime (Needle routes to cpu_info)
    if re.search(r"\b(?:system\s+)?uptime\b|\bhow\s+long\b.*?\b(?:running|on|up)\b", normalized):
        return {"name": "system_uptime", "arguments": {}}

    # Fix: "find large/old/duplicate files" → correct find tool
    if re.search(r"\bfind\b.*\blarge\b.*\bfiles?\b", normalized):
        return {"name": "find_large_files", "arguments": {}}
    if re.search(r"\bfind\b.*\bold\b.*\bfiles?\b", normalized):
        return {"name": "find_old_files", "arguments": {}}
    if re.search(r"\bfind\b.*\bduplicate\b.*\bfiles?\b", normalized):
        return {"name": "find_duplicate_files", "arguments": {}}

    return None


def _execute_call(call: dict, tool_registry, confidence: float | None = None) -> dict:
    """Execute one Needle-compatible call and keep the CLI response shape."""
    exec_result = tool_registry.execute_tool(call["name"], call["arguments"])
    result = {
        "route": "tool_call",
        "tool": call["name"],
        "arguments": call["arguments"],
        "success": exec_result.success,
        "result": exec_result.result,
        "error": exec_result.error,
        "status": exec_result.status,
        "message": exec_result.message,
        "data": exec_result.data,
    }
    if confidence is not None:
        result["confidence"] = confidence
    return result




def _try_runtime_fact_route(query: str, tool_registry, *, diagnostics=None):
    """Use a narrowly scoped selector only for ambiguous backend-fact queries."""
    from emberos.runtime_routing import select_runtime_fact

    selection = select_runtime_fact(query)
    if diagnostics is not None:
        diagnostics["runtime_fact_selection"] = selection.get("attempts", {})
    tool_name = selection.get("tool")
    if not tool_name:
        return None
    call = {"name": tool_name, "arguments": {}}
    try:
        tool_registry.validate_arguments(tool_name, call["arguments"])
    except (TypeError, ValueError, KeyError):
        return None
    if diagnostics is not None:
        diagnostics["runtime_fact_selected"] = tool_name
    return _execute_call(call, tool_registry, confidence=selection.get("confidence"))


def _route_multi_step(calls: list[dict], tool_registry, *, confidence: float | None) -> dict:
    """Execute a batch of Needle-selected calls in order (multi-step mode only).

    No argument grounding (_known_intent_call, undo-target matching) applies
    here -- every tool needing it is excluded from MULTISTEP_MODE_ALLOWED by
    construction (see the comment on that constant).

    Stops at the first failed step. Every successful, undo-capable step is
    captured into one composite undo entry covering the whole chain, in
    reverse order -- see ToolRegistry.execute_tool_chain.
    """
    bad = next((c["name"] for c in calls if c.get("name") not in MULTISTEP_MODE_ALLOWED), None)
    if bad is not None:
        return {
            "route": "unresolved_tool_request",
            "needle_confidence": confidence,
            "reason": "multi_step_unsupported_tool",
            "response": (
                f"Multi-step mode doesn't support '{bad}' yet. "
                "Please ask for one action at a time, or drop that part of the request."
            ),
            "truncated": False,
        }
    results, composite = tool_registry.execute_tool_chain(calls)
    tool_registry.install_chain_undo(composite)
    return {
        "route": "multi_tool_call",
        "results": results,
        "calls": calls,
        "confidence": confidence,
        "chain_undo_available": composite is not None,
        "truncated": False,
    }


# ── Proven-confusion-pair guard ─────────────────────────────────────────────

# Explicit "set/change/turn [the/my] [speaker] volume to N" clause
_SET_VOLUME_CLAUSE_RE = re.compile(
    r"\b(?:set|change|turn)\b(?:\s+(?:the|my))?\s+(?:speaker\s+)?volume\s+to\s+(\d+)\b",
    re.IGNORECASE,
)

# Relative volume change words -- if present, this is not an absolute set
_RELATIVE_VOLUME_RE = re.compile(
    r"\b(?:up|down|increase|decrease|raise|lower|louder|quieter|softer|by)\b",
    re.IGNORECASE,
)


def _fix_set_volume_misroute(calls: list[dict], query: str) -> list[dict]:
    """Post-process Needle function_calls to fix proven confusion pair.

    Trigger: keyword 'set' appearing twice in compound queries
    (once in volume clause, once in display/other clause) causes Needle to
    misroute 'set volume to N' as volume_down{steps=N}.

    Guard triggers only if:
      1. Explicit clause 'set/change/turn volume to N' is present in query
      2. No relative change indicators ('up', 'down', 'by', etc.) are present
      3. A volume_down or volume_up call was produced with steps == N
    """
    if _RELATIVE_VOLUME_RE.search(query):
        return calls

    match = _SET_VOLUME_CLAUSE_RE.search(query)
    if not match:
        return calls

    target_level = int(match.group(1))
    fixed = []
    for call in calls:
        name = call.get("name")
        args = call.get("arguments", {})
        if name in ("volume_down", "volume_up") and args.get("steps") == target_level:
            fixed.append({"name": "set_volume", "arguments": {"level": target_level}})
        else:
            fixed.append(call)
    return fixed


def _known_absolute_volume_call(query: str) -> dict | None:
    """Extract the literal level from an explicit, absolute volume command."""
    if (_RELATIVE_VOLUME_RE.search(query)
            or re.search(r"\b(?:and|then|also|after\s+that)\b", query, re.IGNORECASE)):
        return None
    match = _SET_VOLUME_CLAUSE_RE.search(query)
    if not match:
        return None
    return {"name": "set_volume", "arguments": {"level": int(match.group(1))}}

# ── RAM-status confusion guard ───────────────────────────────────────────────

_MEMORY = r"(?:(?:system|physical) )?(?:ram|memory)"
_RAM_READ = re.compile(
    r"(?:(?:can|could|would) you )?(?:please )?"
    rf"(?:how much (?:free |available |used )?{_MEMORY} "
    r"(?:do (?:i|we) have(?: left)?|is (?:free|available|used|in use|left))"
    rf"|(?:check|show|read) (?:me )?(?:(?:my|the) )?(?:available |free )?{_MEMORY}(?: status| usage)?)"
    r"(?: on (?:this|my|the) (?:machine|computer|laptop|device))?(?: right now)?[?.!]*",
    re.I,
)

_RAM_STATUS_CLAUSE_RE = re.compile(
    r"\b(?:ram|memory|mem)\b.*?\b(?:status|usage|used|available|free|check|show)\b"
    r"|\b(?:how\s+much\s+(?:ram|memory))\b"
    r"|\b(?:check|show)\b.*?\b(?:ram|memory)\b",
    re.IGNORECASE,
)

_HARDWARE_PROFILE_RE = re.compile(
    r"\b(?:installed|total\s+ram|how\s+much\s+ram\s+(?:do\s+i\s+have|is\s+installed)|"
    r"hardware\s+(?:info|spec|profile)|system\s+info|specs?)\b",
    re.IGNORECASE,
)


def _fix_ram_status_misroute(calls: list[dict], query: str) -> list[dict]:
    if _HARDWARE_PROFILE_RE.search(query):
        return calls
    if not _RAM_STATUS_CLAUSE_RE.search(query):
        return calls
    fixed = []
    for call in calls:
        name = call.get("name")
        if name in ("get_system_info", "cpu_temperature"):
            fixed.append({"name": "ram_status", "arguments": {}})
        else:
            fixed.append(call)
    return fixed

_DELETE_WITHOUT_TARGET = re.compile(
    r"(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?"
    r"(?P<negation>(?:do\s+not|don['’]t|never)\s+)?(?:delete|remove)\s+"
    r"(?:(?:the|a|my)\s+)?file\s*[.!?]?", re.I
)

_NEGATED_TASK_ACTION = re.compile(
    r"^\s*(?:(?:please\s+)?(?:do\s+not|don['’]t|never)\s+"
    r"(?:add|create|make|remind|remember|complete|finish|mark|remove|delete)\b|"
    r"(?:i\s+)?(?:do\s+not|don['’]t)\s+want\s+(?:you\s+)?to\s+"
    r"(?:add|create|make|remind|remember|complete|finish|mark|remove|delete)\b)",
    re.IGNORECASE,
)

_TASK_CREATION_REQUEST = re.compile(
    r"\b(?:add|create|make|new)\b.*?\btask\b|"
    r"\b(?:remind\s+me\s+to|remember\s+to)\b",
    re.IGNORECASE,
)
_TASK_PRIORITY_DECLARATION = re.compile(
    r"\bwith\s+priority\s+(?P<with_priority>[a-z][a-z0-9-]*)\b|"
    r"\bpriority\s*:\s*(?P<colon_priority>[a-z][a-z0-9-]*)\b|"
    r"\bwith\s+(?P<reversed_priority>[a-z][a-z0-9-]*)\s+priority\b|"
    r"\bpriority\s+(?P<common_unsupported>urgent|critical|medium|asap|highest|lowest)\b",
    re.IGNORECASE,
)
_TASK_SUPPORTED_PRIORITY_TRAILER = re.compile(
    r"\s+(?:with\s+)?priority\s*[:\s]+(?:low|normal|high)\s*[.!?]*$",
    re.IGNORECASE,
)
_TASK_DATE_CLAUSE = re.compile(
    r"\b(?:due(?:\s+on)?|by|on)\s+(?P<date>[^.!?\n]+)", re.IGNORECASE
)
_TASK_AMBIGUOUS_DATE = re.compile(
    rf"\b(?:due(?:\s+on)?|by|on)\s+(?:{_TASK_DATE_VALUE_PATTERN})\s+or\s+"
    rf"(?:{_TASK_DATE_VALUE_PATTERN})\s*[.!?]*$",
    re.IGNORECASE,
)
_TASK_UNCLEAR_DATE_START = re.compile(
    r"^(?:sometime\b|some\s+time\b|someday\b|at\s+some\s+point\b|"
    r"maybe\b|around\b|soon\b|later\b|eventually\b|next\s+quarter\b|"
    r"in\s+the\s+near\s+future\b)",
    re.IGNORECASE,
)


def _task_slot_clarification(query: str) -> dict | None:
    """Reject task slot values we cannot safely preserve or interpret."""
    if not _TASK_CREATION_REQUEST.search(query):
        return None
    # Metadata words inside a quoted task title are content, not task slots.
    unquoted = re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", " ", query)

    priority_match = _TASK_PRIORITY_DECLARATION.search(unquoted)
    if priority_match:
        priority = next(group for group in priority_match.groups() if group is not None).lower()
        if priority not in {"low", "normal", "high"}:
            return {
                "reason": "unsupported_task_priority",
                "response": "Task priority must be low, normal, or high. Which priority should I use?",
            }

    date_scan = _TASK_SUPPORTED_PRIORITY_TRAILER.sub("", unquoted)
    if _TASK_AMBIGUOUS_DATE.search(date_scan):
        return {
            "reason": "ambiguous_task_date",
            "response": "Which of those dates should I use for the task?",
        }

    date_match = _TASK_DATE_CLAUSE.search(date_scan)
    if date_match:
        date_text = date_match.group("date").strip()
        date_text = re.sub(r"\s+with\s+priority\s+[a-z][a-z-]*\b.*$", "", date_text, flags=re.I)
        if _TASK_UNCLEAR_DATE_START.search(date_text):
            return {
                "reason": "unsupported_task_date",
                "response": "I couldn't identify a specific due date. What date should I use?",
            }
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_text):
            try:
                date.fromisoformat(date_text)
            except ValueError:
                return {
                    "reason": "invalid_task_date",
                    "response": "That date is not valid. What due date should I use?",
                }
        if re.fullmatch(r"\d{1,2}/\d{1,2}(?:/\d{2,4})?", date_text):
            return {
                "reason": "ambiguous_task_date",
                "response": "That numeric date can mean more than one calendar date. Please use YYYY-MM-DD or spell out the date.",
            }
    return None


_TASK_ID_MUTATION_REQUEST = re.compile(
    r"^\s*(?:(?:please|can\s+you|could\s+you|would\s+you)\s+)?(?:please\s+)?"
    r"(?P<verb>complete|finish|mark|remove|delete)\b(?P<gap>.*?)"
    r"\b(?<![./\\])tasks?\b(?![/\\]|\.[a-z0-9])",
    re.IGNORECASE,
)
_TASK_PRONOUN_MUTATION_REQUEST = re.compile(
    r"^\s*(?:(?:please|can\s+you|could\s+you|would\s+you)\s+)?(?:please\s+)?"
    r"(?:(?:complete|finish)\s+(?:it|that\s+one|the\s+one(?:\s+we\s+discussed)?)|"
    r"mark\s+(?:it|that\s+one)\s+(?:as\s+)?(?:done|complete))\b",
    re.IGNORECASE,
)
_TASK_ID_REFERENCE = re.compile(
    r"\btask\s+(?:(?:number|no\.?)\s*)?(?:#\s*)?(\d+)\b|\b#\s*(\d+)\b",
    re.IGNORECASE,
)
_ADDITIONAL_TASK_ID = re.compile(
    r"\b(?:or|and)\s+(?:(?:task|number|no\.?)\s*)?(?:#\s*)?\d+\b",
    re.IGNORECASE,
)


def _task_id_clarification(query: str) -> dict | None:
    """Require one explicit task ID for complete/remove task commands."""
    action = _TASK_ID_MUTATION_REQUEST.search(query)
    if not action:
        if _TASK_PRONOUN_MUTATION_REQUEST.search(query):
            return {
                "reason": "missing_task_id",
                "response": "Please provide one task ID so I know which task to update.",
            }
        return None
    if (action.group("verb").casefold() in {"remove", "delete"}
            and re.search(r"\bfile\b", action.group("gap"), re.IGNORECASE)):
        return None
    if (action.group("verb").casefold() in {"remove", "delete"}
            and re.search(r"\b(?:all|every|completed)\b", query, re.IGNORECASE)):
        return None

    ids = [value for match in _TASK_ID_REFERENCE.finditer(query)
           for value in match.groups() if value]
    if len(ids) > 1 or _ADDITIONAL_TASK_ID.search(query):
        return {
            "reason": "ambiguous_task_id",
            "response": "I found more than one task ID. Which single task should I update?",
        }
    if not ids:
        return {
            "reason": "missing_task_id",
            "response": "Please provide one task ID so I know which task to update.",
        }
    return None


_NUMERIC_LEVEL_VALUE = (
    r"(?P<number>negative\s+\d+(?:\.\d+)?|[+-]?\d+(?:\.\d+)?)"
    r"(?:\s*(?P<unit>%|[a-z][a-z0-9/-]*))?(?=\s|[.!?,]|$)"
)
_ABSOLUTE_VOLUME_LEVEL = re.compile(
    rf"\b(?:set|change|turn)\b.*?\b(?:(?:speaker|audio)\s+)?volume\s+to\s+{_NUMERIC_LEVEL_VALUE}",
    re.IGNORECASE,
)
_ABSOLUTE_BRIGHTNESS_LEVEL = re.compile(
    rf"\b(?:set|change|turn|adjust)\b.*?\b(?:(?:screen|display|monitor)\s+)?brightness\s+to\s+{_NUMERIC_LEVEL_VALUE}",
    re.IGNORECASE,
)


def _numeric_level_clarification(query: str) -> dict | None:
    """Prevent unit or range mistakes for absolute volume/brightness values."""
    requests = (
        (_ABSOLUTE_VOLUME_LEVEL, "volume", "unsupported_audio_unit"),
        (_ABSOLUTE_BRIGHTNESS_LEVEL, "brightness", "unsupported_brightness_unit"),
    )
    for pattern, control, unit_reason in requests:
        for match in pattern.finditer(query):
            raw_number = match.group("number").strip().casefold()
            numeric_text = raw_number.split()[-1] if raw_number.startswith("negative ") else raw_number
            unit = (match.group("unit") or "").casefold()
            if unit in {"for", "on", "now", "please", "and", "then", "to"}:
                unit = ""
            if unit not in {"", "%", "percent", "percentage"}:
                return {
                    "reason": unit_reason,
                    "response": f"{control.capitalize()} must be given as a percentage from 0 to 100. What percentage should I use?",
                }
            if "." in numeric_text:
                return {
                    "reason": "unsupported_numeric_precision",
                    "response": f"{control.capitalize()} must be a whole percentage from 0 to 100. What integer value should I use?",
                }
            value = -int(numeric_text) if raw_number.startswith("negative ") else int(numeric_text)
            if not 0 <= value <= 100:
                return {
                    "reason": "out_of_range_level",
                    "response": f"{control.capitalize()} must be between 0 and 100 percent. What value should I use?",
                }
    return None


def route_and_execute(query: str, tool_registry, *, diagnostics: dict | None = None,
                       multi_step_mode: bool = False):
    """
    Route query lewat Needle. Kalau match & confident -> eksekusi beneran
    lewat ToolRegistry asli EmberOS. Kalau tidak ada tool yang cocok ->
    kembalikan respons OS-agent yang aman tanpa generasi LLM.

    tool_registry: instance dari emberos.tools.ToolRegistry (real EmberOS)
    multi_step_mode: opt-in flag, default False. False = original,
    single-action-only behavior, byte-for-byte unchanged. True = a confident,
    allowlisted multi-call request runs as a chain instead of being rejected.
    Every existing caller (benchmarks, evaluators) doesn't pass this, so
    nothing about them changes.
    """
    missing_target = _DELETE_WITHOUT_TARGET.fullmatch(query.strip())
    if missing_target:
        if missing_target["negation"]:
            return {"route": "no_action", "reason": "negated_request", "response": "No action taken."}
        return {"route": "unresolved_tool_request", "status": "unresolved_reference",
                "response": "Which file would you like to delete? Please give its name or path."}
    if _NEGATED_TASK_ACTION.search(query):
        return {"route": "no_action", "reason": "negated_request", "response": "No action taken."}
    task_id_clarification = _task_id_clarification(query)
    if task_id_clarification:
        return {
            "route": "unresolved_tool_request",
            "status": "clarification_required",
            "reason": task_id_clarification["reason"],
            "response": task_id_clarification["response"],
            "truncated": False,
        }
    task_clarification = _task_slot_clarification(query)
    if task_clarification:
        return {
            "route": "unresolved_tool_request",
            "status": "clarification_required",
            "reason": task_clarification["reason"],
            "response": task_clarification["response"],
            "truncated": False,
        }
    numeric_clarification = _numeric_level_clarification(query)
    if numeric_clarification:
        return {
            "route": "unresolved_tool_request",
            "status": "clarification_required",
            "reason": numeric_clarification["reason"],
            "response": numeric_clarification["response"],
            "truncated": False,
        }
    comparison = compare_if_requested(query, tool_registry)
    if comparison is not None:
        return comparison
    multi_agent = orchestrate_if_requested(query, tool_registry)
    if multi_agent is not None:
        return multi_agent
    directory_listing_call = _known_directory_listing_call(query)
    if directory_listing_call:
        try:
            tool_registry.validate_arguments(
                directory_listing_call["name"], directory_listing_call["arguments"]
            )
        except (TypeError, ValueError):
            pass
        else:
            if diagnostics is not None:
                diagnostics["deterministic_read_only_route"] = "list_dir"
            return _execute_call(directory_listing_call, tool_registry)

    history_help = ("I couldn't reliably interpret this conversation-history request. "
                    "Use /memory to view recent conversations, or /memory search <topic> "
                    "to search saved messages.")
    if getattr(tool_registry, "memory", None) is None:
        history_help = ("Conversation history is disabled or unavailable. "
                        "No live system action was taken for this history request.")
    from emberos.history_routing import explicit_history_arguments, select_history

    try:
        history_args = explicit_history_arguments(query)
    except ValueError as exc:
        if str(exc) == "negated_request":
            return {"route": "no_action", "reason": "negated_request",
                    "response": "No action taken.", "truncated": False}
        return {"route": "unresolved_tool_request", "reason": "uncertain_history_request",
                "response": history_help, "truncated": False}
    if history_args is not None:
        if getattr(tool_registry, "memory", None) is None:
            return {"route": "unresolved_tool_request", "reason": "memory_unavailable",
                    "response": history_help, "truncated": False}
        if diagnostics is not None:
            diagnostics["deterministic_read_only_route"] = "search_conversation_history"
        return _execute_call({"name": "search_conversation_history", "arguments": history_args},
                             tool_registry)

    known_file_reference_call = _known_file_reference_call(query)
    if _RAM_READ.fullmatch(" ".join(query.split())):
        if diagnostics is not None:
            diagnostics["deterministic_read_only_route"] = "ram_status"
        return _execute_call({"name": "ram_status", "arguments": {}}, tool_registry)
    known_volume_call = _known_absolute_volume_call(query)
    known_call = known_file_reference_call or _known_intent_call(query)
    history_requested = False
    # Intent separation must not disappear when history storage is disabled.
    selected = select_history(query)
    if diagnostics is not None:
        diagnostics["history_selection"] = {"model_input": query, "raw_model_result": selected}
    validation = selected.get("validation") or {}
    proposals = selected.get("function_calls") or []
    # The small view may propose live-data tools, but is never allowed to
    # execute them. A history choice only prevents conflicting live actions;
    # the main model must still select the tool and supply its arguments.
    history_proposed = any(call.get("name") == "search_conversation_history" for call in proposals)
    if history_proposed:
        if validation.get("negation"):
            return {"route": "no_action", "needle_confidence": selected.get("confidence"),
                    "response": "No action taken.", "reason": "negated_request", "truncated": False}
        runtime_response = _try_runtime_fact_route(
            query, tool_registry, diagnostics=diagnostics
        )
        if runtime_response is not None:
            return runtime_response
        confidence = selected.get("confidence")
        if (selected.get("success") is not True or selected.get("error")
                or validation.get("ungrounded") or len(proposals) != 1
                or proposals[0].get("arguments") != {}
                or confidence is None or confidence < CONFIDENCE_THRESHOLD):
            if not validation.get("ungrounded"):
                runtime_response = _try_runtime_fact_route(
                    query, tool_registry, diagnostics=diagnostics
                )
                if runtime_response is not None:
                    return runtime_response
            return {"route": "unresolved_tool_request", "needle_confidence": confidence,
                    "response": history_help,
                    "reason": "uncertain_history_request", "truncated": False}
        history_requested = True

    model_query = query
    path_alias = None
    if known_call and known_call["name"] == "summarize_file":
        original_path = known_call["arguments"]["path"]
        alias = "document" + Path(original_path).suffix.lower()
        # Keep long OS paths outside the small router's generation context.
        # This substitutes only the supplied file reference; the surrounding
        # request, including negation, remains unchanged for model selection.
        if original_path in query and alias not in query.replace(original_path, "", 1):
            model_query = query.replace(original_path, alias, 1)
            path_alias = alias
    needle_agent.reset()
    result = needle_agent.complete(model_query)
    if diagnostics is not None:
        diagnostics.update(model_input=model_query, raw_model_result=result)

    def unresolved(message, reason):
        return {"route": "unresolved_tool_request", "needle_confidence": result.get("confidence"),
                "response": message, "reason": reason, "truncated": False}

    if result.get("success") is False or result.get("error"):
        return unresolved("I couldn't finish interpreting that request. Please try again.", "model_error")
    validation = result.get("validation") or {}
    if validation.get("negation"):
        return {"route": "no_action", "needle_confidence": result.get("confidence"),
                "response": "No action taken.", "reason": "negated_request", "truncated": False}
    if validation.get("ungrounded"):
        model_calls = result.get("function_calls") or []
        if (known_volume_call and len(model_calls) == 1
                and model_calls[0].get("name") in {"set_volume", "volume_up", "volume_down"}):
            try:
                tool_registry.validate_arguments(
                    known_volume_call["name"], known_volume_call["arguments"]
                )
                return _execute_call(
                    known_volume_call, tool_registry, confidence=result.get("confidence")
                )
            except (TypeError, ValueError):
                pass
        if (known_call and known_call["name"] in {"add_task", "complete_task", "remove_task"}
                and len(model_calls) == 1
                and model_calls[0].get("name") == known_call["name"]):
            try:
                tool_registry.validate_arguments(known_call["name"], known_call["arguments"])
                return _execute_call(known_call, tool_registry, confidence=result.get("confidence"))
            except (TypeError, ValueError):
                pass
        file_tools = {"read_file", "summarize_file", "delete_file"}
        ungrounded_fields = validation.get("ungrounded") or []
        only_file_path_ungrounded = bool(ungrounded_fields) and all(
            str(field).casefold().rsplit(".", 1)[-1] in {"path", "file_path"}
            for field in ungrounded_fields
        )
        if (known_file_reference_call and known_file_reference_call["name"] in file_tools
                and only_file_path_ungrounded
                and (not model_calls or (
                    len(model_calls) == 1
                    and model_calls[0].get("name") == known_file_reference_call["name"]
                ))):
            try:
                tool_registry.validate_arguments(
                    known_file_reference_call["name"], known_file_reference_call["arguments"]
                )
                return _execute_call(
                    known_file_reference_call, tool_registry,
                    confidence=result.get("confidence"),
                )
            except (TypeError, ValueError):
                pass
        default_file_discovery = {
            "find_large_files",
            "find_old_files",
            "find_duplicate_files",
        }
        # These read-only discovery tools have complete safe defaults. If the
        # model selected the same tool but marked optional/default arguments as
        # ungrounded, keep the explicit intent guard authoritative.
        if (known_call
                and known_call["name"] in default_file_discovery
                and len(model_calls) == 1
                and model_calls[0].get("name") == known_call["name"]):
            try:
                tool_registry.validate_arguments(known_call["name"], known_call["arguments"])
                return _execute_call(known_call, tool_registry, confidence=result.get("confidence"))
            except (TypeError, ValueError):
                pass
        return unresolved("I couldn't reliably determine the tool arguments from your message. Please state the target and values explicitly.",
                          "ungrounded_arguments")

    calls = result.get("function_calls") or []
    if (known_volume_call and len(calls) == 1
            and calls[0].get("name") in {"set_volume", "volume_up", "volume_down"}):
        calls = [known_volume_call]
    else:
        calls = _fix_set_volume_misroute(calls, query)
    calls = _fix_ram_status_misroute(calls, query)
    if not history_requested and (
            not calls
            or calls[0].get("name") in {
                "get_system_info", "cpu_info", "get_active_window", "get_volume",
                "running_processes", "cpu_temperature",
            }):
        runtime_response = _try_runtime_fact_route(
            query, tool_registry, diagnostics=diagnostics
        )
        if runtime_response is not None:
            return runtime_response
    if (not history_requested and len(calls) == 1
            and calls[0].get("name") == "cpu_temperature"):
        from emberos.runtime_routing import confirm_cpu_temperature_request

        confirmation = confirm_cpu_temperature_request(query)
        if diagnostics is not None:
            diagnostics["cpu_temperature_intent_check"] = confirmation["result"]
        if not confirmation["selected"]:
            return unresolved(
                "I couldn't confirm that you are asking about CPU temperature. Please name the temperature or overheating check.",
                "uncertain_cpu_temperature_request",
            )
    if history_requested and (len(calls) != 1 or calls[0].get("name") != "search_conversation_history"):
        return unresolved(history_help, "conflicting_history_route")
    if len(calls) > 1 and not multi_step_mode:
        return unresolved("This request needs multiple actions. Please ask for one action at a time for now.", "multiple_actions")
    has_match = bool(calls)
    confident = (
        result["confidence"] is not None
        and result["confidence"] >= CONFIDENCE_THRESHOLD
    )

    if has_match and not confident:
        if (known_call and known_call["name"] == "summarize_file"
                and Path(known_call["arguments"]["path"]).suffix.lower() == ".doc"
                and path_alias and calls[0].get("name") == "summarize_file"
                and calls[0].get("arguments") == {"path": path_alias}):
            from use_cases.file_analysis import legacy_word_unavailable
            return unresolved(str(legacy_word_unavailable(known_call["arguments"]["path"])),
                              "unsupported_document_format")
        # Kalau known_call ada dan Needle pilih tool yang sama, trust known_call.
        if known_call and calls[0].get("name") == known_call.get("name"):
            try:
                tool_registry.validate_arguments(known_call["name"], known_call["arguments"])
                return _execute_call(known_call, tool_registry, confidence=result["confidence"])
            except (TypeError, ValueError):
                pass
        if known_volume_call and calls[0].get("name") == "set_volume":
            try:
                tool_registry.validate_arguments(
                    known_volume_call["name"], known_volume_call["arguments"]
                )
                return _execute_call(
                    known_volume_call, tool_registry, confidence=result["confidence"]
                )
            except (TypeError, ValueError):
                pass
        return {
            "route": "unresolved_tool_request",
            "needle_confidence": result["confidence"],
            "needle_reasoning": result.get("reasoning"),
            "reason": "low_confidence",
            "response": (
                "I couldn't reliably identify the right system action. "
                "Please rephrase the request with the device feature or folder name."
            ),
            "truncated": False,
        }

    if not has_match:
        if known_call:
            if known_file_reference_call:
                try:
                    tool_registry.validate_arguments(
                        known_file_reference_call["name"], known_file_reference_call["arguments"]
                    )
                    return _execute_call(
                        known_file_reference_call, tool_registry,
                        confidence=result.get("confidence"),
                    )
                except (TypeError, ValueError):
                    pass
            reasoning = (result.get("reasoning") or "").lower()
            model_err = (result.get("error") or "").lower()
            # Rescue kalau Needle gagal karena alasan teknis (parameter parsing error,
            # token budget habis) ATAU karena salah reasoning tentang required params --
            # bukan kalau Needle beneran tau gak ada tool yang cocok.
            should_rescue = (
                "token budget" in model_err
                or "missing required parameter" in reasoning
                or "no tool" in reasoning
                or (known_call["name"] in {"complete_task", "remove_task"}
                    and "task_id" in reasoning)
            )
            if should_rescue:
                try:
                    tool_registry.validate_arguments(known_call["name"], known_call["arguments"])
                    return _execute_call(known_call, tool_registry, confidence=result["confidence"])
                except (TypeError, ValueError):
                    pass

        from smollm_fallback import run_fallback
        text, truncated = run_fallback(query)
        return {
            "route": "fallback_llm",
            "needle_confidence": result["confidence"],
            "needle_reasoning": result.get("reasoning"),
            "response": text,
            "truncated": truncated,
        }

    if len(calls) > 1:
        # multi_step_mode is guaranteed True here -- the mode-off case
        # already returned above, before this confidence check even ran.
        return _route_multi_step(calls, tool_registry, confidence=result["confidence"])

    call = calls[0]
    # Existing exact-content parsers may preserve quoted paths/JSON only after
    # the model selects the same tool and passes confidence/native validation.
    # They no longer bypass the model or manufacture confidence=1.0.
    if known_call and known_call["name"] == call.get("name"):
        if path_alias and call.get("arguments", {}).get("path") != path_alias:
            return unresolved("I couldn't match the selected document to your file. Please state the file path again.", "unmatched_file_reference")
        call = known_call
    elif known_volume_call and call.get("name") == "set_volume":
        call = known_volume_call
    try:
        tool_registry.validate_arguments(call.get("name"), call.get("arguments"))
    except (TypeError, ValueError) as exc:
        return unresolved(f"I need valid tool arguments before I can continue: {exc}", "invalid_arguments")
    if call["name"] == "undo_last_action":
        # Argument grounding only, after Needle has selected one confident,
        # affirmative undo call. This cannot turn a refusal or another tool
        # into undo. Preserve an explicitly supplied enum value just as the
        # document path above is preserved, without matching undo synonyms.
        allowed = tool_registry.get_tool("undo_last_action").parameters["target"]["enum"]
        words = set(re.findall(r"\b\w+\b", query.casefold()))
        targets = [value for value in allowed if value and value in words]
        target = call["arguments"].get("target", "")
        if len(targets) > 1:
            return unresolved("Undo can restore only one last action. Please name a single target.", "ambiguous_undo_target")
        if target and targets != [target]:
            return unresolved("I couldn't match the undo target to your request. Please name the target explicitly.", "ungrounded_undo_target")
        if targets:
            call = {**call, "arguments": {**call["arguments"], "target": targets[0]}}
    return _execute_call(call, tool_registry, confidence=result["confidence"])
