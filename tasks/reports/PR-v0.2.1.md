# Version 0.2.1: the language of 0.2.1

Stage 13 of the build plan (`tasks/13-v0.2.1.md`), specified by [docs/20](../../docs/20-language-0.2.1.md). Features read like a plan of the code: keywords in capitals, free text for the reader, marked places for the engine. Outlines run a scenario once per item of a list, a list file or a byte file; steps take data tables, declare validation rules and may cache their results. The core still has one runtime dependency, PyYAML. The interface stays 0.

## What changes for a user

- **The syntax.** `FEATURE:`, `BACKGROUND:`, `SCENARIO:`, `SCENARIO OUTLINE:`; step lines `START`, `GIVEN`, `WHEN`, `THEN`, `AND`, `BUT`, `WAIT`, `WATCH`; control lines `RUN [S]`, `GO to [S] AT MOST 3 TIMES`, `RETURN {ref}`, `FAIL "reason"`; sub-lines `AS [name]`, `ON … [condition]` with its `GO`, `RETRY 3 TIMES EVERY 10 s`, `TIMEOUT`, `WITH`. A keyword in other letters is `S069`. A step sentence may go on over several lines. `uv run python scripts/migrate_features.py <folders>` rewrites features of 0.2.0.
- **Root lines** under `FEATURE:` are the main flow, stored as the scenario `(root)`.
- **Scopes and keys.** Line names are local to their scenario; the root scope is visible everywhere; `{scenario.name.output}` reads another scenario (`D012` without it). Outputs are stored under keys (`<scenario>.<name>` outside the root scope); `Run.outputs(key)`.
- **Outlines.** `SCENARIO OUTLINE` ending with `PER [x] IN {source}`, with `IN BATCHES OF`, `IN CHUNKS OF`, `SAMPLE`, `STOP ON FAILURE`. A list file is indexed by a job of `IndexRows`; `{x.field}` is read by the worker of the step. A failed pass is recorded and the run goes on; `rejected.jsonl` is written by a job of `WriteRejected`. The engine writes no data. `skein run --sample N`.
- **Steps.** `@start`, `@given`, `@when` (a task step now); data tables (`table` parameter); validation rules (`rules=`, rule strings in `outputs=`); the result cache (`cache=True`, `[skein] cache`, `--no-cache`, `skein cache clear`).

## Tasks

| Task | What it does | Report |
|---|---|---|
| T13.1 | `skein.rows`: `index`, `read`, `FORMATS`, `format_of` | `T13.1.md` |
| T13.2 | The lexer: table rows, `S077` | `T13.2.md` |
| T13.3 | The feature model: `Condition`, `Per`, `GoTo` with a cap, `Table`, `Feature.root`, `BoundLine.key`, `Plan.sample` | `T13.3.md` |
| T13.4 | The parser of docs/20; `S069` to `S078` | `T13.4.md` |
| T13.5 | Kinds, step classes and matching by kind; `K002` for `START` | `T13.5.md` |
| T13.6 | `scripts/migrate_features.py`; every feature and test migrated | `T13.6.md` |
| T13.7 | Scopes, keys, the resolution of references; `D011`, `D012`, `K009`, `K010` | `T13.7.md` |
| T13.8 | The engine: root, keys, conditions, outlines, `WriteRejected`, `pass.finished` | `T13.8.md` |
| T13.9 | Indexing by `IndexRows`, row fields, `D013`, `D014` | `T13.9.md` |
| T13.10 | `SAMPLE` and `--sample` | `T13.10.md` |
| T13.11 | Data tables, `P030` | `T13.11.md` |
| T13.12 | Validation rules, `P031` | `T13.12.md` |
| T13.13 | The result cache, `P032` | `T13.13.md` |
| T13.14 | Docs in sync; matrix rows 66 to 75; the docs examples test | `T13.14.md` |
| T13.15 | Version 0.2.1, changelog, decisions, `AGENTS.md` | `T13.15.md` |

## Tests

After the review, 1499 tests pass with `make check` (2 skipped, as on 0.2.0), and the same on Python 3.11, 3.12 and 3.13 (`uv run --python 3.1x pytest -q`: 1499 passed, 2 skipped each). Every migrated test keeps its assertions; each assertion that changed is listed with its cause in docs/20 in the report of T13.3 to T13.6. New: `tests/features/test_v021_*.py` (scopes, outlines, rows, sample, tables, rules, cache, the matrix rows 66 to 75), `tests/unit/rows`, `tests/unit/builtin`, `tests/unit/scripts`, `tests/unit/sdk/test_rules.py`, `tests/unit/worker/test_cache.py`, `tests/unit/planner/test_scopes.py`, `tests/unit/test_docs_examples.py`.

## Decisions (all in `docs/DECISIONS.md`)

T13.1 (how `make check` counted while the examples of docs/20 failed on the 0.2.0 baseline; the line endings of list files), T13.4 (which words `S069` reports; who builds table cells), T13.5 (`K004` of `RUN` and `GO` stays in the scenario kind), T13.6 (an old `When` becomes `START`; what the migration script converts; the docs examples test), T13.7 (what `BoundLine.params` carries for control lines; which names `P011` checks; the `unresolved` namespace; a slice parameter with one row per pass), T13.8 (the numbers of a failed pass record; the execution number of built-in jobs), T13.12 (which `outputs` strings are rule strings), T13.13 (what the cache stores; where it lives), T13.15 (the three rows of docs/20 · From 0.2.0 to 0.2.1).
