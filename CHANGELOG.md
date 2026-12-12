# Changelog

## Unreleased

### Fixed

- `skein show` of a rerun counted its time from the old run's start; the copied `run.started` now has the rerun's own start time.
- `skein show <run> <line>` named a project step by its private module id (`_skein_project_<hash>:double`); it now shows `steps/s.py:double`. `--json` has the full `step_id`.
- After `skein rerun --from`, the console printed `line <n>: resumed …` for the line before the cut, which did not run again; it now prints `line <n>: kept from run <old id>`, and `skein show` marks the copied executions `kept`.
- `skein rerun --from` copied the context snapshots byte for byte, so they kept the old run's `run_id`; they now carry the new run's id.

### Changed

- `skein.cli` and `skein.api` are packages; the run-control code is in `skein/cli/controls.py` and `skein/api/controls.py`. No name changes; behaviour is the same.

## 0.3.0

Run controls and command packages ([docs/21](docs/21-run-controls.md)). Not published to PyPI; the reports are `tasks/reports/T14.*.md`. The feature language, the step contract, the drivers' contract and the interface number (0) do not change; runs made by 0.2.x resume as before.

### Added

- Stops: a line number or a key names a step or `RUN` line; `P033` (no such line, the hint lists the keys) and `P034` (a line the engine does not execute). `line_hash` for every line in `plan.json`, not part of the plan hash. (T14.1)
- `skein run --to <stop>` and `skein resume --to <stop>`: pause after the line has run for the first time (exit 3, `run.paused` with `stop`, `run.json` `stopped`); `controls` in every `run.json`; `Skein.run(..., stop=)`, `Skein.resume(..., stop=)`, `Run.stopped`, `Skein.resolve_stop`, `skein.model.controls.Stop`. (T14.2)
- `skein run --pause` and `skein resume --pause`: one line at a time; in a terminal, Enter, `c`, `s` and `q`; without one, exit 3 after each line; inside an outline, only in pass 1. (T14.3)
- `skein rerun <run|last> --from <stop>`: a new run that reuses an old run up to the first time a line started; `P035` for a line before the cut that changed; `rerun_of` in `run.json`; `Skein.rerun`. (T14.4)
- `skein show [<run|last>] [<stop>] [--pass N] [--log] [--json]`: what a run did, or one line in full; `Skein.show`, `Shown`; `skein resume last`. (T14.5)
- Command packages: the entry point group `skein.commands` and `skein.sdk.Command`; `skein --help` lists the added commands. (T14.6)

## 0.2.2

Not published to PyPI. The interface stays 0 (see `docs/DECISIONS.md`).

### Added

- Drivers declare their optional features: `Driver.features`, read by a step as `ctx.drivers.<name>.features`, and lint rule `L027` that checks them. `skein-drivers-model` 0.2.0 needs it. (T8.1 of skein-drivers)

## 0.2.1

The language of 0.2.1 ([docs/20](docs/20-language-0.2.1.md), now held by
[docs/04](docs/04-feature-language.md)). Not published to PyPI; the reports are
`tasks/reports/T13.*.md`. The interface stays 0 (see `docs/DECISIONS.md`).

### Added

- `skein.rows`: `index(path, out_dir, format="")` and `read(rows, start, stop)` for CSV, TSV, JSONL, JSON, YAML and text list files, `FORMATS`, `format_of`. (T13.1)
- Data tables under a step line (`| … |` rows; `S077`, `S078`); the step receives `table: list[dict]`; `P030`. (T13.2, T13.11)
- Root lines (the main flow under `FEATURE:`, the scenario `(root)`), continuation lines, marked places (`{…}` values, `[…]` names), `SCENARIO OUTLINE` with `PER [x] IN {source}` and its sub-lines `IN BATCHES OF`, `IN CHUNKS OF`, `SAMPLE`, `STOP ON FAILURE`; conditions `[failed]`, `[name]`, `[!name]`, `[<n>]`, `[output <op> value]`; caps written in the `GO` line (`AT MOST N TIMES`). Codes `S069` to `S078`. (T13.3, T13.4)
- `@start`/`Start`, `@given`/`Given`; `GIVEN`, `WHEN` and `THEN` all match task steps. (T13.5)
- Scopes and keys: line names are local to their scenario, the root scope is visible everywhere, `{scenario.name.output}` reads another scenario; `D011`, `D012`, `K009`, `K010`. `Run.outputs(key)`. (T13.7)
- An outline over a list, a `Rows` value, a list file (indexed by a job of the built-in step `IndexRows`) or bytes; a failed pass is recorded and the next pass runs; `rejected.jsonl`, written by a job of `WriteRejected`; the outputs `results`, `failed`, `rejected`, `rows`; the run-log record `pass.finished`. The engine writes no data. (T13.8, T13.9)
- `{x}` and `{x.field}` of rows, read by the worker of the step (`$row`); `D013`, `D014`. (T13.9)
- `SAMPLE <n>`, `skein run --sample <n>`, `Skein.run(..., sample=)`, `run_feature(..., sample=)`. (T13.10)
- Validation rules: `rules=` and rule strings in `outputs=`, checked and converted by the worker; `skein.sdk.rules`; `P031`. (T13.12)
- The result cache: `cache=True` on a step, `<runs>/.cache/`, `[skein] cache`, `skein run --no-cache`, `skein cache clear`, `Result.cached`; `P032`. (T13.13)
- `scripts/migrate_features.py`: rewrites features (and the feature text of Python tests and the examples of Markdown docs) from the syntax of 0.2.0. (T13.6)
- Matrix rows 66 to 75. (T13.14)

### Changed

- **The feature language.** Keywords are written in capitals (`FEATURE:`, `SCENARIO:`, `START`, `GIVEN`, `WHEN`, `THEN`, `AND`, `RUN`, `GO`, `AS`, `ON`, …); a keyword in other letters is `S069`. Control lines and sub-lines read only their marks. **Migration:** run `uv run python scripts/migrate_features.py <folders>`; it prints each place it could not convert (a scenario run by an `Each` line and also elsewhere, feature text inside an f-string). A reference from one scenario to a line of another that is not the root scope now needs the scenario's name (`D012`), and step classes made with `@when` as triggers become `@start`.
- A failed pass no longer fails the `RUN` line unless the outline says `STOP ON FAILURE`; `IN BATCHES OF` is optional (1 by default).
- The catalog and the wiki group steps by kind and show keywords in capitals; the run log's `keyword` is in capitals.
- The plan hash of 0.2.1 differs from that of 0.2.0: a run started on 0.2.0 cannot be resumed on 0.2.1.

### Removed

- `Each`, `Keep going`, `On fail go to:`, `On … go to:`, `Go to:`, `Run "…"`, `As:`, `Fail with`, `, at most N times`, `{each.x}` and every keyword of 0.2.0 in other letters (`When`, `Then`, `Feature:`, …). `CodeCondition` and `OutputCondition` (one `Condition` now). The codes `S020` and `S033`.

## 0.2.0

Driver settings, core services and the run log: the first part of phase 2
([docs/17](docs/17-settings-and-services.md), [docs/18](docs/18-interface-and-packages.md)).
Not published to PyPI; the reports are `tasks/reports/T12.*.md`.

### Added

- Typed driver settings: `Settings` and `setting()` in `skein`, a nested `Config` class on a driver implementation, `Driver.settings()`. The settings of a binding are read from `config/drivers/<binding>.yaml`, then `SKEIN_DRIVERS__<BINDING>__<FIELD>`, then the default; secrets only from the environment. `[skein] config` names the folder. Plan problems `C003` to `C007`. (T12.1 to T12.3)
- Services on a driver: `self.config`, `self.log`, `self.metrics` and `self.project_root`, set by the worker before a capability runs; a driver's metrics are summed into the run's. (T12.4)
- `StepLog` (`ctx.log` and `self.log`): `debug`, `info`, `warning`, `error`, `exception` and `bind`, with `%` arguments and keyword fields; each call also writes a record with every base field to `step.jsonl`, masked. `StepJob.log_context`. (T12.5)
- The run log: one JSONL file per run at `<dir>/<feature>/<run-id>.jsonl` (default `logs/`), with core records (`run.started`, `run.resumed`, `step.started`, `step.finished`, `run.paused`, `run.finished`, `log`) and each job's records, copied when its result is read. `services.log` settings `dir`, `level`, `fields` and `sink` (a `LogSink` class). `run.json` has `log`. (T12.6)
- `skein config [address] [--json]`; the settings of each implementation in `skein list drivers`; `run_feature(..., settings=...)`, `Run.log` and `skein.testing.driver_for_test`. (T12.7)
- `skein.INTERFACE = 0`, printed by `skein --version` as `skein 0.2.0 (interface 0)`; a package declares `SKEIN_INTERFACE`, and a missing or different number is `R008`. (T12.8)
- `skein lint <folder>... [--json]`: the rules `L001` to `L026` for step and driver packages. (T12.9)
- `skein docs <folder>... --out <dir> [--check]`: the wiki pages of a package, deterministic, with `<page>.extra.md` notes. (T12.10)
- Matrix rows 64 (settings resolve from file, environment, default) and 65 (every record of the run log has every base field). (T12.11)

### Changed

- The sample package declares `SKEIN_INTERFACE`, registers its three driver contracts, describes every parameter, gives an example for every step and has `tests/` and `wiki/` folders, so it passes `skein lint` and `skein docs --check`. Its dependency is `skein>=0.2,<1`.
- `Settings` checks every field before it applies `dataclass`, so the `TypeError` naming the class and the field comes first on every Python version, including 3.14 and later, where annotations are evaluated lazily. `.python-version` holds `3.12`. (T12.1)
- Loading a project's step sources no longer compares each loaded module with every project root seen before using `pathlib`; the feature tests run in about a minute instead of five. Behaviour is unchanged. (T12.9)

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
