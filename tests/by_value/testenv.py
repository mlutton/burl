"""The environment a test passes to a process it starts.

A git hook sets `GIT_*` variables, and a process that inherits them works on the caller's
repository instead of the test's throwaway one. A process that reads the caller's settings,
state or session variables would act on the caller's own files. So none of those are passed
on, and `HOME` is always a folder the test made.
"""
import os

WITHHELD = ("GIT_", "BURL_", "XDG_", "CLAUDE_")


def env(stand_in, **extra):
    """The caller's environment without the withheld variables, with `HOME` set to stand_in."""
    kept = {key: value for key, value in os.environ.items() if not key.startswith(WITHHELD)}
    return {**kept, "HOME": str(stand_in), **extra}
