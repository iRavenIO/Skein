# skein.engine

The run loop. It takes a checked plan and drives it line by line: branches, frames, routes, events, the journal, resume and rerun.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Package docstring only. |
| `controller.py` | The run loop over the branches of a run. |
| `branches.py` | The branches of a run and the pool of running jobs. |
| `frames.py` | The frame stack and its actions. |
| `decide.py` | Decides what runs after a line. The only place that reads routes and handlers. |
| `otherwise.py` | `OTHERWISE`: runs the step instead of a line, a scenario or a `RUN` line that has failed, and goes on with it after a resume. |
| `forks.py` | Parallel scenarios: `IN PARALLEL` and `AFTER`. |
| `passes.py` | Passes of an outline with `IN PARALLEL {n}`. |
| `each.py` | Sources of an outline: a list, the rows of a `Rows` value, the bytes of a file. |
| `events.py` | The event bus, gates and async watchers. |
| `services.py` | The services of a run: starts them, looks after them, gives their drivers to the lines, stops them. |
| `controls.py` | Stops: pause a run after a line. |
| `progress.py` | `Progress`: tells the console which line starts, waits and ends, and how long it took. |
| `inputs.py` | Checks that the inputs of a run did not change while it ran. |
| `beside.py` | Runs a built-in job that prepares the run, on the machine of the engine. |
| `staging.py` | Which input files are in the store (`staged.json`), and what a job gets for a path. |
| `snapshot.py` | Puts the project into the store before the first line, when a line is placed where the folder is not. |
| `rerun.py` | `skein rerun --from`: the cut and the check of the lines before it. |
| `exporter.py` | `Exporter`: starts the process that sends the spans of a run, and waits for its end. |
| `resume.py` | Rebuilds the run state from the journal. |
| `runtime.py` | `EngineRuntime`: the `Runtime` protocol that kinds use. |

## Use

You do not call the engine directly. A run through the API or the CLI uses it:

```console
uv run python -c 'from skein.testing import run_flow; print(run_flow("flows/hello.skein", {"name": "Ada"}, root="examples/quickstart").status)'
```

## Dependencies

- Imports: `skein.kinds`, `skein.executors`, `skein.builtin`, `skein.registry`, `skein.services`, `skein.storage`, `skein.env`, `skein.sdk`, `skein.look`, `skein.model`.
- Imported by: `skein.api` and `skein.cli`.

## Rules

- The engine reads and writes no data. Jobs do that.
- It never imports `skein.rows` directly.
- `decide.py` is the only place that reads routes and handlers.
- It does not import `skein.planner`; the two are independent layers.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/engine -q
```
