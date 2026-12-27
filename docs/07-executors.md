# 07 · Executors

An executor decides **where** a step job runs. It knows nothing about flows, routes or retries.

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
    params: dict                     # resolved, typed values; a File is {"$file": path, "root": "run" | "project" | "abs" | "store" | "uri"}
    inputs: list[str]                # every path in the run store this job reads
    error: dict | None               # for on_failure: reason, message, code, attempt
    drivers: dict[str, dict]         # name -> binding, use, contract (of a fake), contract_name, capabilities, options, state
    env: dict[str, str]              # name the step sees -> name to read where the job runs
    secret_names: list[str]
    workdir: str                     # this execution's folder, relative to the run root
    timeout_s: float
    dry_run: bool
    run_view: str | None = None      # watchers only: snapshot relative to the run root
    options: dict = field(default_factory=dict)  # see below
```

What an executor finds in `options`:

| Key | Value |
|---|---|
| `store` | `{"url", "access"}`: the address of the run store, and `direct` or `sync` |
| `project` | `{"mode", "snapshot", "lock_hash"}` ([16](16-placement.md#project-code)) |
| `frame` | the id of the frame that the line runs in |
| `settings` | the settings the job runs with: the `options` of its instance, then the settings of each tag of its line ([16](16-placement.md#2-executor-instances), rule 3). No secret. A job of the built-in steps of a `RUN` line has those of that line; the job that makes the archive of the project runs beside the engine and has none |
| `executor`, `logdir` | the name of the instance, and the folder of the job in the run |

A job from Skein 0.8.1 or older has no `settings`: an executor takes `config.options` then.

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
    offers: set[str]                             # the tags it can satisfy
    max_jobs: int | None                         # how many jobs it runs at the same time; None: no limit

    def prepare(self, run: RunInfo) -> None: ...
    def submit(self, job: StepJob) -> Handle: ...
    def wait(self, handle: Handle) -> Result: ...
    def wait_any(self, handles, timeout_s=None) -> tuple[Handle, Result] | None: ...
    def logs(self, handle: Handle) -> Iterator[str]: ...
    def cancel(self, handle: Handle) -> None: ...
    def find(self, job_id: str) -> Handle | None: ...   # a job that is still running, after an engine restart
    def check_secrets(self, names: Sequence[str]) -> list[str]: ...    # those not defined where its jobs run
    def address(self, handle: Handle, port: int) -> str | None: ...    # where other jobs reach a port of this job
```

Before a run starts, the planner gives `check_secrets` the names of all secrets that the lines on this instance need, once. The base class says that none is missing. `local` and `inline` give those that the environment of the engine does not have. A type whose jobs get secrets from elsewhere asks its platform ([16](16-placement.md#secrets-of-an-instance)).

`address` gives `host:port`, or `None` when no other job can reach the job. The base class gives `127.0.0.1:<port>`.

`wait_any` gives the first of several jobs that finished, with its result, or `None` after `timeout_s`. The base class has one that waits for the first handle: it is right for every executor, but nothing runs at the same time as far as the engine sees. An executor whose jobs run at the same time should have its own. The local executor looks at its processes every 10 to 100 ms. The inline executor runs one job at a time (`max_jobs = 1`), because its steps share one process, and gives the jobs in the order they were submitted.

Every executor starts the worker in the same way:

```console
python -m skein.worker --store <url> --access <direct|sync> --job <run id>/<folder of the job>
```

`--job` is the folder of `job.json` in the store, so a job costs the same however many jobs the run has. The project is the folder in `SKEIN_PROJECT_ROOT`, else the current folder; a worker with access `sync` makes it its current folder. The worker writes `result.json` beside `job.json`. Exit status 0 means that the result is there, also when the step failed; 2 that the job could not be read; 3 that the store did not take what the job made.

The form of 0.7, `<job id> --project <dir> --store <url>`, still works. There `--job` is the path of `job.json` in the run, a worker without it looks for the file under `steps/`, and a file that holds another job id ends the worker with exit status 4.

**Access `direct`**: `--store` is the address of a folder, `file://…`, that the engine and the worker both see. The worker reads and writes the run there.

**Access `sync`**: `--store` is the URL of the remote store ([16](16-placement.md#3-the-run-store)). The worker makes a temporary folder with the layout of the run. It fetches `job.json`, every path in `job.inputs`, the work folder of the line and the state of the drivers of the job, and runs the job as with `direct`. Then it sends what changed: the work folder, the records and logs of the job, the state of the drivers, and `result.json` last, so its presence means that the rest is there. With `project = "snapshot"` it also unpacks the [archive of the project](16-placement.md#project-code) and works in it. It removes the folder at the end. `SIGTERM` stops the step; the worker sends its logs, writes no result and tidies up. Its output goes to `step.log` as well as to the standard output.

A worker that opens the store itself needs the settings of the store. It finds them in its environment: `SKEIN_STORE_SETTINGS` has the settings as JSON without the secrets, and the names of the variables with the secrets. `BaseExecutor` has what an executor needs to start a worker:

| Method | Gives |
|---|---|
| `worker_command(job, store_url=None, python="python")` | the command as a list. `store_url` replaces the address of the store when the worker sees the folder somewhere else |
| `worker_env(job)` | variables with their values, none of them secret |
| `worker_secrets(job)` | names of variables with secrets: those of the job, and those of the store when this worker opens it |
| `worker_variables(job)` | names of all variables whose values the worker needs, the secrets included |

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
| `local` | A subprocess in its own process group, with the project as working directory. Its environment holds `PATH`, `HOME`, `LANG`, `LC_ALL`, `TMPDIR`, `SYSTEMROOT` when present, `PYTHONPATH` for imports (that of the engine first, then the folder of Skein), and the variables of `job.env`. The runtime prints logs when the job ends, not live. Timeout: `SIGTERM` to the group, then `SIGKILL` after 5 s. The process id is journaled, so `find` works after a restart. | every real run |
| `inline` | The worker function is called in the engine's process. Driver objects can be passed in directly. No environment isolation; timeouts are best effort. | `skein.testing`, debugging |
| `remote-test` | `skein.testing.RemoteTestExecutor`: a subprocess with access `sync` that starts in `/`, outside the project. Its environment holds `PATH`, `TMPDIR`, `PYTHONPATH` for skein itself, and the variables of the job. It enforces no tag. | tests of what a worker elsewhere needs |

`inline` exists because a test hands fake driver objects to a run, and objects cannot cross a process boundary. Both executors use `worker.execute(job, project_root, store, driver_objects=None, mask=None)`.

Executors keep one handle per job id and reject a second submission with different data. They reuse a saved result without running the worker. Inline cancellation reports `interrupted`; timeout and cancellation cannot stop its thread, but a late result cannot replace the result saved by `wait`.

Every executor has an `environment` mapping. `Skein.run` sets it to the resolved environment. Relative store URLs resolve under `RunInfo.project_root`. The runtime journals the local process id in a second `attempt.started` record with `locator`. Resume waits for a live job; a rerun uses `<folder>-r<n>` for job records and logs, with the same job id and attempt number.

`step_hash` comes from `sdk/contract.py`. It excludes source identity and project-overridable scheduling fields (`id`, `source_file`, `needs`, `default_needs`, `timeout_s`, `retry`). Worker logs and captured stdout append to `step.log`; masked outputs also produce a warning there.

## Executor packages

A package registers its class under `skein.executors`; the name of the entry point is the `type` in `skein.toml`:

```toml
[project.entry-points."skein.executors"]
docker = "skein_executors_docker:DockerExecutor"
```

The class extends `skein.executors.base.BaseExecutor`, sets `type_name`, and takes the instance as `config`: `__init__(self, config: ExecutorInstance | None = None)`. Options that it refuses raise a `ValueError`, which becomes `R005`. It must write `submit`, `wait` and `cancel`, and should write `wait_any`, `logs`, `find` and `check_secrets`. The base class has the rest, with the command and the variables of a worker.

`executor_contract` tests it with small jobs of its own, which are part of the installed `skein`:

```python
from skein.env.config import ExecutorInstance
from skein.testing import executor_contract
from skein_executors_docker import DockerExecutor


def make() -> DockerExecutor:
    return DockerExecutor(ExecutorInstance("box", "docker", options={"image": "skein-test:1"}))


TestDocker = executor_contract(make)
```

Each call of `make` gives a new executor with the same configuration, not prepared. The image needs the same version of `skein`, and no project. These arguments are optional:

| Argument | Meaning |
|---|---|
| `store_url` | the store that the workers reach. Without it: a temporary folder for access `direct`, `memory://` for `sync`, which only processes of the same machine reach |
| `store_settings`, `store_secrets` | the settings that open it, and for the path of a secret setting the variable with its value |
| `secret` | a variable that is defined where the jobs run. The suite sets it for the engine when it is not set. Default `SKEIN_CONTRACT_SECRET` |
| `short_s` | the time limit of the job that exceeds it, 3 seconds |

What the suite tests:

- the result, the files and the logs of a job; a second submission of the same job;
- three jobs with `wait_any`; for a type with its own `wait_any`, that a slow job does not hold up a fast one;
- a step that fails (its message), a worker that ends without a result (`crashed`), a job over its time limit (`timeout`), a cancelled job (`interrupted`);
- `find` by a new executor object, as after a restart of the engine, and `None` for a job that is not there;
- a secret that reaches the step and is in no file and no log; a variable that the job does not name and does not get;
- `check_secrets` and `address`.

## Other backends

Docker, Temporal, Argo Workflows and Airflow are later executor types. How tags, data, watchers and clusters map to each of them, and what V1 already fixes so that they fit, is in [16 · Placement and data across backends](16-placement.md).

Two different questions are kept apart: **where a job runs** (an executor instance) and **who drives the run** (the engine, through the `Runtime` protocol, [06](06-kinds.md#the-kind-interface)).

### Everything is a job

A `THEN` line with `on_failure` and `cleanup` is up to three jobs; a gate adds one job before every step; a `WAIT` line adds one job per poll. On the local type a job is a subprocess; on a container backend it is a container or a pod. Placement handles this without a special case: lines without tags stay on the first instance, next to the engine, and only lines that ask for a container, isolation or a GPU leave it.

### Handing over the driving

Later phases can let Temporal, Argo or Airflow drive a whole run, or the part of it placed on one instance. Two properties of the design make that possible, and both are already true in V1:

- **The graph of a flow is fixed at plan time and every loop has a cap** ([04](04-flow-language.md#names-and-references)). A `Plan` can therefore be compiled into a static workflow: routes become branches, capped loops unroll, `Each` becomes the target's fan-out over a runtime list.
- **The engine touches the world only through `Runtime`** (`run_job`, `commit`, `sleep`, `pause`, `emit`). A Temporal workflow that implements `Runtime` with activities and timers can run the same controller logic durably.

Before starting phase 4 or 5, a short spike on the target is part of the phase.

## Choosing an executor

An executor **type** is code (`local`, `inline`). An executor **instance** is a named, configured use of a type in `skein.toml`; a project can have several instances of one type. `[executors] order` lists the instances to consider. A line goes to the first one whose `offers` cover the line's effective tags (project defaults, the step's `needs`, and `REQUIRES` of the flow, the scenario and the line). If none does, that is a plan problem. All jobs of a line (attempts and hooks) go to that instance. A `Watch` line can have `REQUIRES` too. The full rules are in [16](16-placement.md).

Configuring `inline` in `skein.toml` reports `R005`; use it through the testing API or an executor object. `BaseExecutor.enforces` is empty for `local`, `inline` and `remote-test`: their tags are accepted, not enforced. `Skein.run(executor=...)` accepts an executor object or type name and replaces all configured executors for that run. Passing `driver_objects` without an executor selects inline execution.

Kinds and executor types are registered through entry points (`skein.kinds`, `skein.executors`) like steps are. The core ships five kinds and the types `local`, `inline` and `remote-test`.
