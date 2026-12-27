# unit/model

The data model: flows, the fallback result, runtime data and events. The package under test is [src/skein/model](../../../src/skein/model/README.md).

| File | What it tests |
|---|---|
| `test_feature.py` | Flow files: a round trip from text to model and back, for each control and with a root, and tagged unions and seconds. |
| `test_result_fallback.py` | The fallback result: it has outputs and a reason, it survives JSON, a result of an older run is no fallback, and the reason is required. |
| `test_runtime_data.py` | Runtime data: the range of result codes, the fixed set of reasons, the outcome constructors, job phases, event names, and commits that return a new version. |

## Test

```console
uv run pytest tests/unit/model -q
```
