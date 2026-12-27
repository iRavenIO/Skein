# quickstart/steps

The step module of the quickstart. It imports `Result` and `then` from [skein](../../../src/skein/README.md).

| File | What it is |
|---|---|
| `hello.py` | The step `greet {name}` on line 4. It logs a greeting and returns the output `greeting` as `Hello, <name>!`. This file must stay equal to the quickstart in the root README. |

## Test

```console
uv run pytest tests/smoke/test_quickstart.py -q
```
