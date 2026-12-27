# service/steps

| File | What it has |
|---|---|
| `trend_steps.py` | `predict` reads the numbers of a file and asks the driver `trend` for the next ones |

The step asks a driver, as always. That a server of this run answers is the matter of the flow and of `skein.toml`. The flow is in [flows/](../flows/README.md).

## Test

```console
uv run pytest tests/features/test_v090_examples.py -q
```
