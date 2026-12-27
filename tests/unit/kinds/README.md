# unit/kinds

The step kinds: attempts and retries, checks, outline runs (`RUN`), hooks, called scenarios, `START` and `WAIT`. The package under test is [src/skein/kinds](../../../src/skein/kinds/README.md).

| File | What it tests |
|---|---|
| `test_attempts.py` | Retries: an error starts new attempt jobs, and a returned failure is not retried unless asked. |
| `test_checks.py` | The check kind: its keyword, its table and entry points, where a start step may be placed, and read-only capabilities. |
| `test_each.py` | `RUN` of an outline: one pass per item, in order, on isolated branches. An empty list, and a value that is not a list, fail the line. |
| `test_hooks.py` | Hooks: on success, cleanup runs, then the commit, then the step after. On failure, the failure hook runs first, then cleanup and events. |
| `test_scenario.py` | Called scenarios: the outputs of a called scenario can be read by the caller, and a return value can be named with `AS`. |
| `test_start_schedule.py` | `START every …` and `START every day at …`, and `[skein] timezone` (T20.5). |
| `test_start.py` | `START`: a match commits its outputs and the run goes on, a skip ends the run with its reason, and an error fails the line. |
| `test_wait.py` | `WAIT`: a check that is done on the third try, a deadline that fails the line with a timeout, and `begin` that runs once. |

## Test

```console
uv run pytest tests/unit/kinds -q
```
