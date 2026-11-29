"""Bounded speaker and display controls for the mentor presentation."""

import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass

from emberos.outcomes import ToolOutput
from emberos.undo import UndoConflict, UndoEntry
from use_cases import system_queries


@dataclass
class DemoSettings:
    volume: int = 50
    brightness: int = 70
    muted: bool = False
    theme: str = "light"

    def describe(self):
        sound = "muted" if self.muted else "sound on"
        return f"Brightness {self.brightness}% · Volume {self.volume}% ({sound})"

    def answer(self, query):
        return settings_reply(self, query, "demo", {})

    def read(self, field):
        return getattr(self, field)

    def write(self, field, value):
        setattr(self, field, value)


class LaptopSettings:
    """Use the desktop adapters, including PipeWire on Linux desktops."""

    def __init__(self):
        self.wpctl = shutil.which("wpctl") if system_queries.IS_LINUX_DESKTOP else None
        self.gdbus = shutil.which("gdbus") if system_queries.IS_LINUX_DESKTOP else None
        self.gnome_brightness = None

    def _gnome_screen(self, level=None):
        method = "Get" if level is None else "Set"
        command = [self.gdbus, "call", "--session", "--dest", "org.gnome.SettingsDaemon.Power",
                   "--object-path", "/org/gnome/SettingsDaemon/Power", "--method",
                   "org.freedesktop.DBus.Properties." + method, "org.gnome.SettingsDaemon.Power.Screen",
                   "Brightness"]
        if level is not None:
            command.append(f"<int32 {level}>")
        return subprocess.run(command, check=True, capture_output=True, text=True, timeout=5).stdout.strip()

    def _screen_level(self):
        if self.gdbus and self.gnome_brightness is not False:
            try:
                match = re.fullmatch(r"\(<(?:int32 )?(\d+)>,\)", self._gnome_screen())
                if not match or int(match[1]) > 100:
                    raise ValueError("The desktop did not report a valid display brightness.")
                self.gnome_brightness = True
                return int(match[1])
            except (OSError, ValueError, subprocess.SubprocessError):
                if self.gnome_brightness:
                    raise ValueError("The desktop brightness control is unavailable.")
                self.gnome_brightness = False
        result = self._checked(system_queries.get_brightness())
        levels = {int(value) for value in re.findall(r"(\d+)%", result)}
        if len(levels) != 1:
            raise ValueError("The active displays do not report a single brightness level.")
        return levels.pop()

    def _pipewire(self, *args):
        result = subprocess.run([self.wpctl, *args], capture_output=True, text=True, timeout=5)
        if result.returncode:
            raise ValueError("PipeWire could not reach the default speaker.")
        return result.stdout.strip()

    @staticmethod
    def _checked(result):
        if not getattr(result, "success", True):
            raise ValueError(str(result))
        return str(result)

    def read(self, field):
        if field == "brightness":
            return self._screen_level()
        if field == "theme":
            if system_queries.IS_LINUX_DESKTOP:
                value = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
                                       check=True, capture_output=True, text=True, timeout=5).stdout.strip(" '\n")
                if value not in {"prefer-dark", "prefer-light", "default"}:
                    raise ValueError("The desktop returned an unknown color preference.")
                return value.removeprefix("prefer-")
            if sys.platform == "win32":
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
                    light, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return "light" if light else "dark"
            raise ValueError("Theme control is unavailable on this desktop.")
        if self.wpctl:
            result = self._pipewire("get-volume", "@DEFAULT_AUDIO_SINK@")
            match = re.fullmatch(r"Volume:\s*([0-9]+(?:\.[0-9]+)?)(\s+\[MUTED\])?", result, re.I)
            if not match:
                raise ValueError("PipeWire returned an unreadable speaker level.")
            return bool(match[2]) if field == "muted" else round(float(match[1]) * 100)
        result = self._checked(system_queries.get_volume())
        levels = [int(value) for value in re.findall(r"(\d+)%", result)]
        if len(set(levels)) != 1:
            raise ValueError(f"I couldn't read a single {field} level across the active outputs.")
        return "(muted)" in result.casefold() if field == "muted" else levels[0]

    def write(self, field, value):
        if field == "theme":
            if system_queries.IS_LINUX_DESKTOP:
                subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "color-scheme",
                                "default" if value == "default" else "prefer-" + value],
                               check=True, capture_output=True, text=True, timeout=5)
            else:
                self._checked(system_queries.set_dark_mode(value == "dark"))
        elif field == "brightness":
            if self.gnome_brightness is None:
                self._screen_level()
            if self.gnome_brightness:
                self._gnome_screen(value)
            else:
                self._checked(system_queries.set_brightness(value))
        elif self.wpctl:
            if field == "muted":
                self._pipewire("set-mute", "@DEFAULT_AUDIO_SINK@", str(int(value)))
            else:
                self._pipewire("set-volume", "@DEFAULT_AUDIO_SINK@", f"{value}%")
        elif field == "volume":
            self._checked(system_queries.set_volume(value))
        elif self.read("muted") != value:
            self._checked(system_queries.mute_volume())


_TARGET = (r"(?:(?:the|my) )?(screen brightness|display brightness|brightness|screen|display|"
           r"speaker volume|volume|speakers?|audio|sound|it)")
_LEVEL = r"(-?\d{1,3})(?:\s*(?:%|percent))?"


def _target(word, context):
    if word == "it":
        if not context:
            raise ValueError("Do you mean screen brightness or speaker volume?")
        return context
    return "brightness" if word in {"screen brightness", "display brightness", "brightness", "screen", "display"} else "volume"


def _command(clause, context):
    clause = re.sub(r"^(?:i'm about to (?:join a call|present|share my screen)|the room is dark|"
                    r"this room is dark|the screen is too bright|that's too loud)[,.]\s*", "", clause)
    clause = re.sub(r"^(?:(?:please|(?:can|could|would) (?:you|u))\s+)+", "", clause)
    clause = re.sub(r"[, ]+please$", "", clause)
    if clause in {"show my settings", "show my current settings", "check my settings"}:
        return ("all", "read", None)
    theme = re.fullmatch(r"(?:switch(?: the desktop)? to|use|enable|turn on) (dark|light) (?:mode|theme)", clause)
    if theme:
        return ("theme", "set", theme[1])
    if clause in {"check my theme", "what's my theme", "what theme am i using"}:
        return ("theme", "read", None)
    if re.fullmatch(r"(?:are (?:my|the) speakers|is (?:the )?(?:audio|sound)) muted", clause):
        return ("muted", "read", None)
    mute = re.fullmatch(r"(mute|silence|unmute)(?: (?:my |the )?(?:speakers?|sound|audio|volume|it|them))?"
                        r"(?: for (?:now|the meeting|my call))?", clause)
    if mute:
        return ("muted", "set", mute[1] != "unmute")
    read = re.fullmatch(r"(?:what(?:'s| is)|check|show|read) " + _TARGET + r"(?: set to| level)?", clause)
    if read:
        return (_target(read[1], context), "read", None)
    adjust = re.fullmatch(r"(set|turn|change|adjust|lower|raise|increase|decrease|bring|dim) " + _TARGET
                          + r"(?: (up|down))? (to|by) " + _LEVEL, clause)
    if adjust:
        field, amount = _target(adjust[2], context), int(adjust[5])
        if not 0 <= amount <= 100:
            raise ValueError("Choose a percentage from 0 to 100.")
        if adjust[4] == "to":
            return (field, "set", amount)
        if adjust[3] or adjust[1] in {"lower", "decrease", "dim", "raise", "increase"}:
            down = adjust[3] == "down" or adjust[1] in {"lower", "decrease", "dim"}
            return (field, "relative", -amount if down else amount)
        raise ValueError("Should I raise or lower that setting?")
    short = re.sub(r" (?:a little|a bit)$", "", clause)
    for pattern, sign in ((r"(?:lower|decrease|turn down) " + _TARGET, -1),
                          (r"(?:raise|increase|turn up) " + _TARGET, 1),
                          (r"turn " + _TARGET + r" down", -1), (r"turn " + _TARGET + r" up", 1)):
        match = re.fullmatch(pattern, short)
        if match:
            return (_target(match[1], context), "relative", sign * 10)
    for field, down, up in [
        ("brightness", r"dim (?:my |the )?(?:screen|display)|make (?:my |the )?(?:screen|display) dimmer|(?:my |the )?screen is too bright",
         r"brighten (?:my |the )?(?:screen|display)|make (?:my |the )?(?:screen|display) brighter|(?:my |the )?screen is too dim"),
        ("volume", r"make (?:the |my )?(?:speakers?|audio|sound) quieter|(?:that's|it's) too loud",
         r"make (?:the |my )?(?:speakers?|audio|sound) louder|(?:that's|it's) too quiet"),
    ]:
        if re.fullmatch(down, short):
            return (field, "relative", -10)
        if re.fullmatch(up, short):
            return (field, "relative", 10)
    return None


def _write_verified(device, field, target):
    device.write(field, target)
    actual = device.read(field)
    if actual != target and isinstance(device, LaptopSettings):
        for _ in range(3):
            time.sleep(0.12)
            actual = device.read(field)
            if actual == target:
                break
    if actual != target:
        raise ValueError(f"The requested {field} was {target}, but the device reports {actual}.")
    return actual


def _restore_settings(device, changes):
    for field, (_, expected) in changes.items():
        if device.read(field) != expected:
            raise UndoConflict(f"the {field} setting has changed since your request.")
    replies = []
    for field, (before, _) in reversed(changes.items()):
        _write_verified(device, field, before)
        if field == "muted":
            replies.append("The speakers are muted again." if before else "Sound is back on.")
        elif field == "theme":
            replies.append(f"The desktop theme is back to {before}.")
        else:
            replies.append(f"{field.capitalize()} is back to {before}%.")
    return ToolOutput(" ".join(replies))


def settings_reply(device, query, session, contexts, undo=None):
    """Parse all clauses before any writes. Read settings back after each action."""
    context = contexts.get(session)
    commands = []
    replies = []
    changes = {}
    try:
        for clause in re.split(r"\s+(?:and(?: then)?|then)\s+|\s*;\s*", query.replace("’", "'")):
            command = _command(clause.strip(" ,"), context)
            if command is None:
                return None
            field = command[0]
            context = None if field in {"all", "theme"} else "volume" if field == "muted" else field
            commands.extend([("brightness", "read", None), ("volume", "read", None), ("theme", "read", None)]
                            if field == "all" else [command])
        requested_write = any(action != "read" for _, action, _ in commands)
        if undo is not None and requested_write:
            undo.entry = None
            undo.reason = "There is no verified setting change to undo from that request."
        for field, action, target in commands:
            actual = device.read(field)
            if action == "relative":
                target = max(0, min(100, actual + target))
            if action != "read" and actual != target:
                before = changes.get(field, (actual, actual))[0]
                actual = _write_verified(device, field, target)
                if before == actual:
                    changes.pop(field, None)
                else:
                    changes[field] = (before, actual)
            if field == "theme":
                replies.append(f"The desktop color preference is {actual}.")
            elif field == "brightness":
                replies.append(f"The screen is at {actual}% brightness.")
            elif field == "muted":
                replies.append("The speakers are muted." if actual else "Sound is on.")
            else:
                suffix = " The speakers are muted." if device.read("muted") else " Sound is on."
                replies.append(f"Volume is at {actual}%." + suffix)
        contexts[session] = context
        if undo is not None and requested_write and not changes:
            undo.reason = "The last request left the settings unchanged. There is nothing to undo."
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        replies.append(str(exc))
    if changes and undo is not None:
        undo.entry = UndoEntry("change settings", lambda: _restore_settings(device, changes))
    return " ".join(replies)
