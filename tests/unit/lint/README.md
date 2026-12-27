# unit/lint

The rules of `skein lint`. Each rule has a small sample package. The package under test is [src/skein/lint](../../../src/skein/lint/README.md).

| File | What it tests |
|---|---|
| `packages/` | One sample package for each lint rule (`l001` to `l005`, `l010` to `l016` and `l020` to `l028`) and a `good` package that breaks no rule. `test_lint.py` lints them. |
| `test_lint.py` | `skein lint`: each package breaks exactly its own rule, the good package breaks none, and each problem names its file and its fix. |

## Test

```console
uv run pytest tests/unit/lint -q
```
