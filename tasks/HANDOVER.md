# Handover: Skein V1 build

This note is for the next person or agent who continues the V1 build. It says
where the work stopped, how to continue, and what to watch out for.

## Where the work stopped

- Stages 0 to 6 are done: 43 of 57 tasks, T0.1 to T6.5. Each task has its own
  commit and a report in `tasks/reports/T<id>.md`.
- The last commit is `77b201c` ("T6.5: Add smoke tests for processes, masking
  and portable jobs") on `main`. Nothing has been pushed.
- `make check` passes: 611 tests, plus ruff, formatting, mypy (strict) and
  the import contracts.
- The next task is **T7.1 · The start kind** (`tasks/07-when-watch-wait.md`).
- Stages 7, 8 and 9 are still open (14 tasks). Stop after T9.4. Do not start
  phase 2 of the roadmap.

## How to continue

1. Read `AGENTS.md` and `tasks/README.md`. They hold the working rules.
2. Open `tasks/STATUS.md` and take the first unchecked task.
3. Read the task in its stage file (for example `tasks/07-when-watch-wait.md`)
   and the docs it points to. The docs are the specification. If the code and
   the docs disagree, the code is wrong.
4. Build the task. Run its "Done when" commands and `make check`.
5. If the design is unclear, take the smallest decision that fits the docs.
   Add a row to `docs/DECISIONS.md`, at the end of "Decisions made during
   implementation". The columns are question, decision and task id.
6. Tick the task in `tasks/STATUS.md`. Write `tasks/reports/T<id>.md` with
   the same sections as earlier reports: Changes, Tests, Validation,
   Decisions.
7. Commit once per task. Start the message with the task id, for example
   `T7.1: Add the start kind`.

Never weaken or delete a test to make it pass.

## Environment

- `uv` lives at `~/.local/bin/uv`. Python is 3.13. Run
  `export PATH=$HOME/.local/bin:$PATH` first.
- If you must relock, use
  `uv lock --no-config --default-index https://pypi.org/simple`. The machine's
  default index config does not work for this project.
- A useful check command:
  `make fmt >/dev/null 2>&1; make check > /tmp/skein_check.log 2>&1; echo $?`.
  Use `&&` before `git commit`, so a failed check stops the commit.
- `make check` runs ruff, `ruff format --check`, mypy strict, `lint-imports`
  and pytest. One import contract forbids executors and kinds from importing
  the top `skein` package or `skein.api`.

## Things to know

- **Untracked `.idea/`:** this folder belongs to the user. Never commit it.
  Stage only the paths you changed, usually
  `git add src tests tasks docs`, plus `examples`, `pyproject.toml`,
  `uv.lock` or `skein.toml` when they change.
- **Secrets in tests:** use placeholder values such as `changeme-...`.
  Realistic fake tokens trigger the secret scanner and block the commit.
- **Run folders:** running a feature by hand writes `.runs/` into the
  project, for example `examples/skein_sample/.runs/`. Git ignores it, and
  `copy_sample` skips it. Delete it when you are done.
  `tests/conftest.py` sends run folders made by tests to the pytest temp
  folder.
- **Reference names:** a line's reference name must not match a scenario
  name or another reference name (problem `P010`). Use `As:` to rename a
  line.
- **Test projects:** the steps for matrix-row tests live in
  `tests/smoke/projects/` and `tests/features/projects/`, not in the sample
  package. `tests/smoke/support.py` copies the `processes` smoke project.

## Open points carried into stage 7

- **Row 2:** this row still uses `tests/features/projects/route-new-mr-then.feature`
  in place of the real route feature. T7.5 must switch it back to the sample
  feature once the start kind and the wait kind exist (see the T4.6 row in
  `docs/DECISIONS.md`).
- **Lost output on a crash:** the worker masks stdout and stderr through a
  pipe when a job has secrets. If a worker crashes, output still in the pipe
  can be lost (T6.5 decision).
- **Live step logs:** the console shows a job's step log only when the job
  ends. Live streaming is left for later (T6.3 decision).
- **Masked-output warnings:** the runtime finds them by looking for a fixed
  line (`OUTPUT_MASKED` in `env/masking.py`) in `step.log`. It looks only
  for jobs that have secrets.

## Code map

| Path | What it holds |
| --- | --- |
| `src/skein/language/` | Lexer, parser and references for `.feature` files |
| `src/skein/model/` | Data types: feature, plan, job, result, context, protocols |
| `src/skein/sdk/` | Step classes, decorators, `Retry`, `File`, drivers, fakes |
| `src/skein/registry/` | Loads steps, kinds, executors and drivers |
| `src/skein/planner/` | Matches and binds lines, builds the graph, checks the plan |
| `src/skein/engine/` | Controller, frames, runtime, failure decisions |
| `src/skein/kinds/` | Task, scenario, Each, attempts, hooks, checks |
| `src/skein/executors/` | Inline executor (tests) and local executor (subprocess) |
| `src/skein/worker/` | Worker entry point (`python -m skein.worker`) and job execution |
| `src/skein/storage/` | Run layout, journal, snapshots, logs, console |
| `src/skein/env/` | Configuration, environment resolution, masking |
| `src/skein/api.py`, `cli.py` | `Skein` API and the `skein` command |
| `src/skein/testing/` | `run_feature`, `fake` and the pytest plugin |
| `examples/skein_sample/` | The sample project used by many tests |
