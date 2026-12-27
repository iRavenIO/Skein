# skein.storage

The run store and everything written into a run folder: journal, snapshots, logs, locks, export, and reading a run back.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Package docstring only. |
| `store.py` | The `RunStore` interface and the directory store. |
| `mirror.py` | `MirroredStore`: a run with a local folder and a remote side. |
| `layout.py` | Paths inside a run folder, and new run ids. |
| `journal.py` | Appends to and reads the run journal. |
| `segments.py` | The journal of a run on the remote side: numbered segments that are written once. |
| `services.py` | `services/<name>/service.json`: the state of each service of a run. |
| `snapshots.py` | Context snapshots per frame. |
| `once.py` | The records of `ONCE`: `once/<hash>.json` beside the run folders. |
| `once_remote.py` | The same records in a remote store, with the files of their outputs. |
| `branches.py` | The branches of a run, read from its journal. |
| `lock.py` | One engine per run, and the slots of `max_concurrent`. |
| `engine_lock.py` | One engine per run in a remote store: the object `engine.lock`, renewed and taken over when old. |
| `logs.py` | The core log of a run and the console output. |
| `runlog.py` | The run log: one JSONL file per run. |
| `settled.py` | The list `settled` of a run: the failed lines that their `OTHERWISE` settled. |
| `show.py` | Reads a run for `skein show`. |
| `spans.py` | `SpanReader`: the spans of a run, from its journal and its call records. |
| `usage.py` | What the driver calls of a line or a run used. |
| `export.py` | `skein export`: copies what a run left behind. |
| `prefix.py` | Copies the start of a run into a new one, for `rerun --from`. |
| `paths.py` | Where a file value points. |
| `staging.py` | Input files in a remote store: their key, sending, bringing them back. |
| `project_archive.py` | The project as one archive in a remote store: what it holds, its key, sending and unpacking. |
| `fingerprints.py` | Hashes of input files, remembered between runs. |
| `ignore.py` | Which files of a folder `.gitignore` leaves out, by the rules of git. |

## Use

```console
uv run python -c 'from skein.storage.layout import new_run_id; print(new_run_id())'
```

Prints an id made of the date, the time and four characters. After a run, `uv run skein show last` in the project folder reads it back.

## Dependencies

- Imports: `skein.model`.
- Imported by: `skein.api`, `skein.cli`, `skein.engine`, `skein.executors`, `skein.planner`, `skein.sdk`, `skein.services`, `skein.worker`.

## Rules

- `file://` is a folder (`open_store`). Any other store is a plugin; its runs are a `MirroredStore`.
- Code that reads and writes run files uses the local folder. Only `mirror.py` talks to the remote side.
- The run log is written by the engine only (docs/17).
- `export` and `show` never write to the run folder.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/storage -q
```
