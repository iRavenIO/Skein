# skein.api

The Python API: the class `Skein`. It plans, runs, resumes, reruns and shows flows. The command line calls it, and so can your own code.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Public names of the API. No logic. |
| `skein.py` | The class `Skein`: the parts below together, and the run store. |
| `project.py` | `Project`, the base of `Skein`: opens a project (configuration, registry, environment, settings). |
| `stores.py` | `Stores`: the address of the run store, its local folder, and the files of one run in it. |
| `stopping.py` | Where a run stops: the stop that a text names, and the lines a run can still execute. |
| `texts.py` | The text of one flow that is given and not read from its file, for editors. |
| `engine_job.py` | `skein run --on`: plans here, submits the engine as a job, and follows it. |
| `engine_needs.py` | What such a job needs from its instance: whether it can run there, and its variables. |
| `engine_worker.py` | The engine in the worker of that job. |
| `fetching.py` | The runs of the store: their list and state, and bringing one here for `show`, `resume` and the end of a followed run. |
| `parts.py` | `Skein.parts`: the parts of a flow, one for each job of a CI. |
| `standing.py` | Where a run stands, as its journal has it, for `skein part`. |
| `together.py` | `[ci] together`: the groups of lines that share a job, and those that cannot be. |
| `placing.py` | What the lines need where they run: settings, secrets, and a store that their workers reach. |
| `configuring.py` | `Configuring`: the settings of a project, for `skein config`. |
| `last.py` | `{last.started}`, `{last.finished}` and `{last.run}`: the last run of a flow that passed. |
| `tracing.py` | Starts the process that sends the spans of a run to the tracer of the project. |
| `triggers.py` | `Skein.triggers`: the files that the installed trigger writers make from the `START` lines. |
| `flow_secrets.py` | The names of the variables that can hold a secret of a flow, for those writers. |
| `planning.py` | `Planning`: plan, check, uses, catalog, describe. |
| `starting.py` | What a run needs before its first line: the names of its secrets, the hashes of its cached inputs. |
| `running.py` | `Running`: run a flow. |
| `resuming.py` | `Resuming`: resume a paused or interrupted run. |
| `controls.py` | Run controls: `rerun`, `show`, `last_run`, `resolve_stop` (docs/21). |
| `results.py` | What the API returns: `PlanResult`, `Run`, `ConfigReport`, `Description`, `ProjectUses`. |
| `earlier.py` | `run://<run>/<flow>/<name>` inputs: what an earlier run returned. |
| `naming.py` | The `.skein` extension, and runs made before flows had it. |
| `notes.py` | The end of a run: what the API returns, and what the summary says. |
| `probing.py` | `skein config <binding> --probe`: try the ways a driver can be used. |
| `once.py` | List the records of `ONCE`, set them to done, and forget them. |
| `cache.py` | Clear the result cache of the run store. |

## Use

From the repository root. A flow path is relative to the project root given to `Skein`. An empty tuple means no problems.

```console
uv run python -c 'from skein import Skein; print(Skein("examples/quickstart").plan("flows/hello.skein", {"name": "Ada"}).problems)'
```

## Dependencies

- Imports: `skein.engine`, `skein.planner`, `skein.registry`, `skein.executors`, `skein.services`, `skein.storage`, `skein.worker`, `skein.env`, `skein.sdk`, `skein.model`.
- Imported by: `skein.cli`, `skein.testing`, and `skein` itself (the lazy name `Skein`).

## Rules

- `__init__.py` holds no logic. `skein.py` joins the parts.
- `skein.api` never imports `skein.rows`: rows are read by jobs only.
- It sits above the planner and the engine and below `testing`, `lint`, `wiki` and `cli`.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/test_api_interrupt.py tests/unit/test_public_api.py -q
```
