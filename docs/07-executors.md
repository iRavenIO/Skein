# 07 · Executors

An executor decides **where** a step job runs. It knows nothing about features, routes or retries.

## The step job

```python
# model/job.py
@dataclass(frozen=True)
class StepJob:                       # pure data, sent as JSON
    job_id: str                      # "<run_id>/<execution>/<phase>/<attempt>": unique and stable
    run_id: str
    execution: int                   # sequence number of this line or watcher execution
    attempt: int
    phase: str                       # run | begin | check | on_failure | cleanup
    step: str                        # "skein_steps_review.classify:classify"
    step_hash: str                   # hash of the step's contract as the planner saw it
    params: dict                     # resolved, typed values; a File is {"$file": path, "root": "run" | "project"}
    inputs: list[str]                # every path in the run store this job reads
    error: dict | None               # for on_failure: reason, message, code, attempt
    drivers: dict[str, dict]         # name -> binding, use, contract, capabilities, options, state
    env: dict[str, str]              # name the step sees -> name to read where the job runs
    secret_names: list[str]
    workdir: str                     # this execution's folder, relative to the run root
    timeout_s: float
    dry_run: bool
    run_view: str | None = None      # watchers only: snapshot relative to the run root
    options: dict = field(default_factory=dict)  # executor, logdir, max_output_bytes, step_source
```

Four properties make a job portable:

- **No absolute paths.** Every path is relative to one of two roots: the **project root** (the code and its files) and the **run root** (this run's folder in the run store). The executor tells the worker where the project is and where the store is.
- **Declared data.** `inputs` lists everything the job reads from the run store. Output files go under `workdir`; job records and logs use `options["logdir"]`, and drivers use their declared `state` paths. A worker without a shared disk can therefore fetch exactly what it needs ([16](16-placement.md#3-the-run-store)).
- **No secret values.** `env` holds names only. The worker reads the values from its own environment.
- **A stable identity.** `job_id` names the job on any system (a container name, a workflow id), and `step_hash` lets the worker refuse a step whose contract differs from the planned contract.

## The interface

```python
# model/protocols.py
class Executor(Protocol):
    name: str
    offers: set[str]                             # the @needs tags it can satisfy

    def prepare(self, run: RunInfo) -> None: ...
    def submit(self, job: StepJob) -> Handle: ...
    def wait(self, handle: Handle) -> Result: ...
    def logs(self, handle: Handle) -> Iterator[str]: ...
    def cancel(self, handle: Handle) -> None: ...
    def find(self, job_id: str) -> Handle | None: ...   # a job that is still running, after an engine restart
```

The local executor runs the worker entry point:

```console
python -m skein.worker <job-id> --project <dir> --store <url>      # reads job.json, writes result.json
```

## What an executor must guarantee

| # | Guarantee | Why |
|---|---|---|
| 1 | **A submitted job runs at most once.** The executor never retries by itself. If it cannot tell whether the job ran, it reports reason `crashed`. | The engine owns retries, and only for safe steps. |
| 2 | The worker can import the project and reach the run store, and when `wait` returns, `result.json` and every file the job wrote are in the store. | Jobs exchange data only through the run store. |
| 3 | The local worker's environment has the variables named in `job.env`, the base variables listed below and `PYTHONPATH` for imports. Inline execution does not isolate the environment. | Credentials are scoped per step on local runs. |
| 4 | The timeout is enforced: after `timeout_s` the job is killed and the result has reason `timeout`. | A hanging step must not hang the run. |
| 5 | `cancel` kills the job. `find(job_id)` returns a handle to a job that is still running. | `Ctrl-C` and resume. |
| 6 | The worker that runs is the same Skein version as the engine, with the project's step sources importable. | `step_hash` catches a step contract mismatch. |

## The worker

```mermaid
flowchart LR
    J["job.json"] --> L["Import the step by its id<br/>compare step_hash"]
    L --> D["Build the declared drivers<br/>expose only the declared capabilities"]
    D --> C["Build ctx<br/>log, workdir, metrics, env"]
    C --> R["Call the method for this phase"]
    R --> V["Check outputs: types and size"]
    V --> M["Mask secret values in outputs and logs"]
    M --> O["result.json"]
```

The worker catches everything. An exception becomes a result with reason `error` and the traceback in `step.log`. If the worker itself dies, the executor reports reason `crashed`. See [15](15-failure-modes.md).

## Executors in V1

| Executor | How one job runs | Used for |
|---|---|---|
| `local` | A subprocess in its own process group, with the project as working directory. Its environment holds `PATH`, `HOME`, `LANG`, `LC_ALL`, `TMPDIR`, `SYSTEMROOT` when present, `PYTHONPATH` for imports, and the variables of `job.env`. The runtime prints logs when the job ends, not live. Timeout: `SIGTERM` to the group, then `SIGKILL` after 5 s. The process id is journaled, so `find` works after a restart. | every real run |
| `inline` | The worker function is called in the engine's process. Driver objects can be passed in directly. No environment isolation; timeouts are best effort. | `skein.testing`, debugging |

`inline` exists because a test hands fake driver objects to a run, and objects cannot cross a process boundary. Both executors use `worker.execute(job, project_root, store, driver_objects=None, mask=None)`.

Executors keep one handle per job id and reject a second submission with different data. They reuse a saved result without running the worker. Inline cancellation reports `interrupted`; timeout and cancellation cannot stop its thread, but a late result cannot replace the result saved by `wait`.

Every executor has an `environment` mapping. `Skein.run` sets it to the resolved environment. Relative store URLs resolve under `RunInfo.project_root`. The worker finds `job.json` by job id in the execution's phase folder. The runtime journals the local process id in a second `attempt.started` record with `locator`. Resume waits for a live job; a rerun uses `<folder>-r<n>` for job records and logs, with the same job id and attempt number.

`step_hash` comes from `sdk/contract.py`. It excludes source identity and project-overridable scheduling fields (`id`, `source_file`, `needs`, `default_needs`, `timeout_s`, `retry`). Worker logs and captured stdout append to `step.log`; masked outputs also produce a warning there.

## Other backends

Docker, Temporal, Argo Workflows and Airflow are later executor types. How tags, data, watchers and clusters map to each of them, and what V1 already fixes so that they fit, is in [16 · Placement and data across backends](16-placement.md).

Two different questions are kept apart: **where a job runs** (an executor instance) and **who drives the run** (the engine, through the `Runtime` protocol, [06](06-kinds.md#the-kind-interface)).

### Everything is a job

A `THEN` line with `on_failure` and `cleanup` is up to three jobs; a gate adds one job before every step; a `WAIT` line adds one job per poll. On the local type a job is a subprocess; on a container backend it is a container or a pod. Placement handles this without a special case: lines without tags stay on the first instance, next to the engine, and only lines that ask for a container, isolation or a GPU leave it.

### Handing over the driving

Later phases can let Temporal, Argo or Airflow drive a whole run, or the part of it placed on one instance. Two properties of the design make that possible, and both are already true in V1:

- **The graph of a feature is fixed at plan time and every loop has a cap** ([04](04-feature-language.md#references)). A `Plan` can therefore be compiled into a static workflow: routes become branches, capped loops unroll, `Each` becomes the target's fan-out over a runtime list.
- **The engine touches the world only through `Runtime`** (`run_job`, `commit`, `sleep`, `pause`, `emit`). A Temporal workflow that implements `Runtime` with activities and timers can run the same controller logic durably.

Before starting phase 4 or 5, a short spike on the target is part of the phase.

## Choosing an executor

An executor **type** is code (`local`, `inline`). An executor **instance** is a named, configured use of a type in `skein.toml`; a project can have several instances of one type. `[executors] order` lists the instances to consider. A line goes to the first one whose `offers` cover the line's effective tags (project defaults, the step's `needs`, and `@needs` on the feature, scenario and line). If none does, that is a plan problem. All jobs of a line (attempts and hooks) go to that instance. A `Watch` line can carry `@needs` tags too. The full rules are in [16](16-placement.md).

Configuring `inline` in `skein.toml` reports `R005`; use it through the testing API or an executor object. `BaseExecutor.enforces` is empty for `local` and `inline`: their tags are accepted, not enforced. `Skein.run(executor=...)` accepts an executor object or type name and replaces all configured executors for that run. Passing `driver_objects` without an executor selects inline execution.

Kinds and executor types are registered through entry points (`skein.kinds`, `skein.executors`) like steps are. In V1 only the core ships them.
