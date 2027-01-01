# 11 · Configuration, CLI and Python API

## skein.toml

```toml
[skein]
flows = "flows/"
log_level = "info"
timezone = "UTC"                   # of START every day at …: a name such as "Europe/Berlin"
wait = "block"                     # block | exit
input_changed = "fail"             # an input that changed during the run: "fail" or "warn" (docs/09)
max_output_bytes = 1048576         # the outputs of one step, as JSON
max_parallel = 4                   # the most jobs of one run at the same time; default: the number of CPUs
cache = true                       # the result cache of steps that ask for it (05)
config = "config/"                 # settings of drivers and services: config/drivers/<binding>.yaml

[use]
steps = ["steps/", "skein-steps-review"]   # step sources; the first that fits answers (between packages: 05)

[drivers.gitlab]
use = "fake:fixtures/gitlab.yaml"
contract = "skein_sample.drivers:GitLab"

[drivers.model]
use = "fake:fixtures/model.yaml"
contract = "skein_sample.drivers:Model"

[drivers.chat]                     # a fake: scripted answers, no network
use = "fake:fixtures/chat.yaml"
contract = "skein_sample.drivers:Chat"

[project]
name = "pet-shop"                  # part of every ONCE key (20); without it, the name of the root folder

[needs]
default = []                       # tags every line gets

[executors]
order = ["local"]                  # executor instances, first match wins

[executors.local]                  # an instance: a name, a type, the tags it offers
type = "local"
offers = ["network:internal"]

[store]
url = "file://.runs"               # where runs are kept; another scheme needs a store package (18)
cache = ".runs"                    # the local folder of a store that is no folder (16)
binding = "storage"                # the driver binding whose settings the store gets (18)

[ci]
together = []                      # lines that share a job of a CI (21)

[sources.s3]                       # files named s3://… (19): whose settings the plugin gets
binding = "archive"                # default: the binding named like the scheme

[steps.classify]                   # change a step's placement or limits without code
timeout = "2m"

[inputs.env]                       # run inputs read from non-secret environment variables
event   = "CI_PIPELINE_SOURCE"
project = "CI_PROJECT_PATH"
mr_iid  = "CI_MERGE_REQUEST_IID"

[services.echo]                    # what SERVE [echo] in BACKGROUND starts (17)
use = "my_package.servers:Echo"
requires = []                      # the tags that place its job
ready_timeout = "120 s"            # how long a line waits for it; other keys are its settings

[tracing]                          # where the spans of a run go (17); without this table nowhere
use = "file"                       # an installed tracer; other keys are its settings
max_capture_bytes = 65536          # the most that is kept of a request, and of an answer

[config]                           # read in flows as {config.…}; typed by config/schema.py (docs/17)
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

The example uses the sample package's contracts and fixtures. The core ships no real drivers. Configuration durations accept both `m` and `min`. A fake binding needs `contract`. A driver's `env` table maps its variable names to source names.

A key that no code reads is a problem (`C002`), so a setting in the wrong place is not lost. A driver binding takes `use`, `contract`, `env`, `options` and `extends`. A setting of the driver itself, such as `endpoint_url`, goes in `config/drivers/<binding>.yaml` ([17](17-settings-and-services.md)).

Executor tags accepted by `local` are not enforced; `skein plan` reports this. An instance can set `store` (`"direct"`, the default, or `"sync"`), `project` (`"mounted"`, `"image"` or `"snapshot"`) and a table `secrets`: [16](16-placement.md#2-executor-instances) says what they mean and which pairs cannot work. `[store] url` takes `file://` and the scheme of every installed store package; another scheme is a problem that names the missing package. `[steps.<name>]` can set `needs`, `default_needs`, `timeout` and a `retry` table.

The `retry` table accepts `attempts`, `delay`, `backoff`, `max_delay`, `retry_on` and `unsafe_ok`. Retry reasons are `failed`, `error`, `timeout` or `crashed`, not outcome codes; an error of a driver, whatever its kind, is an `error`.

### Environment precedence

| Wins | Source | Example |
|---|---|---|
| 1st | the shell's environment | CI variables such as `GITLAB_TOKEN` |
| 2nd | the file passed with `--env` | `.env` on a laptop |
| 3rd | `[env]` in `skein.toml` | `GITLAB_URL` |

A relative `--env` path is resolved from the current directory. A missing file is an error.

### Run input precedence

Explicit inputs (`--input` in the CLI or `inputs=` in the API) override `[inputs.env]`. For `run` and `step`, `--input k=v` gives text; `--input k=@file` reads text and removes one trailing newline. `--input k=run://last/<flow>/<name>` takes what an earlier run returned ([09](09-data-and-context.md#results-of-an-earlier-run)). `plan --input k=v` accepts JSON values, falling back to text. An input that names a file may point anywhere the user can read; a relative path starts at the project root. A missing or unreadable file is `P037` ([09](09-data-and-context.md#file-values)).

## CLI

```console
skein run <flow|folder> [--input k=v] [--input k=@file] [--env .env]
                           [--driver name=fake:fixtures.yaml] [--wait block|exit]
                           [--dry-run] [--sample N] [--max-parallel N] [--no-cache] [--rehash] [--strict] [--all] [--json]
                           [--to <stop>] [--pause]  # stop after a line, or after every line (21)
                           [--export <dir>]  # copy the returned values of a passed run
                           [--on <instance> [--wait]]  # the engine as a job; --wait alone follows it (16)
                           [--ci-sections off|github|gitlab|auto]  # fold the output of each line in a CI log
skein resume <run-id|last> [--rerun-interrupted] [--force] [--env .env] [--wait block|exit]
                           [--to <stop>] [--pause]
                           [--on <instance> [--wait]]  # the engine that goes on is a job (16)
skein resume --paused [--env .env] [--wait block|exit] # check every paused run once by default
skein part start <flow> [--to <stop>] [--input k=v] [--env .env] [--dotenv <file>]  # a run in parts (21)
skein part next <run-id|last> [--to <stop>] [--env .env] [--dotenv <file>]  # the next job of it
skein part end <run-id|last> [--env .env] [--dotenv <file>]  # its exit status
skein part list <flow> [--env .env] [--json]  # the parts of a flow; runs nothing
skein rerun <run-id|last> --from <stop> [--to <stop>] [--pause] [--no-cache] [--env .env]
                           [--wait block|exit]  # a new run that reuses an old one up to a line (21)
skein show [<run-id|last>] [<stop>] [--pass N] [--log] [--json]  # what a run did, or one line (21)
skein export <run-id|last> <dir> [--include <list>] [--archive] [--force]  # copy what a run left behind
skein plan <flow> [--input k=v] [--env .env] [--lock] [--json] # print the plan; runs nothing
skein check [folder] [--text <flow>] [--env .env] [--strict] [--json] # parse and plan every flow
skein scope [--text] <flow> <line>[:<column>] [--env .env] [--json] # the names a reference may use there
skein uses [project] [--env .env] [--strict]  # what the flows use, as JSON; runs nothing
skein step "<line>" [--input k=v] [--input k=@file] [--env .env] # run one step alone
skein list steps|drivers|kinds|executors [--json]   # drivers: the bound ones and the installed contracts (skein.drivers)
skein describe "<line or step name>"   # with the whole docstring
skein migrate flow [project]       # FEATURE: to FLOW:, features/ to flows/ (Flow files)
skein migrate extension [project]  # rename *.feature to *.skein (Flow files)
skein migrate with [project]       # WITH driver = binding to WITH [binding] (Flow files)
skein migrate requires [project]   # tag lines to REQUIRES lines (Flow files)
skein catalog [--format md|json]   # every step in use, for people and AI agents
skein once list [--flow <name>] [--lost] [--json] # the records of ONCE: hash, key, state, run, time
skein once done <hash|key part> [--yes]           # say that a thing was done, so that no later run does it
skein once forget <hash|key part> [--yes]         # remove records, so that a later run does the thing again
skein cache clear                  # remove <runs>/.cache/, the result cache
skein runs [--status paused]       # list runs in the run store, also those of other computers
skein runs --status submitted      # runs whose engine is a job that has not begun (16)
skein runs --status running        # find runs whose engine has not finished
skein config [address] [--env .env] [--json]   # every setting of a binding or service, its value and its source
skein config <binding> --probe [--json]    # try a driver binding with real calls
skein lint <folder>... [--json]          # check a package against the interface (18)
skein docs <folder>... --out <dir> [--check]   # write, or check, the wiki pages of a package (18)
skein                                    # what to do first; exit 2
skein --help                             # every command, with one sentence each
skein --version                          # skein 0.11.3 (interface 1)
skein <command> … --root <folder>        # name the project of any command above but lint and docs
skein <command> … --color auto|always|never     # when to show colour (The look of the output)
skein <command> ...                      # a command of a command package (skein.commands, 21)
```

The CLI finds the nearest ancestor containing `skein.toml`, starting from the flow or folder, or from the current directory for commands without a path. **The project is found from the path as given**: links are not followed, so a test root whose `flows/` is a link to the real one uses its own `skein.toml` and `config/`. `--root <folder>` names the project root and is used as it is; a folder without `skein.toml` is an error (exit 2). A folder requires `run --all`. `--driver name=use` replaces a configured binding's `use` for that run; an unknown name is an error.

`resume` uses exit mode unless `--wait block` is given. Unknown, finished or locked runs return exit status 2. `--force` permits a changed plan. `--rerun-interrupted` runs an interrupted attempt of a step that is not safe again; without it, that attempt fails with reason `interrupted`. Ctrl-C cancels the active job and returns exit status 1 with reason `interrupted`, without writing `run.finished`.

A **stop** is a line number or a key ([21](21-run-controls.md#stops)); one that names no line is `P033`, one that names a line the engine does not execute is `P034`, both exit 2 before anything runs. `--to` and `--pause` cannot be used with `--all`. `run --pause` in a terminal asks after every line (Enter: the next line, `c`: continue, `s`: `skein show` of the line, `q`: quit, resume later); without a terminal it exits 3 after one line. `rerun --from` refuses a line before the cut that changed since the old run with `P035`. `show` and `resume` take `last`, the newest run in the run store.

`check` does not require run input values. A secret setting without a value ([17](17-settings-and-services.md#when-they-are-resolved-and-how-they-reach-the-driver)) a step file that imports another (`R009`) and a step that sends a schema it does not declare (`R010`) are warnings on stderr of `check` and `plan`, not problems. `plan --lock` writes only valid plans; `check` compares existing lock entries. `runs --status` accepts `running`, `passed`, `failed`, `skipped` or `paused`.

`skein.lock` is TOML with a table per flow path and a key per line number: `{ step = "<id>", hash = "<pattern hash>" }`. The hash covers the keyword and pattern. Writing one flow keeps the other entries. The API uses project-relative flow paths when possible.

`run --max-parallel N` sets the most jobs at the same time for this run, also after a `skein resume`, instead of `[skein] max_parallel`. It has an effect only where the flow says `IN PARALLEL` ([20](20-language.md#sub-lines-of-per)); `1` runs one job after another. The console writes the [branch](03-execution.md#branches) after a line or a step that is not in the main one: `line 6: THEN work {x} [2:3]` is line 6 in the third pass of line 2.

`run --sample N` applies `SAMPLE N` to every `PER` line that has no `SAMPLE` of its own ([04](04-flow-language.md#outlines)); the plan records it, so a sampled run has its own plan hash and `resume` keeps the sample. `run --no-cache` turns the result cache off for one run ([05](05-steps.md#the-result-cache)); `run --rehash` reads every input file of a cached step again; `skein cache clear` removes `<runs>/.cache/`, which `skein runs` never lists. `run --dry-run` executes only read-only steps, skips `WAIT` lines and uses `dry_outputs` for skipped lines. Problem `P028` reports missing or mistyped dry outputs, one per line. Only read-only watchers run; skipped lines run no hooks. Resume keeps the run's dry-run mode.

`step` reads only `input` and `config`; each other reference gives `P029`. It writes its one-line flow to `<runs>/.steps/step-<hash of the line>.skein`, so the run can be inspected and resumed.

### The look of the output

Every command writes through one module, `skein.look`. A command package uses it too, so all commands look the same. No other module of the core has an escape code or asks whether an output is a terminal.

**Who reads.** In a terminal the output is made for a person: the state stands first, the columns stand under each other, and a text that does not fit goes on under its own column. Only a value of less weight is cut, with `…`, such as what a step does in `skein list steps`. A sentence, a key and the name of a flow are never cut. `skein show` has up to 200 letters of each value that a line returned, and `skein show <run> <line>` has all of it. An output that is not a terminal (a pipe, a file, a CI job) has plain lines for a program that reads them, and nothing in it is cut.

In a terminal a command that found nothing says so (`There are no runs yet.`, `ok  no problems`); a program gets no line, as before. A path is written from the current folder, a time in the time of this computer, and in every list as `25 Dec 03:05`, with the year when it is not this one. `show`, `resume`, `rerun`, `export`, `part` and `runs summary` also take the end of a run id, such as `101502-a3f1`, when one run has it; else they name the ones that fit. Between two groups of lines is one empty line. Numbers and times end at the same place. The values of `skein config` are of mixed types, so its numbers stand left, as its texts do. In a terminal of less than 60 columns each record of a table such as that of `skein runs` or `skein plan` stands alone: the state and the name first, the other values below them, and an empty line before the next one. `skein config` cuts no value: one without room stands below its name. A row of a run has its state, the number of its line and its time there, and the sentence stands below them. A text and a time end at column 80 at most, also in a wider terminal.

A command to copy is never dim or cut. Every view names it in one form: what it is for, dim and in lower case, and the command behind it, as in `see it with: skein show 20261224-202031-fe18`. The one to run next is the last one. A command that does not fit behind these words stands alone on the next line. When it does not fit in the column of the text, it begins at the first column. When it does not fit there either, it goes on before an option, behind a `\` that a shell reads.

A command of `skein` to copy is written as the person can run it. Under `uv run` it begins with `uv run`. `--root` is repeated when it was given, or when the project was found from the path of the flow and is not that of the current folder; `once` takes it before `list`, `done` and `forget`. `--env` is repeated when the next command takes it. A command of a package keeps its own options. `skein.look.command(text)` gives this form, and `Screen.next` and `Screen.command` use it. A job of a CI and JSON keep the plain words.

**Bold, dim and colour.** Bold marks what matters, dim the rest. Only six words have a colour, and nothing else has one. The colours are the named ones of the terminal, so they follow a light or a dark scheme.

| What | How it looks |
|---|---|
| a heading, the name of a flow, a place in a file | bold |
| the word of a result, such as `passed   4 lines in 3.5 s` | bold in its colour |
| the head of a table, a second line, the code of a problem, a time | dim |
| `ok`, `passed` | green |
| `waiting`, `paused`, `warning` | yellow |
| `failed` | red |
| `missing`, `interrupted`, `changed`, `extra` | bold |
| `skipped`, `kept` | dim |
| `settled`: the line failed, and its `OTHERWISE` settled it. Only the column of states says so; the journal, JSON and plain lines say `otherwise` | as it is |
| `once`: the line was done by an earlier run, and its record gave the values | as it is |

Text of others, such as the error of a server or the name of a file, is shown without its control characters: it cannot move the cursor, erase a line, begin a line of its own or set the title of the window.

There is no colour in these cases, unless `--color always` is given:

- the output is not a terminal;
- the variable `NO_COLOR` is set, or `TERM` is `dumb`;
- `--json` is given; the JSON itself never has colour;
- the variable `CI` is set, and the job does not say with `FORCE_COLOR=1` that it can show colour.

**A failure** has three lines on the error stream: what happened, with its place and its code; why; what to do now.

```text
flows/greet.skein:3:3: input name was not given (P012)
  A line of the flow reads this input.
  Run it with --input name=<value>.
```

In a terminal a person reads what to do before the reason, and the reason is dim. When a command to run next ends the text, it stands last. The word `failed` is bold when no result follows. After two problems of a flow or more comes their number. A path is short when that is shorter from the current folder, a missing file is said once, and no failure begins with `skein:`. A missing input gives the command that was given, with its inputs: `run it with: skein run flows/greet.skein --input name=<value>`. A value that was given may be a secret, so each given input is written as `name=<value>`; `name=@file` stays whole.

```text
failed   broken/words.skein:3:3  P002
         no THEN step matches 'the letter for ann is written'
         Closest patterns:
           the letter to {name} is written
           the total of {count} orders is made
           the parcel to {name} is sent
         Each step line is the sentence of one step.

failed   broken/words.skein:5:3  D001
         ...

failed   2 problems in 1 file
```

When a run has failed, its failure stands below the result and begins with the place, without the word `failed`. A mistake in the arguments, a problem of a plan, a fault that `skein lint` finds and an error of the worker all look like this. A warning too; in a terminal its first word is `warning` and not `failed`. The output itself has no failures, so a program can read it alone; with `2>&1` it gets both, in the order in which they were written.

**A run** in a terminal shows what is done, what goes on now and what waits. A line that has ended stays, with its time and with what the step said. The lines that run or wait stand below it and are written over.

```text
flows/orders.skein  2 scenarios, 4 lines

ok       line  3  the orders of {input.file}                               0.2 s
         read 3 orders
ok       line  5  the total of {orders.count} orders is made               0.2 s
running  line  9  RUN a letter for each customer [Write letters]
ok       line 14    the letter to {name} is written  Write letters 1       0.3 s
running  line 14    the letter to {name} is written  Write letters 2
```

The passes of a `RUN` line stand below it, two columns further in. `Write letters 2` is the second pass of the scenario; the name is dim. A time ends at the last column, and at column 80 in a wider terminal; at least three columns before the times are free. The line of `skein step` has no number, as nobody saw a file with it. The heading and the result count the same: each line of the flow once, also when it ran for three names. A line that an earlier run has done is `kept`.

At the end, after an empty line, stands how the run ended. Its word is bold, so a person sees it first. Below it stand what the run returned and the command that shows it. The command to run next, such as `skein resume`, stands last.

A line that waits stays below an empty line, with the time at which it gives up. A line of a step that says the same as the one before it stands once. An error that `OTHERWISE` settled is one dim line below its row, and the result has their number: `passed   1 line in 0.7 s, 1 settled by OTHERWISE`.

Every command that did something ends with a result whose word is bold: `ok       4 changes`, `ok       no problems in ../sample`. `skein show` has the same rows, the same count and the same words as the run. `skein catalog` and `skein describe` write Markdown only where the output is not a terminal. In a terminal the catalog has a rule under the name of each kind, and names the codes, the drivers and `safe` of a step only where they are not the usual ones; `skein describe` has them all. A help has its commands in groups, one line of usage and one column of texts. A word that is no command gets the names that are near, if there are any.

Where the output is not a terminal, each change is a line of its own. A program can read these:

| Line | When |
|---|---|
| `line 5: THEN the total is made` | the line starts |
| `total \| 3 orders` | the step with the name `total` says something |
| `line 5: ok in 0.4 s` | the step or the `RUN` line has ended: `ok`, `failed`, `skipped`, `otherwise` (its `OTHERWISE` settled it), `cached` or `once` (`ONCE` gave the result of an earlier run) |
| `waiting at line 7; continue: skein resume <run>` | the run waits, exit status 3 |
| `Run passed (exit status 0)` and the lines under it | the run has ended or is paused |

A failed run then has its failure in three lines on the error stream, with the command that runs the flow again from that line.

In a command package:

```python
from skein import look

screen = look.out()
rows = [[look.Cell.state("ok"), "greet", "0.4 s"], [look.Cell.state("waiting"), "approve", ""]]
for line in look.table(screen, rows, heads=("state", "flow", "time")):
    screen.write(line)
look.say("ok", "1 letter was written")
look.failure("no such shop", "The name is not in shops.toml.", "Add it, or correct the name.")
```

### Runs from a script

`skein run <flow> --json` writes everything for people to stderr, and one JSON object to stdout when the run ends:

| Key | Value |
|---|---|
| `run_id`, `folder` | the run and its folder; null when nothing ran |
| `feature` | the path of the flow, relative to the project |
| `status`, `exit_status` | as below |
| `returns` | what the first scenario returned, by name; a file or folder as its path |
| `totals` | the driver calls, errors by kind, retries and tokens of the run ([08](08-drivers.md#call-records)) |
| `failure` | `reason` and `message` of a failed run, else null |
| `settled` | the failed lines that their `OTHERWISE` settled ([below](#settled-failures)); an empty list when there is none |
| `problems` | the plan problems of a flow that did not run, with `code`, `message`, `file` and `line` |

With `--all` the object has `exit_status` and `runs`, a list of these objects. A command refused before a flow is planned, such as `--sample 0`, writes no object and exits 2.

`skein runs summary <run-id|last>…` prints one row per run: flow, status, exit status, time, calls, errors, tokens and failed passes. `--flow <path>` takes every run of one flow, `--status` only those with a status, and `--json` prints the rows as JSON.

### `skein export`

`skein export <run-id|last> <dir>` copies what a run left behind into a folder. It reads the run's folder and never writes to it. `--include` takes one or more of these parts, separated by commas, or `all`; the default is `returns`:

| Part | What | Where |
|---|---|---|
| `returns` | what the first scenario returned | a file as `<name><suffix>`, with the name of its `RETURN … AS [name]`, or `result` for a value without a name; a folder or a list of files as the folder `<name>/`; the other values together in `returns.json` |
| `outputs` | the files of every line | `outputs/<line>-<key or step>/`, with a folder per execution when the line ran more than once |
| `logs` | the run log and the logs of each step | `logs/` |
| `journal`, `plan` | the journal and the plan | `journal.jsonl`, `plan.json` |

`--archive` writes the same files as `<dir>/<run id>.tar.gz`. A folder that is not empty, or an archive that exists, is refused with exit status 2 unless `--force` is given; `--force` writes over files of the same name and removes nothing.

`skein run … --export <dir>` exports `returns` when the run passes (exit status 0 or 5). The folder is checked before the run starts. It works on one flow, not with `--all` or `--dry-run`.

### CI sections

`skein run` can put what it prints for each line into a section that the job's page folds. `--ci-sections auto`, the default, chooses `github` when `GITHUB_ACTIONS=true`, `gitlab` when `GITLAB_CI=true`, and `off` otherwise. The header of a section is `line <n> · ` and the first 60 characters of the line's text.

| Mode | Before the line | After the line |
|---|---|---|
| `github` | `::group::<header>` | `::endgroup::` |
| `gitlab` | `section_start:<unix time>:skein_line_<n>[collapsed=true]` and the header | `section_end:<unix time>:skein_line_<n>` |

Sections do not nest: a section ends when the next line starts, so the lines that a `RUN` line calls follow its section. In `gitlab`, a line that runs again has the name `skein_line_<n>_<k>` for its `k`-th time, because GitLab needs a name of its own for each section. Only the CLI prints these marks; the run log and the API do not change.

### Exit statuses

| Status | Meaning |
|---|---|
| 0 | passed, or skipped by the `START` step |
| 1 | failed |
| 2 | invalid: a syntax error or a plan problem; nothing ran |
| 3 | paused on a `WAIT` line, or by a stop (`--to`, `--pause`); resume later |
| 4 | internal error in Skein itself, or the run store failed ([16](16-placement.md)) |
| 5 | passed with problems: at least one pass of an outline failed, within what `ALLOW … FAILURES` allows or under a `RUN` line whose failure was routed; with `--strict`, also a line that passed after a driver call failed ([08](08-drivers.md#call-records)) |

`run.json` of a run with failed passes has `failed_passes`, their number, and the summary prints it with the path of `rejected.jsonl`.

#### Settled failures

A failure that an [`OTHERWISE`](20-language.md#otherwise-what-is-done-instead) settled does not change the exit status, also not with `--strict`. So that it does not look like no failure, the summary of `skein run` ends with `warning: OTHERWISE settled 2 failed lines` (in a terminal the result says `2 settled by OTHERWISE`). When a gate had refused some of them, both say how many, because nothing was tried there. `run.json`, `Run.settled` and `--json` have the list `settled`:

| Key | Value |
|---|---|
| `flow`, `line` | the path of the flow and the number of the line that failed |
| `key` | the name of the line, or of its step |
| `level` | whose `OTHERWISE` took the failure: `line`, `run line` (the call failed) or `scenario` (the one at its end) |
| `reason`, `message` | the first failure of the line |
| `step` | the step that ran instead |
| `status` | `otherwise`: the step passed; `skipped`: it said that nothing has to be done |
| `count` | how often this happened, such as in the passes of an outline |

`run.json` has the list only when something was settled.

With `--all`, the status is the most severe one of the flows' statuses, in the order 0, 5, 3, 1, 2, 4. In GitLab CI, a job that may pause or pass with problems shows a warning instead of a failure with:

```yaml
allow_failure:
  exit_codes: [3, 5]
```

### Problem codes

Every problem has a code; all of them are listed in [20](20-language.md#problem-codes).

### `skein once`

`skein once list` prints each record of [`ONCE`](20-language.md#once-do-a-thing-once-over-all-runs) in the run store: the first 12 characters of the hash, the key, the state, the run and the time. `--flow` takes the name of a flow, `--json` prints the whole records. The state is one of three:

| State | Meaning |
|---|---|
| `done` | The thing was done. No later run does it again. |
| `started` | A job works on it now, or was killed while it did. |
| `lost` | The job ended, and nobody knows whether the thing happened ([20](20-language.md#a-lost-answer)). In the JSON such a record is `started` and has `"lost": true`. |

`--lost` lists only the lost ones.

`skein once done` says that the things its argument names were done, so that no later run does them. It is for a lost answer when you know that the thing happened. Nobody has the outputs, so a later run skips the line: a line that reads them needs a `?`. A record that is `done` already stays as it is. So does one that only says `started`, while its run has not ended: a job may be at work on it. When you know that its job is gone, name it by the start of its hash. The argument and `--yes` are as below.

`skein once forget` removes the records that its argument names. The argument is the start of a hash (6 characters or more), one whole part of the key (the value, the name of the line or scenario, the flow or the project), or the whole key with ` / ` between its parts. One part of a key names only records of this project, also when others use the same run store; the command says on the error stream how many of theirs it left. A hash or a whole key names a record of any project. Without `--yes` it prints what it would remove and removes nothing. When no record matches, the exit status is 2.

Forget a record when the thing should happen again, or when a line failed with `interrupted` and you know that it did not happen.

### Flow files

A flow file has the extension `.skein`. A folder is searched for `*.skein`; a file with another extension is refused with exit status 2.

`skein migrate flow [project]` changes a project from before 0.6.0. It prints each change:

- The header `FEATURE:` of every flow file becomes `FLOW:`, also in the `gherkin` blocks of `.md` files and in the strings of `.py` files.
- `features` under `[skein]` becomes `flows`. A folder with the name `features/` is renamed to `flows/`; a folder with another name keeps it.
- The paths `features/…` in `skein.lock`, in documents, in scripts and in settings follow. A path is changed only when it names the folder itself or something in it. Data and results (such as `.csv`, `.json` and `.txt`) are not touched.
- When a folder `flows/` exists too, nothing is changed and the exit status is 2.

`skein migrate extension [project]` changes a project from before 0.4.0. The two commands work in either order. It prints each change:

- Every `*.feature` in the flows folder is renamed: with `git mv` when git tracks the file, else directly.
- In the project's own text files (such as `README.md`, scripts, a `Makefile`, CI files, `skein.lock`) the names of these files and `*.feature` get the new extension. In Python files only strings and comments change.
- When a `.skein` file with the same name exists, nothing is changed and the exit status is 2.
- In a migrated project there is nothing to do, and the exit status is 0.

`skein migrate with [project]` and `skein migrate requires [project]` change a project from before 0.7.0. They work in either order, on flow files, on the code blocks of `.md` files and on the strings of `.py` files, and print each file they change. Data and results are not touched.

- `with`: the line `WITH <driver> = <binding>` becomes `WITH [<binding>]`. When a step has two drivers of one contract, the new line does not say which one gets the binding. Such a line is not changed but reported with the name of the step, which needs a [`using` sentence](05-steps.md#two-drivers-of-one-contract). So are two `WITH` lines under a step that the project does not have, unless their bindings have different contracts.
- `requires`: the tag lines above `FLOW:`, a scenario or a step line become one `REQUIRES` line under it, with `AND` between the tags. A tag line above anything else, such as a `RUN` line, is reported and not changed.
- The new lines have no free text. Add it: `REQUIRES a graphics card [gpu]` tells the reader why.
- The exit status is 2 when something is reported, else 0. Both may run twice.
- A run that was paused before the migration has another plan: `skein resume` needs `--force`.

A run made before keeps the old path in its `run.json`. `skein resume` finds the flow under its new name and says so; `rerun`, `runs summary --flow` and `run://` find such runs too.

### Problems as JSON

`skein check --json` and `skein plan --json` print one object and nothing else on stdout. The exit statuses stay the same.

```json
{
  "ok": false,
  "problems": [
    {
      "code": "D008",
      "severity": "error",
      "message": "{config.y} is not a key of [config] in skein.toml",
      "hint": "Add the key to [config], or mark the reference with ?.",
      "file": "/project/flows/f.skein",
      "line": 2, "column": 3, "end_line": 2, "end_column": 22
    }
  ]
}
```

`severity` is `error` or `warning`; `ok` is false when there is an error. Lines and columns count from 1. The range starts where the problem was found and ends after the last character of that line, so `end_column` is the column behind it. A problem without a place has `null` in these fields.

### The scope at a line

`skein scope <flow> <line>[:<column>] --json`, and `Skein.scope_at(flow, line, column)`, tell an editor what can be written at a position:

| Field | Content |
|---|---|
| `names` | each line whose outputs can be read there: `name` as a reference writes it, `line`, `outputs` with their types, `always`: false when only some paths produce it, so it needs `?`, and `codes`: the codes its step names, when it names some |
| `loop_variables` | the `PER` variables, with `fields` when the list is a file or a value in `[config]`; else `null` |
| `inputs` | the names of `{input.…}` that the flow uses |
| `needs` | the inputs of the scenario, from its `NEEDS` line: each is read as `{<name>}` |
| `config` | the keys of `{config.…}` with their types; from `config/schema.py` when there is one |
| `scenarios` | the scenarios for `RUN`, `GO to` and `AFTER`, and whether each is an outline |
| `stops` | the lines that `--to` accepts: number and key |
| `partial_from` | the line of the first syntax error, or `null`. That line and those after it are not read. |

A position on a line, or on a line that continues it, is before that line. On an empty line, a column further in than the line above still continues it.

On an `OTHERWISE` line, `names` has also `failure`, with `step`, `reason` and `message` ([20](20-language.md#otherwise-what-is-done-instead)). At the end of a scenario the names of its own lines have `always: false` there: any of these lines may be the one that failed.

### A text that is not saved

An editor asks about a flow before it is saved. With `--text`, the text of one flow comes from the input, as UTF-8, and not from its file:

```text
skein check --text <flow> [folder] [--json]           # the whole project, with this text for <flow>
skein scope --text <flow> <line>[:<column>] [--json]  # the names at a position of this text
```

Everything else is as if the text were saved at `<flow>`: the other flows, the paths, `RUN`, the settings. The file need not exist. `<flow>` must be a `.skein` path inside the project, else the command refuses it with exit status 2. `check` also checks `<flow>` when the folder does not hold it. A text that is not UTF-8 is a flow that cannot be read (`P005`).

In Python: `Skein.check(text=(flow, text))` and `Skein.scope_at(flow, line, column, text=text)`. Both raise `ValueError` for a path that cannot be a flow of the project.

### What a project uses

`skein uses [project]` prints one JSON document: what the flows of the project use. It reads the plan of every flow and runs no step. A library that keeps projects reads this document and does not have to read the flow language.

```json
{ "v": 1,
  "flows": ["flows/review.skein"],
  "drivers": ["gitlab", "model"],
  "secrets": ["GITLAB_TOKEN", "SKEIN_DRIVERS__MODEL__API_KEY"],
  "hosts": [{"host": "gitlab.example.com", "from": "flows/review.skein:14"}],
  "settings": ["drivers.gitlab.base_url", "gitlab_host", "model"],
  "contracts": [{"name": "skein_drivers_gitlab.generated:GitLab", "values": ["review.post"]}],
  "unknown": [{"what": "host", "of": "http", "from": "flows/fetch.skein:9", "why": "built from an input"}] }
```

| Key | Holds |
|---|---|
| `flows` | The flows that were read, as paths from the project root. |
| `drivers` | The bindings of `skein.toml` that a line uses. |
| `secrets` | The names of the variables that hold a secret which a run reads: those of the steps and the driver contracts, the secret settings of the bindings, of the project, of the services, the run store and the tracer. Never a value. |
| `hosts` | Each host that is written in a flow, in lower case and without a port, with the flow and the line. |
| `settings` | What is read by name: a key of the project's settings (`{config.gitlab_host}` gives `gitlab_host`), and the address of a driver's setting that names a host (`drivers.gitlab.base_url`). A host that is written as a setting is listed here, under the name of the setting, and is not unknown. |
| `contracts` | The contract of each binding that a line uses, by its own name, and the literal values that the lines give to the parameters the contract lists. |
| `unknown` | What cannot be known before a run, with its place and the reason. `what` is `host` or `value`; `of` is the binding for a host and the contract for a value. |

- **Nothing is guessed and nothing is left out.** A host or a value that a flow builds while it runs is in `unknown`: `built from an input`, `built from the result of a line`, `built from a row`, `built while the flow runs`. A parameter that the line does not give is `the step gives it to the driver`. A driver whose contract does not name its host parameters gives one entry, at the first line that uses it: `the driver does not say`.
- A driver says which of its parameters name a host, and which values are listed ([08](08-drivers.md#what-a-project-uses)). A host is read from a line when the step has a parameter with the same name as that parameter of a capability the step calls.
- A text with references gives a host when the host stands before the first reference: `https://api.example.com/items/{input.id}`. When the host is exactly one setting, `https://{config.gitlab_host}/api`, the setting is listed.
- Every list is sorted and the keys keep this order, so the same project gives the same bytes. The document holds no value of a setting.
- Exit status 0, also with entries in `unknown`. `--strict` makes any of them an error: the document is still printed, and the status is 2. A flow that cannot be read, or a project with a problem of its own, gives the problems and no document, with status 2.
- The document has a JSON schema: `src/skein/planner/uses.schema.json`. `v` changes when a reader of version 1 could no longer read it.

### Where each step is

`skein list steps --json` gives each step `file` and `line`: the start of its function or class, its decorators included. A decorator that keeps the function (`functools.wraps`) is followed to it. `file` is relative to the project, or absolute for an installed package. Both are `null` when they cannot be known.

### What the catalog shows

For each step: keyword, pattern, description, parameters with types and descriptions, outputs with types, codes with names, drivers and capabilities, whether it is safe, examples. `skein catalog --format md > STEPS.md` gives an AI agent everything it needs to write a flow, and an unknown line in `skein check` prints the three closest patterns.

The catalog groups steps by kind (start, task, wait, watch), then by name. In Markdown, a step without examples shows its keyword, in capitals, and pattern; a step that takes a data table says so, and the rules of its parameters and outputs are shown. `describe` accepts a step name, id or line. For a line it shows references as written, literals as `the value <json>` and templates as `the text "<text>"`. It plans the line in a temporary folder.

## Python API

```python
from skein import Skein

sk = Skein(root=".", env_file=".env")

plan = sk.plan("flows/route-new-mr.skein", inputs={"repo": "pet-shop", "mr_iid": 42})
plan.problems            # () when valid; the result is a PlanResult
plan.required_inputs     # ("repo", "mr_iid", "event", "project")

run = sk.run("flows/route-new-mr.skein", inputs={"repo": "pet-shop", "mr_iid": 42})
run.status               # "passed" | "failed" | "skipped" | "paused" | "invalid"
run.exit_status          # 0..5
run.path                 # ("Main", "Ask for approval", "Assign reviewers"), for high risk
run.outputs("classify")  # {"risk": "high", "reason": "..."}; the argument is a key (04)
run.executions           # line executions; attempts and hooks are separate lists
run.dir                  # absolute Path to .runs/<run-id>, or None for an invalid plan
run.failure              # Failure, or None
run.reason               # why the START step skipped the run, or None
run.settled              # the failed lines that an OTHERWISE settled, a list of dicts
run.explain()            # status, path, failure and the failing attempt's log

sk.resume(run.id)
run = sk.run("flows/route-new-mr.skein", stop=Stop.to(8))  # from skein.model.controls
run.stopped              # {"line": 8, "key": "classify", "by": "to"}, or None
sk.resume(run.id, stop=Stop.pause())
sk.rerun(run.id, "14")   # a new run from line 14 (docs/21); also stop=, cache=, console=
sk.show(run.id, "classify").text()   # Shown; .json() for the same data
sk.resolve_stop("classify", flow="flows/route-new-mr.skein")   # (8, "classify") or a Problem
sk.scope_at("flows/route-new-mr.skein", 8)   # what a reference may read at line 8
sk.parts("flows/route-new-mr.skein")   # Parts: one for each job of a CI, .whole and .problems (21)
sk.triggers()            # {"deploy/skein.crontab": "…"}, with .refused, .accepted, .starts and .problems (docs/18)
sk.export(run.id, "out", include=("returns",), archive=False, force=False)  # the files written, as paths
sk.catalog()             # the same data as `skein catalog --format json`
sk.uses()                # ProjectUses: .document as `skein uses` prints it, or .problems
sk.describe("classify")  # Description with step, bindings, problems and markdown()
sk.step("THEN score the check tests")
sk.list_runs(status="running")
```

`Skein(..., runs=...)` replaces the configured runs folder. `run(..., executor=...)` accepts an executor object or type name and replaces every configured instance for that run. `driver_objects=` supplies objects by binding name and selects `inline` when no executor is given. `run(..., dry_run=True)` starts a dry run; `run(..., sample=n)` samples every `PER` that has no `SAMPLE` of its own; `run(..., cache=False)` turns the result cache off (`None`, the default, takes `[skein] cache`; `skein.testing.run_flow` passes `cache=False` unless asked); `sk.clear_cache()` removes the cache.

The API prints nothing by default. Pass `console=Console()` from `skein.storage.logs` to `run`, `resume` or `step` for logs and the summary. `resume(..., force=True, rerun_interrupted=True)` exposes the CLI overrides; set `Skein(..., wait="block")` to block on resume.

Resume reads inputs from `run.started` in the journal. CLI resume reloads `skein.toml`; the API uses the configuration loaded when the `Skein` instance was created.

`sk.once_records(flow=None)` gives the records of `ONCE` as dictionaries, the oldest first, and `sk.forget_once("ann hello", dry_run=False)` removes those it names and gives them back. `sk.done_once("ann hello", dry_run=False)` sets those it names to `done` and gives back the ones it changed. `sk.once_of_others("ann hello")` is the number of records of other projects that both leave.

`skein.cli` only parses arguments, calls this API and maps `run.exit_status` to the process exit.

### Command packages

A package adds a command to `skein` by registering an object in the entry point group `skein.commands`; the entry point's name is the command's name, and the object follows `skein.sdk.Command` (`help`, `arguments(parser)`, `run(args) -> int`). The CLI loads the group when it builds the parser for a subcommand or for `--help` (not for `--version`) and lists the added commands after the built-in ones. A built-in name, a name two packages register, an entry point that fails to load and an object that is not a `Command` are not added, with one warning per name on stderr. An exception from `run` is exit 4 with the traceback on stderr. See [21](21-run-controls.md#command-packages-skeincommands).

## What a run leaves behind

```text
.runs/<run-id>/                    run id: 20261205-101502-a3f1
├── run.json                       id, flow, status, exit_status, path, timings, metrics, dry_run, failure, log, controls; inputs_changed when an input changed
├── inputs.json                    the inputs as they were at the start, with their hashes (docs/09)
├── plan.json                      every line with its step id, bindings and line_hash; the plan hash
├── journal.jsonl                  append-only; the source for resume
├── lock                           process id, present while the engine holds the run lock
├── skein.log                      the core log
├── context/
│   ├── root.json                  latest snapshot of each frame
│   └── root.4.2.json
├── steps/
│   └── 0003-classify/             execution number and reference name
│       ├── attempt-1/             job.json, result.json, step.log, step.jsonl, calls.jsonl
│       ├── attempt-2/
│       ├── on_failure/            job.json, result.json, step.log, step.jsonl
│       ├── cleanup/
│       └── files/                 File outputs of this execution
├── services/
│   └── small/                     one folder for each service of the run
│       ├── service.json           its state, address and number of restarts
│       └── 1/                     its job: job.json, address.json, binding.json, step.log, files/
├── tracing.json                   only with a tracer: how far the spans were sent (docs/17)
├── spans.jsonl                    only with the tracer `file`: the spans
└── driver-state/
    └── model/
```

`WAIT` jobs use `begin-<n>/` and `check-<n>/` instead of `attempt-<n>/`. Watchers store their frozen context in `steps/<NNNN>-<watcher>/run_view.json`; they do not appear in `Run.executions`. A resumed attempt runs in `<folder>-r<n>` beside its first folder, with the same job id.

`run.json` starts with status `running` and `exit_status: null`; the final write replaces it. A skipped run adds `reason`. A run whose first scenario ends with `RETURN` adds `returned`: the value of each name (`value` without a name). A paused run adds `waiting` (line, step, text, deadline, next_check) and ends with `run.paused`, not `run.finished`; a run paused by a stop adds `stopped` (line, key, `by`) instead. Every run records `controls` (`{"to": <line or null>, "pause": <bool>}`, those of the last engine session). A rerun records `rerun_of` (`{"run": <old id>, "from": {"line": <n>, "key": <key or null>}}`). `plan.json` stores `line_hash` for every line: a hash of the keyword, the text with its continuation lines, the step id and the bindings; the plan hash does not include it. A run made before 0.3.0 has none of these and resumes as before. Outputs live in context snapshots, not in `run.json`. Driver-store keys are hashed into file names.

Each job's `step.jsonl` holds the structured records of its step and drivers. The engine copies them, with its own records, into the **run log**, one JSONL file per run at `<log dir>/<flow>/<run-id>.jsonl` in the project (`logs/` by default, see [17](17-settings-and-services.md#the-log-service)); `run.json` names it in `log`.

The console prints each step log line with the reference name in front when the job ends. For a person, the frames of a Python traceback are one line: the file, the line and the function of the last frame in the project. The exception behind them is shown too, unless the line about the failed try says it. Secrets are masked everywhere ([10](10-security.md)).
