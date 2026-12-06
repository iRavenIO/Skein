# Stage 5 · Failure

Result: retries, hook jobs, local and global handlers behave exactly as the two charts in docs/03 §3 and §4.

Read first: [docs/15](../docs/15-failure-modes.md), [docs/03 §3 and §4](../docs/03-execution.md#3-executing-one-step-line), [docs/05 · Retry](../docs/05-steps.md#retry), [docs/05 · Methods](../docs/05-steps.md#methods).

---

### T5.1 · The attempt loop

Build `kinds/attempts.py`:

```python
def run_with_retries(line: BoundLine, base_job: StepJob, retry: Retry, rt: Runtime) -> Result: ...
```

Details:
- Effective retry: the `Retry` sub-line of the line if present (attempts and delay; backoff 1.0), else the step's `retry`, else the default for safe or not safe steps from the Fields table.
- After a failed attempt: retry only if attempts are left **and** the failure reason is in `retry_on` **and** the result is `retryable`. A returned code 1 has reason `failed`. Declared codes 2–99 are successes here.
- Delay before attempt `n+1`: `min(delay * backoff**(n-1), max_delay)`. Emit `step.retrying` before sleeping. Sleep through `rt.sleep` so tests can use a fake clock.
- Each attempt is a new job with `attempt` incremented and its own `attempt-N/` folder.
- `kinds/task.py` now uses this helper.

Tests: retried on `error`; not on `failed`; `retry_on=("failed",)`; backoff arithmetic with a fake clock; not-safe default of 1 attempt.

Done when: `uv run pytest tests/unit/kinds -q`

---

### T5.2 · Hook jobs

Build in `kinds/attempts.py`: `run_hooks(line, base_job, result, rt)`:
- after the last failed attempt: an `on_failure` job with `error = {reason, message, code, attempt}`, if the step defines `on_failure`;
- then, on success and on failure: a `cleanup` job, if the step defines `cleanup`.

Details:
- Whether a step defines a hook comes from `StepDef.methods`.
- Hook timeout: 60 s. A hook's failure is logged in `skein.log` and journaled as `hook.finished` with `ok: false`; it never changes the line's result.
- Order on success: `cleanup`, then commit, then `step.after`. Order on failure: `on_failure`, `cleanup`, `step.failed`, `step.after`.
- A vetoed line and a `loop_cap` failure run no hooks.

Tests: order of journal records in each case; a failing hook; hooks run after a timeout result.

Done when: `uv run pytest tests/unit/kinds -q`

---

### T5.3 · Handlers and `Fail with`

Build:
- `engine/decide.py`: the failure half of the chart in docs/03 §4, exactly:
  1. local `On fail go to:` on the failed line → `Jump`; set `ctx.failure`; the run is not marked failed;
  2. else, already inside the global handler → `End(failed=True)`;
  3. else, Background has `On fail go to:` → `Handler(scenario)`: mark the run failed, drop all frames, push one frame for the handler scenario on the root context, set `state.in_global_handler`;
  4. else → `End(failed=True)`.
- `kinds/scenario.py`: `Fail with "reason"` → `Outcome.failed` with reason `fail_line`.
- Failures inside an `Each` pass: as specified in T4.4; `On fail go to:` on the `Each` or `Run` line itself is a local handler for that line.
- `{run.failure.step}`, `{run.failure.reason}`, `{run.failure.message}` resolve from `ctx.failure`.

Details:
- When the global handler's scenario ends, the run ends failed.
- A failure inside a called frame with no local handler on the failing line: the frame is abandoned and the failure is offered to the calling `Run` or `Each` line's own `On fail go to:`, then outward frame by frame, and only then to the global handler (docs/03 §4).
- `decide.py` remains the only module that reads routes and handlers; add a test that greps `src/skein/engine` and `src/skein/kinds` for `on_fail` and `routes` usage outside `decide.py` and the model.

Tests: each branch of the chart; handler runs once; a failing handler does not loop; outward propagation through two call levels.

Done when: `uv run pytest tests/unit/engine -q`

---

### T5.4 · Rows 13–15, 18–20, 22, 51, 57

Build in `tests/features/test_failure.py`: rows 13, 14, 15, 18, 19, 20, 22, 51, 57 (row 57 patches the task kind's `execute` to raise for one line).

Details:
- Use fakes with `$sequence` containing a `$raise` first to make a step fail once.
- Row 14 asserts: exactly one `post_note` call, an `on_failure` job folder, a `cleanup` job folder, the handler scenario in `run.path`, status `failed`.
- Re-run rows 6 and 9 from stage 4; they must still pass, now through the real failure path.

Done when:
```console
uv run pytest tests/features -q
make check
```
