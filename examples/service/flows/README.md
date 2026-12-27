# service/flows

| File | What it shows |
|---|---|
| `predict-sales.skein` | `SERVE` in `BACKGROUND`, and two lines that use the service through `WITH [trend]` |

The step is in [steps/](../steps/README.md), and the words are explained in [docs/20](../../../docs/20-language.md#serve-what-runs-beside-the-flow).

## Test

```console
uv run pytest tests/features/test_v090_examples.py -q
```
