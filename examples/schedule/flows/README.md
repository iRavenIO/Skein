# schedule/flows

| File | What it shows |
|---|---|
| `new-orders.skein` | `START every day at …`, `{last.started}`, and an input from `[config]`, since a schedule gives none |

The steps are in [steps/](../steps/README.md). The schedules are in [docs/06](../../../docs/06-kinds.md#schedules).

## Test

```console
uv run pytest tests/features/test_v090_examples.py -q
```
