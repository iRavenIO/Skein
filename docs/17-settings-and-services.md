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
    SJ -- "copied when the job ends" --> RL["logs/&lt;feature&gt;/&lt;run-id&gt;.jsonl"]
    E["Engine"] -- "core records" --> RL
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
| Field types | `str`, `int`, `float`, `bool`, `list[str]`, `dict[str, str]`, any of these `\| None`, or another `Settings` subclass (a group). |
| `setting(default)` | A default makes the field optional. Without a default it is **required**. |
| `secret=True` | The value comes only from the environment, is never written to a run folder, and is masked like every secret ([10](10-security.md#secrets)). A secret cannot have a default. |
| `doc` | One sentence, shown by `skein list drivers` and `skein config`. |
| Inheritance | A subclass of an implementation may subclass its `Config` to add or re-default fields. |
| No `Config` | The driver has no settings. Fakes have none. `options` in the binding still go to the constructor, as in V1. |

`Settings` subclasses are frozen dataclasses: `Settings.__init_subclass__` applies `dataclass(frozen=True, kw_only=True)`. `setting()` returns a `dataclasses.field` with the flags in its metadata.

### Addresses

Every setting has an **address**: where it lives, then its field path.

| Owner | Address | YAML file | Environment variable |
|---|---|---|---|
| a driver binding `model` | `drivers.model.api_key` | `config/drivers/model.yaml`, key `api_key` | `SKEIN_DRIVERS__MODEL__API_KEY` |
| a group inside it | `drivers.model.retry.max` | same file, `retry: {max: 3}` | `SKEIN_DRIVERS__MODEL__RETRY__MAX` |
| the log service | `services.log.level` | `config/services/log.yaml`, key `level` | `SKEIN_SERVICES__LOG__LEVEL` |

The environment name is `SKEIN_` followed by the address in upper case, with each `.` replaced by `__` and each `-` by `_`. Settings belong to a **binding**, not to a class: `[drivers.gitlab_public]` reads `config/drivers/gitlab_public.yaml`, so two bindings of one implementation have separate settings, and a `With` sub-line selects the other binding's settings with it.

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

A missing YAML file is the same as an empty one. Text from the environment is converted to the field type: numbers as for run inputs; `bool` from `true/false/1/0/yes/no` (any case); `list[str]` from a JSON array or comma-separated text; `dict[str, str]` from a JSON object; `None` from an empty value when the type allows `None`.

| Problem | Code |
|---|---|
| A required setting has no value. The message names the file and the variable that would supply it. | `C003` |
| A secret setting is written in a YAML file. | `C004` |
| A value cannot become the field type (from the file or the environment). | `C005` |
| The YAML file has a key the schema does not know. | `C006` |
| The YAML file cannot be read, or is not a mapping. | `C007` |

These are found by `skein check` and `skein plan` and stop `skein run` before anything runs (exit status 2), like every plan problem.

### When they are resolved, and how they reach the driver

Settings are resolved for every binding a plan uses, when the run starts, and again when it resumes. They are **not** part of the plan or its hash: like environment variables, they describe the place a run happens, so changing them never needs `--force`.

The engine puts the result in the job:

| In `StepJob.drivers[name]` | Holds |
|---|---|
| `settings` | every non-secret value, as JSON |
| `secret_settings` | field path → the environment variable that holds it |

The secret variables are added to `StepJob.env` and `secret_names`, so the local executor passes exactly those and the masker knows them. The worker builds the `Config` instance from both and sets `self.config` before the step runs. `job.json` therefore never contains a secret value.

A driver object passed in tests (`driver_objects`) whose `config` is already set keeps it; otherwise the worker sets it as above.

## Services on a driver

Before the step method runs, the worker sets these attributes on every driver the step declared:

| Attribute | Meaning |
|---|---|
| `self.config` | The `Config` instance, or `None` when the class declares no `Config`. |
| `self.log` | A `StepLog` (below) with `source = "driver"` and `driver = <binding name>`. |
| `self.metrics` | The same `Metrics` object as the step's `ctx.metrics`. |
| `self.store` | The driver store, as in V1. |
| `self.project_root` | The project root, a `Path`. Relative paths a driver accepts are relative to it. |

A driver's constructor runs before these are set. Use them in capabilities, not in `__init__`.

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
| `feature` | The feature path relative to the features folder, without `.feature`. |
| `run_id` | The run. |
| `scenario`, `frame` | Where the line runs. |
| `line` | The line number in the feature file. |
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
| `<log dir>/<feature>/<run_id>.jsonl` | the engine | every record of the run: core records, and each job's records, copied when the job ends |

`<log dir>` is the `dir` setting of the log service, relative to the project root. `<feature>` keeps sub-folders: `features/ops/deploy.feature` logs to `logs/ops/deploy/<run_id>.jsonl`. `run.json` gets a `log` field with that path.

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

## Where the code goes

| Module | Holds |
|---|---|
| `model/settings.py` | `SettingDef` (name, type name, default as JSON, required, secret, doc, children), `LogSink` |
| `sdk/settings.py` | `Settings`, `setting()`, `settings_defs(cls)` |
| `sdk/driver.py` | `Driver.config`, `log`, `metrics`, `project_root`; `Driver.settings()` |
| `env/settings.py` | `resolve(defs, address, config_dir, environ) -> Resolved` with values, secret variables, sources and problems |
| `storage/runlog.py` | `JsonlSink`, the run-log writer, copying a job's records |
| `worker/log.py` | `StepLog`, the `step.jsonl` writer |
| `services/log.py` | `LogSettings` (a `Settings` subclass) |

`skein.services` sits beside `skein.worker`, directly above `skein.sdk`, in the import layers (`LogSettings` is a `Settings` subclass, so it needs `skein.sdk`). `skein` exports `Settings`, `setting` and `StepLog`.

## CLI

```console
skein config                       # every binding of the project and the log service
skein config model                 # one binding: each setting, its value and where it came from
skein config services.log
```

Each line is `<address> = <value> (<source>)`: the value is `***` for a secret and `<missing>` for a setting with no value; the source is `file`, `env`, `default` or `missing`. `--json` prints `{"settings": [...], "problems": [...]}`. `skein config` exits with status 2 when a setting has a problem. `skein list drivers` also shows each implementation's settings with their types, defaults and docs.

## Testing

- `run_feature(..., settings={"drivers.model.model": "test"})` gives values as if they were in YAML files; the environment and defaults still apply.
- `Run.log` is the list of run-log records, in order.
- `skein.testing.fake()` drivers get `log`, `metrics` and `project_root` like real ones.
- `skein.testing.driver_for_test(cls, root, settings=None, environ=None)` builds an implementation outside a run, with its services set as the worker would: `config` resolved from `settings` (the YAML layer), `environ` and defaults (a problem raises `ValueError`); `log` collecting records in `driver.log.records`; a fresh `metrics`; `store` under `root/.state`; `project_root = root`. Driver packages use it in unit tests.

## Not in 0.2.0

- Reading settings from a secret manager. Secrets come only from the environment.
- Reloading settings during a run.
- A log sink for `step.jsonl`, or shipping records anywhere while the job runs.
