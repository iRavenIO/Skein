# Stage 6 · Local executor and CLI

Result: `skein run` works from the shell. Every step job runs in its own subprocess with only its declared environment, and secrets are masked everywhere.

Read first: [docs/15](../docs/15-failure-modes.md), [docs/07](../docs/07-executors.md), [docs/10](../docs/10-security.md), [docs/11](../docs/11-config-cli-api.md).

---

### T6.1 · Environment and masking

Read: [docs/10 · Secrets](../docs/10-security.md#secrets), [docs/11 · Environment precedence](../docs/11-config-cli-api.md#environment-precedence).

Build:
- `env/resolve.py`: `resolve_env(shell: Mapping, env_file: Path | None, defaults: Mapping) -> ResolvedEnv`. Precedence shell > file > defaults. `ResolvedEnv.get(name)`, `.source(name)`, `.subset(names) -> dict`.
  - `.env` file format: `NAME=value` lines, `#` comments, optional single or double quotes, no interpolation.
- `env/masking.py`: `Masker(secret_values)` with `mask(text) -> str` and `mask_json(obj) -> tuple[obj, changed: bool]`. For each secret value of 4 or more characters it replaces the value, its standard base64 form and its URL-encoded form with `***`.
- Planner: a declared variable that resolves nowhere is a plan problem (already in T2.9; now feed it the real `ResolvedEnv`). A name declared `:secret` that appears in `[env]` of `skein.toml` is a plan problem.
- A line's declared environment is the union of the step's `env` and the `env` of every driver it uses, with a binding's `env` map applied (`GITLAB_TOKEN = "PUBLIC_GITLAB_TOKEN"` means: read `PUBLIC_GITLAB_TOKEN`, give it to the driver as `GITLAB_TOKEN`).
- Run inputs from `[inputs.env]`: read from the resolved environment; lowest precedence after `--input` and API inputs.

Tests: precedence; file parsing; masking of the three forms; short values are not masked; the binding env map.

Done when: `uv run pytest tests/unit/env -q`

---

### T6.2 · Worker entry point and the local executor

Read: [docs/07 · Executors in V1](../docs/07-executors.md#executors-in-v1).

Build:
- `worker/__main__.py`: `python -m skein.worker <job-id> --project <dir> --store <url>`: open the store, `fetch` `job.json` and `job.inputs` (a no-op for a directory store), read the job, build a `Masker` from the values of `job.secret_names` in its own environment, call `execute`, mask outputs, metrics and the driver store writes, write `result.json` next to the job. Exit status 0 whenever a result file was written.
- `executors/local.py`: `LocalExecutor`:
  - `submit`: write `job.json`; start `[sys.executable, "-m", "skein.worker", job_id, "--project", root, "--store", store_url]` in a **new process group** (`start_new_session=True`) with `cwd` = project root, `env` = base set (`PATH`, `HOME`, `LANG`, `LC_ALL`, `TMPDIR`, `SYSTEMROOT` on Windows, `PYTHONPATH` as needed to import the project and `skein`) plus, for every source name in `job.env`, its value from the resolved environment (the worker applies the mapping); stdout and stderr to `step.log` and to the log stream.
  - `wait`: wait up to `timeout_s`; on timeout send `SIGTERM` to the process group, wait 5 s, then `SIGKILL`; result reason `timeout`.
  - The handle's locator is the process id; the runtime adds it to the journal (`attempt.located`, or a field on `attempt.started` rewritten as a follow-up record).
  - `find(job_id)`: look the locator up in the journal; return a handle if that process is alive **and** its command line contains the job's path; else `None`.
  - The executor never starts a job twice and never retries.
  - A process that ends without a readable `result.json` → reason `crashed`, with the exit status in the message.
  - `logs`: iterate the lines written so far. `cancel`: terminate as on timeout.
  - The executor is built per instance: `offers`, `options` and tag settings come from `[executors.<name>]`. The `local` type ignores sizing settings; the planner already marked them "accepted, not enforced".
- Register `local` and `inline` under `skein.executors`.
- `registry` / planner: choose the executor per line from `[executors] order` and `@needs` tags; `inline` is never chosen from configuration (docs/10).

Details:
- The worker must import the project's local `steps/` and `drivers/`: the job carries the project root; the worker puts it on `sys.path` and uses the folder-import routine in `sdk/loading.py`.
- The driver store directory is `.runs/<id>/driver-state/<name>/`; pass it in the job's driver options.

Tests (unit, real subprocesses, each under 3 s): a job runs; only declared variables are present; the env mapping; timeout kills the whole group (a step that spawned a child); crash; logs captured; `find` on a live and on a dead job.

Done when: `uv run pytest tests/unit/executors tests/unit/worker -q`

---

### T6.3 · Logs and the console

Build `storage/logs.py`:
- `skein.log`: the core log (Python `logging`, level from `log_level`).
- `step.log` per attempt and per hook.
- Console: every step log line prefixed with the reference name (`classify | ...`), masked. Engine messages (line started, attempt failed, retrying in N s, jump, pause) are short single lines.
- At the end of a run print a summary: status, the path through scenarios, counts of executions and retries, metric totals, the run folder.

Details:
- Masking for the console and for `skein.log` uses a `Masker` built from every secret declared anywhere in the plan.
- No colour codes when stdout is not a terminal or when `NO_COLOR` is set.

Tests: prefixing; masking; summary content.

Done when: `uv run pytest tests/unit/storage -q`

---

### T6.4 · `skein run` and exit statuses

Read: [docs/11 · CLI, Exit statuses](../docs/11-config-cli-api.md#cli).

Build in `cli.py` and `api.py`:
- `skein run <feature|folder> [--input k=v] [--input k=@file] [--env FILE] [--driver name=fake:FILE] [--wait block|exit] [--all]` (`--dry-run` comes in T8.3).
- `--input k=@file` reads the value from a file. `--input` values are strings; conversion to the parameter type happens at binding.
- A folder needs `--all`; features run one after another; the exit status is the highest of the runs.
- Map run status to exit status exactly as in docs/03 §5.
- `--env` is also accepted by `plan` and `check`.
- `Ctrl-C`: cancel the running job, journal the interruption, exit with status 1. The run can be resumed after T8.2.

Tests: `tests/smoke/test_cli_run.py` (marked `smoke`): run the sample readiness feature through `subprocess.run(["skein", "run", ...])` with fake bindings; assert exit status 0 and the run folder; an invalid feature gives 2; a failing feature gives 1.

Done when:
```console
uv run skein run examples/skein_sample/features/readiness.feature
uv run pytest tests/smoke -q
```

---

### T6.5 · Rows 16, 17, 41, 42, 44, 45, 59

Build:
- `tests/smoke/test_processes.py`: rows 16 (timeout; `cleanup` still runs), 17 (`os._exit(9)`; reason `crashed`; retried because the step is safe), 44 (an undeclared variable set in the parent is absent in the step).
- `tests/features/test_safety.py`: row 45 (an output containing `{input.x}`, `Go to: Main` and a newline is passed to the next step unchanged and nothing else happens).
- `tests/smoke/test_portable_job.py`: row 59: after a run, pick a finished `run` job that has a `File` input; copy only its `job.json` and the paths in `job.inputs` into a new empty directory store; run `python -m skein.worker` against that store; the new `result.json` equals the original (ignoring timings).
- `tests/smoke/test_masking.py`: rows 41 and 42 through the local executor: the secret value appears nowhere under the run folder (search every file) and not in captured stdout; `result.json` holds `***`; the summary shows a warning for row 42.

Details:
- The test steps for these rows live in `tests/smoke/projects/` and `tests/features/projects/`, not in the sample package.

Done when:
```console
uv run pytest tests/features tests/smoke -q
make check
```
