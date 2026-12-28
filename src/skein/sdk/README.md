# skein.sdk

What step and driver authors build on: step and driver base classes, decorators, value types, settings, rules and fakes. Most names are also exported by `skein`.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Exports `Command`, `DriverError`, `ModelRefusal`, `RemoteRoot`, `RemoteStore`, `Source`, `StoreError`. |
| `step.py` | `Step`, the keyword base classes and decorators, `Retry`, `File`. |
| `driver.py` | `Driver`, `capability`, `DriverError`, `ModelRefusal`, the driver store. |
| `settings.py` | `Settings` and `setting()`: typed settings of a driver. |
| `services.py` | `Service`: something that runs beside a run, named in `[services.<name>]`. |
| `values.py` | `Rows`, `Slice`, `Chunk`, `Folder`. |
| `result.py` | Result helpers. |
| `patterns.py` | Compiles step patterns and converts parameter types. |
| `rules.py` | Validation rules of parameters and outputs. |
| `routes.py` | Route conditions: a code, a bool output, or an output against a value. |
| `loading.py` | Imports the step files of a folder. |
| `compiling.py` | Compiles the code of a project from its source, never from a `.pyc`. |
| `contract.py` | Stable hashes of the step contract that a worker checks. |
| `calls.py` | The record of one driver call while it runs. |
| `retry.py` | Retries of a driver call, one mechanism for all drivers. |
| `schema_check.py` | Checks a JSON value against a part of JSON Schema. |
| `fakes.py` | Builds a fake of any driver contract. |
| `command.py` | `Command`: adds a command to `skein` through the group `skein.commands`. |
| `sources.py` | `Source`: plugins for objects on remote storage, group `skein.sources`. |
| `guard.py` | The opened store of a plugin, whose errors have no secret in their text. |
| `stores.py` | `RemoteStore`, `RemoteRoot`: plugins for a run store that is no folder, group `skein.stores`. |
| `tracers.py` | `Tracer` and `Span`: where the spans of a run go, group `skein.tracers`. |
| `triggers.py` | `Trigger`, `StartLine`, `ProjectInfo`: writers of a platform's schedule or CI file, group `skein.triggers`. |

## Use

A step, as in [examples/quickstart/steps/hello.py](../../../examples/quickstart/steps/hello.py):

```python
from skein import Result, then


@then("greet {name}", outputs={"greeting": str})
def greet(ctx, name):
    """Say hello to someone."""
    return Result(0, outputs={"greeting": f"Hello, {name}!"})
```

How a pattern matches a line:

```console
uv run python -c 'from skein.sdk.patterns import compile_pattern; print(compile_pattern("score the check {check}").match("score the check tests"))'
```

## Dependencies

- Imports: `skein.language`, `skein.storage`, `skein.model`.
- Imported by: almost every other package, and step and driver packages outside the core.

## Rules

- What packages outside the core rely on is covered by the interface number in `skein.model.interface` ([docs/18](../../../docs/18-interface-and-packages.md)).
- It is below the registry, planner and engine, so it cannot import them.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/sdk -q
```
