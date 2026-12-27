# scripts

Tools for maintaining projects and this repository. They are not part of the installed package.

## Contents

| File | What it does |
|---|---|
| `migrate_features.py` | Rewrites features from the syntax of 0.2.0 to that of 0.2.1 (docs/20, From 0.2.0 to 0.2.1). |
| `compare_speed.py` | Runs the sample flow with this version and an earlier one in turns, and exits 1 when this one is more than 5 % slower. |

## Use

From the repository root. The paths may be files or folders:

```console
uv run python scripts/migrate_features.py examples
```

It prints one line per changed file and per place it could not convert, and exits 1 if there is such a place. On the current examples it changes nothing.

Compare the speed with a tag. It takes about a minute; run it on a machine that does nothing else:

```console
uv run python scripts/compare_speed.py v0.7.1
```

## Dependencies

- Standard library only.
- `tests/unit/scripts/` tests it.

## Rules

- Python code is never changed, only string literals that hold feature text. In `.md` files only `gherkin` blocks change.
- A second run changes nothing.
- A `.py` file whose first lines hold `# skein: no-migrate` is left alone.
- `migrate_features.py` rewrites files in place. Commit first, so you can review the change.

## Test

```console
uv run pytest tests/unit/scripts -q
```
