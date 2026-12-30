# Working on burl

This is a public repository: nothing in any file, commit message or pull request may hold contact details, credentials, personal data, private paths, host names, network addresses, a person's name, a link to a session, or a private ticket number. No real transcript, flag file or tool output goes in, tests included: fixtures are written by hand.

## Everyone

- Work in your own git worktree beside the clone, made from `origin/main`. Leave the main clone and other worktrees as they are.
- The rules are this file and `README.md`. The shared standards and core check, kept in mlutton/reed, are added in a separate change.
- burl has one job: say what happened in a coding-agent session and what to fix. Nothing else goes in.
- The core is `burl/core`: pure decisions, with the time passed in as a value, importing nothing with effects. Effects go in `burl/shell`. Standard library only, Python 3.12 or later.
- The transcript format is read in one place, `burl/core/transcript.py`. A line it does not know is counted, never guessed at.
- The check command is `./checks/all.sh`. It takes no arguments. Exit 0: it passed. Exit 1: a stage failed. Exit 2: it could not run; stop and report, and install nothing.
- A test run by hand starts under `ulimit -f 200000; ulimit -v 4000000`. New tests go in `tests/by_value/` as `test_*.py`, or the check never runs them.
- A test file that starts a process takes its environment from `tests/by_value/testenv.py`.
- The commit hooks are switched on once per clone by its owner (`README.md`, "Commit hooks"). Never use `--no-verify`; a refused commit means fix the text or stop and report.
- A pull request body follows `.github/pull_request_template.md`, including "Red first" and "Merge danger", and says that an AI agent opened it.
- Merging and repository settings are the owner's.
