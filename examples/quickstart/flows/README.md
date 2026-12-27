# quickstart/flows

The flow of the quickstart. Run it from `examples/quickstart` with `skein run flows/hello.skein --input name=Ada`. The [root README](../../../README.md) shows the same file.

| File | What it is |
|---|---|
| `hello.skein` | Flow `Hello` on line 1. Its scenario runs `greet` with `input.name` on line 3. This file must stay equal to the flow at the top of the root README. |

## Test

```console
uv run pytest tests/smoke/test_quickstart.py -q
```
