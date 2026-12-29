"""Finds and reads the settings file and says which flags folder is in use."""

import collections
import os
import tomllib

from burl.core import settings as core
from burl.shell import files

SETTINGS_LIMIT = 64 * 1024

# path: the settings file read, or "" for none. settings: None when there are problems.
# folder: the flags folder to use; default: the folder used when no setting names one.
Loaded = collections.namedtuple("Loaded", "path settings problems folder default")


def load(env):
    """env: a mapping of environment variables."""
    user_dir = os.path.expanduser("~")
    default = core.default_folder(env, user_dir)
    path, required, problem = core.settings_path(env, user_dir)
    if problem:
        return Loaded("", None, [problem], default, default)
    try:
        if not required:
            os.lstat(path)
        table = tomllib.loads(files.read_file(path, SETTINGS_LIMIT).decode("utf-8"))
    except (FileNotFoundError, NotADirectoryError) as error:
        if required or os.path.lexists(path):
            return Loaded(path, None, [f"cannot be read: {type(error).__name__}"], default, default)
        path, table = "", {}
    except (OSError, files.Unreadable) as error:
        return Loaded(path, None, [f"cannot be read: {type(error).__name__}"], default, default)
    except (ValueError, RecursionError) as error:  # not UTF-8, or not TOML
        return Loaded(path, None, [f"is not valid TOML: {ascii(str(error))}"], default, default)
    values, problems = core.parse_settings(table, user_dir)
    folder = (values.folder if values else None) or default
    if not folder and not problems:
        problems, values = ["no absolute flags folder can be made; set flags.folder"], None
    return Loaded(path, values, problems, folder, default)
