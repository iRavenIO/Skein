# data

Run folders and one order file from older versions of Skein. The tests use them to check that old runs still resume and that the order of records does not change. The [tests overview](../README.md) lists the levels.

| File | What it is |
|---|---|
| `run-0.2.2/` | A project and its runs made by skein 0.2.2. `tests/unit/planner/test_stops.py` and `tests/features/test_v030_to.py` read it. |
| `run-0.3.0/` | A project, steps, fixtures and runs made by skein 0.3.0. `tests/features/test_v040_resume_old.py` copies it and checks that its runs still resume. |
| `run-0.4.0/` | A project, steps, fixtures and runs made by skein 0.4.0. `tests/features/test_v050_resume_04.py` copies it and checks that its runs still resume. |
| `order-0.4.0.json` | The records of a 0.4.0 run in their order. `tests/unit/engine/test_record_order.py` compares the engine against it. |

## Test

```console
uv run pytest tests/unit/planner/test_stops.py tests/unit/engine/test_record_order.py tests/features/test_v030_to.py tests/features/test_v040_resume_old.py tests/features/test_v050_resume_04.py -q
```
