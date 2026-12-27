# schedule/steps

| File | What it has |
|---|---|
| `orders.py` | `new_orders` reads the orders since a time, `report` writes one line for each |

The time comes as text with its time zone. The flow is in [flows/](../flows/README.md).

## Test

```console
uv run pytest tests/features/test_v090_examples.py -q
```
