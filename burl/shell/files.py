"""Every file burl reads or writes, outside the settings' own parsing."""

import datetime
import os
import re
import secrets
import stat

from burl.core import hooks, review

TRANSCRIPT_LIMIT = 100 * 1024 * 1024  # read well within the Stop hook's timeout
STATE_LIMIT = 1024 * 1024
ERRORS_FILE = "errors.log"
OURS_RX = re.compile(review.ID_RX.pattern + r"\.(json|reviewed)|\.incoming\.[0-9a-f]{16}\.tmp")


class Unreadable(Exception):
    """A path that is not a regular file, or a file over its limit."""


class NotAFile(Unreadable):
    pass


class TooLarge(Unreadable):
    pass


def read_file(path, limit):
    """The bytes of a regular file. OSError, NotAFile or TooLarge. A pipe is refused, never waited on."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise NotAFile
        data = f.read(limit + 1)
    if len(data) > limit:
        raise TooLarge
    return data


def read_or_none(path, limit):
    try:
        return read_file(path, limit)
    except (OSError, ValueError, Unreadable):  # ValueError: a path no system call accepts
        return None


def in_repository(folder):
    """Whether the folder or any parent of it holds .git."""
    place = os.path.realpath(folder)
    while True:
        if os.path.lexists(os.path.join(place, ".git")):
            return True
        parent = os.path.dirname(place)
        if parent == place:
            return False
        place = parent


def can_write(folder):
    """Whether files can be written in the folder, or the folder made."""
    place = folder
    while not os.path.lexists(place) and os.path.dirname(place) != place:
        place = os.path.dirname(place)
    return os.path.isdir(place) and os.access(place, os.W_OK | os.X_OK)


def write_file(folder, name, data):
    """The file gets its new bytes whole, readable by its owner only."""
    os.makedirs(folder, mode=0o700, exist_ok=True)
    tmp = os.path.join(folder, f".incoming.{secrets.token_hex(8)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, os.path.join(folder, name))
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


def reviewed_at(folder, session):
    data = read_or_none(os.path.join(folder, f"{session}.reviewed"), 100) or b""
    text = data.decode("ascii", "replace").strip()
    return text if review.TIME_RX.fullmatch(text) else ""


def load_states(folder):
    """([State], {session: reviewed time}) of every stored session. PermissionError propagates."""
    states, reviewed = [], {}
    try:
        names = sorted(os.listdir(folder))
    except (FileNotFoundError, NotADirectoryError):
        return states, reviewed
    for name in names:
        session, _, kind = name.partition(".")
        if kind != "json" or not review.ID_RX.fullmatch(session):
            continue
        state = review.parse_state(read_or_none(os.path.join(folder, name), STATE_LIMIT) or b"")
        if state and state.session == session:
            states.append(state)
            reviewed[session] = reviewed_at(folder, session)
    return states, reviewed


def _errors_text(folder):
    data = read_or_none(os.path.join(folder, ERRORS_FILE), STATE_LIMIT) or b""
    return data.decode("ascii", "replace")


def errors_file_is_ours(folder):
    """Whether errors.log in the folder may be written: it is absent, or holds only error lines."""
    path = os.path.join(folder, ERRORS_FILE)
    if not os.path.lexists(path):
        return True
    data = read_or_none(path, STATE_LIMIT)
    return data is not None and hooks.ours(data.decode("ascii", "replace"))


def recorded_errors(folders):
    """The error lines of the folders; a folder inside a repository holds none of ours."""
    lines = []
    for folder in dict.fromkeys(f for f in folders if f):
        if not in_repository(folder):
            lines += hooks.error_lines(_errors_text(folder))
    return lines


def record_error(folder, line):
    if errors_file_is_ours(folder):
        write_file(folder, ERRORS_FILE, hooks.with_error(_errors_text(folder), line).encode("ascii"))


def prune(folder, now):
    """Delete the stored files and error lines that have expired, and nothing else in the folder."""
    changed = {}
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if OURS_RX.fullmatch(entry.name):
                    seconds = entry.stat(follow_symlinks=False).st_mtime
                    changed[entry.name] = datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc)
        for name in review.expired(changed, now):
            os.unlink(os.path.join(folder, name))
    except (FileNotFoundError, NotADirectoryError):  # no folder yet, or another session deleted a file
        pass
    path = os.path.join(folder, ERRORS_FILE)
    if os.path.isfile(path) and errors_file_is_ours(folder):
        text = _errors_text(folder)
        kept = hooks.without_old_errors(text, now)
        if kept != text:
            if kept:
                write_file(folder, ERRORS_FILE, kept.encode("ascii"))
            else:
                os.unlink(path)


def _projects(user_dir):
    """The folders under Claude Code's folder that hold transcripts."""
    base = os.path.join(user_dir, ".claude", "projects")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    return [os.path.join(base, n) for n in names if re.match(r"\w|-", n)]


def transcript_ids(user_dir):
    """The ids of the sessions that have a transcript."""
    found = set()
    for project in _projects(user_dir):
        try:
            names = os.listdir(project)
        except OSError:
            continue
        for name in names:
            session, _, kind = name.partition(".")
            if kind == "jsonl" and review.ID_RX.fullmatch(session):
                found.add(session)
    return found


def find_transcript(session, user_dir):
    """The path of a session's own transcript under Claude Code's folder, or None."""
    paths = [os.path.join(p, f"{session}.jsonl") for p in _projects(user_dir)]
    return next((p for p in paths if os.path.isfile(p)), None)


def remove_state(folder, session):
    try:
        os.unlink(os.path.join(folder, f"{session}.json"))
    except (FileNotFoundError, NotADirectoryError):
        pass
