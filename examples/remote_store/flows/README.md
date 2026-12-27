# remote_store/flows

| File | What it shows |
|---|---|
| `count-words.skein` | A line beside the engine and a line with `REQUIRES [gpu]` that read the same input file, and a file that the run returns |

The steps are in [steps/](../steps/README.md), and the words are explained in [docs/20](../../../docs/20-language.md).

## Test

```console
uv run pytest tests/features/test_v082_example.py -q
```
