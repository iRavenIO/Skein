# skein.testing

Helpers to test flows, steps and drivers, and a pytest plugin.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | The public helpers. Each is loaded when it is used: the registry loads `remote-test` in every command, and pytest is no dependency of skein. |
| `parts.py` | `parts_conformance`: a flow run whole and in parts is the same run. |
| `run.py` | `run_flow` and `plan_flow`. |
| `step.py` | `run_step`: one step without a flow, also with a failure that is made up. |
| `driver.py` | `driver_for_test`: a driver outside a run, with its services set. |
| `contract.py` | `contract_suite` for driver implementations. |
| `fakes.py` | Re-exports `fake` from `skein.sdk`. |
| `plugin.py` | The pytest plugin with the fixture `skein_project` and the mark `own_executor`. |
| `stores.py` | `MemoryStore`: `memory://`, a run store in the memory of the process, with switches for tests. |
| `remote_executor.py` | `RemoteTestExecutor`, type `remote-test`: jobs that share only the run store with the engine. |
| `store_suite.py` | `store_contract`: what every run store must do. |
| `executor_suite.py` | `executor_contract`: what every executor must do. |
| `jobs.py` | The steps of its small jobs, so that an image needs no project. |
| `service_suite.py` | `service_contract`: what every service must do. |
| `tracer_suite.py` | `tracer_contract`: what every tracer must do. |
| `trigger_suite.py` | `trigger_contract`: what every trigger writer must do. |
| `services.py` | `EchoService`: a small HTTP service, and `EchoClient`, the driver that talks to it. |
| `switches.py` | What the plugin reads from the environment: `SKEIN_TEST_STORE` runs a suite with a remote store, `SKEIN_TEST_EXECUTOR` with jobs elsewhere. |

## Use

```console
uv run python -c 'from skein.testing import run_flow; print(run_flow("flows/hello.skein", {"name": "Ada"}, root="examples/quickstart").status)'
```

Prints `passed`. The run uses the inline executor and a temporary runs folder.

## Dependencies

- Imports: `skein.api`, `skein.executors`, `skein.worker`, `skein.builtin`, `skein.registry`, `skein.env`, `skein.storage`, `skein.sdk`, `skein.model`.
- Imported by: `skein.lint`, and the tests of this repository and of step and driver packages.

## Rules

- The plugin is registered in the entry point group `pytest11`.
- A test run writes its run log beside the temporary runs folder, not into the project, unless it sets `services.log.dir`.
- The result cache is off unless `cache=True`.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/testing -q
```
