# Stage 9 · Finish

Result: V1 is complete: the whole matrix is green, the docs describe exactly what was built, and a new user can follow the quickstart.

---

### T9.1 · The whole matrix

Build `tests/test_matrix_complete.py`:
- Parse the tables of [docs/12 · The test matrix](../docs/12-testing.md#the-test-matrix) and collect the row numbers.
- Collect every test function named `test_row_NN_*` under `tests/features` and `tests/smoke`.
- Fail if a row has no test, or a test names a row that does not exist.

Then run everything three times in a row to catch flaky tests; fix any that fail even once (do not add retries to tests).

Done when:
```console
uv run pytest -q
uv run pytest -q
uv run pytest -q
make check
```

---

### T9.2 · Docs in sync

Go through `docs/01` to `docs/13` section by section and compare with the code:
- every module, class, function, field, keyword, sub-line, CLI flag and file name mentioned exists with that name;
- every code example in the docs runs or parses (add `tests/test_docs_examples.py` that extracts the fenced `gherkin` blocks and parses them with the real keyword table, and the `toml` block of docs/11 and loads it);
- everything recorded under "Decisions made during implementation" in `docs/DECISIONS.md` is reflected in the doc it touches.

Update `docs/14-roadmap.md`: mark phase 1 as done.

Done when: `make check`

---

### T9.3 · Quickstart that works

Build:
- A "Quickstart" section in `README.md`: install, create a project with one feature and one step, `skein check`, `skein run`, look at the run folder. Under 40 lines.
- `examples/quickstart/`: exactly the project the section describes.
- `tests/smoke/test_quickstart.py`: copies `examples/quickstart/` to a temp folder and runs the commands of the section in order.
- `examples/skein_sample/README.md`: how to run each sample feature and what to expect.

Done when:
```console
uv run pytest tests/smoke/test_quickstart.py -q
```

---

### T9.4 · Version 0.1.0

Build:
- `version = "0.1.0"` in `pyproject.toml` and `__version__`.
- `CHANGELOG.md` with one entry for 0.1.0 listing what V1 contains and the items of "Deliberately out of phase 1".
- `uv build` produces a wheel; install it into a fresh virtual environment in a temp folder and run `skein --version` and the quickstart there.
- Tag `v0.1.0`. Do not publish to PyPI and do not push.

Done when:
```console
make check
uv build
```
All boxes in `STATUS.md` are ticked. Stop here and report: what was built, the decisions recorded during implementation, and anything that should be reviewed before phase 2.
