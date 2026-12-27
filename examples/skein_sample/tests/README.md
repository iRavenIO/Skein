# Sample tests

Tests of the steps of the [Skein sample](../README.md). Each one checks that the examples of a step match its own pattern.

## Contents

| File | What it tests |
|---|---|
| `__init__.py` | Package marker. |
| `test_assign.py` | Examples of the step in `assign.py`. |
| `test_checklist.py` | Examples of the step in `checklist.py`. |
| `test_classify.py` | Examples of the step in `classify.py`. |
| `test_collect.py` | Examples of the step in `collect.py`. |
| `test_comment.py` | Examples of the step in `comment.py`. |
| `test_fix.py` | Examples of the step in `fix.py`. |
| `test_judge.py` | Examples of the step in `judge.py`. |
| `test_list_checks.py` | Examples of the step in `list_checks.py`. |
| `test_merge_request_opened.py` | Examples of the step in `merge_request_opened.py`. |
| `test_notify.py` | Examples of the step in `notify.py`. |
| `test_score.py` | Examples of the step in `score.py`. |
| `test_sum.py` | Examples of the step in `sum.py`. |
| `test_wait_duration.py` | Examples of the step in `wait_duration.py`. |
| `test_wait_file.py` | Examples of the step in `wait_file.py`. |
| `test_wait_for_approval.py` | Examples of the step in `wait_for_approval.py`. |
| `test_watch_budget.py` | Examples of the step in `watch_budget.py`. |
| `test_watch_steps.py` | Examples of the step in `watch_steps.py`. |

## Use

From the repository root:

```console
uv run pytest examples/skein_sample/tests -q
```

## Dependencies

- `skein_sample.steps`, `skein.sdk.loading`, `skein.sdk.patterns`.

## Rules

- The default test run of the repository covers `tests/` only (`testpaths` in [pyproject.toml](../../../pyproject.toml)), so name this folder to run it.
- A new step needs a test file here and at least one example.
