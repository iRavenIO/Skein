# remote_store/steps

| File | What it has |
|---|---|
| `words.py` | `longest` and `count` read the input file, `report` writes a file |

A step gets a path and returns values. It is the same on every executor; the worker brings the file from the store and sends back what the step made. The flow is in [flows/](../flows/README.md).

## Test

```console
uv run pytest tests/features/test_v082_example.py -q
```
