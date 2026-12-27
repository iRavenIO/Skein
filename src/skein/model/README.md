# skein.model

Data classes and protocols that every other package shares. No input or output.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Package docstring only. |
| `feature.py` | `Feature`, `Scenario`, `Line`, sub-lines and routes. |
| `plan.py` | `Plan`, `BoundLine`, `Problem`, and the plan hash. |
| `binding.py` | References and literals bound to step parameters. |
| `definitions.py` | `StepDef`, `DriverDef`, `CapabilityDef`. |
| `job.py` | `StepJob`: one phase of one step, as data. |
| `result.py` | `Result`, `Outcome`, `Failure`. |
| `work.py` | What a line asks the engine for while it runs. |
| `protocols.py` | The `Kind`, `Executor`, `Runtime` and `OutlineSource` protocols. |
| `stores.py` | `RemoteStore`, `RemoteRoot` and `StoreError`: the interface of a remote run store. |
| `context.py` | `RunContext`: the data of a run. |
| `origin.py` | `Origin`: where the project of a run was when it started. |
| `controls.py` | `Stop`: pause after a line. |
| `events.py` | Names and payloads of lifecycle events. |
| `spans.py` | `Span`: something that began and ended in a run, for a tracer. |
| `settings.py` | `SettingDef` and the `LogSink` protocol. |
| `interface.py` | The interface number that step and driver packages rely on. |
| `serialize.py` | `to_json` and `from_json` for the model classes. |

## Use

```console
uv run python -c 'from skein.model.result import Result; from skein.model.serialize import from_json, to_json; data = to_json(Result(0, outputs={"n": 1})); print(data["outputs"], from_json(Result, data).code)'
```

## Dependencies

- Imports: no other Skein package.
- Imported by: every other package.

## Rules

- It is the bottom layer. It imports nothing else of Skein.
- No file or network access.
- A field marked `omit_default` is left out of the JSON while it has its default, so that older plans keep their hash.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/model -q
```
