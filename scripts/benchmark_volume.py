"""Guard the one live volume change in the Linux routing benchmark."""

import json
import os
import re
import shutil
import subprocess


class Unavailable(Exception):
    """The current mixer cannot support a verifiably reversible benchmark."""


def command(*args):
    return subprocess.run(args, check=True, timeout=5, capture_output=True, text=True,
                          env={**os.environ, "LC_ALL": "C"}).stdout


class VolumeTrial:
    def __init__(self, journal=None):
        self.journal = journal
        self.pulse = bool(shutil.which("pactl"))
        self.sink = command("pactl", "get-default-sink").strip() if self.pulse else "Master"
        self.before = self.read()
        levels = self.before["levels"]
        if len(set(levels)) != 1 or len(set(self.before["mute"])) > 1:
            raise Unavailable("Channel levels or mute switches differ")
        level = self.before["percent"]
        if not 0 <= level <= 100:
            raise Unavailable("Volume is outside the reversible percentage range")
        self.target = level - 1 if level else 1
        self.record = {"backend": "pactl" if self.pulse else "amixer", "endpoint": self.sink,
                       "before": self.before, "target_percent": self.target,
                       "write_attempted": False, "restored": None}

    def read(self):
        if self.pulse:
            sinks = json.loads(command("pactl", "-f", "json", "list", "sinks"))
            sink = next((s for s in sinks if s["name"] == self.sink), None)
            if not sink or sink["name"] == "auto_null" or "null-sink" in sink.get("driver", ""):
                raise Unavailable("No live PulseAudio output")
            volume = sink["volume"]
            if not volume or type(sink.get("mute")) is not bool:
                raise Unavailable("Cannot read playback levels or mute state")
            return {"channels": list(volume), "levels": [v["value"] for v in volume.values()],
                    "percent": int(next(iter(volume.values()))["value_percent"].rstrip("%")),
                    "mute": [sink["mute"]]}
        output = command("amixer", "get", self.sink)
        if re.search(r"Capabilities:.*\b(?:cvolume|cswitch)\b", output):
            raise Unavailable("Master has capture controls that the setter might also change")
        limits = re.search(r"Limits: Playback (\d+) - (\d+)", output)
        rows = re.findall(r"^\s*([^:\n]+): Playback (\d+) \[(\d+)%\](.*)$", output, re.M)
        if not limits or not rows or int(limits[2]) - int(limits[1]) < 100:
            raise Unavailable("No fine-grained ALSA playback control")
        switches = [re.search(r"\[(on|off)\]", rest) for _, _, _, rest in rows]
        if "pswitch" in output and not all(switches):
            raise Unavailable("Cannot read all playback mute switches")
        return {"channels": [r[0].strip() for r in rows], "levels": [int(r[1]) for r in rows],
                "percent": int(rows[0][2]), "mute": [s[1] == "off" for s in switches if s]}

    def restore(self):
        before = self.before
        state = self.read()
        if state == before:
            return
        if state["channels"] != before["channels"]:
            raise RuntimeError("Mixer channel layout changed during the trial")
        if self.pulse:
            command("pactl", "set-sink-volume", self.sink, *map(str, before["levels"]))
            if state["mute"] != before["mute"]:
                command("pactl", "set-sink-mute", self.sink, str(int(before["mute"][0])))
        else:
            args = ["amixer", "set", self.sink, "playback", str(before["levels"][0])]
            if state["mute"] != before["mute"]:
                args.append("mute" if before["mute"][0] else "unmute")
            command(*args)

    def run(self, execute):
        # Recheck after potentially slow routing, before handing control to the real tool.
        if self.pulse and command("pactl", "get-default-sink").strip() != self.sink:
            raise RuntimeError("Default audio endpoint changed before the trial")
        if self.read() != self.before:
            raise RuntimeError("Volume changed since preflight")
        if self.journal:
            temporary = self.journal.with_suffix(".partial")
            temporary.write_text(json.dumps(self.record))
            temporary.replace(self.journal)
        self.record["write_attempted"] = True
        try:
            result = execute()
            after = self.read()
            self.record.update(after=after, target_verified=(
                after["percent"] == self.target and after["channels"] == self.before["channels"]
                and len(set(after["levels"])) == 1 and after["mute"] == self.before["mute"]))
            return result
        finally:
            self.record["restored"] = False
            for _ in range(2):
                try:
                    self.restore()
                    self.record["final"] = self.read()
                    if self.record["final"] == self.before:
                        self.record["restored"] = True
                        if self.journal:
                            self.journal.unlink(missing_ok=True)
                        break
                except (OSError, ValueError, RuntimeError, Unavailable, subprocess.SubprocessError) as exc:
                    self.record["restore_error"] = str(exc)


def recover_volume(journal):
    """Recover the exact mixer state if an isolated worker died inside a write."""
    original = json.loads(journal.read_text())
    trial = VolumeTrial.__new__(VolumeTrial)
    trial.before = original["before"]
    trial.pulse = original["backend"] == "pactl"
    trial.sink = original["endpoint"]
    trial.restore()
    if trial.read() != trial.before:
        raise RuntimeError("Original mixer state could not be verified")
    journal.unlink()
    return original
