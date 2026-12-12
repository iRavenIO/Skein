# Stage 14 · Version 0.3.0: run controls and command packages

This adds four ways to control and inspect a run from the command line, and one way for other packages to add commands to `skein` ([docs/21](../../docs/21-run-controls.md)). The feature language, the step contract, the drivers' contract and the interface number (0) do not change.

## What it adds

| Command | What it does |
|---|---|
| `skein run <feature> --to <stop>` | runs until a line has run, then pauses the run (exit 3) |
| `skein run <feature> --pause` | pauses after every line; in a terminal, asks what to do next |
| `skein rerun <run> --from <stop>` | a new run that reuses an old run up to a line, and runs from that line again |
| `skein show <run> [<stop>]` | what a run did, or everything about one line of it |
| entry points `skein.commands` | other packages (such as `skein-tools`) add commands to `skein` |

A stop is a line number or a key. New problem codes: `P033` (a stop matches no line), `P034` (a stop names a line the engine does not execute), `P035` (`rerun --from`: a line before the cut changed).

## Tasks

| Task | Commit | Result |
|---|---|---|
| T14.1 | Stops and line hashes in the planner | `planner/stops.py`; `line_hash` in `plan.json`, not in the plan hash |
| T14.2 | `--to` | the stop check before every decision; `stopped` and `controls` in `run.json` |
| T14.3 | `--pause` | the terminal prompt (Enter, `c`, `s`, `q`); one line per call without a terminal |
| T14.4 | `rerun --from` | `storage/prefix.py`, `engine/rerun.py`, `Skein.rerun`, `rerun_of` |
| T14.5 | `show` | `storage/show.py`, `Skein.show`, `resume last` |
| T14.6 | `skein.commands` | `skein.sdk.Command`; the CLI loads the group, not for `--version` |
| T14.7 | Docs, version 0.3.0 | docs/03, 11, 13, 15, 21, README, AGENTS, CHANGELOG |

Each task has its report in `tasks/reports/T14.*.md`; the decisions are rows of `docs/DECISIONS.md` marked T14.1 to T14.6.

## Compatibility

- Runs made by 0.2.x resume as before: their `run.json` has no `controls`, `stopped` or `rerun_of` and their `plan.json` no `line_hash`. `tests/data/run-0.2.2/` holds a run made by skein 0.2.2 (paused by a `WAIT` line); a test resumes it and another checks that its plan still hashes to the value in its journal.
- A 0.2.x run cannot be the old run of `rerun --from` (no line hashes): exit 2, "start a new run".

## Tests

- New: `tests/unit/planner/test_stops.py`, `tests/unit/engine/test_controls.py`, `tests/unit/storage/test_prefix.py`, `tests/unit/test_cli_pause.py`, `tests/unit/test_show.py`, `tests/unit/test_cli_commands.py`, `tests/features/test_v030_{to,pause,rerun,show}.py`.
- `make check`: passed, 1616 tests (1523 before the stage).

## Open

- `cli.py` (681 lines) and `api.py` (1093 lines) are past the guide of about 300 lines per module; splitting them is left for a separate change.
