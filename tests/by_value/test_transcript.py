"""By-value tests of the transcript reader, burl/core/transcript.py."""

import unittest

from burl.core import transcript as core
from examples import DENIED, at, call, lines, queued, result, said


def read(*records):
    return core.read_transcript(lines(*records))


class Flags(unittest.TestCase):
    def test_the_kind_of_a_failed_call(self):
        table = [
            ("Exit code 2\nls: cannot access 'x'", {}, "failed"),
            ("PreToolUse:Bash hook error: [/x/no-sudo]: Not run: sudo", {}, "refused"),
            ("Error: PreToolUse:Bash hook error: no", {}, "refused"),
            ("a page about a PreToolUse:Bash hook error: text", {}, "failed"),
            (DENIED, {}, "denied"),
            ("Permission for this action was denied by the Claude Code auto mode classifier.", {}, "denied"),
            ("anything", {"toolDenialKind": "user"}, "denied"),
            ("Exit code 1", {}, None),
            ("<tool_use_error>Cancelled: parallel tool call Bash(x) errored</tool_use_error>", {}, None),
            ("Sibling tool call errored", {}, None),
            ("Exit code 1\nTraceback", {}, "failed"),
            ([{"type": "text", "text": "Exit code 127"}], {}, "failed"),
            (None, {}, "failed"),
        ]
        for text, extra, kind in table:
            with self.subTest(text=text, extra=extra):
                got = read(call("t1"), result("t1", text, **extra))
                self.assertEqual([f.kind for f in got.flags], [kind] if kind else [])
                self.assertEqual(got.skipped, 0)

    def test_a_call_that_succeeded_is_no_flag(self):
        for value in (False, None):
            with self.subTest(value=value):
                self.assertEqual(read(call("t1"), result("t1", "Exit code 2", error=value)).flags, [])

    def test_the_same_call_failing_again_is_repeated(self):
        flags = read(call("t1"), result("t1", "no"), call("t2"), result("t2", "no"),
                     call("t3", "pwd"), result("t3", "no")).flags
        self.assertEqual([f.kind for f in flags], ["failed", "repeated", "failed"])

    def test_a_bash_retry_with_another_description_is_repeated(self):
        first, again = call("t1", "make x"), call("t2", "make x")
        first["message"]["content"][0]["input"]["description"] = "Build"
        again["message"]["content"][0]["input"]["description"] = "Build again"
        flags = read(first, result("t1", "no"), again, result("t2", "no")).flags
        self.assertEqual([f.kind for f in flags], ["failed", "repeated"])

    def test_a_call_that_passed_in_between_is_not_repeated(self):
        flags = read(call("t1"), result("t1", "no"), call("t2"), result("t2", "ok", error=False),
                     call("t3"), result("t3", "no")).flags
        self.assertEqual([f.kind for f in flags], ["failed", "failed"])

    def test_a_denial_and_its_interruption_are_one_flag(self):
        stop = said("[Request interrupted by user for tool use]")
        self.assertEqual([f.kind for f in read(call("t1"), result("t1", DENIED), stop).flags], ["denied"])
        later = read(call("t1"), result("t1", DENIED), call("t2"), stop).flags
        self.assertEqual([f.kind for f in later], ["denied", "interrupted"])

    def test_two_calls_with_no_record_are_not_a_repeat(self):
        flags = read(result("t1", "no"), result("t2", "no")).flags
        self.assertEqual([(f.kind, f.tool) for f in flags], [("failed", "unknown")] * 2)

    def test_a_flag_holds_its_time_tool_and_one_short_line(self):
        got = read(call("t1", name="Read"), result("t1", "a\x1b\n b" + "c" * 400, second=7)).flags[0]
        self.assertEqual((got.at, got.tool, len(got.detail)), (at(7), "Read", core.DETAIL_LIMIT))
        self.assertTrue(got.detail.startswith("a bccc"))

    def test_a_tool_name_that_is_not_plain_is_unknown(self):
        for name, shown in (("mcp__a-b__do.it:now", "mcp__a-b__do.it:now"), ("x" * 128, "x" * 128),
                            ("x" * 129, "unknown"), ("run this", "unknown"), ("a\nb", "unknown"), ("", "unknown")):
            with self.subTest(name=name):
                self.assertEqual(read(call("t1", name=name), result("t1", "no")).flags[0].tool, shown)

    def test_an_interruption_of_its_own_after_a_denial_is_a_flag(self):
        stop = said("[Request interrupted by user]")
        rule = "Permission for this action was denied by the Claude Code auto mode classifier."
        for records in ((call("t1"), result("t1", rule), stop),
                        (call("t1"), result("t1", DENIED), stop, stop),
                        (call("t1"), result("t1", DENIED), said("do X"), stop)):
            with self.subTest(records=len(records)):
                self.assertEqual([f.kind for f in read(*records).flags], ["denied", "interrupted"])

    def test_an_interruption_is_a_flag_and_not_a_message(self):
        for text in ("[Request interrupted by user]", "[Request interrupted by user for tool use]"):
            with self.subTest(text=text):
                got = read(said([{"type": "text", "text": text}]))
                self.assertEqual(([f.kind for f in got.flags], got.messages), (["interrupted"], []))


class Messages(unittest.TestCase):
    def test_what_counts_as_typed_by_the_user(self):
        table = [
            (said("no, use the other file"), ["no, use the other file"]),
            (said([{"type": "text", "text": "two"}, {"type": "image"}]), ["two"]),
            (said("hi", origin={"kind": "human"}), ["hi"]),
            (said("hi", origin={"kind": "peer"}), []),
            (said("skill text", isMeta=True), []),
            (said("a summary", isCompactSummary=True), []),
            (said("a brief", isSidechain=True), []),
            (said("<command-name>/retro</command-name><command-args>last one</command-args>"), ["/retro last one"]),
            (said("<command-message>x</command-message>"), []),
            (said("<local-command-stdout>ok</local-command-stdout>"), []),
            (said("<task-notification>done</task-notification>"), []),
            (said("  "), []),
            (queued("stop, wrong branch"), ["stop, wrong branch"]),
            (queued([{"type": "text", "text": "wait"}], commandMode="prompt"), ["wait"]),
            (queued("done", commandMode="task-notification"), []),
            (queued("hi", origin={"kind": "peer"}), []),
            (result("t1", "output", error=False), []),
            (said("<bash-input>ls</bash-input>"), ["! ls"]),
            (said([{"type": "text", "text": "[Request interrupted by user]"}, {"type": "text", "text": "stop"}]),
             ["stop"]),
        ]
        for record, texts in table:
            with self.subTest(record=record):
                got = read(record)
                self.assertEqual(([m.text for m in got.messages], got.skipped), (texts, 0))

    def test_where_words_can_stand_inside_a_tool_result(self):
        said_so = DENIED + " To tell you how to proceed, the user said:\nuse drafts"
        note = "\n\nNote: The user's next message may contain a correction or preference."
        table = [
            ("AskUserQuestion", False, '"Which?"="neither"', ['"Which?"="neither"']),
            ("AskUserQuestion", False, "No response after 60s", []),
            ("AskUserQuestion", True, "InputValidationError: AskUserQuestion failed", []),
            ("AskUserQuestion", True, "PreToolUse:AskUserQuestion hook error: no", []),
            ("AskUserQuestion", True, said_so, ["use drafts"]),
            ("Bash", True, said_so + note, ["use drafts"]),
            ("Bash", True, DENIED + note, []),
            ("Bash", True, "Permission for this action was denied. Reason: the user said: only read", []),
            ("Bash", False, "a log where the user said: hi", []),
        ]
        for tool, error, text, words in table:
            with self.subTest(tool=tool, text=text):
                got = read(call("t1", name=tool), result("t1", text, error=error))
                self.assertEqual([m.text for m in got.messages], words)


class Unknown(unittest.TestCase):
    def test_a_line_that_is_not_a_known_record_is_counted(self):
        for raw in (b'{"type": "user", "mess', b"[1]", b'"x"', b"7", b"null", b"\xff\xfe", b"{}",
                    b'{"type": "brand-new"}', b'{"type": 5}', b'{"type": ["user"]}', b"[" * 100_000):
            with self.subTest(raw=raw[:40]):
                got = core.read_transcript(raw + b"\n" + lines(said("hi")))
                self.assertEqual(([m.text for m in got.messages], got.skipped), (["hi"], 1))

    def test_a_line_of_a_read_type_with_another_shape_is_counted(self):
        good = said("x")
        no_time = {k: v for k, v in good.items() if k != "timestamp"}
        odd = [
            {"type": "user", "timestamp": at(1)},
            {**good, "message": None},
            {**good, "message": {"content": 3}},
            said([None]),
            said([{"text": "no type"}]),
            said([{"type": "text", "text": 1}]),
            no_time,
            {**good, "timestamp": "2040-03-20T09:00:00Z"},
            {**good, "timestamp": "2040-13-40T09:00:00.000Z"},
            {**good, "timestamp": 5},
            {"type": "assistant", "timestamp": at(1), "message": {"content": [{"type": "tool_use", "id": []}]}},
            {"type": "assistant", "timestamp": at(1), "message": {"content": [{"type": "tool_use", "id": "t"}]}},
            result(["t"], "no"),
            result("t1", "no", error="true"),
            result("t1", 4),
            result("t1", [{"type": "text"}]),
            {"type": "attachment", "attachment": "x"},
            {"type": "attachment", "attachment": {}},
            queued(None),
            {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "no time"}},
        ]
        for record in odd:
            with self.subTest(record=record):
                got = read(record)
                self.assertEqual((got.skipped, got.flags, got.messages, got.last_at), (1, [], [], ""))

    def test_a_line_with_no_time_does_not_take_the_one_before(self):
        second = {k: v for k, v in said("later").items() if k != "timestamp"}
        got = read(said("first"), second)
        self.assertEqual(([m.text for m in got.messages], got.skipped, got.last_at), (["first"], 1, at(2)))

    def test_known_lines_that_are_passed_over_are_not_counted(self):
        passed = [{"type": kind} for kind in core.KNOWN_TYPES if kind not in core.READ_TYPES]
        passed += [{"type": "attachment", "attachment": {"type": "a-reminder"}},
                   {"type": "brand-new", "isSidechain": True}]
        self.assertEqual(read(*passed).skipped, 0)

    def test_blank_lines_are_not_counted(self):
        got = core.read_transcript(b"\n  \n\t\n" + lines(said("hi")) + b"\n")
        self.assertEqual((len(got.messages), got.skipped), (1, 0))

    def test_entrypoint_and_last_time(self):
        got = read(call("t1", second=4), {"type": "system", "timestamp": at(9)}, said("x", second=5))
        self.assertEqual((got.entrypoint, got.last_at), ("cli", at(9)))


if __name__ == "__main__":
    unittest.main()
