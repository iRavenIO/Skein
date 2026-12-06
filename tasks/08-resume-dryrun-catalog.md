# Stage 8 · Resume, dry run, catalog

Result: an interrupted run continues correctly, `--dry-run` shows the path without changing anything, and the catalog commands are complete.

Read first: [docs/15](../docs/15-failure-modes.md), [docs/03 §7 and §8](../docs/03-execution.md#7-resume), [docs/09 · The journal](../docs/09-data-and-context.md#the-journal), [docs/11](../docs/11-config-cli-api.md).

---

### T8.1 · Journal replay

Build `engine/resume.py`: `rebuild(layout, plan) -> RunState`:
- Replays `journal.jsonl` from the start and reproduces: the frame stack (from `call`, `jump`, `return`), each frame's context (from `commit`), loop counters, the position inside an `Each` (pass number, results so far), the wait state, metric totals, `state.failed` and `in_global_handler`.
- Returns also the **pending record**: the last `line.started` / `attempt.started` without its matching finish, if any.

Details:
- Replay never runs a step. It only reads.
- After a full replay of a finished run, the rebuilt root context must equal `context/root.json`. Use this as a property test over the runs produced by the feature tests.
- The plan hash in `run.started` must equal the hash of the current plan; otherwise `rebuild` refuses unless `force=True`.

Tests: for every feature test run folder produced so far (collect them through a fixture), truncate the journal at each record boundary and check that `rebuild` returns a consistent state (stack non-empty unless finished, versions monotonic).

Done when: `uv run pytest tests/unit/engine -q`

---

### T8.2 · `skein resume`

Build: `Skein.resume(run_id, rerun_interrupted=False, force=False)` and the CLI flags.

After `rebuild`, apply the table of [docs/03 §7](../docs/03-execution.md#7-resume):

| Pending record | Action |
|---|---|
| none (last was a commit, a jump, or `run.paused`) | continue with the next line or the next check |
| an attempt whose `result.json` exists | journal `attempt.finished` from it and continue as if nothing happened |
| an attempt the executor can `find` still running | wait for it, then the same |
| otherwise, an attempt of a **safe** step | run that attempt again (same attempt number, new folder suffix `-r1`) |
| otherwise, an attempt of a step that is **not safe** | the line fails with reason `interrupted` → normal failure path; with `rerun_interrupted=True` run it again instead |
| a hook job | run the hook again |

Details:
- Resuming a finished run is an error message and exit status 2. So is resuming a run whose lock is held by a live engine.
- Before re-running a safe attempt, kill any process the executor's locator still points to.
- `run.resumed` is journaled before anything else happens.
- A resumed run keeps its run id and folder.

Tests (unit, by building journals by hand): each row of the table.

Done when: `uv run pytest tests/unit/engine -q`

---

### T8.3 · Dry run

Read: [docs/03 §8](../docs/03-execution.md#8-dry-run).

Build:
- Planner check (the Dry run row): with `dry_run=True`, every step that declares a non-read-only capability and has `outputs` must have `dry_outputs` covering every output with the right type.
- `kinds/task.py` and `kinds/wait.py`: when `rt.dry_run` and the line has a non-read-only capability → no job; result code 0 with `dry_outputs`; journal `attempt.finished` with `skipped: "dry-run"`; record the skipped capability names.
- `Wait` lines in a dry run: done at once with `dry_outputs` (or no outputs).
- `skein run --dry-run`; `run.json` has `dry_run: true`; the summary lists each skipped line with its capabilities.
- `ctx.dry_run` is `True` in the jobs that do run.

Tests: unit tests for the planner check and the skip.

Done when: `uv run pytest tests/unit -q`

---

### T8.4 · Catalog, describe, lock, runs, step

Read: [docs/11 · CLI](../docs/11-config-cli-api.md#cli).

Build the remaining commands:
- `skein catalog [--format md|json]`: every step of the sources in use, grouped by keyword. The Markdown form has, per step: the example lines, description, a parameter table, an outputs table, codes, drivers and capabilities, safe yes or no.
- `skein describe "<line or step name>"`: one step in the same form; for a line, also how each parameter was bound.
- `skein list steps|drivers|kinds|executors [--json]`: complete the JSON forms.
- `skein plan --lock` and the lock comparison in `skein check` (from T2.9).
- `skein step "<line>" [--input k=v]`: wrap the line in a one-line feature and run it; references other than `input` and `config` are a plan problem.

Tests: golden files for `catalog --format md` and `--format json` of the sample package; `describe`; `step`.

Done when:
```console
uv run skein catalog --format md
uv run pytest tests/unit -q
```

---

### T8.5 · Rows 27–29, 46, 47, 55, 56

Build:
- `tests/smoke/test_resume.py`: rows 27 and 28. Start `skein run` as a subprocess on a feature whose second step sleeps; when its `attempt.started` appears in the journal, kill the **engine** process (`SIGKILL`); then `skein resume <id>`. Row 27: the safe step runs again and the run passes. Row 28: the unsafe step is not run again (assert one call in the fake's `calls.jsonl`), reason `interrupted`, the handler runs, status failed.
- `tests/features/test_waiting.py`: row 29 (edit the feature after a pause; resume refuses; with `force` it continues).
- `tests/smoke/test_resume.py`: row 55 (finish a run, cut the journal back to just before the last `attempt.finished` of a step that is not safe, resume: the fake's `calls.jsonl` still has one call and the run passes) and row 56 (write a lock file with the test's own process id, then `skein resume`: exit status 2).
- `tests/features/test_safety.py`: rows 46 and 47.

Details:
- In row 27/28 the step job is a child of the engine. Killing the engine may leave the child running; the local executor must start jobs in their own process group and the test must clean up. On resume, an orphaned job of a safe step may still finish; that is why only safe steps are re-run.

Done when:
```console
uv run pytest tests/features tests/smoke -q
make check
```
