# Unit tests

One module at a time, without processes where possible. See the [tests overview](../README.md). A folder has the name of the package in [src/skein](../../src/skein/README.md) that it tests. The API is tested by files at this level.

## Contents

| Name | What it tests |
|---|---|
| `__init__.py` | Package marker. |
| `builtin/` | Unit tests of `skein.builtin`. |
| `cli/` | Unit tests of `skein.cli`. |
| `engine/` | Unit tests of `skein.engine`. |
| `env/` | Unit tests of `skein.env`. |
| `executors/` | Unit tests of `skein.executors`. |
| `kinds/` | Unit tests of `skein.kinds`. |
| `language/` | Unit tests of `skein.language`. |
| `lint/` | Unit tests of `skein.lint`. |
| `look/` | Unit tests of `skein.look`. |
| `model/` | Unit tests of `skein.model`. |
| `planner/` | Unit tests of `skein.planner`. |
| `registry/` | Unit tests of `skein.registry`. |
| `rows/` | Unit tests of `skein.rows`. |
| `scripts/` | Unit tests of `scripts/migrate_features.py`. |
| `sdk/` | Unit tests of `skein.sdk`. |
| `services/` | Unit tests of `skein.services`. |
| `storage/` | Unit tests of `skein.storage`. |
| `test_api_interrupt.py` | Ctrl-C fails the run and keeps it resumable; driver overrides. |
| `test_cli_all_status.py` | The exit status of `skein run --all` (docs/11 · Exit statuses). |
| `test_cli_check.py` | `skein check` on a file, a line and a project. |
| `test_cli_commands.py` | Command packages: the entry point group `skein.commands` (docs/21). |
| `test_cli_config.py` | `skein config`, and the settings in `skein list drivers`. |
| `test_cli_lint.py` | Messages of `skein lint` for a wrong path. |
| `test_cli_pause.py` | The prompt of `--pause` in a terminal: answers, end of input and Ctrl-C. |
| `test_cli_uses.py` | `skein uses`: the document, its schema, `--strict`. |
| `test_cli_plan.py` | `plan`, `check`, lock file and `list --json`. |
| `test_docs_examples.py` | Every flow in docs/ parses. |
| `test_editor_names.py` | The names of the core that the Editor reads. |
| `test_driver_probe.py` | `skein config <binding> --probe` (docs/17 · Probe). |
| `test_layout.py` | Every module imports. |
| `test_lazy_import.py` | `import skein` is light: a worker never loads the planner, the engine or the API. |
| `test_public_api.py` | The public names of `skein.api` and the methods of `Skein`, and where the code lives. |
| `test_review_faults.py` | Faults of the API that are corrected: one test for each. |
| `test_show.py` | The pieces of `skein show`: cutting values, passes of frames, rows. |
| `test_split.py` | The run-control code lives in its own modules beside the CLI and the API; every name stays where it was (docs/13). |
| `test_support_processes.py` | `tests.support.processes` stops every process of a project, also one that is just starting. |
| `test_interface_1.py`, `interface_1.txt` | The snapshot of interface 1: names, arguments, fields, file places, problem codes and printed JSON. It may only grow. |
| `test_traceback_run.py` | A step that raises: a person sees where, and every other reader gets the whole traceback. |
| `test_version.py` | The version and the interface number. |
| `testing/` | Unit tests of `skein.testing`. |
| `wiki/` | Unit tests of `skein.wiki`. |
| `worker/` | Unit tests of `skein.worker`. |

## Use

```console
uv run pytest tests/unit/language -q
```

## Dependencies

- `skein`, `skein_sample` and [tests/support](../support/README.md).

## Rules

- Put a new test in the folder of the package it tests.
- `lint/packages/` and `wiki/expected/` are test data: sample packages and expected pages.

## Test

```console
uv run pytest tests/unit -q
```
