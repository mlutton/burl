"""The one reader of the Claude Code transcript format: bytes in, values out.

The format is undocumented and grows new line types, so this reader never guesses. A line it
does not know (not JSON, not an object, a type that is not in KNOWN_TYPES, or a line of a read
type whose needed parts have another shape) is skipped and counted; the count is shown, so
that a changed format is not silent. No line stops the reader. Blank lines are not counted.

A flag is a fact a script can see: a refused, denied, failed or repeated tool call, or an
interruption. It never says whether the call mattered; the skill judges that. Times are the
transcript's own, ISO 8601 UTC with milliseconds, so they compare as text.
"""

import collections
import json
import re
from datetime import datetime

# What we know of an undocumented format. READ_TYPES are read for flags and messages; the rest
# of KNOWN_TYPES are passed over. A line of any other type is counted.
READ_TYPES = ("assistant", "user", "attachment")
KNOWN_TYPES = READ_TYPES + (
    "system", "summary", "custom-title", "ai-title", "agent-name", "last-prompt", "queue-operation",
    "file-history-snapshot", "progress", "permission-mode", "mode", "pr-link")

KINDS = ("interrupted", "denied", "refused", "repeated", "failed")  # the order of a summary
DETAIL_LIMIT = 200
TIME_RX = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", re.ASCII)
TIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"
TOOL_RX = re.compile(r"[A-Za-z0-9_.:-]{1,128}")

INTERRUPTED = "[Request interrupted by user"
REJECTED = "The user doesn't want to proceed with this tool use"  # denied by the user, not by a rule
DENIED = (REJECTED, "Permission for this action", "Permission to use")
SAID = "the user said:"  # after it, in a rejected call's result, the user's own reason
SAID_END = "\n\nNote: The user's next message"  # the program's own words again
UNANSWERED = "No response after"  # the result of a question that timed out
REFUSED_RX = re.compile(r"\A\W*(?:Error: )?\w+:\S+ hook error\b")
QUIET_RX = re.compile(r"\A\s*Exit code 1\s*\Z")  # grep, diff or test saying "no"
CANCELLED_RX = re.compile(r"\A\W*(?:<?tool_use_error>)?(?:Cancelled: parallel tool call|Sibling tool call errored)")
COMMAND_RX = re.compile(r"<command-name>\s*(\S+?)\s*</command-name>")
ARGS_RX = re.compile(r"<command-args>(.*?)</command-args>", re.S)
SHELL_RX = re.compile(r"<bash-input>(.*?)</bash-input>", re.S)  # a command typed after "!"
MACHINE = ("<local-command", "<task-notification", "<system-reminder", "<bash-stdout", "<bash-stderr")

Flag = collections.namedtuple("Flag", "at kind tool detail")
Message = collections.namedtuple("Message", "at text")
Transcript = collections.namedtuple("Transcript", "flags messages entrypoint last_at skipped")

# One known line as the reader's own value. who: "assistant", "user", "queued" or "" (passed over).
# calls: (id, name, key). results: (call id, is an error, text). texts: the text blocks, or for a
# queued message only those the user typed.
Line = collections.namedtuple("Line", "who at entrypoint denial person calls results texts",
                              defaults=(False, False, (), (), ()))


# ---- one line ----------------------------------------------------------------

def _need(true):
    if not true:
        raise ValueError("another shape")


def _blocks(content):
    """content as a list of blocks; ValueError for any other shape."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    _need(isinstance(content, list))
    for block in content:
        _need(isinstance(block, dict) and isinstance(block.get("type"), str))
        _need(block["type"] != "text" or isinstance(block.get("text"), str))
    return content


def _texts(blocks):
    return tuple(b["text"] for b in blocks if b["type"] == "text")


def _time(value):
    """value when it is a time as the transcript writes one, else ""."""
    if not (isinstance(value, str) and TIME_RX.fullmatch(value)):
        return ""
    try:
        datetime.strptime(value, TIME_FORMAT)
    except ValueError:
        return ""
    return value


def _call_key(name, given):
    """What makes two calls the same: for Bash the command, since its description is reworded on a retry."""
    if name == "Bash" and isinstance(given, dict) and "command" in given:
        given = given["command"]
    return name, json.dumps(given, sort_keys=True)


def _from_person(record):
    origin = record.get("origin")
    return (not record.get("isMeta") and not record.get("isCompactSummary")
            and (not isinstance(origin, dict) or origin.get("kind") in (None, "human")))


def _line(record):
    """The Line a record holds. ValueError when its type is unknown or a needed part has another shape."""
    kind = record.get("type")
    _need(isinstance(kind, str) and kind in KNOWN_TYPES)
    at = _time(record.get("timestamp"))
    entrypoint = record.get("entrypoint")
    entrypoint = entrypoint if isinstance(entrypoint, str) else None
    passed = Line("", at, entrypoint)
    if kind not in READ_TYPES:
        return passed
    if kind == "attachment":  # of these, only a message typed while the session was working
        held = record.get("attachment")
        _need(isinstance(held, dict) and isinstance(held.get("type"), str))
        if held["type"] != "queued_command":
            return passed
        _need(at)
        texts = _texts(_blocks(held.get("prompt")))
        typed = held.get("commandMode") in (None, "prompt") and _from_person(held) and _from_person(record)
        return Line("queued", at, entrypoint, texts=texts if typed else ())
    message = record.get("message")
    _need(at and isinstance(message, dict))
    blocks = _blocks(message.get("content"))
    if kind == "assistant":
        calls = []
        for block in blocks:
            if block["type"] == "tool_use":
                _need(isinstance(block.get("id"), str) and isinstance(block.get("name"), str))
                calls.append((block["id"], block["name"], _call_key(block["name"], block.get("input"))))
        return Line("assistant", at, entrypoint, calls=tuple(calls))
    results = []
    for block in blocks:
        if block["type"] == "tool_result":
            error, content = block.get("is_error"), block.get("content")
            _need(isinstance(block.get("tool_use_id"), str) and (error is None or isinstance(error, bool)))
            text = "" if content is None else "\n".join(_texts(_blocks(content)))
            results.append((block["tool_use_id"], error is True, text))
    return Line("user", at, entrypoint, denial=bool(record.get("toolDenialKind")), person=_from_person(record),
                results=tuple(results), texts=_texts(blocks))


def _lines(data):
    """Each line as a Line, or None for one that is not known. Blank and sidechain lines give nothing."""
    for raw in data.split(b"\n"):
        if not raw.strip():
            continue
        try:
            record = json.loads(raw)
            _need(isinstance(record, dict))
            if record.get("isSidechain") is True:
                continue
            line = _line(record)
        except (ValueError, RecursionError):
            line = None
        yield line


# ---- what the lines mean -----------------------------------------------------

def plain(text, limit):
    """One line of printable text, cut to limit."""
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return line if len(line) <= limit else line[:limit - 3] + "..."


def tool_name(name):
    """A tool's name is shown and stored, so only a plain one is kept."""
    return name if TOOL_RX.fullmatch(name) else "unknown"


def failure_kind(denial, text):
    """The kind of a tool result marked as an error, or None when it is no friction."""
    if denial or text.startswith(DENIED):
        return "denied"
    if REFUSED_RX.match(text):
        return "refused"
    return None if QUIET_RX.match(text) or CANCELLED_RX.match(text) else "failed"


def typed_text(text):
    """What the user typed, or None for text the program wrote in their place."""
    text = text.strip()
    if not text or text.startswith((INTERRUPTED,) + MACHINE):
        return None
    if text.startswith("<command-"):
        name, args = COMMAND_RX.search(text), ARGS_RX.search(text)
        return f"{name[1]} {args[1].strip() if args else ''}".strip() if name else None
    shell = SHELL_RX.match(text)
    if shell:
        return f"! {shell[1].strip()}"
    return text


def said_in_result(tool, is_error, text):
    """The user's words inside a tool result, or None: the reason typed when rejecting a call,
    or the answer to a question the session asked with a tool."""
    if text.startswith(REJECTED):
        return text.partition(SAID)[2].partition(SAID_END)[0].strip() or None
    if tool == "AskUserQuestion" and not is_error and not text.startswith(UNANSWERED):
        return text.strip() or None
    return None


def read_transcript(data):
    """The flags, the user's messages and the number of unknown lines of a transcript's bytes."""
    calls, failed, flags, messages = {}, set(), [], []
    entrypoint = None
    just_rejected = False  # the interruption line that follows the user's own rejection is the same event
    last_at, skipped = "", 0
    for line in _lines(data):
        if line is None:
            skipped += 1
            continue
        last_at = max(last_at, line.at)
        entrypoint = line.entrypoint if entrypoint is None else entrypoint
        if line.who == "queued":
            text = typed_text("\n".join(line.texts))
            if text:
                messages.append(Message(line.at, text))
        elif line.who == "assistant":
            just_rejected = False
            for ident, name, key in line.calls:
                calls[ident] = (name, key)
        elif line.who == "user":
            for ident, is_error, text in line.results:
                call = calls.get(ident)
                what = failure_kind(line.denial, text) if is_error else None
                words = said_in_result(call[0] if call else None, is_error, text)
                if words:
                    messages.append(Message(line.at, words))
                if not is_error:
                    failed.discard(call)
                if what is None:
                    continue
                just_rejected = just_rejected or text.startswith(REJECTED)
                if what == "failed" and call in failed:
                    what = "repeated"
                if call:
                    failed.add(call)
                tool = tool_name(call[0]) if call else "unknown"
                flags.append(Flag(line.at, what, tool, plain(text, DETAIL_LIMIT)))
            if any(t.strip().startswith(INTERRUPTED) for t in line.texts):
                if not just_rejected:
                    flags.append(Flag(line.at, "interrupted", "-", ""))
                just_rejected = False
            if line.person:
                text = "\n".join(filter(None, map(typed_text, line.texts)))
                if text:
                    just_rejected = False
                    messages.append(Message(line.at, text))
    return Transcript(flags, messages, entrypoint, last_at, skipped)
