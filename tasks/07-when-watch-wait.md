# Stage 7 · When, Watch, Wait

Result: the remaining three kinds work: a `When` line filters the run, `Watch` lines gate and observe, `Wait` lines poll, block or pause.

Read first: [docs/15](../docs/15-failure-modes.md), [docs/06](../docs/06-kinds.md), [docs/03 §5 and §6](../docs/03-execution.md#5-run-status).

---

### T7.1 · The start kind

Build `kinds/start.py` `execute` and `start_matches` in the controller:
- One `run` job for the `When` step before `run.started`. Extra parameters of the step are filled from run inputs of the same name.
- `Result.skip(reason)` → run status `skipped`, exit status 0, the reason in `run.json` and in the summary. Nothing else runs; no `run.started` event.
- Code 0 → the step's outputs are committed under its reference name; the run goes on with the next line.
- An error in the `When` step fails the run (status `failed`); no handlers run, because the run never started.

Tests: match, skip, error; extra parameters from inputs and from `[inputs.env]`.

Done when: `uv run pytest tests/unit/kinds -q`

---

### T7.2 · Events, metrics, the watch kind

Read: [docs/06 · Watch steps](../docs/06-kinds.md#watch-steps).

Build:
- `engine/events.py`: `Bus` with `subscribe(watch_line)`, `emit(event, **data) -> bool`, `wait_async()`.
  - On `run.started`, every Background `Watch` line is subscribed to the events its step lists, filtered by `only`.
  - `step.before` with gates: run each gate in Background order as a job (phase `run`, param `event`), stop at the first one that does not return code 0, and return `False`.
  - Other watchers: submit the job and do not wait; collect handles; `wait_async()` waits for all of them before `run.finished`. Results go to `skein.log` and the journal only.
- `kinds/watch.py` `execute`: builds the watcher job with `run_view` = path of a context snapshot frozen at that moment.
- `EngineRuntime.emit` delegates to the bus. The task and wait kinds call `rt.emit("step.before", ...)` first; `False` gives `Outcome.failed` with reason `vetoed` and no hooks.
- Metrics: `Runtime.commit` adds `Result.metrics` to `RunContext.metrics`. Metrics of failed attempts are added too (the tokens were spent): add them through a separate `rt.add_metrics` call, journaled in `attempt.finished`.

Details:
- Watchers do not trigger watchers.
- With the inline executor, async watchers run in a thread; with the local executor they are just subprocesses that are not awaited yet.
- A gate is a safe step, so its job goes through the attempt loop. A gate that still has no answer after its attempts counts as "stop" (fail closed); the veto message carries the gate's error.
- `wait_async()` waits for each async watcher up to its timeout, then cancels it and logs that. A failed or killed async watcher is logged and never changes the run.

Tests: gate order and veto; async watcher results never reach the context; metric totals visible to a gate; `only` filter.

Done when: `uv run pytest tests/unit/engine tests/unit/kinds -q`

---

### T7.3 · The wait kind, block mode

Read: [docs/03 §6](../docs/03-execution.md#6-waiting), [docs/06 · Wait steps](../docs/06-kinds.md#wait-steps).

Build `kinds/wait.py` `execute`:
1. `step.before` gates.
2. `begin` job once (with retries, since wait steps are always safe), if the step defines it.
3. Deadline = now + (`Timeout` sub-line or the step's `timeout`). Journal `wait.checked` with the deadline after `begin`.
4. Loop: a `check` job (timeout `check_timeout`).
   - a `Result` → finish like a task: hooks, commit, routes;
   - "not done" → if the deadline has passed: failure with reason `timeout`; else `rt.pause(next_check_time)`.
   - a failed `check` job (error, crash): retried on the next poll; three consecutive failures fail the line with that reason.
5. In block mode `rt.pause` sleeps until the next poll (through `rt.sleep`), shows one console line with what it waits for and the time left, and returns `True`.

Details:
- Poll interval: the step's `poll`.
- The wait state (begin done, deadline, consecutive failures) is in the journal, so T7.4 and T8.2 can continue it.

Tests with a fake clock: done on the third check; deadline; `begin` once; check errors.

Done when: `uv run pytest tests/unit/kinds -q`

---

### T7.4 · Pause: exit mode

Build:
- `EngineRuntime.pause` in exit mode: journal `run.paused` and return `False`; the wait kind returns `Outcome.paused()`; the controller finishes with status `paused`, exit status 3. `run.json` holds what it waits for and the deadline.
- `engine/resume.py` (first part): `resume_paused(run)`: only for a run whose last journal record is `run.paused`: rebuild state by replaying the journal (T8.1 generalises this; here implement the replay for runs without `Each` in progress and extend in T8.1), then re-enter the wait line at step 4 of T7.3.
- `skein resume <run-id>` and `skein resume --paused` for paused runs: one check each; still not done → exit status 3 again; done → continue the run to its end.
- `skein runs [--status paused]`: list run id, feature, status, started, waiting for.

Details:
- `--paused` over several runs: the exit status is the highest status among them.
- `--wait` on the command line overrides `[skein] wait`.

Tests: pause, resume not done, resume done, deadline passed while paused.

Done when: `uv run pytest tests/unit/engine -q`

---

### T7.5 · Rows 1, 12, 21, 24–26, 53, 54

Build:
- `tests/features/test_flow.py`: row 1 (the real `route-new-mr.feature`, low risk) and row 12. Switch row 2 to the real feature with its `Wait` line (fake `approval_state: approved`).
- `tests/features/test_failure.py`: rows 21, 53, 54.
- `tests/features/test_waiting.py`: rows 24, 25 (durations of 1–3 s), 26 (through the API: `run` with `wait="exit"`, change the fake's answer, `resume`).

Done when:
```console
uv run pytest tests/features -q
make check
```
