# burl

burl says what happened in a coding-agent session (Claude Code) and what to fix.

- A hook flags friction while a session runs: a call that was refused, denied, failed or repeated, and an interruption.
- A command shows a session's flags and the messages you typed in it.
- A skill, `/session-review`, turns those into at most five findings. When you have named where fixes go, it asks you yes, later or no on each.

The reader has not yet run on a real transcript. The first real review is the test.

## Use

In a session, type `/session-review`, with a session id to review an earlier one.

The command, which the skill runs and you can run yourself:

```
session-review settings          the settings in use
session-review show [SESSION]    your messages and the friction flags
session-review done [SESSION]    mark the session reviewed, up to now
session-review pending           sessions with flags that nobody has reviewed
```

`SESSION` is a session id or its first 8 or more characters. Without it, the session that runs the command. `show` reads the transcript itself, so it also works without the hook. When the transcript is gone it prints the stored flags, without detail or messages. What `show` prints goes to the terminal only and is stored nowhere.

Exit codes: 0 done, 1 refused (nothing was written), 2 usage error or unexpected error.

When you start a new session, or use `/clear`, the hook adds one line of context naming earlier sessions with three or more unreviewed flags, used between 2 hours and 14 days ago.

## Where fixes go

Nowhere, until you say. The settings file names the target repository, the labels and the note command, and none of them has a default. With no settings file, or no repository in it, the skill shows its findings and opens nothing.

With `fixes.repository` set, each finding you answer "yes" becomes part of a pull request (small) or a ticket (large) in that repository. A "later" is handed to `fixes.note_command`, when set, as one JSON object on standard input with `session`, `kind` (`friction` or `improvement`), `subject`, `what` and `suggest`.

The settings file is `$BURL_SETTINGS` (an absolute path to a file that exists), else `$XDG_CONFIG_HOME/burl/settings.toml`, else `~/.config/burl/settings.toml`. [examples/settings.toml](examples/settings.toml) lists every key. An unknown table or key, a wrong type or a bad value is a problem, never ignored: the command refuses and the hook stores no flags.

## The transcript reader

burl has its own reader, in [burl/core/transcript.py](burl/core/transcript.py), and does not call mlutton/tally, which also reads Claude Code session files.

- Tally's one command, `ingest`, stores token counts for each model call, and session identity, in a database. It reads no tool results for what went wrong, no refusals, interruptions or typed messages, and its design keeps raw text out of its database. Its output cannot answer what this repository asks.
- The two fail in opposite ways on purpose. Tally stops at a file holding a line it cannot count, since a wrong sum is worse than none. This reader skips the line, counts it and goes on, since a missed flag costs little.
- What the two share is decoding a line of JSON.

This is worth revisiting if tally offers a command that prints a session's events.

The format is undocumented. A line is not known when it is not JSON or not an object, when its `type` is not in the reader's list, or when a line of a type the reader reads has a part of another shape. A last line still being written counts too. Blank lines and sidechain lines are not counted. `show` always prints the count, and `pending` prints the total when it is not zero.

## What a flag stores

A flag is its time, its kind and the tool's name. Never tool output, a command, a message or the session's title. A tool name that is not plain is stored as `unknown`.

The record around a session's flags holds a version, the session id, the transcript's path, the time of its last line and the count of unknown lines. `done` adds one file holding the time of the review. A session with unknown lines and no flags is stored too, so that a changed format is not silent.

The flags folder is `flags.folder`, else `$XDG_STATE_HOME/burl`, else `~/.local/state/burl`. Files in it are readable by their owner only. It must be outside every repository: when it or any parent holds `.git`, the command refuses and the hook stores nothing. If your own top folder is a repository, set `flags.folder` to a folder outside it. A session's files are deleted when a new session starts and none of them changed in 30 days.

## When something goes wrong

- The hook never blocks a session. It exits 0 with nothing on standard error, whatever happens, and prints only the reminder.
- It calls no model, makes no network request and starts no process.
- An error is recorded as one line in `errors.log` in the flags folder: time, event, the kind of error, and the burl file and line. No message, transcript path or input text. The newest 50 are kept, for 30 days at most. An `errors.log` there that holds anything else is left as it is, and nothing is recorded.
- `show` and `pending` show recorded errors. `pending` and `settings` say when the flags folder cannot be written, since then nothing could be recorded.
- A transcript over 100 MB is not read: the hook records `transcript-too-large`, and `show` says so and prints the stored flags, if there are any.
- When the settings cannot be used, the error goes to the default flags folder.
- In a headless session (`$CLAUDE_CODE_ENTRYPOINT` starts with `sdk`), and in one where a variable named in `flags.skip_when_set` is set, the hook does nothing.

## Install

Needs Python 3.12 or later as `python3`. Nothing else.

1. Clone this repository and check out the commit you want to pin:

   ```
   git clone <this repository's URL> /absolute/path/to/burl
   git -C /absolute/path/to/burl checkout <commit>
   ```

2. Put the command on your `PATH`, and give Claude Code the skill:

   ```
   ln -s /absolute/path/to/burl/bin/session-review <a folder on your PATH>/session-review
   mkdir -p ~/.claude/skills
   ln -s /absolute/path/to/burl/skills/session-review ~/.claude/skills/session-review
   ```

3. Add the hook to your Claude Code settings (`~/.claude/settings.json`), beside any hooks already there:

   ```json
   {
     "hooks": {
       "Stop": [
         {"hooks": [{"type": "command", "command": "/absolute/path/to/burl/bin/session-friction", "timeout": 30}]}
       ],
       "SessionStart": [
         {"hooks": [{"type": "command", "command": "/absolute/path/to/burl/bin/session-friction", "timeout": 10}]}
       ]
     }
   }
   ```

4. If you want fixes opened somewhere, or another flags folder, write the settings file from [examples/settings.toml](examples/settings.toml) and check it with `session-review settings`.

Another repository installs burl the same way: keep a clone at a pinned commit, and point the links and the hook at it. To update, check out a newer commit.

To uninstall, remove the two hook entries and the two links, then the clone, the settings file and the flags folder.

## Layout

- `burl/core`: decisions, as pure modules.
- `burl/shell`: everything that reads or writes a file, a clock or the environment.
- `bin`: the hook and the command.
- `skills/session-review`: the skill.

## Checking a change

Python 3.12 or later, standard library only. The supported versions, 3.12, 3.13 and 3.14, are listed in `checks/python-versions`.

```
./checks/all.sh
```

The stages, in order: `imports` (every module imports, and every import written inside a function resolves), `tests` (the whole suite, `python3 -m unittest discover -s tests/by_value`), then `tests on X.Y` for each other listed version. Every listed version must be installed: `pythonX.Y` on `PATH`, or one that `uv python find` finds (`uv python install X.Y`). Exit 0 means it passed, 1 that a stage failed, 2 that it could not run, 3 that an argument was given. The hosted job (`.github/workflows/check.yml`) runs the same file for every pull request and every push to `main`, one job per listed version.

Each stage runs under a file-size limit of 200,000 blocks, an address-space limit of 4,000,000 KB and a 300-second timeout.

The shared standards and core check, kept in mlutton/reed, are added in a separate change.

## Commit hooks

Once per clone: `git config core.hooksPath .githooks`, and `git config burl.privateScan <the private-text scan program>`. The hooks refuse a commit whose author or committer is not the clone's GitHub no-reply address, and a commit whose message or staged files fail the scan. `git commit --no-verify` and commits made by rebase, cherry-pick or am are not covered.
