"""The Stop and SessionStart hook.

Stop: reads the session's whole transcript and stores its friction flags. Reading it whole
each time means a missed or repeated run changes nothing.

SessionStart, for a new session or after /clear: gives one line of context naming earlier
sessions whose flags nobody has reviewed, or nothing.

It never blocks a session, calls no model and makes no network request. An error is recorded
as one line that `session-review` shows.
"""

import datetime
import json
import os

from burl.core import hooks, review, settings
from burl.core.transcript import read_transcript
from burl.shell import config, files

INPUT_LIMIT = 10_000_000
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


class Problem(Exception):
    """A failure with a fixed word to record in place of an exception's class."""


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _where(error):
    """The deepest burl file and line the error passed through."""
    found, trace = "burl:0", error.__traceback__
    while trace:
        name = os.path.relpath(trace.tb_frame.f_code.co_filename, ROOT)
        if name.startswith("burl" + os.sep):
            found = f"{name}:{trace.tb_lineno}"
        trace = trace.tb_next
    return found


def _record(folder, event, error):
    reason = error.args[0] if isinstance(error, Problem) else type(error).__name__
    try:
        if folder and not files.in_repository(folder):
            files.record_error(folder, hooks.error_line(_now(), event, reason, _where(error)))
    except BaseException:  # there is nowhere left to say it
        pass


def _stop(folder, session, path):
    try:
        data = files.read_file(path, files.TRANSCRIPT_LIMIT)
    except FileNotFoundError:
        raise Problem("transcript-missing")
    except files.TooLarge:
        raise Problem("transcript-too-large")
    except (OSError, ValueError, files.Unreadable):
        raise Problem("transcript-unreadable")
    record = review.state_record(session, path, read_transcript(data), _now())
    if record:
        files.write_file(folder, f"{session}.json", json.dumps(record).encode())
    elif data:  # a count from a line that was still being written must not stay
        files.remove_state(folder, session)


def _start(folders, folder):
    now = _now()
    for place in dict.fromkeys(folders):  # errors may also sit in the default folder
        try:
            if place and not files.in_repository(place):
                files.prune(place, now)
        except Exception as error:
            _record(folder, "SessionStart", error)
    line = review.reminder(review.pending(*files.load_states(folder), now))
    if not line:
        return b""
    return json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                              "additionalContext": line}}).encode() + b"\n"


def run(stream, env):
    """stream: the event's bytes are read from it. Returns what to write to standard output."""
    folder, name = "", "unknown"
    try:
        folder = settings.default_folder(env, os.path.expanduser("~"))  # until the settings say otherwise
        if hooks.headless(env.get("CLAUDE_CODE_ENTRYPOINT")):
            return b""
        try:
            raw = stream.read(INPUT_LIMIT + 1)
            event = json.loads(raw) if len(raw) <= INPUT_LIMIT else None
        except (ValueError, RecursionError):
            event = None
        name = hooks.event_name(event)
        loaded = config.load(env)
        if loaded.problems:
            raise Problem("settings")
        if files.in_repository(loaded.folder):
            raise Problem("flags-folder-in-repository")
        folder = loaded.folder
        if hooks.launched(loaded.settings.skip_when_set, env):
            return b""
        action = hooks.action(event)
        if action[0] == "error":
            raise Problem("unexpected-input")
        if action[0] == "stop":
            _stop(folder, action[1], action[2])
        elif action[0] == "start":
            return _start((folder, loaded.default), folder)
    except BaseException as error:  # a session never fails, or waits, because of its review
        _record(folder, name, error)
    return b""
