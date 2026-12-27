# examples

Small projects that run without a network and without another package. Each has its own README with its commands.

| Folder | What it shows |
|---|---|
| [quickstart/](quickstart/README.md) | The smallest project: one flow, one file of steps |
| [tickets/](tickets/README.md) | A help desk on stand-in drivers: `WITH`, `NEEDS`, `REQUIRES`, `ONCE` |
| [remote_store/](remote_store/README.md) | A run in a store, with a worker that shares no folder with the engine |
| [service/](service/README.md) | A model server that runs beside the flow (`SERVE`), and the spans of the run |
| [schedule/](schedule/README.md) | A daily flow that reads what is new since its last good run, and its line for cron |
| [skein_sample/](skein_sample/README.md) | An installable package with drivers, steps and wiki pages |

Start with `quickstart/`. The language is in [docs/20](../docs/20-language.md).

## Test

```console
uv run pytest tests/test_docs_examples.py tests/features/test_v070_example.py tests/features/test_v082_example.py tests/features/test_v090_examples.py -q
```
