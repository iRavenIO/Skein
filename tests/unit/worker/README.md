# unit/worker

The worker that runs one job: its cache, call records, step identity, logs, values and entry point. The package under test is [src/skein/worker](../../../src/skein/worker/README.md).

| File | What it tests |
|---|---|
| `test_cache.py` | The result cache: the key follows the step, the parameters and the non-secret settings. The store layout and atomic writes (T13.13). |
| `test_calls.py` | Call records and `usage`: one call, failing calls, a retried call as one record, and masked records. |
| `test_execute.py` | Running a step in a worker: normal results, metrics and logs. Invalid outputs are not retried, and a contract mismatch does not run. |
| `test_failure.py` | `ctx.failure` and `Skip` in the worker (T21.2). |
| `test_features.py` | Optional driver features: a driver without features has none, a fake has every feature of its contract, and features are not a way around the declared capabilities. |
| `test_identity.py` | The identity of a step: package steps, editable package steps, built-in steps, and project steps with every project file they import. |
| `test_log.py` | The step log and `step.jsonl` (T12.5): base fields on every record, the level of each method, and a threshold that filters `step.jsonl` but not the step log. |
| `test_main.py` | The worker entry point: a job runs and its secrets are masked, a job is found, and a missing job is reported. |
| `test_main_job_path.py` | The job path: with a job, the run folder is not searched. A job file with another id ends with status 4. Without a job, the search still finds the run. |
| `test_once_job.py` | A job with `ONCE`: when the step runs, what becomes of its record, and what the failure says. |
| `test_once_settle.py` | Jobs of several runs that settle, free and start one key on a shared store at the same time. |
| `test_snapshot.py` | A worker in the unpacked project (T19.7), a project that cannot be archived, and an image built for another `uv.lock`. |
| `test_sync_access.py` | The worker with access `sync` (T19.6): what it fetches and pushes and in which order, a job that fails or is killed, and whole runs with both accesses. |
| `test_values.py` | Rows, Slice and Chunk in jobs and outputs (T11.1): each parameter arrives as its object, a URI stays a URI, and rows outputs are stored with relative paths. |

## Test

```console
uv run pytest tests/unit/worker -q
```
