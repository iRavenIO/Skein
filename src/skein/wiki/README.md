# skein.wiki

`skein docs`: generates one Markdown page for each driver contract, step, executor, store, tracer and trigger writer of a package ([docs/18](../../../docs/18-interface-and-packages.md)).

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | `build_pages`, `write_pages`, `check_pages`, `home_page`, `with_notes`, `DocsError`. |
| `pages.py` | The text of the pages. |
| `split.py` | A driver page over 400 KB, as an index and a page for each group. |
| `install.py` | The install command of a page, with the repository of the package. |
| `text.py` | Docstrings without dead links and without a version that is no number. |
| `worker.py` | The docs process, `python -m skein.wiki.worker <folder>`, which prints the pages as JSON. |

## Use

Check that the committed pages of the sample are current:

```console
uv run skein docs examples/skein_sample --out examples/skein_sample/wiki --check
```

Without `--check` the command writes the pages.

## Dependencies

- Imports: `skein.registry`, `skein.sdk`, `skein.model`.
- Imported by: `skein.cli`.

## Rules

- Generated pages are not edited by hand. Change the code and generate them again.
- It shares a layer with `skein.lint`; the two do not import each other.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/wiki -q
```
