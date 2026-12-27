# skein.rows

Reads list files (CSV, TSV, JSONL, JSON, YAML, text) for outlines: `index` once, then `read` any range of rows.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Package docstring only. |
| `formats.py` | The formats and how a line of each is parsed. |
| `records.py` | Records of a CSV or TSV file, also when a field holds line breaks. |
| `index.py` | `index`: one read of a list file; writes a copy and an offsets file. |
| `read.py` | `read`: rows `start` to `stop - 1`, found by seeking. |

## Use

```console
uv run python -c 'import tempfile, pathlib; from skein.rows.index import index; from skein.rows.read import read; t = pathlib.Path(tempfile.mkdtemp()); (t / "a.csv").write_text("id,name\n1,Ada\n2,Grace\n"); rows = index(t / "a.csv", t / "out"); print(rows["count"], read(rows, 1, 2))'
```

Prints `2 [{'id': '2', 'name': 'Grace'}]`.

## Dependencies

- Imports: `skein.sdk`.
- Imported by: `skein.builtin`, `skein.worker`.

## Rules

- Only the worker and the built-in steps may import this package. The engine, kinds, planner and API never do ([docs/20](../../../docs/20-language.md), Indexing).
- JSON and YAML files are loaded whole, so they are for small files. The other formats are read line by line.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/rows -q
```
