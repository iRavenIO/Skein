# skein.planner

Turns a flow and the registry into a checked `Plan`. It matches lines to steps, binds values, follows the data and checks everything before a run. Problem codes such as `P005` come from here and from the packages it calls.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Package docstring only. |
| `plan.py` | `plan`: flow file to `Plan`. |
| `match.py` | Matches a line to a step. |
| `bind.py` | Binds parameters to literals and references. |
| `needs.py` | The calls of a scenario with `NEEDS`: which value each input gets. |
| `withs.py` | The `WITH` lines: which binding each driver of a step gets. |
| `checks.py` | Checks that matching, binding and data flow do not cover. |
| `serve.py` | The services of a flow: `SERVE`, their contracts and places. |
| `secrets.py` | Asks each executor which secrets of its lines it does not have. |
| `dataflow.py` | Every reference is produced on every path. |
| `graph.py` | The scenario graph: lines, jumps and calls. |
| `scopes.py` | Scopes, keys and the resolution of references. |
| `scope.py` | The names a reference may use at one position, for editors. |
| `outline.py` | The `PER` line of an outline against its sources. |
| `otherwise.py` | The checks of `OTHERWISE`, and how its outputs fit `RETURN`. |
| `parallel.py` | Problems of `IN PARALLEL` and `AFTER`. |
| `inputs.py` | The paths a flow reads, checked before any job. |
| `reach.py` | The lines a run can execute; settings are resolved for these only. |
| `stops.py` | Stops and line hashes for run controls. |
| `uses.py` | What the flows of a project use, for `skein uses`: drivers, secrets, hosts, settings, contracts, and what cannot be known. Pure: it reads plans. |
| `uses.schema.json` | The JSON schema of that document. |
| `lock.py` | Writes and compares `skein.lock`. |
| `validation.py` | Validates project files and scans step imports without running them. |

## Use

Run from the quickstart folder:

```console
cd examples/quickstart
uv run skein plan flows/hello.skein --input name=Ada
```

## Dependencies

- Imports: `skein.registry`, `skein.builtin`, `skein.language`, `skein.env`, `skein.storage`, `skein.worker`, `skein.sdk`, `skein.model`.
- Imported by: `skein.api`.

## Rules

- A plan problem means nothing ran.
- It does not import `skein.engine`; the two are independent layers.
- It never imports `skein.rows` directly.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/planner -q
```
