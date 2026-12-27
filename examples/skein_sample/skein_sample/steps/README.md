# Sample steps

One step definition per file, for the workflows of the [Skein sample](../../README.md). `checklist.py` is not in the registered list of [pyproject.toml](../../pyproject.toml).

## Contents

| File | What the step does |
|---|---|
| `__init__.py` | Imports the step modules that the package registers. |
| `merge_request_opened.py` | `START`: a merge request is opened. |
| `collect.py` | Collect the changed files of a merge request. |
| `classify.py` | Classify the risk of a diff. |
| `assign.py` | Assign reviewers. |
| `comment.py` | `Comment`: write a note on a merge request. |
| `checklist.py` | A step that takes a data table. |
| `list_checks.py` | List the checks in a file. |
| `score.py` | Score one check. |
| `sum.py` | Sum the scores. |
| `fix.py` | Propose a fix for the failing checks. |
| `judge.py` | Judge a text with a rubric. |
| `notify.py` | Post a message in a channel. |
| `wait_for_approval.py` | `WAIT` for approval from a person. |
| `wait_duration.py` | `WAIT` for a duration. |
| `wait_file.py` | `WAIT` until a file exists. |
| `watch_budget.py` | `WATCH` the token budget before each step. |
| `watch_steps.py` | `WATCH` every step. |

## Use

See every registered step, its pattern and its drivers, from the repository root:

```console
uv run skein list steps
```

Each step has a page in the [wiki](../../wiki/Home.md).

## Dependencies

- Imports `skein`; some use the contracts in [drivers.py](../drivers.py) through `ctx`.
- The [sample flows](../../flows/README.md) and the [sample tests](../../tests/README.md).

## Rules

- A step declares the capabilities it calls, its outputs and its codes.
- After a change, generate the wiki again: `uv run skein docs examples/skein_sample --out examples/skein_sample/wiki`.

## Test

```console
uv run pytest examples/skein_sample/tests -q
```
