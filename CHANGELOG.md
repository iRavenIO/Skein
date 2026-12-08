# Changelog

## 0.1.2

`Each` over large sources ([docs/19](docs/19-large-sources.md)). Not published to PyPI; the
reports are `tasks/reports/T11.*.md`.

### Added

- `Rows`, `Slice` and `Chunk` values in `skein`, the parameter types `rows`, `slice` and `chunk`, and `Rows` as a step output. (T11.1)
- The sub-lines `In batches of <n>` and `In chunks of <size>` under `Each`, with the problems `S038` and `S039` and a `D004` for a slice or chunk parameter fed by anything else. (T11.2)
- `Each` over a `Rows` value passes slices and over a `File` passes chunks; the engine holds the source, never the items, and records it in the first `call` record. (T11.3)
- `RunStore.clone(path, to)`: a byte source is cloned into the run store where a copy-on-write clone is free (`FICLONE`, `clonefile`), and its size and modification time are recorded. (T11.4)
- Resume rebuilds a rows or bytes source from the journal, between passes and inside one. (T11.5)
- The `results` of every `Each` line are capped at `max_output_bytes`. (T11.6)

## 0.1.1

Fixes from the review of 0.1.0. Not published to PyPI. Every fix has a test that
failed before it; the reports are `tasks/reports/T10.*.md`.

### Fixed

- `uv.lock` is checked to point only at public PyPI; `mypy` also checks `tests/`; `.import_linter_cache/` is ignored. (T10.1)
- Secrets are masked as values, not as JSON text: quotes, backslashes, newlines and non-ASCII characters no longer escape masking. (T10.2)
- URL-safe and unpadded base64 and JSON-escaped forms of a secret are masked, and so are metric names. (T10.2)
- A multi-line secret printed line by line is masked. (T10.2)
- `DriverStore` writes UTF-8 JSON and masks stored values. (T10.2)
- The run lock is decided by `flock` alone: an empty lock file or a recycled pid no longer blocks a run. (T10.3)
- `skein resume` takes the lock before it reads `run.json` and the journal. (T10.3)
- `skein resume` on a missing, empty or wrongly started journal is a problem (`R006`), not an exception. (T10.3)
- An unknown scenario in a route, `On fail go to:` or the Background handler is a plan problem (`K004`). (T10.4)
- A sub-line under a keyword that does not allow it is a syntax problem (`S034`). (T10.4)
- Loop-cap counters belong to an activation of a frame, so a second `Run` of a scenario counts from zero. (T10.5)
- A route whose cap is used up fails the line before anything of it is committed. (T10.5)
- `check_loops` follows the global handler, and no longer flags a forward route when the way back is capped. (T10.5)
- A badly indented `"""` still opens a doc string. (T10.6)
- A second doc string, Background `On fail` or `With` for one driver is a syntax problem (`S035` to `S037`); an empty second doc string no longer crashes the parser. (T10.6)
- `@needs:` is allowed above a `Watch` line in Background. (T10.6)
- `And` after a line that did not parse repeats that line's keyword. (T10.6)
- A watcher that cannot be built or submitted no longer fails the line; a gate that cannot is a veto. New journal record `watcher.failed`. (T10.7)
- An unknown `{config.…}` key (`D008`), a config or input value of the wrong type (`D009`) and a nested path into an output with no keys (`D010`) are plan problems. (T10.8)
- A `Wait` deadline starts with the line and is journaled before `begin`. (T10.9)
- A check that is not retryable fails the line at once, and every check writes `wait.checked`. (T10.9)
- `Return` of a null value commits `{value: null}`. (T10.10)
- The `skein.drivers` entry points are read and shown by `skein list drivers`. (T10.10)
- `run.finished` is journaled before `run.json` is written; `skein resume` completes a stale `run.json`. (T10.10)
- The local executor finds a worker by its job id when the pid was never journaled, and reads `ps` output without cutting it at 80 columns. (T10.10, T10.1)
- The inline executor passes the resolved environment to steps and masks with the same values. (T10.10)
- Row tests must assert or run something; rows 14, 25 and 54 check the order of the journal; the docs examples are planned. (T10.11)

### Did not reproduce

- `With` against a binding whose contract lacks the capability: already `P015` and `P016` (T10.4).
- The truncation robustness of the parser on the documented features (T10.6).
- `attempt.started` before the submit: it was already journaled that way (T10.10).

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
