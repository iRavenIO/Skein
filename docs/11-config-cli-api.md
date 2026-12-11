# 11 · Configuration, CLI and Python API

## skein.toml

```toml
[skein]
features = "features/"
log_level = "info"
wait = "block"                     # block | exit
max_output_bytes = 1048576         # the outputs of one step, as JSON
cache = true                       # the result cache of steps that ask for it (05)
config = "config/"                 # settings of drivers and services: config/drivers/<binding>.yaml

[use]
steps = ["steps/", "skein-steps-review"]   # step sources, in order of precedence

[drivers.gitlab]
use = "fake:fixtures/gitlab.yaml"
contract = "skein_sample.drivers:GitLab"

[drivers.model]
use = "fake:fixtures/model.yaml"
contract = "skein_sample.drivers:Model"

[drivers.chat]                     # a fake: scripted answers, no network
use = "fake:fixtures/chat.yaml"
contract = "skein_sample.drivers:Chat"

[needs]
default = []                       # tags every line gets

[executors]
order = ["local"]                  # executor instances, first match wins

[executors.local]                  # an instance: a name, a type, the tags it offers
type = "local"
offers = ["network:internal"]

[store]
url = "file://.runs"               # where runs are kept

[steps.classify]                   # change a step's placement or limits without code
timeout = "2m"

[inputs.env]                       # run inputs read from non-secret environment variables
event   = "CI_PIPELINE_SOURCE"
project = "CI_PROJECT_PATH"
mr_iid  = "CI_MERGE_REQUEST_IID"

[config]                           # read in features as {config.…}
checks_file = "checks.yaml"
owners.lead = "lead-reviewer"
gitlab.group = "platform"
team.channel = "#platform-alerts"
budget.tokens = 200000

[env]                              # non-secret defaults only
GITLAB_URL = "https://gitlab.example.com"
```

Not in this file, on purpose:

- **Retry and timeout defaults** live on each step, with defaults in the base classes. A `[steps.<name>]` table can override them per project.
- **Package versions** are pinned by the project's own `pyproject.toml` or lock file. Skein does not install anything.
- **Secrets.**

The example uses the sample package's contracts and fixtures. V1 ships no real drivers. Configuration durations accept both `m` and `min`. A fake binding needs `contract`. A driver's `env` table maps its variable names to source names.

Executor tags accepted by `local` are not enforced; `skein plan` reports this. V1 supports `file://` stores, executor `store = "direct"` and `project = "mounted"` only. `[steps.<name>]` can set `needs`, `default_needs`, `timeout` and a `retry` table.

The `retry` table accepts `attempts`, `delay`, `backoff`, `max_delay`, `retry_on` and `unsafe_ok`. Retry reasons are `failed`, `error`, `timeout` or `crashed`, not outcome codes.

### Environment precedence

| Wins | Source | Example |
|---|---|---|
| 1st | the shell's environment | CI variables such as `GITLAB_TOKEN` |
| 2nd | the file passed with `--env` | `.env` on a laptop |
| 3rd | `[env]` in `skein.toml` | `GITLAB_URL` |

A relative `--env` path is resolved from the current directory. A missing file is an error.

### Run input precedence

Explicit inputs (`--input` in the CLI or `inputs=` in the API) override `[inputs.env]`. For `run` and `step`, `--input k=v` gives text; `--input k=@file` reads text and removes one trailing newline. `plan --input k=v` accepts JSON values, falling back to text.

## CLI

```console
skein run <feature|folder> [--input k=v] [--input k=@file] [--env .env]
                           [--driver name=fake:fixtures.yaml] [--wait block|exit]
                           [--dry-run] [--sample N] [--no-cache] [--all]
skein resume <run-id> [--rerun-interrupted] [--force] [--env .env] [--wait block|exit]
skein resume --paused [--env .env] [--wait block|exit] # check every paused run once by default
skein plan <feature> [--input k=v] [--env .env] [--lock] # print the plan; runs nothing
skein check [folder] [--env .env] [--strict] # parse and plan every feature
skein step "<line>" [--input k=v] [--input k=@file] [--env .env] # run one step alone
skein list steps|drivers|kinds|executors [--json]   # drivers: the bound ones and the installed contracts (skein.drivers)
skein describe "<line or step name>"
skein catalog [--format md|json]   # every step in use, for people and AI agents
skein cache clear                  # remove <runs>/.cache/, the result cache
skein runs [--status paused]       # list runs in the run store
skein runs --status running        # find runs whose engine has not finished
skein config [address] [--env .env] [--json]   # every setting of a binding or service, its value and its source
skein lint <folder>... [--json]          # check a step or driver package against the interface (18)
skein docs <folder>... --out <dir> [--check]   # write, or check, the wiki pages of a package (18)
skein --version                          # skein 0.2.0 (interface 0)
```

The CLI finds the nearest ancestor containing `skein.toml`, starting from the feature or folder, or from the current directory for commands without a path. A folder requires `run --all`. `--driver name=use` replaces a configured binding's `use` for that run; an unknown name is an error.

`resume` uses exit mode unless `--wait block` is given. Unknown, finished or locked runs return exit status 2. `--force` permits a changed plan. `--rerun-interrupted` runs an interrupted attempt of a step that is not safe again; without it, that attempt fails with reason `interrupted`. Ctrl-C cancels the active job and returns exit status 1 with reason `interrupted`, without writing `run.finished`.

`check` does not require run input values. `plan --lock` writes only valid plans; `check` compares existing lock entries. `runs --status` accepts `running`, `passed`, `failed`, `skipped` or `paused`.

`skein.lock` is TOML with a table per feature path and a key per line number: `{ step = "<id>", hash = "<pattern hash>" }`. The hash covers the keyword and pattern. Writing one feature keeps the other entries. The API uses project-relative feature paths when possible.

`run --sample N` applies `SAMPLE N` to every `PER` line that has no `SAMPLE` of its own ([04](04-feature-language.md#outlines)); the plan records it, so a sampled run has its own plan hash and `resume` keeps the sample. `run --no-cache` turns the result cache off for one run ([05](05-steps.md#the-result-cache)); `skein cache clear` removes `<runs>/.cache/`, which `skein runs` never lists. `run --dry-run` executes only read-only steps, skips `WAIT` lines and uses `dry_outputs` for skipped lines. Problem `P028` reports missing or mistyped dry outputs, one per line. Only read-only watchers run; skipped lines run no hooks. Resume keeps the run's dry-run mode.

`step` reads only `input` and `config`; each other reference gives `P029`. It writes its one-line feature to `<runs>/.steps/step-<hash of the line>.feature`, so the run can be inspected and resumed.

### Exit statuses

| Status | Meaning |
|---|---|
| 0 | passed, or skipped by the `START` step |
| 1 | failed |
| 2 | invalid: a syntax error or a plan problem; nothing ran |
| 3 | paused on a `WAIT` line; resume later |
| 4 | internal error in Skein itself |

With `--all`, the status is the highest of the features' statuses. In GitLab CI, a job that may pause uses `allow_failure: { exit_codes: 3 }`.

### Problem codes of the registry and of packages

| Code | Meaning |
|---|---|
| `R005` | the project configures something that cannot be: the `inline` executor, or a driver binding that cannot be loaded or whose `Config` cannot be built |
| `R006` | a run that cannot resume: its journal or `run.json` is unusable |
| `R007` | a broken `skein.drivers` entry point |
| `R008` | a step or driver package declares no `SKEIN_INTERFACE`, or another number than the core's ([18](18-interface-and-packages.md#how-a-package-declares-it)) |
| `C003`-`C007` | a setting is missing, is a secret written in a file, has a value of the wrong type, is unknown, or its file is unreadable ([17](17-settings-and-services.md#resolution)) |
| `L001`-`L026` | the rules of `skein lint` ([18](18-interface-and-packages.md#skein-lint-checking-a-package)) |

### What the catalog shows

For each step: keyword, pattern, description, parameters with types and descriptions, outputs with types, codes with names, drivers and capabilities, whether it is safe, examples. `skein catalog --format md > STEPS.md` gives an AI agent everything it needs to write a feature, and an unknown line in `skein check` prints the three closest patterns.

The catalog groups steps by kind (start, task, wait, watch), then by name. In Markdown, a step without examples shows its keyword, in capitals, and pattern; a step that takes a data table says so, and the rules of its parameters and outputs are shown. `describe` accepts a step name, id or line. For a line it shows references as written, literals as `the value <json>` and templates as `the text "<text>"`. It plans the line in a temporary folder.

## Python API

```python
from skein import Skein

sk = Skein(root=".", env_file=".env")

plan = sk.plan("features/route-new-mr.feature", inputs={"repo": "pet-shop", "mr_iid": 42})
plan.problems            # () when valid; the result is a PlanResult
plan.required_inputs     # ("repo", "mr_iid", "event", "project")

run = sk.run("features/route-new-mr.feature", inputs={"repo": "pet-shop", "mr_iid": 42})
run.status               # "passed" | "failed" | "skipped" | "paused" | "invalid"
run.exit_status          # 0..4
run.path                 # ("Main", "Ask for approval", "Assign reviewers"), for high risk
run.outputs("classify")  # {"risk": "high", "reason": "..."}; the argument is a key (04)
run.executions           # line executions; attempts and hooks are separate lists
run.dir                  # absolute Path to .runs/<run-id>, or None for an invalid plan
run.failure              # Failure, or None
run.reason               # why the START step skipped the run, or None
run.explain()            # status, path, failure and the failing attempt's log

sk.resume(run.id)
sk.catalog()             # the same data as `skein catalog --format json`
sk.describe("classify")  # Description with step, bindings, problems and markdown()
sk.step("THEN score the check tests")
sk.list_runs(status="running")
```

`Skein(..., runs=...)` replaces the configured runs folder. `run(..., executor=...)` accepts an executor object or type name and replaces every configured instance for that run. `driver_objects=` supplies objects by binding name and selects `inline` when no executor is given. `run(..., dry_run=True)` starts a dry run; `run(..., sample=n)` samples every `PER` that has no `SAMPLE` of its own; `run(..., cache=False)` turns the result cache off (`None`, the default, takes `[skein] cache`; `skein.testing.run_feature` passes `cache=False` unless asked); `sk.clear_cache()` removes the cache.

The API prints nothing by default. Pass `console=Console()` from `skein.storage.logs` to `run`, `resume` or `step` for logs and the summary. `resume(..., force=True, rerun_interrupted=True)` exposes the CLI overrides; set `Skein(..., wait="block")` to block on resume.

Resume reads inputs from `run.started` in the journal. CLI resume reloads `skein.toml`; the API uses the configuration loaded when the `Skein` instance was created.

`cli.py` only parses arguments, calls this API and maps `run.exit_status` to the process exit.

## What a run leaves behind

```text
.runs/<run-id>/                    run id: 20261205-101502-a3f1
├── run.json                       id, feature, status, exit_status, path, timings, metrics, dry_run, failure, log
├── plan.json                      every line with its step id and bindings; the plan hash
├── journal.jsonl                  append-only; the source for resume
├── lock                           process id, present while the engine holds the run lock
├── skein.log                      the core log
├── context/
│   ├── root.json                  latest snapshot of each frame
│   └── root.4.2.json
├── steps/
│   └── 0003-classify/             execution number and reference name
│       ├── attempt-1/             job.json, result.json, step.log, step.jsonl
│       ├── attempt-2/
│       ├── on_failure/            job.json, result.json, step.log, step.jsonl
│       ├── cleanup/
│       └── files/                 File outputs of this execution
└── driver-state/
    └── model/
```

`WAIT` jobs use `begin-<n>/` and `check-<n>/` instead of `attempt-<n>/`. Watchers store their frozen context in `steps/<NNNN>-<watcher>/run_view.json`; they do not appear in `Run.executions`. A resumed attempt runs in `<folder>-r<n>` beside its first folder, with the same job id.

`run.json` starts with status `running` and `exit_status: null`; the final write replaces it. A skipped run adds `reason`. A paused run adds `waiting` (line, step, text, deadline, next_check) and ends with `run.paused`, not `run.finished`. Outputs live in context snapshots, not in `run.json`. Driver-store keys are hashed into file names.

Each job's `step.jsonl` holds the structured records of its step and drivers. The engine copies them, with its own records, into the **run log**, one JSONL file per run at `<log dir>/<feature>/<run-id>.jsonl` in the project (`logs/` by default, see [17](17-settings-and-services.md#the-log-service)); `run.json` names it in `log`.

The console prints each step log line with the reference name in front when the job ends. Secrets are masked everywhere ([10](10-security.md)).
