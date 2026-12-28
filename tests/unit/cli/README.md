# unit/cli

The `skein` command line: the output of `check`, `plan`, `run`, `runs`, `scope`, `migrate` and `config`. The package under test is [src/skein/cli](../../../src/skein/cli/README.md).

| File | What it tests |
|---|---|
| `test_arguments.py` | Every command and every option has a sentence; what `skein` alone says. |
| `test_control_characters.py` | A text of others cannot move the cursor: `run`, `show`, `check`, `--json`, and what a step prints. |
| `test_check_json.py` | `skein check --json`, `skein plan --json` and `skein scope`: problems, warnings and the catalog an editor needs. |
| `test_ci_sections.py` | `skein run --ci-sections`: automatic detection, the off switch, and the GitHub and GitLab markers. |
| `test_editor.py` | `check --text`, `scope --text` and the source of a step: what an editor asks while the text is not saved. |
| `test_migrate_flow.py` | `FEATURE:`, `features/` and `skein.features` are refused with the name of the command. `skein migrate flow` changes the files, the folder and the paths, leaves data alone, and keeps the runs. |
| `test_extension.py` | Only `.skein` files are accepted. `skein migrate extension` renames files, keeps the runs of renamed flows and changes nothing when a name is taken. |
| `test_migrate_v070.py` | `skein migrate with` and `skein migrate requires`. |
| `test_once.py` | `skein once`: the records of a project. |
| `test_option_places.py` | An option before, between and after the arguments of every command. |
| `test_problems_end.py` | The line after the problems of a flow: how many, in how many files, and nothing new in a pipe. |
| `test_reasons.py` | Each reason of a failure belongs to a text that the code still has. |
| `test_remote_views.py` | `skein runs`, `show`, `export` and `config` with a run store that is not a folder. |
| `test_review_of_views.py` | What a person reads of a handler, a shared end, a quoted text and a command in a CI job. |
| `test_root.py` | Every project command takes the project root, and the root is used as given. |
| `test_run_json.py` | `skein run --json` output for a passed run, a failed or refused run, and a run folder. |
| `test_run_tail.py` | A run is named by the end of its id too. |
| `test_runs_summary.py` | The rows of `skein runs summary`, and the error for wrong use. |
| `test_tracer_problems.py` | What a tracer says about its settings in `check` and `run`: masked, and also when its method is faulty. |

## Test

```console
uv run pytest tests/unit/cli -q
```
