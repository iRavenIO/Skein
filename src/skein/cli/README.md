# skein.cli

The `skein` command. It reads arguments, calls the API and prints the result. The entry point is `skein.cli:main`.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | `main`: finds the command. `skein run`, `plan`, `check`, `uses`, `describe`, `step`, `list`, the other commands that start no run, and the commands of packages. |
| `arguments.py` | The arguments and options of every command. |
| `check.py` | JSON output of `check` and `plan`, and `skein scope` for editors. |
| `ci.py` | Folded sections in CI logs for `skein run --ci-sections`. |
| `part.py` | `skein part`: a run in parts, and the parts of a flow. |
| `common.py` | Helpers used by every command. |
| `controls.py` | The `--pause` prompt, stop messages, and `resume`, `rerun`, `show`, `export`. |
| `listing.py` | `runs`, `once`, `plan`, `list`, `config`, `lint` and `docs`: JSON, and plain lines for a program. |
| `migrate_sublines.py` | `skein migrate with` and `skein migrate requires`: the sub-lines of 0.7.0. |
| `migrate.py` | `skein migrate flow` and `skein migrate extension`: bring a project of an older skein to the forms of today. |
| `reasons.py` | Why an error of the API stops a command, and what to do now. |
| `results.py` | `skein run --json` and `skein runs summary`. |
| `views.py` | What a person sees of the commands that show something. |
| `config_view.py` | What a person sees of `skein config`. |

## Use

```console
uv run skein --help
uv run skein list steps
uv run skein check
```

The last two use the [skein.toml](../../../skein.toml) of the repository root, which selects the sample steps.

## Dependencies

- Imports: `skein.look`, `skein.api`, `skein.lint`, `skein.wiki`, `skein.engine`, `skein.planner`, `skein.language`, `skein.registry`, `skein.storage`, `skein.sdk`, `skein.model`.
- Imported by: nothing; it is the top layer.

## Rules

- Nothing may import `skein.cli`.
- A command writes a failure with `skein.look.failure` or `refused` of `reasons.py`, on the error stream, and never with `print`.
- A command asks `look.out().person` who reads. The plain lines and the JSON are for programs: they change only with a row in [tests/look/changes.md](../../../tests/look/changes.md). The view of a person is in `views.py`.
- Options that only change printing do not change the run log (docs/11, CI sections).
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/cli tests/unit/test_cli_check.py tests/unit/test_cli_plan.py -q
```
