# Test support

Helpers that several tests share. No tests live here. See the [tests overview](../README.md).

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Package marker. |
| `drivers.py` | Test support: a driver with settings, bound in a copy of the sample project. |
| `keyed_model.py` | A project whose second line needs a model driver with a secret setting. |
| `old_runs.py` | Run folders made by an older skein (`tests/data/run-<version>`), copied to a new place. |
| `otherwise.py` | A project for the tests of `OTHERWISE`; each step notes its call. |
| `parallel.py` | What the parallel flows of the tests share: steps that nap, and what overlapped. |
| `processes.py` | Stop the processes of one test project, and wait until none is left. |
| `recording.py` | A driver that tells its usage and fails when asked to (docs/08 · Call records). |
| `resume.py` | Stop a finished run's journal early, as if the engine had died there. |
| `rows.py` | Test support: large sources without skein-drivers. |
| `runlog.py` | Helpers for the run-log tests. |
| `uses.py` | Drivers that say which of their parameters name a host, and a project for `skein uses`. |
| `sources.py` | A source plugin for `mem://` URIs, registered through fake entry points. |
| `v021.py` | Test support: a small project whose steps need no drivers. |

## Use

Import a helper from a test, for example:

```python
from tests.support.resume import cut
```

## Dependencies

- `skein` and `skein_sample`.
- Tests in `tests/features`, `tests/unit` and `tests/smoke`.

## Rules

- Keep a helper here only when more than one test file needs it or it sets up a whole project.

## Test

The helpers are exercised by the tests that import them:

```console
uv run pytest tests/features -q
```
