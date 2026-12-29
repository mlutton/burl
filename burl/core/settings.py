"""Where the settings file is, and what a parsed one means. Values in, values out."""

import collections
import posixpath
import re

# folder: None for the default. skip_when_set, labels: tuples. repository, note_command: None when unset.
Settings = collections.namedtuple("Settings", "folder skip_when_set repository labels note_command")
NONE = Settings(None, (), None, (), None)

KEYS = {"flags": ("folder", "skip_when_set"), "fixes": ("repository", "labels", "note_command")}
REPOSITORY_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/(?!\.\.?\Z)[A-Za-z0-9_.-]{1,100}", re.ASCII)
VARIABLE_RX = re.compile(r"[A-Za-z_][A-Za-z0-9_]*", re.ASCII)


def settings_path(env, user_dir):
    """(path, it must exist, problem). env: the environment's variables; user_dir: what "~" stands for."""
    given = env.get("BURL_SETTINGS") or ""
    if given:
        if not posixpath.isabs(given):
            return "", True, "BURL_SETTINGS must be an absolute path"
        return given, True, ""
    base = env.get("XDG_CONFIG_HOME") or ""
    if not posixpath.isabs(base):
        base = posixpath.join(user_dir, ".config")
    return posixpath.join(base, "burl", "settings.toml"), False, ""


def default_folder(env, user_dir):
    """The flags folder when no setting names one, or "" when no absolute path can be made."""
    base = env.get("XDG_STATE_HOME") or ""
    if not posixpath.isabs(base):
        base = posixpath.join(user_dir, ".local", "state")
    return posixpath.join(base, "burl") if posixpath.isabs(base) else ""


def _expanded(path, user_dir):
    """path with a leading "~" filled in, or "" when the result is not an absolute path."""
    if path == "~" or path.startswith("~/"):
        path = user_dir + path[1:]
    return path if posixpath.isabs(path) and "\0" not in path else ""


def _text(value):
    return isinstance(value, str) and value.strip() != "" and value.isprintable()


def _texts(value):
    return isinstance(value, list) and all(_text(v) for v in value)


def parse_settings(table, user_dir):
    """(Settings, []) or (None, problems) for the table a TOML file holds. Nothing is ignored."""
    problems, got = [], {}
    for name, value in table.items():
        if name not in KEYS:
            problems.append(f"unknown table or key {name!r}")
        elif not isinstance(value, dict):
            problems.append(f"{name} must be a table")
        else:
            for key, item in value.items():
                if key in KEYS[name]:
                    got[key] = item
                else:
                    problems.append(f"unknown key {name}.{key!r}")
    folder, skip, repository, labels, note = NONE
    if "folder" in got:
        folder = _expanded(got["folder"], user_dir) if _text(got["folder"]) else ""
        if not folder:
            problems.append("flags.folder must be an absolute path, or one that starts with ~/")
    if "skip_when_set" in got:
        value = got["skip_when_set"]
        if _texts(value) and all(VARIABLE_RX.fullmatch(v) for v in value):
            skip = tuple(value)
        else:
            problems.append("flags.skip_when_set must be a list of environment variable names")
    if "repository" in got:
        value = got["repository"]
        if isinstance(value, str) and REPOSITORY_RX.fullmatch(value):
            repository = value
        else:
            problems.append("fixes.repository must be owner/name")
    if "labels" in got:
        if _texts(got["labels"]):
            labels = tuple(got["labels"])
        else:
            problems.append("fixes.labels must be a list of non-empty texts")
        if "repository" not in got:
            problems.append("fixes.labels needs fixes.repository")
    if "note_command" in got:
        value = got["note_command"]
        program = _expanded(value[0], user_dir) if _texts(value) and value else ""
        if program:
            note = (program,) + tuple(value[1:])
        else:
            problems.append("fixes.note_command must be a list of texts, the first an absolute path to a program")
        if "repository" not in got:
            problems.append("fixes.note_command needs fixes.repository")
    if problems:
        return None, problems
    return Settings(folder, skip, repository, labels, note), []
