# 17 · Settings and services

Version 0.2.0 gives drivers and steps three things the core provides, and one way to configure every driver:

| Part | What it is | Who uses it |
|---|---|---|
| **Settings** | A typed schema per driver implementation, read from YAML, then the environment, then the default. | drivers, the `log` service |
| **Log service** | One structured JSONL log per run, and one per step job. Every record says where it came from. | the core, steps (`ctx.log`), drivers (`self.log`) |
| **Metrics** | The existing `ctx.metrics`, now also reachable from drivers. | steps, drivers |
| **Project root** | The project folder as a `Path`. | drivers |

These are **core services**. They are not drivers. A step reaches them through `ctx`, a driver through attributes the worker sets. A driver never calls another driver: it has no `ctx.drivers`, and a step that needs two drivers calls both itself.

```mermaid
flowchart LR
    subgraph Worker["Worker process: one step job"]
        S["Step<br/>ctx.log · ctx.metrics · ctx.drivers"] --> D1["Driver files<br/>self.config · self.log · self.metrics"]
        S --> D2["Driver model<br/>self.config · self.log · self.metrics"]
    end
    CFG["config/drivers/*.yaml<br/>then SKEIN_* environment<br/>then defaults"] -. "resolved by the engine,<br/>sent in the job" .-> D1
    CFG -.-> D2
    S -- records --> SJ["steps/…/attempt-1/step.jsonl"]
    D1 -- records --> SJ
    D2 -- records --> SJ
    SJ -- "copied when the job ends" --> RL["logs/&lt;flow&gt;/&lt;run-id&gt;.jsonl"]
    E["Engine"] -- "core records" --> RL
    class E part
    classDef part stroke:#137D75,stroke-width:2px
```

## Settings

### Declaring them

A driver implementation declares its settings as a nested class named `Config` that subclasses `Settings`. Fields use type hints and `setting()`:

```python
from skein import Driver, Settings, capability, setting


class OpenAIModel(Model):
    class Config(Settings):
        api_key: str = setting(secret=True, doc="The OpenAI API key.")
        model: str = setting(doc="The model name, for example the one your account uses.")
        base_url: str = setting("", doc="Another endpoint; empty means the SDK default.")
        timeout_s: float = setting(60.0, doc="Seconds before one request gives up.")
        temperature: float | None = setting(None)
        log_prompts: bool = setting(False, doc="Log prompts and answers at debug level.")

    def complete(self, prompt, system="", ...):
        client = self._client(self.config.api_key, self.config.timeout_s)
        ...
```

| Rule | Meaning |
|---|---|
| Field types | `str`, `int`, `float`, `bool`, `list[str]`, `dict[str, str]`, `dict[str, Any]` (any JSON object), `list[dict[str, Any]]`, any of these `\| None`, or another `Settings` subclass (a group). |
| `setting(default)` | A default makes the field optional. Without a default it is **required**. |
| `secret=True` | The value comes only from the environment, is never written to a run folder, and is masked like every secret ([10](10-security.md#secrets)). Its only possible default is `None`, below. |
| A secret that may be absent | `token: str \| None = setting(None, secret=True, doc=...)`. When its variable is not set, or empty, the setting is `None` and there is no problem. Any other default of a secret is a `TypeError`. |
| `variables=True` | On a `list[str]` only: its entries name variables of the environment that the [driver](#variables-of-a-binding) or the [service](#variables-of-a-service) reads. |
| `doc` | One sentence, shown by `skein list drivers` and `skein config`. |
| Inheritance | A subclass of an implementation may subclass its `Config` to add or re-default fields. |
| No `Config` | The driver has no settings. Fakes have none. `options` in the binding still go to the constructor, as in V1. |

`Settings` subclasses are frozen dataclasses: `Settings.__init_subclass__` applies `dataclass(frozen=True, kw_only=True)`. `setting()` returns a `dataclasses.field` with the flags in its metadata.

### Variables of a binding

Some drivers hand variables on: the environment of a command, or of a server they start. Which ones depends on the project, so the binding lists them. The driver marks that setting:

```python
class LocalShell(Shell):
    class Config(Settings):
        env: list[str] = setting([], variables=True, doc="What a command gets: NAME, NAME:secret.")
```

```yaml
# config/drivers/shell.yaml
env: [PATH, "DEPLOY_KEY:secret"]
```

- An entry is `NAME`, or `NAME:secret`, as in the `env` of a step. Anything else is `C005`.
- For each line that uses the binding, the names are in `job.env`, and the secret ones in `secret_names`. So the executor delivers them to the worker, and the values of the secret ones are masked.
- The driver reads them from `os.environ`. The step does not get them in `ctx.env`, unless it names them in its own `env`.
- A variable that is not set is `P017`, and stops a run. For a secret, `skein check` and `skein plan` only warn, as for a secret setting. For a line whose executor has its own secrets, that executor is asked instead ([16](16-placement.md#secrets-of-an-instance)). A secret with a default in `[env]` is `P027`.
- The `env` table of a binding in `skein.toml` maps the names of the contract, not these: write the name that is set.

### Addresses

Every setting has an **address**: where it lives, then its field path.

| Owner | Address | YAML file | Environment variable |
|---|---|---|---|
| a driver binding `model` | `drivers.model.api_key` | `config/drivers/model.yaml`, key `api_key` | `SKEIN_DRIVERS__MODEL__API_KEY` |
| a group inside it | `drivers.model.retry.max` | same file, `retry: {max: 3}` | `SKEIN_DRIVERS__MODEL__RETRY__MAX` |
| the log service | `services.log.level` | `config/services/log.yaml`, key `level` | `SKEIN_SERVICES__LOG__LEVEL` |
| the [tracer](#tracing) | `services.tracing.endpoint` | `config/services/tracing.yaml`, key `endpoint` | `SKEIN_SERVICES__TRACING__ENDPOINT` |
| a [service of a run](#services-of-a-run) `forecaster` | `services.forecaster.model` | `config/services/forecaster.yaml`, key `model` | `SKEIN_SERVICES__FORECASTER__MODEL` |

The environment name is `SKEIN_` followed by the address in upper case, with each `.` replaced by `__` and each `-` by `_`. Settings belong to a **binding**, not to a class: `[drivers.gitlab_public]` reads `config/drivers/gitlab_public.yaml`, so two bindings of one implementation have separate settings, and a `With` sub-line selects the other binding's settings with it.

Every binding also has the settings `call_retries` and `call_retry_max_wait_s` ([08](08-drivers.md#retries-of-a-call)), `max_concurrent` ([08](08-drivers.md#calls-at-the-same-time)) and `capture` ([below](#what-is-kept-of-a-call)), without its `Config` declaring them.

The config folder is `[skein] config` in `skein.toml`, default `"config/"`, relative to the project root.

### Resolution

```mermaid
flowchart TB
    F{"In the YAML file?"} -- yes --> S1{"secret?"}
    S1 -- yes --> P2["plan problem C004"]
    S1 -- no --> V["use it"]
    F -- no --> E{"SKEIN_… variable set?"}
    E -- yes --> V
    E -- no --> D{"has a default?"}
    D -- yes --> V
    D -- no --> P1["plan problem C003"]
```

1. **The YAML file.** The file wins: a value in the file is used even when the variable is also set.
2. **The environment** fills what the file leaves out. "The environment" is the same merged environment as everywhere else ([11](11-config-cli-api.md#environment-precedence)): the shell, then `--env`, then `[env]` in `skein.toml`.
3. **The default.**
4. Otherwise the setting is missing: a plan problem.

A missing YAML file is the same as an empty one. Text from the environment is converted to the field type: numbers as for run inputs; `bool` from `true/false/1/0/yes/no` (any case); `list[str]` from a JSON array or comma-separated text; `dict[str, str]` and `dict[str, Any]` from a JSON object; `None` from an empty value when the type allows `None`.

| Problem | Code |
|---|---|
| A required setting has no value. The message names the file and the variable that would supply it. | `C003` |
| A secret setting is written in a YAML file. | `C004` |
| A value cannot become the field type (from the file or the environment). | `C005` |
| The YAML file has a key the schema does not know. | `C006` |
| The YAML file cannot be read, or is not a mapping. | `C007` |

These stop `skein run` before anything runs (exit status 2), like every plan problem. `skein check` and `skein plan` find them too, with one difference: a **secret without a value is a warning** there, printed on stderr, and does not change the exit status. A project can be checked on a machine that has no keys.

### One binding from another

Two bindings of one driver often differ in one setting. `extends` takes the rest from the other binding:

```toml
[drivers.model_fast]
use = "skein_drivers_model.anthropic:AnthropicModel"

[drivers.model_smart]
extends = "model_fast"             # the key and the rest come from model_fast
```

`config/drivers/model_smart.yaml` then holds only `model:`.

- The binding's own file and its own variables (`SKEIN_DRIVERS__MODEL_SMART__…`) win. What neither has comes from the file and the variables of the base, secrets included; then the default.
- Without `use`, `contract`, `env` or `options`, it has those of the base.
- `[drivers.<name>] extends` belongs in `skein.toml` ([11](11-config-cli-api.md#skeintoml)). One level only. An unknown base, a base that itself has `extends`, and a `use` that differs from the base's are `C002`.
- A base replaced by a fake (`--driver`) still gives its settings: the other binding stays real.
- `skein config model_smart` prints `(from model_fast)` after each value that came from the base.

### When they are resolved, and how they reach the driver

Settings are resolved when the run starts, and again when it resumes or is run again, **for the bindings of the lines the run can reach**:

- Every route, `GO`, `RUN` and handler counts as taken, so a line that some route reaches counts.
- Nothing after the line of `--to` counts. `rerun --from` counts from its line, and `resume` from the last line that started.
- A binding replaced by a fake (`--driver name=fake:FILE`, a `fake()` given as a driver object, `skein.testing`) is never resolved: no settings file and no variable is read, and `self.config` is `None`.

They are **not** part of the plan or its hash: like environment variables, they describe the place a run happens, so changing them never needs `--force`.

The engine puts the result in the job:

| In `StepJob.drivers[name]` | Holds |
|---|---|
| `settings` | every non-secret value, as JSON |
| `secret_settings` | field path → the environment variable that holds it |

The secret variables, and those a binding [names](#variables-of-a-binding), are added to `StepJob.env`, and the secrets among them to `secret_names`, so the local executor passes exactly those and the masker knows them. The worker builds the `Config` instance from both and sets `self.config` before the step runs. `job.json` therefore never contains a secret value.

A driver object passed in tests (`driver_objects`) whose `config` is already set keeps it, and its binding is not resolved; otherwise the worker sets it as above.

## Project settings

`[config]` in `skein.toml` holds plain values that lines read as `{config.…}` ([09](09-data-and-context.md)). A project can give them types, defaults, checks and secrets with one class named `Project` in `config/schema.py`:

```python
from typing import Any

from skein import Settings, setting


class Project(Settings):
    threshold: int = setting(3, doc="How many matches are enough.")
    labels: list[dict[str, Any]] = setting([], doc="The labels to give.")
    token: str = setting(secret=True, doc="The token of the tracker.")

    def __post_init__(self):
        if self.threshold < 0:
            raise ValueError("threshold must be 0 or more")
```

| Rule | Meaning |
|---|---|
| Where a value comes from | The first of: `config/project.yaml`, the environment (`SKEIN_CONFIG__THRESHOLD`), `[config]` in `skein.toml`, the default. |
| Problems | The codes `C003` to `C007` above, with the key and the source of the value. `[config]` is checked too: an unknown key is `C006`. An unusable `schema.py` is `C007`. |
| `{config.x}` | A key the schema does not have, and a value whose type the parameter does not take, are plan problems. |
| A check in `__post_init__` | Its message becomes `C005`. While a secret has no value, the check runs until it reads that secret. |
| A secret | It comes only from the environment. A line may give it to a `str` parameter of a step, alone or inside a text; any other line that reads it is `C008`. The job holds the variable's name; the worker reads the value and masks it. |
| A secret without a value | `C003` stops a run whose lines read it. `skein check` and `skein plan` warn. |
| The result cache | The key holds the name of a secret, not its value: a new token does not run a cached step again. |
| No `config/schema.py` | `[config]` is read as it is written, without types. |

A step gets these values only through the parameters of its line. `skein config config` lists each key, its value and its source.

## Services on a driver

Before the step method runs, the worker sets these attributes on every driver the step declared:

| Attribute | Meaning |
|---|---|
| `self.config` | The `Config` instance, or `None` when the class declares no `Config`. |
| `self.log` | A `StepLog` (below) with `source = "driver"` and `driver = <binding name>`. |
| `self.metrics` | The same `Metrics` object as the step's `ctx.metrics`. |
| `self.store` | The driver store, as in V1. |
| `self.project_root` | The project root, a `Path`. Relative paths a driver accepts are relative to it. |

`self.secret(value)` adds a secret that the driver made to those that are masked ([08](08-drivers.md#secrets-a-driver-makes)).

A driver's constructor runs before these are set. Use them in capabilities, not in `__init__`.

## Services of a run

A service is something that runs beside a run, such as a model server. A flow asks for it with `SERVE … [name]` in `BACKGROUND` ([20](20-language.md)); the project says what it is:

```toml
[services.forecaster]
use = "my_package.servers:ModelServer"   # a class that implements Service
requires = ["gpu"]                       # the tags that place its job; default none
ready_timeout = "5 min"                  # how long a line waits for it; default 120 s
model = "small"                          # every other key is a setting of the service
```

`skein.sdk.services.Service` is the protocol:

| Member | Meaning |
|---|---|
| `Config` | Its settings, a `Settings` class as in a driver. A service without settings leaves it out. |
| `contract` | The driver contract that its address serves: a name such as `"forecast"`, or `"module:Class"`. |
| `port` | The port on which it listens. |
| `serve()` | Does the work and runs until the job is stopped. Returning is the end of the service. |
| `ready()` | Whether it answers. It is asked again and again while `serve` runs. |
| `binding(address)` | The driver that talks to it at `<host>:<port>`: `{"use": "module:Class", "settings": {…}}`. It holds no secret. |

- The class is made without arguments and then gets `self.config`. `contract` and `port` are read after that, so they may follow from the settings, but not from a secret one.
- The settings are resolved like those of a driver. The order is the YAML file, the environment, the table in `skein.toml`, the default. A secret comes from the environment only.
- `log` and `tracing` are services of the core, and a service cannot have their names. It cannot have the name of a driver binding either, because `WITH [name]` must mean one thing.

`skein config services.forecaster` shows `use`, `requires`, `ready_timeout` and every setting.

A package tests its service with the contract suite of `skein.testing`, which runs it as a job:

```python
from skein.testing import service_contract


def make():
    service = ModelServer()
    service.config = ModelServer.Config(model="small", port=18080)
    return service


TestModelServer = service_contract(make)
```

### What the engine does

1. After the `START` line, the engine submits one job for each service of `BACKGROUND`, on the instance that the plan names, and goes on. A `START` line that uses a service starts them earlier. Such a job has no time limit and does not count for `max_parallel`. With `skein run --to` they all start too.
2. The job makes the service, runs `serve()` and asks `ready()`. The engine gives it the address, `Executor.address(handle, port)`.
3. A line that uses the service waits before its job starts, up to `ready_timeout`; other branches go on. Then the driver of the line is `binding(address)`.
4. A service that ends while the run goes on is started once more. After a second end, the lines that use it fail ([15](15-failure-modes.md#services)).
5. When the run ends, pauses or fails, the engine stops the jobs. `skein resume` starts them again.

`services/<name>/service.json` in the run folder says how the service is: `{"state": "ready", "address": "127.0.0.1:8080", "restarts": 0}`. The states are `starting`, `ready`, `failed` and `stopped`. `skein show` prints them.

- With the `inline` executor, a service is a process beside the engine.
- A dry run starts no service. A line that uses one is skipped, whatever its capabilities are.
- The result cache ([20](20-language.md)) knows a service by its `use` and settings, not by its address.
- `skein rerun` starts the services of the new run.

### Variables of a service

The job of a service gets its secret settings and no other variable of the project. A service that needs more, such as the address of a proxy or a token that a library reads, has a setting with `variables=True`, as a [driver](#variables-of-a-binding) has:

```python
class ModelServer:
    class Config(Settings):
        env: list[str] = setting([], variables=True, doc="What it reads: NAME, NAME:secret.")

    def serve(self):
        os.environ.get("HTTPS_PROXY")
```

```toml
[services.forecaster]
use = "my_package.servers:ModelServer"
env = ["HTTPS_PROXY", "HF_TOKEN:secret"]
```

- The names go into `job.env` of the service's job, and the secret ones into `secret_names`: they are masked, `binding` must not give them away, and an instance elsewhere is asked for them ([16](16-placement.md#secrets-of-an-instance)).
- What is wrong with an entry has the codes of a binding: `C005` for no name, `P017` for a variable that is not set, `P027` for a secret with a default in `[env]`. Only the services that the flow serves count.
- `service_contract` gives a service the variables that its settings name, when the test has them.

### A fake in place of a service

```console
skein run flows/predict.skein --driver forecaster=fake:fixtures/forecast.yaml
```

The fake answers and the service does not start. The fake has the contract of the service:

- When the class has `contract` as a plain text, no setting is read.
- When `contract` is a property, the settings are resolved as for a run and the property is read. They must be right (`C003` to `C007`), but no secret needs a value. A contract that follows from a secret cannot be told.
- When the contract cannot be told, the command ends with exit status 2 and says why.

## The log service

### Records

Every record is one JSON object on one line. Base fields are always present (`null` when they do not apply); what a step or driver adds goes under `fields`, so it can never overwrite a base field.

| Field | Meaning |
|---|---|
| `ts` | UTC time, ISO 8601 with milliseconds. |
| `level` | `debug`, `info`, `warning`, `error`. |
| `message` | The text, masked. |
| `source` | `core`, `step` or `driver`. |
| `event` | Core records only: `run.started`, `run.resumed`, `step.started`, `step.finished`, `pass.finished`, `run.paused`, `run.finished`, `log` for any other core message. |
| `feature` | The flow path relative to the flows folder, without `.skein`. |
| `run_id` | The run. |
| `scenario`, `frame` | Where the line runs. |
| `line` | The line number in the flow file. |
| `keyword` | `START`, `GIVEN`, `WHEN`, `THEN`, `WAIT`, `WATCH` (the keyword of the line, in capitals; for `AND` and `BUT` the keyword they repeat). |
| `step` | The line's reference name. |
| `step_id` | The step's id (`package.module:Name`). |
| `execution`, `attempt`, `phase` | As in the job id. |
| `driver` | The binding name, for driver records. |
| `record_id` | `<run_id>/<execution>/<phase>/<attempt>/<n>` for step and driver records, `<run_id>/core/<n>` for core records. Unique; see "Delivery". |
| `fields` | A JSON object; `{}` when nothing was added. Includes the service's static `fields` setting. |

A job writes `step.started` when it is submitted and `step.finished` when its result is read, one pair per attempt, hook and watcher job. A dry run that skips a line writes only `step.finished` (status `skipped`, reason `dry-run`). `run.paused` carries `status` and `exit_status` like `run.finished`.

`step.finished` adds `fields.status` (`ok`, `failed`, `pending`, `skipped`), `fields.reason` and `fields.duration_ms`, and `fields.cached: true` when the result came from the result cache ([05](05-steps.md#the-result-cache)). `pass.finished` is written when a pass of an outline ends: `fields.line` (the `RUN` line), `fields.pass` (from 1), `fields.item` (the index in the source), `fields.status` (`passed` or `failed`) and `fields.path` (the scenarios the pass went through, in order). `run.finished` adds `fields.status` and `fields.exit_status`.

### The API: `StepLog`

`ctx.log` and a driver's `self.log` are `StepLog` objects. `StepLog` keeps the methods steps already use and adds fields:

```python
ctx.log.info("scored %s checks", len(checks))              # as before: also goes to step.log
ctx.log.info("scored", checks=len(checks), model="gpt")    # fields
log = ctx.log.bind(ticket=ticket_id)                       # a StepLog that adds ticket to every record
log.warning("no label")
self.log.debug("request", duration_ms=412, tokens=96)      # inside a driver
```

`debug`, `info`, `warning`, `error` and `exception` take `(message, *args, **fields)`; `%` formatting of `args` works as in `logging`. A field value that is not JSON is stored as its `repr`. Every record also goes, as text, to `step.log` and the console, exactly as in V1.

### Files

| File | Written by | Holds |
|---|---|---|
| `<run folder>/steps/<NNNN>-<ref>/<attempt folder>/step.jsonl` | the worker | the records of one job: its step and its drivers |
| `<log dir>/<flow>/<run_id>.jsonl` | the engine | every record of the run: core records, and each job's records, copied when the job ends |

`<log dir>` is the `dir` setting of the log service, relative to the project root. `<flow>` keeps sub-folders: `flows/ops/deploy.skein` logs to `logs/ops/deploy/<run_id>.jsonl`. `run.json` gets a `log` field with that path.

### Delivery

The engine is the only writer of the run log. When a job ends it appends that job's `step.jsonl` records in order, then its own `step.finished` record. A crash between the two can copy a job's records again on resume: a reader that needs exactly-once removes duplicates by `record_id`.

### Masking

The worker masks each record's strings (message and fields, keys included) with the job's masker before writing `step.jsonl`; the engine masks its own records. Secret settings are part of the masker.

### Settings of the log service

`config/services/log.yaml`, address `services.log`:

| Setting | Default | Meaning |
|---|---|---|
| `dir` | `"logs"` | where run logs go |
| `level` | `"info"` | the lowest level written to `step.jsonl` and the run log; `step.log` keeps its V1 behaviour |
| `fields` | `{}` | static fields added to every record's `fields`, for example `team: platform` |
| `sink` | `"jsonl"` | `jsonl`, or `"module:Class"` implementing `LogSink` |

`LogSink` is a protocol in `skein.model`: `__init__(path: Path, settings)`, `write(record: dict) -> None`, `close() -> None`. The sink writes only the run log; `step.jsonl` is always JSONL because it is part of the run folder.

## Tracing

A tracer gets the spans of a run: what ran, when, for how long, inside what, and how it ended. The project names it in `skein.toml`; without `use` nothing starts.

```toml
[tracing]
use = "file"               # the name of an installed tracer
max_capture_bytes = 65536  # the most that is kept of a request, and of an answer
```

The core has the tracer `file`, which writes the spans as JSON lines to `<run>/spans.jsonl`. Others come in packages ([18](18-interface-and-packages.md#tracer-packages)). A tracer's own settings have the address `services.tracing`: `config/services/tracing.yaml` first, then `SKEIN_SERVICES__TRACING__<NAME>`, then the other keys of `[tracing]`, then the default. A secret comes only from the environment. `skein config services.tracing` shows them.

### Spans

Steps, drivers and workers do nothing for it: the spans are made from the journal and the [call records](08-drivers.md#call-records), so they are the same with every executor and every store.

```text
run
└── branch                  the main one, and one for each parallel scenario and pass
    ├── branch
    └── line                one execution of a line, RUN lines too
        └── attempt         run 1, run 2, check 1, on_failure 1, …
            └── call        a driver call
                └── retry   the second try of that call, the third, …
```

The trace id is `trace_id` of `run.json`. The ids of lines, branches and calls are the ones in `job.json` and `calls.jsonl`; the others follow from the trace too, so a span has the same id after a resume. In `calls.jsonl` the parent of a call is the line; in the trace the attempt is between them. A span is sent when it has ended. The lines of a called scenario are beside its `RUN` line, under the branch.

The step under an [`OTHERWISE`](20-language.md#otherwise-what-is-done-instead) has a span `line` of its own, inside that of its line, and its attempts hang under it.

`status` is `ok` or `error`. A line with a [fallback](05-steps.md) is `ok`, and so is a line whose `OTHERWISE` passed or skipped it. The attributes start with `skein.`; one without a value is left out:

| Span | Attributes |
|---|---|
| run | `run_id`, `status`, `exit_status`, `reason`, `message`, `metrics` |
| branch | `branch`, `scenario`, `line` (the `RUN` line), `pass` |
| line | `line`, `text`, `key`, `step_id`, `execution`, `frame`, `branch`, `state` (as in `skein show`), `tries`, `reason`; `otherwise` (the step that ran instead), `failure_reason` and `failure_message` when the line failed and has an `OTHERWISE` |
| attempt | `job_id`, `phase`, `attempt`, `executor`, `step_id`, `code`, `reason`, `message`, `metrics` |
| call | `binding`, `capability`, `driver`, `contract`, `settings` (no secret), `error_kind`, `error_data`, `retries`, `dropped`, `input_tokens`, `output_tokens`, `extra`, `result_bytes`, `flags`, `once`, `content`, `request`, `answer`; under an `OTHERWISE` also `otherwise`, `failure_reason` and `failure_message` |
| retry | `binding`, `capability`, `try`, `error_kind` |

`driver` is the class that did the call, or the fake; `contract` is what it is called as, such as `skein_drivers_model.contract:Model`. Every call has both, also one that failed, so a tracer knows the calls of a model by their contract.

### What is kept of a call

Every binding has the setting `capture`: `meta`, or `full` with the content. The default is `full` for a binding whose contract is `model`, since the prompt and the answer are what one looks for there, and `meta` for every other one. A fake counts like its contract.

With `full` the worker writes `calls/<span id>.json` beside `calls.jsonl`: `request` (every parameter) and `answer`, or `error` for a call that failed. Each is masked, and then cut at `max_capture_bytes`; one that was cut is the start of its JSON text, and `full_bytes` has its whole size. The span has both, and in `content` the path of the file. A run without a tracer keeps none of this.

### Who sends

One process beside the engine, `python -m skein.tracing`, follows the journal and gives the tracer up to 100 spans at a time, at least once a second. **It never fails or slows a run**:

- When an export fails, the same spans are tried again after 0.5 s, 1 s, 2 s and so on, at most 30 s. A span can so arrive twice; its id is the same.
- A tracer can also say that some spans are lost for good, because its backend will never take them ([18](18-interface-and-packages.md#tracer-packages)). They are not tried again, and the next spans follow.
- After the end of the run, or of its engine, the process tries for 8 s more to send what is left. The engine waits for it 10 s at most, and then stops it.
- All that went wrong is one warning in the run log and in `skein.log`.
- `<run>/tracing.json` says how far it came: `seq` (the last journal record whose spans are done), `unsent`, `failed` (exports) with the last `error`, and `lost` (spans) with the last `lost_reason`. The counts are those of the last process. After a resume the next process goes on there. A rerun sends only what it ran itself.

The attributes are masked with the secrets of the run and those of the tracer. The process gets the secrets through a pipe, never as an argument or in a file.

## Where the code goes

| Module | Holds |
|---|---|
| `model/spans.py`, `storage/spans.py` | `Span`; the spans of a run from its records |
| `sdk/tracers.py`, `builtin/file_tracer.py` | the protocol of a tracer; the tracer `file` |
| `env/tracing.py`, `services/tracing.py` | the table `[tracing]`; the tracer and its resolved settings |
| `tracing.py`, `engine/exporter.py` | the process that sends the spans; its start and its end |
| `worker/capture.py` | the request and the answer of a call |
| `model/settings.py` | `SettingDef` (name, type name, default as JSON, required, secret, doc, children), `LogSink` |
| `sdk/settings.py` | `Settings`, `setting()`, `settings_defs(cls)` |
| `sdk/driver.py` | `Driver.config`, `log`, `metrics`, `project_root`; `Driver.settings()` |
| `env/settings.py` | `resolve(defs, address, config_dir, environ) -> Resolved` with values, secret variables, sources and problems |
| `storage/runlog.py` | `JsonlSink`, the run-log writer, copying a job's records |
| `worker/log.py` | `StepLog`, the `step.jsonl` writer |
| `services/log.py` | `LogSettings` (a `Settings` subclass) |
| `sdk/services.py` | `Service`, the protocol of a service of a run |
| `env/services.py`, `registry/services.py` | The tables `[services.<name>]`; the classes and their resolved settings |

`skein.services` sits beside `skein.worker`, directly above `skein.sdk`, in the import layers (`LogSettings` is a `Settings` subclass, so it needs `skein.sdk`). `skein` exports `Settings`, `setting` and `StepLog`.

## CLI

```console
skein config                       # every binding and service of the project and the log service
skein config model                 # one binding: each setting, its value and where it came from
skein config services.log
skein config model --probe         # try the binding with real calls
```

Each line is `<address> = <value> (<source>)`: the value is `***` for a secret and `<missing>` for a setting with no value; the source is `file`, `env`, `default` or `missing`. `--json` prints `{"settings": [...], "problems": [...]}`. `skein config` exits with status 2 when a setting has a problem. `skein list drivers` also shows each implementation's settings with their types, defaults and docs. Without an address, lines for the secrets of the [executor instances](16-placement.md#secrets-of-an-instance) follow.

### Probe

`skein config <binding> --probe` calls the implementation's `probe`, which tries the ways the binding can be used and returns one `ProbeRow(name, works, seconds, error_kind, detail)` for each. The command prints them as a table, or with `--json` as `{"probe": [...]}`. Exit status 0 when at least one way works, 1 when none does, and 2 when the binding cannot be probed: it has a settings problem, or its class has no `probe`. **The calls are real and may cost money.** Secrets are masked in everything it prints.
What the driver prints or logs during the probe goes to standard error, masked too.

## Testing

- `run_flow(..., settings={"drivers.model.model": "test"})` gives values as if they were in YAML files; the environment and defaults still apply.
- `Run.log` is the list of run-log records, in order.
- `skein.testing.fake()` drivers get `log`, `metrics` and `project_root` like real ones.
- `skein.testing.driver_for_test(cls, root, settings=None, environ=None)` builds an implementation outside a run, with its services set as the worker would: `config` resolved from `settings` (the YAML layer), `environ` and defaults (a problem raises `ValueError`); `log` collecting records in `driver.log.records`; a fresh `metrics`; `store` under `root/.state`; `project_root = root`. Driver packages use it in unit tests.

## Not in 0.2.0

- Reading settings from a secret manager. Secrets come only from the environment.
- Reloading settings during a run.
- A log sink for `step.jsonl`. What a run did goes elsewhere while it runs with a [tracer](#tracing).
