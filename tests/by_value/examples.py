"""Hand-written transcript records, as values. Nothing here comes from a real session."""

import json

SESSION = "0a1b2c3d-0000-4000-8000-000000000001"
OTHER = "0a1b2c3d-0000-4000-8000-000000000002"
DENIED = "The user doesn't want to proceed with this tool use. The tool use was rejected."


def at(second):
    return f"2040-03-20T09:00:{second:02d}.000Z"


def call(ident, command="ls", name="Bash", second=0, when=None):
    return {"type": "assistant", "timestamp": when or at(second), "entrypoint": "cli",
            "message": {"content": [{"type": "tool_use", "id": ident, "name": name, "input": {"command": command}}]}}


def result(ident, text, error=True, second=1, when=None, **extra):
    return {"type": "user", "timestamp": when or at(second), "message": {"content": [
        {"type": "tool_result", "tool_use_id": ident, "content": text, "is_error": error}]}, **extra}


def said(content, second=2, when=None, **extra):
    return {"type": "user", "timestamp": when or at(second), "message": {"content": content}, **extra}


def queued(prompt, second=3, **extra):
    return {"type": "attachment", "timestamp": at(second),
            "attachment": {"type": "queued_command", "prompt": prompt, **extra}}


def lines(*records):
    """The bytes of a transcript holding the records."""
    return b"".join(json.dumps(r).encode() + b"\n" for r in records)


def session(when, failures=3, entrypoint="cli"):
    """A session with one correction and some failed calls, all at the time `when`."""
    records = [said("no, the other branch", when=when, entrypoint=entrypoint)]
    for i in range(failures):
        records += [call(f"t{i}", str(i), when=when), result(f"t{i}", "Exit code 2\nboom", when=when)]
    return lines(*records)
