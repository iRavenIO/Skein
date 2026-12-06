# 11 · Configuration, CLI and Python API

## skein.toml

```toml
[skein]
features = "features/"
log_level = "info"
wait = "block"                     # block | exit
max_output_bytes = 1048576         # the outputs of one step, as JSON

[use]
steps = ["steps/", "skein-steps-review"]   # step sources, in order of precedence

[drivers.gitlab]
use = "skein_drivers_gitlab:GitLabHTTP"

[drivers.model]
use = "skein_drivers_model:HTTPModel"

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

### Environment precedence

| Wins | Source | Example |
|---|---|---|
| 1st | the shell's environment | CI variables such as `GITLAB_TOKEN` |
| 2nd | the file passed with `--env` | `.env` on a laptop |
| 3rd | `[env]` in `skein.toml` | `GITLAB_URL` |

### Run input precedence

`--input` on the command line, then `inputs=` of the API, then `[inputs.env]`.

## CLI

```console
skein run <feature|folder> [--input k=v] [--input k=@file] [--env .env]
                           [--driver name=fake:fixtures.yaml] [--wait block|exit]
                           [--dry-run] [--all]
skein resume <run-id> [--rerun-interrupted] [--force]
skein resume --paused              # check every paused run once
skein plan <feature> [--lock]      # print the plan and the required inputs; runs nothing
skein check <folder> [--strict]    # parse and plan every feature
skein step "<line>" [--input k=v]  # run one step alone
skein list steps|drivers|kinds|executors [--json]
skein describe "<line or step name>"
skein catalog [--format md|json]   # every step in use, for people and AI agents
skein runs [--status paused]       # list runs in the run store
```

### Exit statuses

| Status | Meaning |
|---|---|
| 0 | passed, or skipped by the `When` step |
| 1 | failed |
| 2 | invalid: a syntax error or a plan problem; nothing ran |
| 3 | paused on a `Wait` line; resume later |
| 4 | internal error in Skein itself |

With `--all`, the status is the highest of the features' statuses. In GitLab CI, a job that may pause uses `allow_failure: { exit_codes: 3 }`.

### What the catalog shows

For each step: keyword, pattern, description, parameters with types and descriptions, outputs with types, codes with names, drivers and capabilities, whether it is safe, examples. `skein catalog --format md > STEPS.md` gives an AI agent everything it needs to write a feature, and an unknown line in `skein check` prints the three closest patterns.

## Python API

```python
from skein import Skein

sk = Skein(root=".", env_file=".env")

plan = sk.plan("features/route-new-mr.feature", inputs={"repo": "pet-shop", "mr_iid": 42})
plan.problems            # [] when valid
plan.required_inputs     # ["repo", "mr_iid", "event", "project"]

run = sk.run("features/route-new-mr.feature", inputs={"repo": "pet-shop", "mr_iid": 42})
run.status               # "passed" | "failed" | "skipped" | "paused"
run.exit_status          # 0..4
run.path                 # ["Main", "Ask for approval", "Assign reviewers"]
run.outputs("classify")  # {"risk": "high", "reason": "..."}
run.executions           # every line execution with attempts and results
run.dir                  # Path(".runs/<run-id>")

sk.resume(run.id)
sk.catalog()             # the same data as `skein catalog --format json`
```

`cli.py` only parses arguments, calls this API and maps `run.exit_status` to the process exit.

## What a run leaves behind

```text
.runs/<run-id>/                    run id: 20261205-101502-a3f1
├── run.json                       status, exit status, path, timings, metric totals, dry_run
├── plan.json                      every line with its step id and bindings; the plan hash
├── journal.jsonl                  append-only; the source for resume
├── lock                           the process id of the engine working on this run
├── skein.log                      the core log
├── context/
│   ├── root.json                  latest snapshot of each frame
│   └── root.4.2.json
├── steps/
│   └── 0003-classify/             execution number and reference name
│       ├── attempt-1/             job.json, result.json, step.log
│       ├── attempt-2/
│       ├── on_failure/            job.json, result.json, step.log
│       ├── cleanup/
│       └── files/                 File outputs of this execution
└── driver-state/
    └── model/
```

The console prints every log line with the reference name in front. Secrets are masked everywhere ([10](10-security.md)).
