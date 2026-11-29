"""Regression coverage for settings undo in the mentor web request path."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from emberos.mentor_demo import MentorDemo


class MentorUndoTest(unittest.TestCase):
    def setUp(self):
        self.demo = MentorDemo("fixture", None)
        self.addCleanup(self.demo.workspace.cleanup)
        self.device = self.demo.settings

    def ask(self, text, session="a"):
        return self.demo.answer(text, session)

    def test_screenshot_and_second_undo(self):
        self.device.brightness = 43
        self.ask("change my brightness to 30")
        self.assertIn("30%", self.ask("What's my brightness?"))
        self.assertIn("43%", self.ask("undo that"))
        self.assertEqual(self.device.brightness, 43)
        self.assertIn("no action to undo", self.ask("undo that"))

    def test_noop_and_duplicate_field(self):
        self.ask("set volume to 30")
        self.ask("set volume to 30")
        self.assertIn("unchanged", self.ask("undo that"))
        self.ask("set volume to 20 and set volume to 10")
        self.assertIn("30%", self.ask("change it back"))

    def test_sessions_and_compound_change(self):
        self.ask("set my brightness to 45 and mute my speakers")
        self.assertIn("no action", self.ask("undo that", "b"))
        reply = self.ask("put it back")
        self.assertIn("70%", reply)
        self.assertIn("Sound is back on", reply)
        self.assertFalse(self.device.muted)

    def test_external_change_prevents_partial_restore(self):
        self.ask("set my brightness to 45 and mute my speakers")
        self.device.brightness = 55
        self.assertIn("has changed", self.ask("undo that"))
        self.assertEqual(self.device.brightness, 55)
        self.assertTrue(self.device.muted)

    def test_verified_part_of_partial_request(self):
        write = self.device.write
        def fail_audio(field, value):
            if field == "volume":
                raise OSError("audio unavailable")
            write(field, value)
        with patch.object(self.device, "write", side_effect=fail_audio):
            self.assertIn("audio unavailable", self.ask("set my brightness to 45 and set volume to 20"))
        self.assertIn("70%", self.ask("undo that"))

    def test_cleanup_supersedes_settings_undo(self):
        self.ask("set my brightness to 40")
        self.ask("fix my computer")
        self.ask("yes")
        self.assertIn("cleanup", self.ask("undo that"))
        self.assertEqual(self.device.brightness, 40)


if __name__ == "__main__":
    unittest.main()
