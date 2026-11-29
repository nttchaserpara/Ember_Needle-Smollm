"""Local presentation fixture with simulated tabs and a disposable Desktop."""

import re
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from emberos.demo_settings import DemoSettings, LaptopSettings, settings_reply
from emberos.undo import UndoManager
from use_cases.system_queries import get_ram_status


# Browser, title, days since last visit, pinned.
TABS = (
    ("Chrome", "Project dashboard", 0, True),
    ("Chrome", "Last week's webinar", 7, False),
    ("Firefox", "Meeting agenda", 1, False),
    ("Firefox", "Past event registration", 5, False),
    ("Edge", "Research notebook", 8, True),
    ("Edge", "Old train timetable", 4, False),
)
DOCUMENTS = {
    "scan-01.txt": "Receipt for the team lunch. Amount paid: $24.00.",
    "scan-02.txt": "Meeting agenda: review the prototype and agree on next steps.",
    "download.txt": "Train itinerary: Taipei to Hsinchu, departure at 09:15.",
    "export.txt": "Receipt for the projector cable. Amount paid: $12.50.",
}


def topic(body):
    for word, folder in (("receipt", "Expenses"), ("agenda", "Meetings"), ("itinerary", "Travel")):
        if word in body.casefold():
            return folder
    return None


class MentorDemo:
    mentor_demo = True
    multistep_enabled = False

    def __init__(self, auth_token, rate_limiter, *, live_settings=False):
        self.auth_token = auth_token
        self.rate_limiter = rate_limiter
        self.live_settings = live_settings
        self.settings = LaptopSettings() if live_settings else DemoSettings()
        self.setting_contexts = {}
        self.settings_undo = defaultdict(UndoManager)
        self.workspace = TemporaryDirectory(prefix="ember-mentor-")
        self.desktop = Path(self.workspace.name) / "Desktop"
        self.desktop.mkdir()
        for name, body in DOCUMENTS.items():
            (self.desktop / name).write_text(body, encoding="utf-8")
        self.tabs = list(TABS)
        self.pending = set()
        self.last_changes = []

    def moves(self):
        moves = []
        for name in DOCUMENTS:
            source = self.desktop / name
            if not source.is_file() or source.is_symlink():
                continue
            group = topic(source.read_text(encoding="utf-8"))
            if group:
                target = self.desktop / group / name
                if not target.parent.is_symlink() and not target.exists() and not target.is_symlink():
                    moves.append((source, target))
        return moves

    def answer(self, message, session):
        query = " ".join(message.casefold().strip(" .?!").split())
        undo = self.settings_undo[session]
        if query in {"undo", "undo that", "undo it", "undo the last change", "put it back",
                     "change it back", "revert that"}:
            self.pending.discard(session)
            return str(undo.undo())
        answer = settings_reply(self.settings, query, session, self.setting_contexts, undo)
        if answer is not None:
            self.pending.discard(session)
            return answer
        self.setting_contexts.pop(session, None)
        stale = [tab for tab in self.tabs if tab[2] >= 3 and not tab[3]]
        if query in {"yes", "go ahead", "apply it", "yes please", "do it"}:
            if session not in self.pending:
                return "There is no cleanup waiting for confirmation."
            self.pending.clear()
            undo.entry = None
            undo.reason = "The last action was a Desktop cleanup. Settings undo only restores laptop settings."
            changes = []
            for source, target in self.moves():
                target.parent.mkdir(exist_ok=True)
                source.rename(target)
                changes.append(f"Moved {source.name} to {target.parent.name}.")
            for tab in stale:
                self.tabs.remove(tab)
                changes.append(f"Closed {tab[1]} in {tab[0]}.")
            self.last_changes = changes
            return "\n".join(changes) or "Everything is already in place."

        if query in {"no", "cancel", "leave it"}:
            self.pending.discard(session)
            return "Okay, I'll leave everything as it is."

        if query in {"fix my computer", "fix my laptop", "clean up my laptop",
                     "tidy up my computer", "what would you clean up"}:
            moves = self.moves()
            if not stale and not moves:
                return "The Desktop is organized and there are no inactive, unpinned tabs left to close."
            self.pending.add(session)
            return (f"I found {len(stale)} unpinned tabs last used at least three days ago "
                    f"and {len(moves)} loose documents I can group by content. "
                    "Shall I close those tabs and organize the Desktop?")

        if re.search(r"\b(changed|changes|moved|closed)\b", query):
            return "\n".join(self.last_changes) or "No cleanup has been applied yet."
        if re.search(r"\b(tabs|browsers)\b", query):
            return "\n".join(f"{browser} · {title} ({days} days ago{', pinned' if pinned else ''})"
                             for browser, title, days, pinned in self.tabs)
        if re.search(r"\b(receipts?|expenses?|agenda|meeting|itinerary|desktop|files)\b", query):
            group = None
            if re.search(r"\b(receipts?|expenses?)\b", query):
                group = "Expenses"
            elif "agenda" in query or "meeting" in query:
                group = "Meetings"
            elif "itinerary" in query:
                group = "Travel"
            lines = []
            for path in sorted(self.desktop.rglob("*.txt")):
                if path.name not in DOCUMENTS or not path.resolve().is_relative_to(self.desktop):
                    continue
                body = path.read_text(encoding="utf-8")
                if group is None or topic(body) == group:
                    line = str(path.relative_to(self.desktop))
                    lines.append(f"{line} — {body}" if group else line)
            return "\n".join(lines) or "I couldn't find matching documents on the demo Desktop."
        if re.search(r"\b(memory|ram)\b", query):
            return get_ram_status()
        return ("I can adjust screen brightness and speaker volume, mute or unmute the speakers, "
                "tidy the demo Desktop, check tabs, find documents, or read available RAM.")
