"""A test file that starts processes takes their environment from `testenv`.

Every Python file under `tests/` that imports `subprocess` must import `testenv`.
`missing_testenv` decides that from the source text; a file that cannot be read as Python is
reported too, never passed. The last tests check what `testenv.env` withholds.
"""

import ast
import os
import unittest
from pathlib import Path
from unittest import mock

import testenv

TESTS = Path(__file__).resolve().parents[1]


def imported_modules(source):
    """The top-level names of every module the source imports, at any depth."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def missing_testenv(sources):
    """The names, sorted, of the files that import `subprocess` without `testenv` or cannot be parsed."""
    found = []
    for name, source in sources.items():
        try:
            names = imported_modules(source)
        except (SyntaxError, ValueError):
            found.append(name)
            continue
        if "subprocess" in names and "testenv" not in names:
            found.append(name)
    return sorted(found)


class TheDecision(unittest.TestCase):
    CASES = (
        ("imports neither", "import os\n", False),
        ("imports both", "import subprocess\nimport testenv\n", False),
        ("imports testenv from", "import subprocess\nfrom testenv import env\n", False),
        ("imports testenv only", "import testenv\n", False),
        ("subprocess alone", "import subprocess\n", True),
        ("from subprocess", "from subprocess import run\n", True),
        ("subprocess inside a function", "def f():\n    import subprocess\n", True),
        ("one name of a list", "import os, subprocess\n", True),
        ("a comment naming testenv", "import subprocess  # testenv\n", True),
        ("not Python", "def (:\n", True),
    )

    def test_each_case(self):
        for label, source, reported in self.CASES:
            with self.subTest(label=label):
                self.assertEqual(missing_testenv({"x.py": source}), ["x.py"] if reported else [])


class TheTestsFolder(unittest.TestCase):
    def test_every_file_that_starts_processes_imports_testenv(self):
        sources = {str(path.relative_to(TESTS)): path.read_text(encoding="utf-8") for path in TESTS.rglob("*.py")}
        self.assertIn("by_value/test_the_hooks.py", sources)
        self.assertEqual(missing_testenv(sources), [])


class WhatIsPassedOn(unittest.TestCase):
    def test_the_callers_git_burl_xdg_and_claude_variables_are_withheld(self):
        planted = {name: "planted" for name in
                   ("GIT_DIR", "BURL_SETTINGS", "XDG_STATE_HOME", "CLAUDE_CODE_SESSION_ID", "HOME")}
        with mock.patch.dict(os.environ, {**planted, "KEPT_VARIABLE": "kept"}):
            made = testenv.env("/stand-in")
        self.assertEqual(made["HOME"], "/stand-in")
        self.assertEqual(made["KEPT_VARIABLE"], "kept")
        self.assertEqual([k for k in made if k.startswith(testenv.WITHHELD)], [])


if __name__ == "__main__":
    unittest.main()
