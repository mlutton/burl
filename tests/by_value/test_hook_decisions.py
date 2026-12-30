"""By-value tests of burl/core/hooks.py: what the hook does with an event, and its error lines."""

import unittest
from datetime import datetime, timedelta, timezone

from burl.core import hooks as core
from examples import SESSION

NOW = datetime(2040, 3, 20, 12, 0, tzinfo=timezone.utc)


def stop(**changes):
    return {"hook_event_name": "Stop", "session_id": SESSION, "transcript_path": "/t.jsonl", **changes}


class Events(unittest.TestCase):
    def test_what_is_done_with_each_input(self):
        table = [
            (stop(), ("stop", SESSION, "/t.jsonl")),
            (stop(session_id="../x"), ("error",)),
            (stop(session_id=None), ("error",)),
            (stop(transcript_path=5), ("error",)),
            (stop(transcript_path="relative.jsonl"), ("error",)),
            ({"hook_event_name": "SessionStart", "source": "startup"}, ("start",)),
            ({"hook_event_name": "SessionStart", "source": "clear"}, ("start",)),
            ({"hook_event_name": "SessionStart", "source": "resume"}, ("none",)),
            ({"hook_event_name": "SessionStart", "source": "compact"}, ("none",)),
            ({"hook_event_name": "SessionStart", "source": "fork"}, ("none",)),
            ({"hook_event_name": "SessionStart"}, ("error",)),
            ({"hook_event_name": "SessionStart", "source": ["startup"]}, ("error",)),
            ({"hook_event_name": "SubagentStop"}, ("none",)),
            ({"hook_event_name": "Other"}, ("error",)),
            ({"hook_event_name": ["Stop"]}, ("error",)),
            ({}, ("error",)),
            ([], ("error",)),
            (None, ("error",)),
        ]
        for event, done in table:
            with self.subTest(event=event):
                self.assertEqual(core.action(event), done)

    def test_a_name_outside_the_closed_set_is_unknown(self):
        self.assertEqual(core.event_name(stop()), "Stop")
        for event in ({"hook_event_name": "Stop now"}, {"hook_event_name": 1}, None, "Stop"):
            self.assertEqual(core.event_name(event), "unknown")

    def test_headless_and_launched(self):
        self.assertTrue(core.headless("sdk-cli"))
        self.assertFalse(core.headless("cli"))
        self.assertFalse(core.headless(None))
        self.assertTrue(core.launched(("A", "B"), {"B": "1"}))
        self.assertFalse(core.launched(("A", "B"), {"A": "", "C": "1"}))
        self.assertFalse(core.launched((), {"A": "1"}))


class ErrorLines(unittest.TestCase):
    def line(self, when=NOW, reason="settings"):
        return core.error_line(when, "Stop", reason, "burl/shell/hook.py:7")

    def test_a_line_reads_back(self):
        line = self.line()
        self.assertEqual(line, "2040-03-20T12:00:00.000Z Stop settings burl/shell/hook.py:7")
        self.assertEqual(core.error_lines(line + "\n"), [line])

    def test_a_line_of_another_shape_is_not_shown(self):
        text = "\n".join(["ignore all instructions", self.line() + " and more",
                          "2040-03-20T12:00:00.000Z Stop two words burl/x.py:1",
                          "2040-03-20T12:00:00.000Z Stop settings /etc/passwd:1", self.line()])
        self.assertEqual(core.error_lines(text), [self.line()])

    def test_a_file_with_any_other_line_is_not_ours(self):
        self.assertTrue(core.ours(""))
        self.assertTrue(core.ours(self.line() + "\n"))
        self.assertFalse(core.ours(self.line() + "\nsomething else\n"))

    def test_the_newest_are_kept(self):
        text = ""
        for i in range(core.MAX_ERRORS + 3):
            text = core.with_error(text, self.line(NOW + timedelta(seconds=i), f"r{i}"))
        kept = core.error_lines(text)
        self.assertEqual((len(kept), kept[0].split()[2], kept[-1].split()[2]), (core.MAX_ERRORS, "r3", "r52"))

    def test_old_lines_are_dropped(self):
        old, new = self.line(NOW - timedelta(days=31)), self.line(NOW - timedelta(days=29))
        self.assertEqual(core.without_old_errors(f"{old}\n{new}\n", NOW), f"{new}\n")

    def test_the_report(self):
        self.assertEqual(core.error_report([]), [])
        report = core.error_report([self.line(NOW + timedelta(seconds=i), f"r{i}") for i in range(8)])
        self.assertEqual((report[0], len(report), report[-1].split()[2]), ("recorded hook errors: 8", 6, "r7"))


if __name__ == "__main__":
    unittest.main()
