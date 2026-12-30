"""By-value tests of burl/core/settings.py, and of the example settings file."""

import tomllib
import unittest
from pathlib import Path

from burl.core import settings as core

ROOT = Path(__file__).resolve().parents[2]
USER = "/stand-in"


class Places(unittest.TestCase):
    def test_where_the_settings_file_is(self):
        table = [
            ({}, ("/stand-in/.config/burl/settings.toml", False)),
            ({"XDG_CONFIG_HOME": "/conf"}, ("/conf/burl/settings.toml", False)),
            ({"XDG_CONFIG_HOME": "relative"}, ("/stand-in/.config/burl/settings.toml", False)),
            ({"BURL_SETTINGS": "/x.toml", "XDG_CONFIG_HOME": "/conf"}, ("/x.toml", True)),
            ({"BURL_SETTINGS": ""}, ("/stand-in/.config/burl/settings.toml", False)),
        ]
        for env, want in table:
            with self.subTest(env=env):
                self.assertEqual(core.settings_path(env, USER), (*want, ""))
        self.assertTrue(core.settings_path({"BURL_SETTINGS": "x.toml"}, USER)[2])

    def test_the_default_folder(self):
        self.assertEqual(core.default_folder({}, USER), "/stand-in/.local/state/burl")
        self.assertEqual(core.default_folder({"XDG_STATE_HOME": "/s"}, USER), "/s/burl")
        self.assertEqual(core.default_folder({"XDG_STATE_HOME": "s"}, USER), "/stand-in/.local/state/burl")
        self.assertEqual(core.default_folder({}, "relative"), "")


class Values(unittest.TestCase):
    def parse(self, text):
        return core.parse_settings(tomllib.loads(text), USER)

    def test_every_setting(self):
        got, problems = self.parse(
            '[flags]\nfolder = "~/flags"\nskip_when_set = ["LAUNCHED"]\n'
            '[fixes]\nrepository = "someone/some.repo"\nlabels = ["needs triage"]\n'
            'note_command = ["~/bin/note", "--new"]\n')
        self.assertEqual(problems, [])
        self.assertEqual(got, core.Settings("/stand-in/flags", ("LAUNCHED",), "someone/some.repo",
                                            ("needs triage",), ("/stand-in/bin/note", "--new")))

    def test_an_empty_file_sets_nothing(self):
        self.assertEqual(self.parse(""), (core.NONE, []))
        self.assertEqual(self.parse("[flags]\n[fixes]\n"), (core.NONE, []))

    def test_each_problem_names_the_key(self):
        repo = '[fixes]\nrepository = "someone/repo"\n'
        table = [
            ("[flag]\n", "flag"),
            ("flags = 1\n", "flags"),
            ('folder = "/x"\n', "folder"),
            ('[flags]\nfolders = "/x"\n', "folders"),
            ('[flags]\nfolder = "relative"\n', "flags.folder"),
            ('[flags]\nfolder = "~other/x"\n', "flags.folder"),
            ("[flags]\nfolder = 3\n", "flags.folder"),
            ('[flags]\nskip_when_set = "A"\n', "flags.skip_when_set"),
            ('[flags]\nskip_when_set = ["A=B"]\n', "flags.skip_when_set"),
            ('[fixes]\nrepository = "<owner>/<name>"\n', "fixes.repository"),
            ('[fixes]\nrepository = "owner"\n', "fixes.repository"),
            ('[fixes]\nrepository = "owner/name/more"\n', "fixes.repository"),
            ('[fixes]\nrepository = "owner/.."\n', "fixes.repository"),
            ('[fixes]\nrepository = "owner/name\\n"\n', "fixes.repository"),
            ('[fixes]\nrepository = ""\n', "fixes.repository"),
            ('[fixes]\nlabels = ["a"]\n', "fixes.labels needs fixes.repository"),
            (repo + 'labels = "a"\n', "fixes.labels"),
            (repo + 'labels = [""]\n', "fixes.labels"),
            (repo + "note_command = []\n", "fixes.note_command"),
            (repo + 'note_command = "/n"\n', "fixes.note_command"),
            (repo + 'note_command = ["note"]\n', "fixes.note_command"),
            (repo + 'note_command = ["/n", 1]\n', "fixes.note_command"),
            ('[fixes]\nnote_command = ["/n"]\n', "fixes.note_command needs fixes.repository"),
        ]
        for text, named in table:
            with self.subTest(text=text):
                got, problems = self.parse(text)
                self.assertIsNone(got)
                self.assertIn(named, "; ".join(problems))


class TheExample(unittest.TestCase):
    text = (ROOT / "examples" / "settings.toml").read_text(encoding="utf-8")

    def test_as_it_stands_it_sets_nothing(self):
        self.assertEqual(tomllib.loads(self.text), {})

    def test_uncommented_every_key_is_known_and_only_the_placeholder_is_refused(self):
        # A line that would act starts with "#" and no space; prose starts with "# ".
        acting = "\n".join(line[1:] for line in self.text.split("\n")
                           if line.startswith("#") and line[1:2] not in (" ", ""))
        table = tomllib.loads(acting)
        self.assertEqual({k: sorted(v) for k, v in table.items()}, {k: sorted(v) for k, v in core.KEYS.items()})
        self.assertEqual(core.parse_settings(table, USER), (None, ["fixes.repository must be owner/name"]))
        table["fixes"]["repository"] = "someone/repo"
        self.assertEqual(core.parse_settings(table, USER)[1], [])


if __name__ == "__main__":
    unittest.main()
