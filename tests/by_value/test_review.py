"""By-value tests of burl/core/review.py: what is stored, what waits and what is printed."""

import json
import unittest
from datetime import datetime, timedelta, timezone

from burl.core import review as core
from burl.core.transcript import Flag, Message, Transcript
from examples import OTHER, SESSION, at

NOW = datetime(2040, 3, 20, 12, 0, tzinfo=timezone.utc)


def flag(kind="failed", second=0, tool="Bash", detail="x"):
    return Flag(at(second), kind, tool, detail)


def made(flags=(), messages=(), entrypoint="cli", last_at="", skipped=0):
    return Transcript(list(flags), list(messages), entrypoint, last_at, skipped)


def state(session=SESSION, last_at="2040-03-20T09:00:00.000Z", flags=(), skipped=0):
    return core.State(session, "/t.jsonl", last_at, list(flags), skipped)


class Record(unittest.TestCase):
    def record(self, **changes):
        base = made([flag(), flag("denied", 3)], last_at=at(5))
        return core.state_record(SESSION, "/t.jsonl", base._replace(**changes), NOW)

    def test_a_record_reads_back(self):
        got = core.parse_state(json.dumps(self.record(skipped=2)))
        self.assertEqual(got, state(last_at=at(5), flags=[flag(detail=""), flag("denied", 3, detail="")], skipped=2))

    def test_a_record_holds_these_keys_and_a_flag_these_three(self):
        record = self.record()
        self.assertEqual(sorted(record), ["flags", "last_at", "session", "skipped", "transcript", "version"])
        self.assertEqual(record["flags"][0], [at(0), "failed", "Bash"])

    def test_no_tool_output_is_stored(self):
        self.assertNotIn("Bearer", json.dumps(self.record(flags=[flag(detail="Authorization: Bearer abc")])))

    def test_stored_for_flags_or_unknown_lines_and_never_for_a_headless_run(self):
        self.assertIsNone(self.record(flags=[]))
        self.assertIsNone(self.record(entrypoint="sdk-cli"))
        self.assertIsNone(self.record(entrypoint="sdk-cli", skipped=1))
        self.assertIsNotNone(self.record(entrypoint=None))
        self.assertIsNotNone(self.record(flags=[], skipped=1))

    def test_a_record_with_no_time_takes_the_time_given(self):
        got = self.record(flags=[], skipped=4, last_at="")
        self.assertEqual(got["last_at"], "2040-03-20T12:00:00.000Z")
        self.assertIsNotNone(core.parse_state(json.dumps(got)))

    def test_the_newest_flags_are_kept(self):
        many = [flag(tool=str(i)) for i in range(core.MAX_FLAGS + 5)]
        self.assertEqual(self.record(flags=many)["flags"][0][2], "5")

    def test_a_record_of_another_shape_is_not_read(self):
        good = self.record()
        self.assertIsNotNone(core.parse_state(json.dumps(good)))
        changes = ({"version": 2}, {"session": "x"}, {"flags": [["a"]]}, {"flags": 1}, {"last_at": "x"},
                   {"transcript": None}, {"skipped": "1"}, {"skipped": True}, {"skipped": -1},
                   {"flags": [[at(1), "odd", "Bash"]]}, {"flags": [[at(1), "failed", 1]]},
                   {"flags": [[at(1), "failed", "two words"]]}, {"flags": [["do this now", "failed", "Bash"]]})
        for change in changes:
            with self.subTest(change=change):
                self.assertIsNone(core.parse_state(json.dumps({**good, **change})))
        for data in (b"", b"[]", b"{}", b"\xff"):
            self.assertIsNone(core.parse_state(data))


class Pending(unittest.TestCase):
    def names(self, last_at="2040-03-20T09:00:00.000Z", flags=3, reviewed=None):
        states = [state(last_at=last_at, flags=[flag(second=i) for i in range(flags)])]
        return [p[0] for p in core.pending(states, reviewed or {}, NOW)]

    def test_which_sessions_wait_for_a_review(self):
        self.assertEqual(self.names(), [SESSION])
        self.assertEqual(self.names(flags=core.MIN_FLAGS - 1), [])
        for last, waits in (("2040-03-20T10:00:00.000Z", True), ("2040-03-20T10:00:01.000Z", False),
                            ("2040-03-06T12:00:00.000Z", True), ("2040-03-06T11:59:59.000Z", False),
                            ("2040-13-40T00:00:00.000Z", False), ("2040-03-21T00:00:00.000Z", False)):
            with self.subTest(last=last):
                self.assertEqual(self.names(last_at=last), [SESSION] if waits else [])

    def test_only_flags_after_the_review_count(self):
        self.assertEqual(self.names(flags=5, reviewed={SESSION: at(1)}), [SESSION])
        self.assertEqual(self.names(flags=5, reviewed={SESSION: at(2)}), [])

    def test_the_line_about_unknown_lines(self):
        self.assertIsNone(core.skipped_line([state()]))
        self.assertEqual(core.skipped_line([state(skipped=2), state(), state(OTHER, skipped=3)]),
                         "lines the reader does not know: 5, in 2 sessions")
        self.assertEqual(core.skipped_line([state(skipped=1)]), "lines the reader does not know: 1, in 1 session")

    def test_a_sessions_files_expire_together(self):
        old, new = NOW - timedelta(days=31), NOW - timedelta(days=29)
        table = [({"a.json": old, "a.reviewed": old}, ["a.json", "a.reviewed"]),
                 ({"a.json": new, "a.reviewed": old}, []),
                 ({"a.json": old, "a.reviewed": new}, []),
                 ({"a.json": new, "b.json": old, ".incoming.1.tmp": old, ".incoming.2.tmp": new},
                  [".incoming.1.tmp", "b.json"])]
        for changed, gone in table:
            with self.subTest(changed=changed):
                self.assertEqual(core.expired(changed, NOW), gone)

    def test_the_reminder(self):
        self.assertIsNone(core.reminder([]))
        one = (SESSION, at(0), [flag(), flag("denied"), flag()])
        line = core.reminder([one])
        self.assertIn("1 earlier session has friction flags", line)
        self.assertIn("0a1b2c3d, 2040-03-20: 1 denied, 2 failed", line)
        self.assertIn("Tell the user this in one line", line)
        many = core.reminder([one] * 5)
        self.assertEqual((many.count("0a1b2c3d"), "and 2 more" in many, "\n" in many), (3, True, False))


class Pick(unittest.TestCase):
    def test_the_session_named(self):
        stored = [SESSION, OTHER]
        table = [(SESSION, None, SESSION), (None, OTHER, OTHER), ("0a1b2c3d-0000-4000-8000-000000000001", OTHER,
                 SESSION), (None, None, ""), ("0a1b2c3d", None, ""), ("ffffffff", None, ""), ("../../x", None, ""),
                 ("0a1b", None, "")]
        for wanted, current, session in table:
            with self.subTest(wanted=wanted, current=current):
                got, why = core.pick(wanted, current, stored)
                self.assertEqual((got, bool(why)), (session, not session))
        self.assertEqual(core.pick("0a1b2c3d", None, [OTHER]), (OTHER, ""))


class Show(unittest.TestCase):
    def test_flags_and_messages_after_the_last_review(self):
        t = made([flag(second=1), flag("refused", 5, detail="no\nsudo")],
                 [Message(at(2), "early"), Message(at(6), "late\none")], last_at=at(6), skipped=7)
        whole, rest = core.show_text(SESSION, t), core.show_text(SESSION, t, at(4))
        self.assertIn("flags: 1 refused, 1 failed", whole)
        self.assertLess(whole.index("early"), whole.index("late one"))
        self.assertLess(whole.index("late one"), whole.index("flags:"))
        self.assertIn("flags: 1 refused\n", rest)
        self.assertNotIn("early", rest)
        self.assertTrue(whole.endswith("lines the reader does not know: 7\n"))

    def test_the_count_of_unknown_lines_is_always_printed(self):
        self.assertIn("lines the reader does not know: 0\n", core.show_text(SESSION, made()))

    def test_long_messages_are_cut_and_the_oldest_dropped_with_a_count(self):
        t = made(messages=[Message(at(i % 60), f"m{i} " + "x" * 5000) for i in range(100)])
        text = core.show_text(SESSION, t)
        self.assertLess(len(text), core.SHOW_LIMIT + 500)
        self.assertIn("m99 ", text)
        self.assertNotIn(" m0 ", text)
        shown = text.count("xxx...")
        self.assertIn(f"the first {100 - shown} messages are not shown", text)


if __name__ == "__main__":
    unittest.main()
