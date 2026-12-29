"""What the hook does with an event, and the lines that record its errors. Values in, values out."""

import re
from datetime import timedelta

from burl.core.review import ID_RX, moment, stamp

# The event names an error line may hold; any other is written "unknown".
EVENTS = ("Stop", "SessionStart", "SessionEnd", "SubagentStart", "SubagentStop", "PreToolUse",
          "PostToolUse", "PostToolUseFailure", "PermissionRequest", "UserPromptSubmit", "Notification",
          "PreCompact")
REMIND_ON = ("startup", "clear")            # a new session
QUIET_ON = ("resume", "compact", "fork")    # a session that goes on

MAX_ERRORS = 50
ERROR_AGE = timedelta(days=30)
# Nothing else in an error line: no message, no path from a transcript, no input text.
ERROR_RX = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z) ([A-Za-z]{1,40}) "
                      r"([A-Za-z_][A-Za-z0-9_-]{0,79}) ((?:burl|bin)(?:/[A-Za-z0-9_.-]+)*:\d{1,7})", re.ASCII)


def headless(entrypoint):
    """Whether $CLAUDE_CODE_ENTRYPOINT names a run with nobody talking in it."""
    return (entrypoint or "").startswith("sdk")


def launched(skip_when_set, env):
    """Whether one of the variables a launcher sets is set and not empty."""
    return any(env.get(name) for name in skip_when_set)


def event_name(event):
    name = event.get("hook_event_name") if isinstance(event, dict) else None
    return name if isinstance(name, str) and name in EVENTS else "unknown"


def action(event):
    """What to do: ("stop", session, transcript path), ("start",), ("none",) for a known event
    that is not ours, or ("error",) for input that is not an expected event."""
    name = event_name(event)
    if name == "unknown":
        return ("error",)
    if name == "Stop":
        session, path = event.get("session_id"), event.get("transcript_path")
        if isinstance(session, str) and ID_RX.fullmatch(session) and isinstance(path, str) and path.startswith("/"):
            return ("stop", session, path)
        return ("error",)
    if name == "SessionStart":
        source = event.get("source")
        if source in REMIND_ON:
            return ("start",)
        return ("none",) if source in QUIET_ON else ("error",)
    return ("none",)


def error_line(now, event, reason, where):
    return f"{stamp(now)} {event} {reason} {where}"


def error_lines(text):
    """The lines of an error file that have the shape of one, oldest first."""
    return [line for line in text.split("\n") if ERROR_RX.fullmatch(line)]


def ours(text):
    """Whether an error file holds nothing but error lines. Another program's file is left alone."""
    return all(not line or ERROR_RX.fullmatch(line) for line in text.split("\n"))


def _file(lines):
    return "".join(line + "\n" for line in lines)


def with_error(text, line):
    """The error file's new text: the newest MAX_ERRORS lines."""
    return _file((error_lines(text) + [line])[-MAX_ERRORS:])


def without_old_errors(text, now):
    kept = []
    for line in error_lines(text):
        try:
            if now - moment(line.partition(" ")[0]) <= ERROR_AGE:
                kept.append(line)
        except ValueError:
            continue
    return _file(kept)


def error_report(lines, newest=5):
    """What `show` and `pending` print: the count, then the newest few."""
    if not lines:
        return []
    return [f"recorded hook errors: {len(lines)}"] + [f"  {line}" for line in sorted(lines)[-newest:]]
