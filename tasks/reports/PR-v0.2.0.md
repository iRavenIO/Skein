# Version 0.2.0: driver settings, core services and the run log

Stage 12 of the build plan (`tasks/12-v0.2.0.md`). It starts phase 2. Drivers get typed settings and services from the core, every run writes one structured log, the interface has a number, and `skein lint` and `skein docs` check step and driver packages against it. The core still has one runtime dependency, PyYAML. Nothing of V1 changes behaviour: a driver without `Config` works as before.

## What changes for a user

- A driver implementation declares settings in a nested `Config(Settings)` class. Skein reads them from `config/drivers/<binding>.yaml`, then `SKEIN_DRIVERS__<BINDING>__<FIELD>`, then the default. Secrets come only from the environment and never reach a file, a log or an error message.
- A driver gets `self.config`, `self.log`, `self.metrics` and `self.project_root`. A step's `ctx.log` is a `StepLog` with keyword fields.
- Each run writes `logs/<feature>/<run-id>.jsonl`. Every record has the same base fields and says whether the core, a step or a driver wrote it.
- `skein config` shows every setting, its value (`***` for a secret) and where it came from.
- `skein --version` prints `skein 0.2.0 (interface 0)`. A step or driver package declares `SKEIN_INTERFACE`; a different number is `R008`.
- `skein lint <folder>` checks a package (`L001` to `L026`). `skein docs <folder> --out wiki/ [--check]` writes its wiki pages.

## Tasks

| Task | What it does | Report |
|---|---|---|
| T12.1 | `Settings`, `setting()`, `SettingDef`, `Driver.settings()` | `T12.1.md` |
| T12.2 | Resolving settings (file, environment, default); `C003` to `C007`; `[skein] config` | `T12.2.md` |
| T12.3 | Settings in planning and in the job; `job.json` never holds a secret | `T12.3.md` |
| T12.4 | `config`, `log`, `metrics` and `project_root` on drivers; driver metrics summed with the step's | `T12.4.md` |
| T12.5 | `StepLog` and `step.jsonl`; `StepJob.log_context` | `T12.5.md` |
| T12.6 | The run log, `services.log` settings, core records, custom sinks, `run.json` `log` | `T12.6.md` |
| T12.7 | `skein config`, settings in `skein list drivers`, `run_feature(settings=...)`, `Run.log`, `driver_for_test` | `T12.7.md` |
| T12.8 | `skein.INTERFACE`, `SKEIN_INTERFACE`, `R008` | `T12.8.md` |
| T12.9 | `skein lint` with `L001` to `L026`; the sample package passes it | `T12.9.md` |
| T12.10 | `skein docs`: wiki pages, `--check`, `<page>.extra.md` | `T12.10.md` |
| T12.11 | Docs 02, 05, 08, 10, 11, 12, 13, 17, 18 and the README in sync; matrix rows 64 and 65 | `T12.11.md` |
| T12.12 | Version 0.2.0, changelog, roadmap, `AGENTS.md`; no tag | `T12.12.md` |

## Before the tasks

T12.1 to T12.3 were built first. On Python 3.14 and later, annotations are evaluated lazily, so `Settings.__init_subclass__` never saw its fields and `dataclasses` raised its own `ValueError` for a mutable default. It now checks every field before it applies `dataclass`; the test is unchanged. `.python-version` holds `3.12`; the supported range and the CI matrix are unchanged.

## Decisions (all in `docs/DECISIONS.md`)

- **T12.1:** the field check runs before `dataclass`, using `annotationlib` on Python 3.14 and later; `.python-version` is `3.12`.
- **T12.6:** `skein.services` sits on the line of `skein.worker`, because `LogSettings` needs `skein.sdk`; the record's own `fields` win over the static `fields`; the level filters core records too, and an unknown level is `C005`; core `record_id`s continue from the records already in the file after a resume; `step.started` and `step.finished` are written for every attempt, hook and watcher job, and a dry-run skip writes only `step.finished`; a failing sink stops the log, not the run; `run.json` `log` is relative to the project root.
- **T12.7:** the method is `Skein.config_report` (`Skein.config` is the project configuration); the `skein config` line format and `--json` shape; `driver_for_test` names the binding after the contract class in lower case; `Run.log` reads the JSONL file.
- **T12.8:** `INTERFACE` is defined in `model/interface.py` and exported by `skein`; `R008` is checked before an entry point loads, and a mismatching entry point is skipped.
- **T12.9:** `skein.lint` and `skein.wiki` sit between `skein.cli` and `skein.testing` (docs/18 said the layer of `skein.api`, but they need the testing helpers); `L014` leaves unknown drivers to `L015`; how lint finds the package; why the sample registers its drivers and has a `tests/` folder; `project_path` compares paths as strings (see below).
- **T12.10:** `skein docs` reads a package in a child process through the shared loader in `registry/package.py`; what the generated pages contain; what `--check` reports; the sample keeps its wiki in the repository.

## Side effects to review

- `project_path` (`sdk/loading.py`) compared every loaded module with every project root seen so far, with `pathlib`. The sample's new `tests/` folder made it also compare the repository's own test modules, and the feature tests took five minutes. It now uses plain string prefixes: the same behaviour, and the whole suite runs in about a minute. The helpers that copy the sample leave its `tests/` out.
- The catalog golden files (`tests/unit/registry/golden/`) changed because the sample steps now have examples and parameter descriptions. The format is unchanged.
- The sample package gained `SKEIN_INTERFACE`, `__version__`, three `skein.drivers` entry points, docstrings, examples, `tests/` and `wiki/`; `uv.lock` was locked again against public PyPI.

## Checked

- `make check`: ruff, format, mypy (`src` and `tests`), import-linter (2 contracts kept) and 1200 tests pass.
- `uv run skein --version`: `skein 0.2.0 (interface 0)`.
- `uv run skein lint examples/skein_sample`: ok. `uv run skein docs examples/skein_sample --out examples/skein_sample/wiki --check`: exit status 0.

## Not checked

- The tag `v0.2.0` and the push: git is outside this work.
- The CI workflow and a run on Python 3.11, 3.13 and 3.15. The suite ran on 3.12 only.
- `skein-drivers` and `skein-steps` against this core: their work starts next, in `../Drivers` and `../Steps`.
