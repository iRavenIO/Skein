# unit/testing

The helpers that test a driver or a flow, such as `driver_for_test`. The package under test is [src/skein/testing](../../../src/skein/testing/README.md).

| File | What it tests |
|---|---|
| `test_contracts.py` | `store_contract` for `memory://`, `executor_contract` for `local` and `remote-test`, `service_contract` for `EchoService`, and faults that the suites find (T19.8, T20.4). |
| `test_driver_for_test.py` | `driver_for_test`: settings, environment and defaults build the config. A missing setting raises a `ValueError` that names it (T12.7). |
| `test_run_step.py` | `run_step`: a step with and without a made-up failure, its files and its drivers, and wrong calls (T21.5). |
| `test_testing.py` | The test helpers: running a flow on the sample project, problems from `plan_flow`, and driver objects checked against their contract. |

## Test

```console
uv run pytest tests/unit/testing -q
```
