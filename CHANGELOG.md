# Changelog

## 0.1.0

The first version: phase 1 of the [roadmap](docs/14-roadmap.md), a local
proof of concept. Not published to PyPI.

### Contents

- The feature language: parser, keyword table, references, sub-lines and
  plan checks with problem codes. `skein plan`, `skein check` and
  `skein.lock`.
- Steps written in Python with `@when`, `@then`, `@wait` and `@watch`:
  outputs, codes, hooks, retry, timeouts and `dry_outputs`.
- Five kinds: `start` (`When`), `task` (`Then`), `wait`, `watch` and
  `scenario` (`Go to:`, `Run`, `Each`, `Return`, `Fail with`).
- Two executors: `local` (a worker process per step job) and `inline`.
- Drivers bound by contract in `skein.toml`, with fakes that read scripted
  answers from YAML files.
- The run store under `.runs/`: plan, journal, context frames, step jobs,
  results and logs per attempt.
- Waits that block or pause the run (exit status 3), and `skein resume`
  from the journal, including runs whose engine was killed.
- Dry runs (`--dry-run`) that execute only read-only steps.
- The CLI (`run`, `resume`, `plan`, `check`, `step`, `list`, `describe`,
  `catalog`, `runs`) and the Python API (`Skein`).
- Masking of secrets in logs and results.
- `skein.testing` helpers, the test matrix of docs/12 and the sample package
  in `examples/skein_sample/`.
- A quickstart project in `examples/quickstart/`.

### Deliberately out of phase 1

- Running the passes of `Each` in parallel.
- Any real driver.
- A server, a queue, webhooks.
- Sandboxing step code.
- New kinds or executors from packages.
- Windows.
