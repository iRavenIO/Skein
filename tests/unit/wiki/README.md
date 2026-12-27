# unit/wiki

The wiki generator of `skein docs`: its pages, their links and the `--check` mode. The package under test is [src/skein/wiki](../../../src/skein/wiki/README.md).

| File | What it tests |
|---|---|
| `expected/` | The expected wiki pages of the sample project: `Home.md`, and one page for each driver and step. `test_wiki.py` compares against them. |
| `test_wiki.py` | `skein docs` (T12.10): the pages of the sample match the snapshots, each driver and step has a page, the home page links to pages that exist, and `--check` compares the files. |

## Test

```console
uv run pytest tests/unit/wiki -q
```
