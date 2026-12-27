# unit/builtin

The built-in steps of outlines, such as indexing rows and writing JSON lines. The package under test is [src/skein/builtin](../../../src/skein/builtin/README.md).

| File | What it tests |
|---|---|
| `test_rows.py` | The ids of the built-in steps (as in docs/20), JSON lines from a rejected write, and field checks when rows are indexed. |

## Test

```console
uv run pytest tests/unit/builtin -q
```
