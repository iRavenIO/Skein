# Sample flows

The five workflows of the [Skein sample](../README.md). They run on fake drivers.

## Contents

| File | What it does |
|---|---|
| `route-new-mr.skein` | Routes a new merge request: collect files, classify risk, ask approval or assign reviewers. |
| `readiness.skein` | An outline scores each check, sums the scores and fixes while the total is below 60. |
| `fix-loop.skein` | Fix and judge in a loop, at most 3 times. |
| `failure-demo.skein` | Fails on purpose and reports the failed step. |
| `wait-demo.skein` | Waits 2 seconds. |

## Use

From `examples/skein_sample`, with the environment activated as the [sample README](../README.md) says:

```console
skein check --strict
skein run flows/readiness.skein
```

The [sample README](../README.md) gives the command and the expected path for each flow.

## Dependencies

- The steps in [skein_sample/steps](../skein_sample/steps/README.md), the fakes in [fixtures](../fixtures/README.md) and [skein.toml](../skein.toml).
- The [root skein.toml](../../../skein.toml) also points here, and tests under `tests/` copy the sample project.

## Rules

- Each line must match exactly one step.
- Keywords are in capitals ([docs/20](../../../docs/20-language.md)).
- Tests and the sample README expect these paths and exit statuses. Change them together.

## Test

```console
uv run pytest tests/features/test_planning.py -q
```
