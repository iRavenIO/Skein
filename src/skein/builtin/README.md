# skein.builtin

Steps that the core runs itself as jobs, so that the engine never reads or writes data.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Package docstring only. |
| `pick.py` | The step `pick {value:json}`: one value becomes the output of a line, so a route can test it (docs/20, Pick). |
| `otherwise.py` | The steps for `OTHERWISE`: `the line is skipped`, and `the line is done again` for a line with `ONCE` (docs/20). |
| `rows.py` | `IndexRows` and `WriteRejected`, the steps of outlines, and `RecordOnce`, for a scenario with `ONCE` and for a line with `ONCE` that its `OTHERWISE` settled. A flow line cannot match them; the engine sends them as jobs. |
| `staging.py` | `StageInputs`: puts local input files into the run store. A flow line cannot match it. |
| `engine.py` | `run`: the job that is an engine. A flow line cannot match it. |
| `start.py` | `Every` and `EveryDay`: the start steps `every {interval:duration}` and `every day at {time}`. |
| `file_tracer.py` | `FileTracer`: the tracer `file`, which writes the spans of a run to `spans.jsonl`. No step. |
| `crontab.py` | `Crontab`: the trigger writer that turns those schedules into the text of a crontab. No step. |
| `serve.py` | `serve`: the job of a service. A flow line cannot match it. |
| `project.py` | `ArchiveProject`: puts the project into the run store when a run starts. A flow line cannot match it. |

## Use

A flow line `WHEN pick {row.field}` uses `pick`. To see its pattern:

```console
uv run python -c 'from skein.builtin.pick import Pick; print(Pick.pattern)'
```

## Dependencies

- Imports: `skein.model`, `skein.rows`, `skein.sdk`, `skein.storage`.
- Imported by: `skein.engine`, `skein.kinds`, `skein.planner`, `skein.registry`.

## Rules

- A step here runs in the worker like any other step.
- It is one of the two places that may import `skein.rows` (the other is the worker).
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/builtin -q
```
