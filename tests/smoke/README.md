# Smoke tests

Run the real CLI with the local executor and real worker processes. They cover what the inline executor cannot. See the [tests overview](../README.md).

## Contents

| Name | What it tests |
|---|---|
| `__init__.py` | Package marker. |
| `projects/` | The project `processes`, copied by the tests. |
| `support.py` | Shared setup for smoke tests: a copy of the processes project. |
| `test_cli_run.py` | Exit statuses, folders and inputs of `skein run`. |
| `test_config.py` | `skein config` and `skein list drivers` as a process. |
| `test_example_outputs.py` | Every output that the root README and the READMEs of the examples show is that of a real run. |
| `test_job_cost_flat.py` | A job costs the same in a run of 400 passes as in a run of one. It has the marker `speed`: only `make speed` runs it. |
| `test_masking.py` | Secrets are masked in logs and outputs. |
| `test_portable_job.py` | A job is self-contained. |
| `test_processes.py` | Timeouts, crashes and undeclared environment variables. |
| `test_quickstart.py` | The quickstart of the root README matches the example and its commands work. |
| `test_resume.py` | Resume after the engine process is killed, through the CLI and real worker processes. |

## Use

```console
uv run pytest tests/smoke/test_quickstart.py -q
```

## Dependencies

- `skein` as a command, the [quickstart example](../../examples/quickstart/README.md) and [tests/support](../support/README.md).

## Rules

- Rows of the test matrix marked (smoke) are tested here.
- These tests start processes, so they are the slowest.

## Test

```console
uv run pytest tests/smoke -q
```
