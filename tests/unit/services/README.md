# unit/services

The services that a run uses. The log service is the one tested here. The package under test is [src/skein/services](../../../src/skein/services/README.md).

| File | What it tests |
|---|---|
| `test_log.py` | The log service: its defaults, file and environment settings, a bad level (C005), an unknown key (C006), and sink names (T12.6). |

## Test

```console
uv run pytest tests/unit/services -q
```
