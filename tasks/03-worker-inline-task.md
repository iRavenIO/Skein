# Stage 3 · Worker, inline executor, task kind

Result: a straight-line feature (only `Then` lines, no routes, no failures) runs in a test on fakes, and leaves a run folder.

Read first: [docs/15](../docs/15-failure-modes.md), [docs/03 §2, §3, §9](../docs/03-execution.md), [docs/07](../docs/07-executors.md), [docs/09](../docs/09-data-and-context.md), [docs/11 · What a run leaves behind](../docs/11-config-cli-api.md#what-a-run-leaves-behind), [docs/12](../docs/12-testing.md).

---

### T3.1 · Storage: layout, journal, snapshots

Build:
- `storage/store.py`: the `RunStore` protocol (`read_bytes(path)`, `write_bytes(path, data)`, `exists(path)`, `list(prefix)`, `local_path(path) -> Path | None`, `fetch(paths, to_dir)`, `push(from_dir, prefix)`) and `DirectoryStore` for `file://` URLs, where `local_path` returns the real path and `fetch`/`push` copy nothing when source and target are the same directory. `open_store(url, run_id)`. Everything else in `storage/` and the worker reaches a run's files through a `RunStore`.
- `storage/layout.py`: `RunLayout(run_id)` with a property or method for every path in the run-folder tree of docs/11, all **relative to the run root** (the store resolves them): `run_json`, `plan_json`, `journal`, `core_log`, `context_snapshot(frame)`, `step_dir(execution, ref)`, `attempt_dir(...)`, `hook_dir(..., phase)`, `files_dir(...)`, `driver_state(name)`. `new_run_id()` → `YYYYMMDD-HHMMSS-xxxx` (4 hex).
- `storage/journal.py`: `Journal(path)` with `append(type, **data)` (one JSON object per line with `seq`, `ts`, `type`; flush and `os.fsync` after each record) and `read() -> Iterator[dict]`. A trailing partial line (crash while writing) is ignored by `read`.
- `storage/snapshots.py`: `write_snapshot(layout, ctx)`; frame id `root/4.2` → file `root.4.2.json`.
- `storage/lock.py`: `RunLock(layout)`: `acquire()` writes the process id to `lock`; if the file exists and that process is alive, raise `RunLocked`; if the process is gone, take the lock over; `release()` on exit. Use `os.open(..., O_CREAT | O_EXCL)` for the first write.

Details:
- Record types are exactly those of [docs/09 · The journal](../docs/09-data-and-context.md#the-journal).
- Writes of JSON files other than the journal go through "write to temp file, then `os.replace`".
- A journal write that fails raises `JournalError`; the engine lets it end the run with exit status 4 (T3.5).

Tests: layout paths; journal append/read; a truncated last line; lock taken, refused, taken over.

Done when: `uv run pytest tests/unit/storage -q`

---

### T3.2 · Worker

Read: [docs/07 · The worker](../docs/07-executors.md#the-worker), [docs/05 · What ctx offers](../docs/05-steps.md#what-ctx-offers).

Build:
- `worker/context.py`: `StepContext` with `drivers`, `log`, `workdir`, `metrics`, `run_id`, `attempt`, `dry_run`, `env`; for watchers also `run` (a read-only `RunContext` loaded from `job.run_view`). `ctx.drivers.<name>` is a proxy that exposes only the capabilities listed in the job; anything else raises `AttributeError` with a message naming the step and the capability.
- `worker/execute.py`:

```python
def execute(job: StepJob, project_root: Path, store: RunStore,
            driver_objects: dict[str, Driver] | None = None) -> Result: ...
```

  1. import the step class from `job.step`; compute its contract hash (the same function the planner uses, in `sdk/`) and compare with `job.step_hash`: a difference is a result with reason `error`, not retryable, and the step does not run;
  2. build drivers: use `driver_objects[name]` when given, else import `job.drivers[name]["use"]` and construct it; set `.store`;
  3. convert `job.params` (`{"$file": path, "root": ...}` → `File` with the absolute path under the right root);
  4. call the method for `job.phase` (`run`, `begin`, `check`, `on_failure`, `cleanup`);
  5. normalise the return value: `None` → `Result(0)`; for `check`, `True` → `Result(0)`, `False` → a "not done" marker;
  6. validate the code (0, 1, or declared) and the outputs against the step's `outputs` (names and types; `File` outputs must exist inside `job.workdir`); the outputs as JSON may not exceed the limit passed in the job's options (`max_output_bytes`); every failure of this step is not retryable;
  7. catch every exception: `Result` with code 1, reason `error`, the message, and the traceback written to the step log. A `DriverError` passes its `retryable` flag on; every other exception is retryable.

Details:
- `execute` never raises.
- `ctx.metrics.add` accumulates into `Result.metrics`.
- Masking is a function passed in (`mask: Callable[[str], str]`), identity by default; T6.1 supplies the real one.
- `File` outputs are stored in the result as paths relative to the run root. No absolute path is ever written to `job.json` or `result.json`.
- `ctx.env` applies `job.env`: the step asks for the name it declared; the worker reads the mapped name.
- `ctx.idempotency_key` is `"<run_id>:<execution>"`.

Tests: each phase; undeclared capability (row 43's unit form); wrong output type; oversized output; `step_hash` mismatch; exception; non-retryable `DriverError`; `None` return; driver objects versus `use`; no absolute path in the result.

Done when: `uv run pytest tests/unit/worker -q`

---

### T3.3 · Inline executor

Build `executors/base.py` (shared helpers: write `job.json`, read `result.json`) and `executors/inline.py`: `InlineExecutor(driver_objects=None)` implementing the `Executor` protocol by calling `worker.execute` in-process. `offers` is "everything". Timeout: run the call in a thread and return reason `timeout` when it does not finish in `timeout_s` (the thread is abandoned; documented as best effort).

It still writes `job.json` and `result.json` into the attempt folder, so a run folder looks the same as with the local executor.

Tests: submit/wait round-trip; timeout.

Done when: `uv run pytest tests/unit/executors -q`

---

### T3.4 · Runtime and the task kind, one attempt

Build:
- `engine/runtime.py`: `EngineRuntime` implementing `Runtime`: `run_job` (journal `attempt.started`, choose the executor from the bound line, submit, wait, journal `attempt.finished`), `resolve(binding, frame)` (references against the frame's `RunContext`; text templates; conversion to the parameter type; `?` gives `None`), `commit(frame, line, result)` (new context version, journal `commit`, snapshot), `emit` (returns `True`; watchers come in T7.2), `pause` (returns `True`; real behaviour in T7.3).
- `kinds/task.py` `execute`: resolve parameters, build the `StepJob` (phase `run`, attempt 1), `rt.run_job`, on code 0 or a declared code `rt.commit` and return `Outcome.ok`; otherwise `Outcome.failed`. Retries and hooks are added in stage 5.

Details:
- `execution` numbers count line executions from 1 across the whole run.
- Resolving a reference to a `File` output gives `{"$file": <path relative to the run root>, "root": "run"}` in the job params; a file literal gives `"root": "project"`.
- `job_id` is `"<run_id>/<execution>/<phase>/<attempt>"`.
- `job.inputs` lists every run-store path the job reads: each `File` parameter with root `run`, the `run_view` snapshot, and the state folder of each driver the step uses. Compute it in the runtime when the job is built.

Tests (unit, with a stub executor): parameter resolution, commit versions, journal records in order.

Done when: `uv run pytest tests/unit/engine tests/unit/kinds -q`

---

### T3.5 · Controller for straight-line scenarios

Read: [docs/03 §9](../docs/03-execution.md#9-the-controller).

Build:
- `engine/frames.py`: `Frame(scenario, index, ctx, frame_id)`, `RunState(stack, root, failed, counters, ...)`; `next_line()`.
- `engine/decide.py`: for now only "ok → next line" and "failed → end the run failed".
- `engine/controller.py`: `run(plan, state, rt) -> RunStatus` with the exact shape of the pseudocode in docs/03 §9, including `guarded`: any exception from `kind.execute` is logged with its traceback in `skein.log` and becomes `Outcome.failed` with reason `error`; `finish()` writes `run.json`.
- `api.py`: `Skein.run(path, inputs=None, executor=None, driver_objects=None) -> Run` with `status`, `exit_status`, `path`, `outputs(ref)`, `executions`, `dir`, `id`.

Details:
- `Skein.run` plans first; with problems it returns a run-like object with status `invalid` and exit status 2 and creates no run folder.
- `plan.json` is written before the first line runs.
- `Skein.run` and `Skein.resume` hold the `RunLock` for the whole run.
- An unexpected exception inside the engine (including `JournalError`) is caught at the API boundary: status `failed`, exit status 4, traceback in `skein.log`.

Tests: a three-line feature with stub steps runs; `run.json`, `plan.json`, `journal.jsonl`, `context/root.json`, `steps/0001-.../attempt-1/` exist with the documented content.

Done when: `uv run pytest tests/unit/engine -q`

---

### T3.6 · `skein.testing`

Read: [docs/12 · skein.testing](../docs/12-testing.md#skeintesting), [docs/08 · Fakes](../docs/08-drivers.md#fakes).

Build:
- `testing/fakes.py`: re-export `fake` from `skein.sdk.fakes` (built in T2.3).
- `testing/run.py`: `run_feature(path, inputs=None, drivers=None, root=None) -> Run` (inline executor, a temp runs folder, `driver_objects=drivers`), `plan_feature(path, inputs=None, root=None) -> list[Problem]`.
- `testing/contract.py`: `contract_suite(Contract, make)` returning a test class that checks: every capability exists, is callable with the declared parameters, and returns the annotated type.
- `testing/plugin.py`: fixture `skein_project(tmp_path)` that copies a project folder; a `pytest_assertrepr_compare`-free, simple failure helper `Run.explain()` that prints the path and the failing step's log.

Details:
- `run_feature(drivers={...})` passes the objects to the inline executor; they replace the bindings of `skein.toml` for that run. The planner still checks capabilities against each object's contract.

Tests: `contract_suite` against a fake of each sample contract in `tests/contract/`; `run_feature` on a straight-line sample feature.

Done when: `uv run pytest tests/unit/testing tests/contract -q`

---

### T3.7 · Rows 11, 23, 43, 52

Build `tests/features/test_flow.py`, `test_failure.py`, `test_safety.py` (create the files; later stages add to them):
- row 11: one step on two lines, one with `As:`; both outputs readable through `run.outputs(...)`.
- row 23: a step that returns a wrong output type; the run fails with reason `error`.
- row 43: a step that calls an undeclared capability; the call raises inside the step and the run fails.
- row 52: a step that returns 2 MiB of text; reason `error`; the message names `File`.

Done when:
```console
uv run pytest tests/features -q
make check
```
