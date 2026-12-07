# Instructions for coding agents

This repository holds **Skein**: its design in `docs/`, its code, and the task plan it was built from. Version 0.1.0 (V1, the local proof of concept, phase 1 of the roadmap) is built. The current work is **Stage 10, version 0.1.1**: fixing the problems found in the review of 0.1.0 (`tasks/10-v0.1.1.md`).

## Start here

1. Read `README.md`, then every file in `docs/` in number order (`01` to `16`, then `DECISIONS.md`). The docs are the specification.
2. Read `tasks/README.md`. It has the working rules. Follow them exactly.
3. Open `tasks/STATUS.md`, find the first task that is not checked, and do it.
4. Repeat until every task is checked. Then stop. Do not start phase 2.

For Stage 10, also follow the extra rules at the top of `tasks/10-v0.1.1.md`: test first, and a bug that does not reproduce keeps its test and is reported as not reproduced.

## The short version of the rules

- One task at a time, in order. A task is done only when its "Done when" commands pass.
- The docs decide. If code and docs disagree, the code is wrong.
- Never weaken or delete a test to make it pass.
- After each task: run `make check`, tick the task in `tasks/STATUS.md`, commit.
- If the design is unclear or wrong, do not guess silently: take the smallest decision that fits the docs, record it in `docs/DECISIONS.md` under "Decisions made during implementation", and continue.

## Commands

```console
uv sync                 # create the environment
make check              # ruff, mypy, import-linter, pytest: must pass before every commit
uv run pytest tests/unit -q
uv run pytest tests/features -q
uv run pytest tests/smoke -q
```
