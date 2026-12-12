# Tasks: building Skein V1

V1 is phase 1 of the [roadmap](../docs/14-roadmap.md): the core, the five kinds, the `local` and `inline` executors, the journal and resume, `skein.testing`, the CLI and the Python API, and the sample package running on fakes. V1 is finished when every row of the [test matrix](../docs/12-testing.md#the-test-matrix) passes.

## The stages

| Stage | File | Result | Matrix rows |
|---|---|---|---|
| 0 | [00-setup.md](00-setup.md) | an installable, empty package with tooling and CI | — |
| 1 | [01-model-language.md](01-model-language.md) | a feature file is parsed into the model | — |
| 2 | [02-sdk-registry-planner.md](02-sdk-registry-planner.md) | `skein plan`, `skein check`, `skein list` work | 30–40, 48–50, 58 |
| 3 | [03-worker-inline-task.md](03-worker-inline-task.md) | a straight-line feature runs in tests on fakes | 11, 23, 43, 52 |
| 4 | [04-control-flow.md](04-control-flow.md) | routes, jumps, calls, `Each`, `Return`, loop caps | 2–10 |
| 5 | [05-failure.md](05-failure.md) | retries, hooks, local and global handlers | 13–15, 18–20, 22, 51, 57 |
| 6 | [06-local-executor-cli.md](06-local-executor-cli.md) | `skein run` from the shell, subprocesses, masking | 16, 17, 41, 42, 44, 45, 59 |
| 7 | [07-when-watch-wait.md](07-when-watch-wait.md) | `When`, `Watch`, `Wait`, metrics, pause | 1, 12, 21, 24–26, 53, 54 |
| 8 | [08-resume-dryrun-catalog.md](08-resume-dryrun-catalog.md) | resume, dry run, catalog, lock file | 27–29, 46, 47, 55, 56 |
| 9 | [09-finish.md](09-finish.md) | the whole matrix green, docs in sync, version 0.1.0 | all |
| 10 | [10-v0.1.1.md](10-v0.1.1.md) | every bug found in the review of 0.1.0 fixed and tested, version 0.1.1 | all, plus new regression tests |
| 11 | [11-v0.1.2.md](11-v0.1.2.md) | `Each` over indexed list files and over byte chunks, snapshots, a cap on `results`, version 0.1.2 | all, plus four new rows |
| 12 | [12-v0.2.0.md](12-v0.2.0.md) | driver settings, core services, the run log, `skein config`, interface 0, `skein lint`, `skein docs`, version 0.2.0 | all, plus two new rows |
| 13 | [13-v0.2.1.md](13-v0.2.1.md) | the language of 0.2.1: capitals, marks, root lines, outlines with `PER`, scopes, data tables, validation rules, the result cache, version 0.2.1 | all, plus rows 66 to 75 |
| 14 | [14-v0.3.0.md](14-v0.3.0.md) | run controls (`--to`, `--pause`, `rerun --from`, `show`) and command packages (`skein.commands`), version 0.3.0 | all |

Progress is tracked in [STATUS.md](STATUS.md).

After Stage 13, the work continues in two other repositories, each with its own `tasks/`: first [skein-drivers](https://github.com/iRavenIO/skein-drivers), then [skein-steps](https://github.com/iRavenIO/skein-steps). Clone them beside this one (`../Drivers`, `../Steps`).

## Working rules

### Order

1. Do tasks in the order of `STATUS.md`. Do not skip ahead, and do not start a stage before the previous one is fully checked.
2. Before the first task of a stage, read the docs listed at the top of that stage file again.
3. One task, one commit. The commit message starts with the task id: `T2.3: compile step patterns`.

### What "done" means

A task is done when all of these hold:

- everything under **Build** exists,
- every test under **Tests** exists and passes,
- every command under **Done when** succeeds,
- `make check` passes (ruff, mypy, import-linter, the whole test suite so far).

Then tick the task in `STATUS.md` and commit. If a later task breaks an earlier test, fix it before going on.

### The docs are the specification

- `docs/` says what to build. The task files say in which order and how to check it. When a task file and a doc disagree, the doc wins; fix the task file in the same commit.
- Names in the docs (modules, classes, functions, fields, keywords, CLI flags, file names in `.runs/`) are part of the specification. Use them exactly.
- The import rule in [docs/02](../docs/02-architecture.md#the-import-rule) is enforced by import-linter from task T0.3 on. Never add an ignore to get around it.

### When something is unclear or wrong

Do not stop and do not guess silently.

1. Take the smallest decision that is consistent with the docs.
2. Add a row to `docs/DECISIONS.md` under the heading "Decisions made during implementation": the question, the decision, the task id.
3. If the decision changes behaviour a doc describes, update that doc in the same commit.
4. Continue.

Stop and report only if a task cannot be done without contradicting a rule in [docs/03](../docs/03-execution.md) or [docs/04](../docs/04-feature-language.md).

### Tests

- Never delete, skip, loosen or mark a test as expected-to-fail to make the suite pass.
- Every module gets unit tests in `tests/unit/<module>/`. Feature tests go in `tests/features/`, one test function per matrix row, named `test_row_NN_<short_name>`. Smoke tests go in `tests/smoke/`.
- Feature tests use `skein.testing.run_feature` with fakes. They never use the network, real credentials, or `time.sleep` longer than 3 seconds in total per test.
- A test that needs time uses short durations (`1 s`, `2 s`) in its feature file.

### Code

- Python 3.11 or newer. Type hints everywhere; `mypy` must pass.
- Runtime dependencies: only `PyYAML`. Everything else is the standard library (`tomllib`, `argparse`, `dataclasses`, `importlib.metadata`, `json`, `subprocess`).
- No real driver, no network call, no server in this repository. Real drivers live in `skein-drivers`. See "Deliberately out of phase 1" in the roadmap.
- Data classes in `model/` are frozen and JSON-serialisable through one pair of helpers, `to_json` and `from_json`, in `model/`.
- Errors shown to a user name the file, the line and what to do next.
- Keep modules small. If a file passes about 300 lines, split it along the names in [docs/13](../docs/13-project-structure.md).

### Do not

- Do not add features that are not in the docs.
- Do not add parallel execution, a server, real drivers, sandboxing, or new kinds.
- Do not change the feature language or the step contract.
- Do not commit `.runs/`, `.env` or a virtual environment.

## The task template

Every task has the same parts:

```text
### T<stage>.<n> · Title
Read:       the doc sections that specify it
Build:      files, classes, functions
Details:    decisions that the docs leave to the implementation
Tests:      what to test
Done when:  commands that must succeed
```
