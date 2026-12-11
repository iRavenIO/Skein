# Review of version 0.2.1 (Stage 13)

A review of the whole diff against `origin/main`, read against `docs/20-language-0.2.1.md` and `tasks/13-v0.2.1.md` as by a reviewer who did not write it. Every fix below started with a test that failed on the code before it.

## What was checked

| Area | How | Result |
|---|---|---|
| Every rule, code and output of docs/20 | Each section of docs/20 against the code and its tests: lines (`S069` to `S071`), structure (`S072`, `S073`, `K009`, the entry), step lines (`K002`, `S060`), control lines (`K004`, `K010`, `P013`), sub-lines and conditions (`S031`, `S034`, `S074`, `S075`, `P026`), names and references (scopes, the order of reading, `D001`, `D003`, `D006`, `D011`, `D012`, keys), outlines (`S076`, `S038`, `S039`, sources, `PER` sub-lines, outputs, `pass.finished`, the built-in jobs), loop variables (`D013`, `D014`, `$row`), indexing, data tables (`S077`, `S078`, `P030`), rules (`P031`), the cache (`P032`) | all implemented; two had no test (below) |
| No test weakened | Every removed or changed `assert` in `git diff origin/main -- tests`, and every removed test function | seven assertions had become weaker than needed (below); every other change is listed with its docs/20 cause in the reports of T13.3 to T13.6; removed test functions were renamed or replaced (listed in T13.6) |
| The engine reads and writes no data | Every `open`, `read_*`, `stat` and `clone` in `engine/` and `kinds/`; every import of `skein.rows` | only the worker (`$row`, the cache key) and the built-in steps read rows; `IndexRows` and `WriteRejected` make the files; one exception noted under "Open" |
| Rows only in the worker | Every place a reference is resolved | `D013` and `D014` at plan time; a source the planner cannot see reached the engine's resolver (below) |
| Line names and keys | Every commit and lookup in `engine/`, `kinds/`, `resume.py`, the journal | keys everywhere; `ref_name` only names folders and events, as docs/20 says |
| Validation rules | `worker/execute.py` and the tests | a broken parameter rule is `failed` (not retried, step not run), a broken output rule is `error` (retried when safe), nothing is committed |
| The cache | the key, the files, dry runs | no secret in a key or a cache file; a dry run neither reads nor writes |
| Migration | `scripts/migrate_features.py` on a copy of `examples/` and `tests/`; a search of `src/`, `tests/`, `examples/`, `docs/` for the syntax of 0.2.0 | idempotent, nothing left to convert; one text used as "keywords in an output" still had the 0.2.0 form (below) |
| Docs | every doc against the code | `docs/02` did not know `rows/`, `builtin/`, the new model classes or the layer of `rows/` (below) |
| Code quality | leftover names, comments, TODOs, import layers | `keep_going`, `each`, `CallEach`, `EachSource` and comments about `Each` were left (below); no TODO; the layers hold |

## What was found and fixed

1. **Assertions made weaker than needed** (`test_kinds/test_each.py`, `test_frames.py`, `test_loop_caps.py`, `test_flow.py`, `test_v012_each.py`, `test_v012_each_resume.py`, and the new `test_v021_*`): where the outputs of an outline gained `rejected`, the test compared `results` and `failed` one by one instead of the whole dict. Each again compares the whole dict: `{"results": …, "failed": 0, "rejected": None}`, or, after a failed pass, the whole dict with `rejected` and a check that it is a run file named `rejected.jsonl`.
2. **An `AS` name could hold any text** (`AS [my answer]`, `AS [a.b]`): it could never be read by a reference, and a dot could make two keys equal. Now it has letters, digits and `_` only, else `S070` (`test_an_as_name_has_letters_digits_and_underscores`).
3. **A row field the planner could not see reached the engine's resolver**: with a source known only at run time, `{x.field}` in a template failed with "missing value". The engine now fails the line with the message of `D013`, still without reading the row (`test_a_row_field_in_a_template_that_the_planner_could_not_see_fails_the_line`).
4. **No test of a `GO` with its own cap at run time**, and none of a `RUN` line hiding its scenario (`D003`): both added (`test_a_go_line_carries_its_own_cap`, `test_a_run_line_with_the_default_name_hides_its_scenario_d003`).
5. **`L012` with an example in old letters** had no test, and `where()` raised `AttributeError` for a step module without `__file__`: test added, `getattr` used.
6. **Leftover names**: `PendingCall.keep_going` and `.each`, `CallEach`, `EachSource`, `Runtime.each_source`, comments about `Each` in `sdk/values.py`, `model/context.py`, `planner/dataflow.py` and `engine/runtime.py` renamed or rewritten.
7. **The text of matrix row 45** ("an output with braces and keywords") still held `Go to: Main`; it is `GO to [Main]`.
8. **`docs/02`** now lists `rows/` and `builtin/`, the layer of `rows/`, `Condition`, `Per`, `Table`, and the new import contract.
9. **The rule "the engine reads no rows" is enforced** by a third import-linter contract: `skein.engine`, `skein.kinds`, `skein.planner` and `skein.api` never import `skein.rows`.
10. **The two open items of the build**: `examples/skein_sample/pyproject.toml` points `skein` at the repository root (`[tool.uv.sources]`), so `(cd examples/skein_sample && uv run skein check)` works; the sample package has a step that takes a table (`post the checklist on {mr:int}`), with its test and wiki page, and the table example of docs/04 is a gherkin block planned against the sample. The sample's own tests compare the keyword in capitals.
11. A test for the case of both `IN BATCHES OF` and `IN CHUNKS OF` came back in `test_outline_sources.py` (it was in the parser tests only).
12. **`skein.rows.index` loaded the whole file** (`read_bytes`, a list of every line and of every offset): 1 000 000 CSV rows (44 MB) peaked at 266 MB. It now streams (binary, line by line, hash as it reads, copy and offsets written in blocks, each CSV/TSV record checked as it is read); JSON and YAML stay loaded whole. Tests: `test_indexing_a_large_csv_streams` (`tracemalloc` peak under 32 MB; the copy, the offsets and the hash equal to those of the loading version) and `test_streaming_matches_loading_for_odd_line_endings`. The first failed with a peak of 214 MB before the change.
13. **The cache key left out the environment**: a step that reads a non-secret variable could hit an entry made under another value. The key now holds the value of every non-secret variable of the job (never a secret's). Tests: `test_the_key_follows_the_values_of_the_non_secret_variables_never_a_secret` and `test_the_worker_key_reads_the_environment_of_the_run`, both failing before the change. `docs/20` names the new part of the key.

Every decision is in `docs/DECISIONS.md` (rows marked "review").

## Open

- **The clone of a byte source.** For `PER … IN CHUNKS OF`, the engine asks the run store to clone the file into the run (docs/19, rule 5, unchanged since 0.1.2). The store makes the clone, copy-on-write, and no byte passes through the engine, but the clone is a file a feature reads that no job made. Making it a job (a third built-in step) would add to the design of docs/20, so it is left as it is and asked about in the pull request.
- `FrameRequest("each", …)`, the `each` namespace of the context and `engine/each.py` keep the names the task file gives them.

## Checks after the fixes

- `make check`: passed (ruff, format, mypy on `src` and `tests`, import-linter with three contracts kept, 1505 passed).
- `uv run --python 3.11 pytest -q`: 1505 passed. `3.12`: 1505 passed. `3.13`: 1505 passed.
- `(cd examples/skein_sample && uv run skein check)`: exit 0. `uv run skein lint examples/skein_sample`: ok. `skein docs … --check`: exit 0.
