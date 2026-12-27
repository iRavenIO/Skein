# Documentation tests

Keeps the language reference complete. See the [tests overview](../README.md).

## Contents

| File | What it tests |
|---|---|
| `__init__.py` | Package marker. |
| `test_language_reference.py` | docs/20 is the whole specification of the language: nothing is missing in it, and no other document names a keyword or a code that does not exist. |
| `test_otherwise_example.py` | The example of `OTHERWISE` in docs/20, with the step of docs/05, runs and does what the pages say (T21.7). |

## Use

```console
uv run pytest tests/docs -q
```

## Dependencies

- Reads the files in [docs/](../../docs/README.md) and the code in `src/skein`.

## Rules

- [docs/20](../../docs/20-language.md) names every keyword and code. No other document names one that does not exist.
