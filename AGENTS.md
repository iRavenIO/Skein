# Instructions for coding agents

This repository holds **Skein**: its design in `docs/`, its code in `src/skein/`, and the task plan it was built from in `tasks/`.

## Where the project stands

- **Version 0.3.0.** V1, the local proof of concept and phase 1 of the [roadmap](docs/14-roadmap.md), is built (Stages 0 to 9, version 0.1.0). Stage 10 fixed the problems found in the review of 0.1.0 (version 0.1.1). Stage 11 added `Each` over large sources (version 0.1.2). Stage 12 added driver settings, core services, the run log, the interface number, `skein lint` and `skein docs` (version 0.2.0). Stage 13 brought the language of 0.2.1: keywords in capitals, marks, root lines, outlines with `PER`, scopes and keys, data tables, validation rules and the result cache (version 0.2.1, [docs/20](docs/20-language-0.2.1.md)). Version 0.2.2 added `Driver.features`. Stage 14 added run controls (`run --to`, `run --pause`, `rerun --from`, `show`) and command packages (`skein.commands`) (version 0.3.0, [docs/21](docs/21-run-controls.md)).
- Stages 0 to 14 in `tasks/STATUS.md` are ticked. Each task has a report in `tasks/reports/T<id>.md`; `tasks/reports/PR-v0.2.1.md` describes Stage 13 and `tasks/reports/PR-v0.3.0.md` Stage 14.
- **The 0.2.1 work is complete in the three repositories**: the core (this one), the drivers (`../Drivers`: `files`, `model`, `search`, version 0.1.0) and the steps (`../Steps`: `data` and `ai`, version 0.1.0, with the `ticket-triage` example). Features written for 0.2.0 are migrated with `scripts/migrate_features.py`.
- **Stage 14 is done** (version 0.3.0, [tasks/14-v0.3.0.md](tasks/14-v0.3.0.md)). The work goes on in `../Tools` (`skein-tools`), which needs `skein.commands`. What comes after that (a driver for S3, passes that run at the same time) is not planned yet: stop and ask before starting it.
- Across repositories (order of work, shared rules, prerequisites): see [../AGENTS.md](../AGENTS.md).
- Items still open for review before phase 2 are listed under "Fixed in 0.1.1" in `tasks/reports/T9.2.md`.

## Before you change anything

1. Read `README.md`, then every file in `docs/` in number order (`01` to `21`, then `DECISIONS.md`). The docs are the specification; `20` is the record of the 0.2.1 change.
2. Read `tasks/README.md`. Its working rules apply to any new stage.
3. Take the first unchecked task in `tasks/STATUS.md` and follow its file. When every task is checked, go on as `../AGENTS.md` says.

## The short version of the rules

- One task at a time, in order. A task is done only when its "Done when" commands pass.
- The docs decide. If code and docs disagree, the code is wrong.
- A bug fix starts with a test that fails on the current code.
- Never weaken or delete a test to make it pass.
- After each task: run `make check`, tick the task in `tasks/STATUS.md`, write its report, commit.
- If the design is unclear or wrong, do not guess silently: take the smallest decision that fits the docs, record it in `docs/DECISIONS.md` under "Decisions made during implementation", and continue.
- Lock dependencies against public PyPI only: `UV_INDEX_URL=https://pypi.org/simple uv lock`. `tests/test_lock_file.py` fails otherwise.

## Commands

```console
uv sync                 # create the environment
make check              # ruff, format, mypy (src strict, tests), import-linter, pytest
uv run pytest tests/unit -q
uv run pytest tests/features -q
uv run pytest tests/smoke -q
```
