# smoke/projects/processes

Flow files and steps that run real worker processes. The [smoke tests](../../README.md) copy this project with `copy_processes` in `tests/smoke/support.py`.

| File | What it is |
|---|---|
| `flows/` | The flow files, one for each case below. |
| `flows/crash.skein` | Flow `Crash`. A step crashes the worker, and the test checks that the attempt is retried when that is safe. |
| `flows/log-key.skein` | Flow `Log the key`. A step logs a multi-line secret, and the test checks that every line is masked. |
| `flows/log-token.skein` | Flow `Log the token`. A step logs a secret, and the test checks that it is masked in the log. |
| `flows/report.skein` | Flow `Report`. A step writes a report, and the next step counts its lines. |
| `flows/return-token.skein` | Flow `Return the token`. A step returns a secret as an output, and the test checks that it is masked. |
| `flows/timeout.skein` | Flow `Timeout`. A step sleeps past its timeout, and the test checks that the cleanup still runs. |
| `flows/variables.skein` | Flow `Variables`. A step lists the variables, and the test checks that an undeclared variable is absent. |
| `skein.toml` | The project file. It loads the steps in `steps/`. |
| `steps/` | The step module for the flows. |
| `steps/processes.py` | The steps for the flows in `flows/`. They run in real worker processes. |

## Test

```console
uv run pytest tests/smoke -q
```
