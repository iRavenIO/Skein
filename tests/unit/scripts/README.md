# unit/scripts

The migration script for flows from 0.2.0 to 0.2.1. The script under test is [scripts/migrate_features.py](../../../scripts/migrate_features.py).

| File | What it tests |
|---|---|
| `test_compare_speed.py` | The copy of a version that `scripts/compare_speed.py` runs has its own entry points. |
| `test_migrate_features.py` | Every row of the 0.2.0 to 0.2.1 migration table (T13.6), background on fail, and doc strings that stay text. |

## Test

```console
uv run pytest tests/unit/scripts -q
```
