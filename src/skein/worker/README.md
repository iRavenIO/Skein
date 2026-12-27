# skein.worker

Runs one step job anywhere: it reads the job, builds the context and drivers, runs the step and writes the result.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Package docstring only. |
| `__main__.py` | `python -m skein.worker --store <url> --access <direct\|sync> --job <run id>/<folder of the job>`. |
| `execute.py` | Executes one job and returns its result. |
| `remote.py` | What a worker does with a remote store: opens it, fetches its job, pushes what the job made. |
| `staging.py` | The job that puts input files into the store. |
| `snapshot.py` | The job that makes the project archive, and the check of `uv.lock` in an image. |
| `context.py` | The `ctx` object given to a step. |
| `values.py` | Converts job values and validates outputs. |
| `once.py` | `ONCE`: the job of a line, or of a call of a scenario, and its record. |
| `serve.py` | The job of a service: runs it and says when it is ready. |
| `cache.py` | The result cache of safe steps. |
| `identity.py` | What code a step runs, for the cache key. |
| `calls.py` | A record per driver call in `calls.jsonl`, and metrics from them. |
| `capture.py` | Keeps the request and the answer of a call for a tracer: masked, then cut. |
| `slots.py` | At most `max_concurrent` calls of a binding at a time. |
| `log.py` | `StepLog`: structured records in `step.jsonl`. |

## Use

The `local` executor starts the worker for you. To run one step line through it:

```console
cd examples/quickstart
uv run skein step 'THEN greet Ada'
```

## Dependencies

- Imports: `skein.rows`, `skein.storage`, `skein.env`, `skein.sdk`, `skein.model`.
- Imported by: `skein.api`, `skein.executors`, `skein.lint`, `skein.planner`, `skein.testing`, and `skein` itself (`StepLog`).

## Rules

- A worker never loads the planner, the engine or the API (`tests/unit/test_lazy_import.py`).
- A job holds all it needs as data, so it can run in another process.
- It loads only the step file of its job.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/worker -q
```
