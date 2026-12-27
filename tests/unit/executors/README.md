# unit/executors

The executors that run jobs: inline, local, the local command and `wait_any`. The package under test is [src/skein/executors](../../../src/skein/executors/README.md).

| File | What it tests |
|---|---|
| `test_inline.py` | The inline executor: submit and wait, files and logs, a single submission, and a timeout that a late result cannot overwrite. |
| `test_local.py` | The local executor: a job sees only its declared variables, a timeout kills the whole process group, and a worker that dies is reported. |
| `test_local_command.py` | The command that starts a job: it names the store, the access and the folder of the job. |
| `test_wait_any.py` | `wait_any`: the first job that finishes is returned, the local executor kills a job over its timeout, and the inline executor returns jobs in order. |

## Test

```console
uv run pytest tests/unit/executors -q
```
