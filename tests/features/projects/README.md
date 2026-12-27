# tests/features/projects

Flow files and one steps module for the whole-run tests. The [flow tests](../README.md) run them with the inline executor and fakes.

| File | What it is |
|---|---|
| `call-returns.skein` | Flow `A call returns`. A scenario calls another scenario with `RUN`, and the call returns to the caller. |
| `first-route.skein` | Flow `First route wins`. A step classifies a risk, and the first matching `ON` route is taken (`high_risk` before `risk = high`). |
| `readiness-keep-going.skein` | Flow `Readiness score, keep going`. An outline scores each check in a list and keeps going when a score fails. |
| `safety_steps.py` | Steps for the safety tests: one returns text that looks like a reference and a keyword, and one repeats its input. |

## Test

```console
uv run pytest tests/features -q
```
