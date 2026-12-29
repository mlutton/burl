"""Command-line tests of bin/session-review and bin/session-friction.

Each test runs the real files with a stand-in HOME, never the caller's. Times are taken from
the clock here, since which sessions wait for a review depends on their age.
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import testenv
from examples import OTHER, SESSION, lines, said, session

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "bin" / "session-review"
HOOK = ROOT / "bin" / "session-friction"


def written(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.store = self.tmp / ".local" / "state" / "burl"
        self.project = self.tmp / ".claude" / "projects" / "-stand-in-x"
        self.project.mkdir(parents=True)
        self.settings_file = self.tmp / ".config" / "burl" / "settings.toml"
        self.yesterday = written(datetime.now(timezone.utc) - timedelta(days=1))

    def settings(self, text):
        self.settings_file.parent.mkdir(parents=True, exist_ok=True)
        self.settings_file.write_text(text)

    def run_it(self, path, *args, stdin="", **extra):
        return subprocess.run([sys.executable, str(path), *args], input=stdin, capture_output=True,
                              text=True, env=testenv.env(self.tmp, **extra), timeout=60)

    def cli(self, *args, code=0, **extra):
        done = self.run_it(CLI, *args, **extra)
        self.assertEqual(done.returncode, code, done.stderr + done.stdout)
        return done.stderr if code else done.stdout

    def hook(self, event, path=HOOK, **extra):
        done = self.run_it(path, stdin=event if isinstance(event, str) else json.dumps(event), **extra)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def put(self, session_id=SESSION, data=None, **kwargs):
        path = self.project / f"{session_id}.jsonl"
        path.write_bytes(session(self.yesterday, **kwargs) if data is None else data)
        return path

    def stop(self, session_id=SESSION, **extra):
        return self.hook({"hook_event_name": "Stop", "session_id": session_id,
                          "transcript_path": str(self.project / f"{session_id}.jsonl")}, **extra)

    def start(self, source="startup", **extra):
        return self.hook({"hook_event_name": "SessionStart", "source": source, "session_id": OTHER}, **extra)

    def stored(self):
        return sorted(p.name for p in self.store.iterdir()) if self.store.is_dir() else []

    def errors(self, folder=None):
        path = (folder or self.store) / "errors.log"
        return path.read_text().splitlines() if path.is_file() else []


class Loop(Base):
    def test_flag_remind_show_and_done(self):
        self.put()
        self.assertEqual(self.stop(), "")
        context = json.loads(self.start())["hookSpecificOutput"]
        self.assertEqual(context["hookEventName"], "SessionStart")
        self.assertIn("0a1b2c3d", context["additionalContext"])
        self.assertIn("3 failed", self.cli("pending"))
        shown = self.cli("show", "0a1b2c3d")
        self.assertIn("no, the other branch", shown)
        self.assertEqual(shown.count("Exit code 2 boom"), 3)
        self.assertIn("lines the reader does not know: 0", shown)
        self.assertNotIn("recorded hook errors", shown)
        self.cli("done", "0a1b2c3d")
        self.stop()  # a late run of the hook does not undo the review
        self.assertEqual(self.start(), "")
        self.assertIn("no session waits", self.cli("pending"))
        self.assertIn("flags: none", self.cli("show", SESSION))

    def test_what_is_stored_is_for_the_owner_only(self):
        self.put()
        self.stop()
        self.stop(OTHER)  # no transcript: an error line
        self.assertEqual(stat.S_IMODE(self.store.stat().st_mode), 0o700)
        self.assertEqual(sorted((p.name, stat.S_IMODE(p.stat().st_mode)) for p in self.store.iterdir()),
                         [(f"{SESSION}.json", 0o600), ("errors.log", 0o600)])

    def test_unknown_lines_are_stored_and_counted_without_flags(self):
        self.put(data=b'{"type": "brand-new"}\nnot json\n' + lines(said("hi", when=self.yesterday)))
        self.stop()
        self.assertEqual(self.stored(), [f"{SESSION}.json"])
        self.assertIn("lines the reader does not know: 2, in 1 session", self.cli("pending"))
        self.assertIn("lines the reader does not know: 2", self.cli("show", SESSION))
        self.assertEqual(self.start(), "")

    def test_the_commands_work_through_symlinks_from_anywhere(self):
        links = self.tmp / "links"
        links.mkdir()
        for name, target in (("session-review", CLI), ("session-friction", HOOK)):
            os.symlink(target, links / name)
        self.put()
        self.hook({"hook_event_name": "Stop", "session_id": SESSION,
                   "transcript_path": str(self.project / f"{SESSION}.jsonl")}, path=links / "session-friction")
        done = self.run_it(links / "session-review", "show", SESSION)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("flags: 3 failed", done.stdout)


class Hook(Base):
    def test_a_launched_or_headless_session_stores_nothing_and_is_no_error(self):
        self.settings('[flags]\nskip_when_set = ["LAUNCHED_BY"]\n')
        self.put()
        self.stop(LAUNCHED_BY="a-launcher")
        self.stop(CLAUDE_CODE_ENTRYPOINT="sdk-cli")
        self.put(OTHER, entrypoint="sdk-cli")
        self.stop(OTHER)
        self.assertFalse(self.store.exists())
        self.stop(LAUNCHED_BY="")
        self.assertEqual(self.stored(), [f"{SESSION}.json"])

    def test_the_reminder_is_only_for_a_new_session_someone_talks_in(self):
        self.settings('[flags]\nskip_when_set = ["LAUNCHED_BY"]\n')
        self.put()
        self.stop()
        self.assertNotEqual(self.start("clear"), "")
        for source in ("resume", "compact", "fork"):
            self.assertEqual(self.start(source), "")
        self.assertEqual(self.start(LAUNCHED_BY="a-launcher"), "")
        self.assertEqual(self.start(CLAUDE_CODE_ENTRYPOINT="sdk-cli"), "")
        self.assertEqual(self.errors(), [])

    def test_old_stored_files_and_errors_are_deleted_and_no_others(self):
        self.put()
        self.stop()
        old = datetime.now().timestamp() - 31 * 86400
        for name in (f"{OTHER}.json", f"{OTHER}.reviewed", "notes.txt"):
            (self.store / name).write_text("x")
            os.utime(self.store / name, (old, old))
        kept = written(datetime.now(timezone.utc)) + " Stop settings burl/x.py:1"
        (self.store / "errors.log").write_text(f"2000-01-01T00:00:00.000Z Stop settings burl/x.py:1\n{kept}\n")
        self.start()
        self.assertEqual(self.stored(), [f"{SESSION}.json", "errors.log", "notes.txt"])
        self.assertEqual(self.errors(), [kept])

    def test_another_programs_error_file_is_left_alone(self):
        self.store.mkdir(parents=True)
        theirs = "2040-01-01 other app: something broke\n"
        (self.store / "errors.log").write_text(theirs)
        self.start()
        self.hook("")
        self.assertEqual((self.store / "errors.log").read_text(), theirs)
        for command in ("pending", "settings"):
            with self.subTest(command=command):
                self.assertIn("is not burl's", self.cli(command))

    def test_a_count_from_a_line_still_being_written_does_not_stay(self):
        whole = lines(said("hi", when=self.yesterday), said("more", when=self.yesterday))
        self.put(data=whole[:-20])
        self.stop()
        self.assertEqual(self.stored(), [f"{SESSION}.json"])
        self.put(data=whole)
        self.stop()
        self.assertEqual(self.stored(), [])

    def test_an_emptied_transcript_does_not_remove_the_stored_flags(self):
        self.put()
        self.stop()
        self.put(data=b"")
        self.stop()
        self.assertEqual(self.stored(), [f"{SESSION}.json"])
        shown = self.cli("show", SESSION)
        self.assertIn("stored flags only", shown)
        self.assertIn("flags: 3 failed", shown)

    def test_input_that_is_not_an_expected_event_is_recorded(self):
        for event in ("", "[]", "{", "null", "[" * 100_000, {"hook_event_name": "Stop"},
                      {"hook_event_name": "Stop", "session_id": "../x", "transcript_path": "/etc/passwd"},
                      {"hook_event_name": "Other", "secret": "Bearer abc"}):
            with self.subTest(event=str(event)[:60]):
                before = len(self.errors())
                self.assertEqual(self.hook(event), "")
                self.assertEqual(len(self.errors()), before + 1)
        text = "\n".join(self.errors())
        self.assertRegex(text, r"Z Stop unexpected-input burl/shell/hook\.py:\d+")
        self.assertRegex(text, r"Z unknown unexpected-input ")
        for private in ("Bearer", "passwd", "Other"):
            self.assertNotIn(private, text)
        self.assertEqual(self.stored(), ["errors.log"])

    def test_a_transcript_that_cannot_be_read_is_recorded_without_its_path(self):
        os.mkfifo(self.project / f"{OTHER}.jsonl")  # a pipe must not be waited on
        self.stop()
        self.stop(OTHER)
        self.assertEqual([line.split()[2] for line in self.errors()],
                         ["transcript-missing", "transcript-unreadable"])
        self.assertNotIn("stand-in", "".join(self.errors()))

    def test_an_empty_transcript_is_no_error(self):
        self.put(data=b"")
        self.stop()
        self.assertEqual(self.stored(), [])

    def test_the_command_shows_the_errors(self):
        self.stop()
        self.put(OTHER)
        for args in (("pending",), ("show", OTHER)):
            with self.subTest(args=args):
                out = self.cli(*args)
                self.assertIn("recorded hook errors: 1", out)
                self.assertIn("transcript-missing", out)

    def test_a_store_that_cannot_be_written_is_silent_and_said_by_the_command(self):
        self.put()
        self.store.parent.mkdir(parents=True)
        self.store.write_text("a file")
        self.assertEqual((self.stop(), self.start()), ("", ""))
        for command in ("pending", "settings"):
            with self.subTest(command=command):
                self.assertIn("the flags folder cannot be written", self.cli(command))

    def test_bad_settings_store_no_flags_and_record_in_the_default_folder(self):
        elsewhere = self.tmp / "elsewhere"
        self.settings(f'[flags]\nfolder = "{elsewhere}"\nskipwhen = 1\n')
        self.put()
        self.stop()
        self.assertEqual(self.stored(), ["errors.log"])
        self.assertFalse(elsewhere.exists())
        self.assertIn(" Stop settings ", self.errors()[0])
        refused = self.cli("pending", code=1)
        self.assertIn("refused, nothing was written", refused)
        self.assertIn("skipwhen", refused)
        self.assertIn("recorded hook errors: 1", refused)

    def test_errors_in_the_default_folder_show_when_another_folder_is_set(self):
        self.settings(f"[flags]\nfolder = {json.dumps(str(self.tmp / 'elsewhere'))}\n")
        self.store.mkdir(parents=True)
        line = "2040-01-01T00:00:00.000Z unknown ModuleNotFoundError bin/session-friction:1"
        (self.store / "errors.log").write_text(line + "\n")
        self.assertIn(line, self.cli("pending"))

    def test_a_folder_inside_a_repository_stores_nothing(self):
        repository = self.tmp / "repository"
        (repository / ".git").mkdir(parents=True)
        folder = repository / "deep" / "flags"
        self.settings(f"[flags]\nfolder = {json.dumps(str(folder))}\n")
        self.put()
        self.stop()
        self.start()
        self.assertFalse((repository / "deep").exists())
        self.assertEqual([line.split()[2] for line in self.errors()], ["flags-folder-in-repository"] * 2)
        for args in (("pending",), ("settings",), ("show", SESSION), ("done", SESSION)):
            with self.subTest(args=args):
                self.assertIn("inside a repository", self.cli(*args, code=1))
        self.assertFalse((repository / "deep").exists())

    def test_a_link_into_a_repository_is_inside_it(self):
        (self.tmp / "repository" / ".git").mkdir(parents=True)
        os.symlink(self.tmp / "repository", self.tmp / "link")
        self.settings(f"[flags]\nfolder = {json.dumps(str(self.tmp / 'link' / 'flags'))}\n")
        self.cli("pending", code=1)

    def test_when_the_default_folder_is_in_a_repository_nothing_is_written(self):
        (self.tmp / ".git").mkdir()
        self.put()
        self.assertEqual((self.stop(), self.start(), self.hook("")), ("", "", ""))
        self.assertFalse((self.tmp / ".local").exists())

    def test_the_session_title_is_never_kept_or_printed(self):
        title = {"type": "custom-title", "customTitle": "a private title"}
        self.put(data=lines(title) + session(self.yesterday))
        self.stop()
        out = self.start() + self.cli("show", SESSION) + self.cli("pending")
        out += (self.store / f"{SESSION}.json").read_text()
        self.assertNotIn("a private title", out)


class Launcher(Base):
    def broken(self, package_text):
        """A copy of the hook beside a burl package that fails on import."""
        copy = self.tmp / "copy"
        (copy / "bin").mkdir(parents=True)
        shutil.copy(HOOK, copy / "bin" / "session-friction")
        (copy / "burl").mkdir()
        (copy / "burl" / "__init__.py").write_text(package_text)
        return copy / "bin" / "session-friction"

    def test_a_package_that_cannot_be_imported_is_recorded(self):
        path = self.broken("raise RuntimeError('a private message')\n")
        self.assertEqual(self.hook({"hook_event_name": "Stop"}, path=path), "")
        self.assertRegex(self.errors()[0], r"Z unknown RuntimeError bin/session-friction:\d+$")
        self.assertNotIn("private", self.errors()[0])
        self.assertEqual(stat.S_IMODE((self.store / "errors.log").stat().st_mode), 0o600)
        for _ in range(3):
            self.hook({}, path=path)
        self.assertEqual(len(self.errors()), 4)
        self.assertIn("recorded hook errors: 4", self.cli("pending"))

    def test_the_fallback_writes_nothing_inside_a_repository(self):
        path = self.broken("raise RuntimeError\n")
        (self.tmp / ".git").mkdir()
        self.hook({}, path=path)
        self.assertFalse((self.tmp / ".local").exists())


class Settings(Base):
    def test_with_no_settings_file(self):
        out = self.cli("settings")
        self.assertIn("settings file: none\n", out)
        self.assertIn(f"flags folder: {self.store}\n", out)
        self.assertIn("fixes: none set; show the findings and open nothing\n", out)
        self.assertFalse(self.store.exists())

    def test_with_fixes_set(self):
        self.settings('[fixes]\nrepository = "someone/repo"\nlabels = ["one"]\nnote_command = ["/n", "a b"]\n')
        out = self.cli("settings")
        self.assertIn(f"settings file: {self.settings_file}\n", out)
        self.assertIn("fixes repository: someone/repo\n", out)
        self.assertIn('labels: ["one"]\n', out)
        self.assertIn('note command: ["/n", "a b"]\n', out)
        self.assertNotIn("none set", out)

    def test_a_named_file_must_be_absolute_and_exist(self):
        for value in ("relative.toml", str(self.tmp / "missing.toml")):
            with self.subTest(value=value):
                self.assertIn("refused", self.cli("settings", code=1, BURL_SETTINGS=value))
        other = self.tmp / "other.toml"
        other.write_text("")
        self.assertIn(f"settings file: {other}\n", self.cli("settings", BURL_SETTINGS=str(other)))

    def test_a_file_that_cannot_be_used_refuses_every_command(self):
        for text in ("not toml [", "[nope]\n", "\udcff"):
            self.settings_file.parent.mkdir(parents=True, exist_ok=True)
            self.settings_file.write_bytes(text.encode("utf-8", "surrogateescape"))
            for command in ("settings", "pending"):
                with self.subTest(text=text, command=command):
                    self.assertIn("refused, nothing was written", self.cli(command, code=1))

    def test_a_settings_path_that_is_not_a_file_is_refused(self):
        self.settings_file.mkdir(parents=True)
        self.assertIn("refused", self.cli("settings", code=1))
        self.settings_file.rmdir()
        os.symlink(self.tmp / "gone", self.settings_file)
        self.assertIn("refused", self.cli("settings", code=1))


class Cli(Base):
    def test_show_needs_no_hook_and_defaults_to_the_running_session(self):
        self.put()
        self.assertIn("no, the other branch", self.cli("show", CLAUDE_CODE_SESSION_ID=SESSION))
        self.assertFalse(self.store.exists())

    def test_a_short_id_finds_a_session_that_stored_nothing(self):
        self.put(failures=0)
        self.assertIn("no, the other branch", self.cli("show", "0a1b2c3d"))
        self.cli("done", "0a1b2c3d")
        self.put(OTHER)
        self.assertIn("2 sessions start with", self.cli("show", "0a1b2c3d", code=1))

    def test_show_falls_back_to_the_stored_flags(self):
        path = self.put()
        self.stop()
        self.assertNotIn(b"boom", (self.store / f"{SESSION}.json").read_bytes())
        path.unlink()
        shown = self.cli("show", SESSION)
        self.assertIn("stored flags only", shown)
        self.assertIn("flags: 3 failed", shown)
        self.assertIn("lines the reader does not know: 0", shown)

    def test_refusals_write_nothing(self):
        for session_id in (SESSION, OTHER):
            self.put(session_id)
            self.stop(session_id)
        before = self.stored()
        for args in (("show",), ("done",), ("done", "0a1b2c3d"), ("done", "ffffffff"), ("done", "../../x"),
                     ("show", "ffffffff-0000-4000-8000-000000000001"),
                     ("done", "ffffffff-0000-4000-8000-000000000001")):
            with self.subTest(args=args):
                self.assertIn("refused, nothing was written", self.cli(*args, code=1))
        self.assertEqual(self.stored(), before)

    def test_usage_error(self):
        self.cli(code=2)
        self.cli("pending", "x", code=2)


if __name__ == "__main__":
    unittest.main()
