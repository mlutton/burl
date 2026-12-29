"""Neither the package nor the launchers can start a process or reach the network.

The source of `burl/` and `bin/` is read with `ast`: no import of a module that does either,
and no `os` function that starts a process. A file that cannot be read as Python is reported.
"""

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULES = ("subprocess", "socket", "urllib", "http", "ssl", "asyncio", "multiprocessing", "ctypes")
OS_PREFIXES = ("system", "exec", "spawn", "posix_spawn", "popen", "fork")


def forbidden(source):
    """What the source imports or names that starts a process or reaches the network."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return ["not readable as Python"]
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] in MODULES]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            top = node.module.split(".")[0]
            if top in MODULES:
                found.append(node.module)
            elif top == "os":
                found += [f"os.{a.name}" for a in node.names if a.name == "*" or a.name.startswith(OS_PREFIXES)]
        elif (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os"
              and node.attr.startswith(OS_PREFIXES)):
            found.append(f"os.{node.attr}")
    return found


class TheDecision(unittest.TestCase):
    def test_each_case(self):
        for source in ("import subprocess", "from subprocess import run", "import os, socket",
                       "import urllib.request", "from http import client", "def f():\n    import ssl",
                       "import asyncio", "import multiprocessing.pool", "import ctypes", "os.system('x')",
                       "os.execv('x', [])", "os.spawnl(0, 'x')", "os.posix_spawn('x', [], {})", "os.popen('x')",
                       "os.fork()", "os.forkpty()", "from os import system", "from os import *", "def (:"):
            with self.subTest(source=source):
                self.assertTrue(forbidden(source))
        for source in ("import os", "os.path.join('a')", "from os import path", "from burl.shell import files"):
            with self.subTest(source=source):
                self.assertEqual(forbidden(source), [])


class TheSource(unittest.TestCase):
    def test_no_file_of_the_package_or_the_launchers_does_either(self):
        files = sorted((ROOT / "burl").rglob("*.py")) + sorted((ROOT / "bin").iterdir())
        files = [f for f in files if f.is_file()]
        self.assertIn(ROOT / "bin" / "session-friction", files)
        self.assertIn(ROOT / "burl" / "shell" / "hook.py", files)
        found = {str(f.relative_to(ROOT)): forbidden(f.read_text(encoding="utf-8")) for f in files}
        self.assertEqual({name: names for name, names in found.items() if names}, {})


if __name__ == "__main__":
    unittest.main()
