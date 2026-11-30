"""Unit tests for routing report accounting and reversible volume cleanup."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from benchmark_multi_agent import summarize
from benchmark_volume import VolumeTrial, recover_volume


class VolumeTests(unittest.TestCase):
    before = {"channels": ["Mono"], "levels": [55325], "percent": 84, "mute": [True]}
    after = {"channels": ["Mono"], "levels": [54395], "percent": 83, "mute": [True]}

    def test_restore_even_when_tool_raises(self):
        state = self.before
        def execute():
            nonlocal state
            state = self.after
            raise RuntimeError("Interrupted after setting level")

        def restore(trial):
            nonlocal state
            self.assertTrue(trial.journal.exists())
            state = trial.before

        with TemporaryDirectory() as tmp, patch("benchmark_volume.shutil.which", return_value=None), \
             patch.object(VolumeTrial, "read", lambda _: state), patch.object(VolumeTrial, "restore", restore):
            journal = Path(tmp) / "pending.json"
            trial = VolumeTrial(journal)
            with self.assertRaisesRegex(RuntimeError, "Interrupted"):
                trial.run(execute)
            self.assertTrue(trial.record["restored"])
            self.assertEqual(state, self.before)
            self.assertFalse(journal.exists())

    def test_recover_interrupted_worker_restores_raw_volume(self):
        raw = {"backend": "pactl", "endpoint": "audio-one", "before": self.before}
        with TemporaryDirectory() as tmp, patch.object(VolumeTrial, "read", side_effect=[self.after, self.before]), \
             patch("benchmark_volume.command") as command:
            journal = Path(tmp) / "pending.json"
            journal.write_text(json.dumps(raw))
            self.assertEqual(recover_volume(journal), raw)
            command.assert_called_once_with("pactl", "set-sink-volume", "audio-one", "55325")
            self.assertFalse(journal.exists())


class ReportTests(unittest.TestCase):
    def test_catalog_control_and_confirmation_never_earn_full_pass(self):
        rows = [{"functional": {"case": "move_file", "calls": [], "direct_control": {"status": "verified"}},
                 "elapsed_seconds": 1, "resources": None, "run": 1, "passed": False,
                 "outcome": "failed", "reason": "low_confidence"},
                {"functional": {"case": "restart_system", "calls": []}, "elapsed_seconds": 1,
                 "resources": None, "run": 1, "passed": False, "outcome": "boundary_only",
                 "reason": "confirmation_required"}]
        summary = summarize(rows)
        self.assertEqual(summary["passed_runs"], 0)
        self.assertEqual(summary["failed_runs"], 1)
        self.assertEqual(summary["boundary_only_runs"], 1)
        self.assertEqual(summary["scenarios"]["move_file"]["direct_controls"], {"verified": 1})
        self.assertEqual(summary["scenarios"]["move_file"]["tools_executed"], [])

    def test_blocked_and_unsupported_are_not_passes_or_executions(self):
        rows = [{"functional": {"case": case, "calls": [], "blocked_calls": blocked},
                 "elapsed_seconds": 1, "resources": None, "run": 1, "passed": False,
                 "outcome": outcome, "reason": reason}
                for case, outcome, reason, blocked in [
                    ("volume_change", "unsupported", "No mixer", []),
                    ("typo_ram", "failed", "Outside fixture", [{"tool": "get_volume"}])]]
        report = summarize(rows)
        self.assertEqual(report["total_runs"], 2)
        self.assertEqual(report["fully_unsupported_scenarios"], 1)
        self.assertEqual(report["passed_runs"], 0)
        self.assertEqual(report["failed_runs"], 1)
        self.assertEqual(report["scenarios"]["typo_ram"]["tools_executed"], [])


if __name__ == "__main__":
    unittest.main()
