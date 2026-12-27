# tickets/flows

| File | What it shows |
|---|---|
| `answer-tickets.skein` | `WITH` with a binding and with the sentence of a step that has two models, `REQUIRES`, `ONCE` for a value and without one, a scenario with `NEEDS`, passes at the same time |
| `welcome.skein` | `ONCE` under the title of an outline, and `ONCE` with the natural key of a step |

The words are explained in [docs/20](../../../docs/20-language.md), the steps are in [steps/](../steps/README.md).

## Test

```console
uv run pytest tests/features/test_v070_example.py -q
```
