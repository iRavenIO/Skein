# Skein

Skein runs AI and data pipelines written as plain-language feature files.

A **feature** is one workflow made of named **scenarios**. A step line starts with a keyword in capitals (`START`, `GIVEN`, `WHEN`, `THEN`, `WAIT`, `WATCH`) that says how it runs; the places the engine reads are marked (`{…}` for a value, `[…]` for a name). The rest matches a **step definition**: a decorated Python function or a class that declares what it needs (drivers, environment, inputs) and what it returns (typed outputs and outcome codes). Control lines (`RUN`, `GO`, `RETURN`, `FAIL`) jump to or call scenarios; an outline (`SCENARIO OUTLINE` … `PER [x] IN {source}`) runs once per item of a list, a list file or a byte file. Steps may take data tables, declare validation rules and cache their results. The engine checks the whole workflow before anything runs, then drives it line by line and records the run.

```gherkin
FEATURE: Route new merge requests

  BACKGROUND:
    WATCH the budget before each step
    ON [failed]
      GO to [Report the failure]

  SCENARIO: Main
    START a merge request is opened in {input.repo}
    THEN collect the changed files of {input.mr_iid}
    AND classify the risk of {collect.diff} as low, medium, high
      ON [high_risk]
        GO to [Ask for approval]
    GO to [Assign reviewers]

  SCENARIO: Ask for approval
    WAIT for approval from {config.owners.lead}
      TIMEOUT 2 h
    GO to [Assign reviewers]

  SCENARIO: Assign reviewers
    THEN assign 2 reviewers from {config.gitlab.group}
    AND comment {classify.reason} on {input.mr_iid}

  SCENARIO: Report the failure
    THEN notify the channel {config.team.channel} about {run.failure.step}
```

```console
$ skein check features/                 # parse and plan everything; runs nothing
$ skein run features/route-new-mr.feature --input repo=pet-shop --input mr_iid=42
```

## Why

Agentic pipelines need a fixed, inspectable skeleton around steps whose results are not fixed: classify, judge, fix, ask a person. Skein gives that skeleton three properties:

- **Checked before it runs.** Unknown lines, missing drivers, missing environment variables, unreachable data and unbounded loops are plan problems. A plan problem means nothing ran.
- **Declared, not discovered.** Every step states the capabilities it calls, the variables it may read, the outputs it returns and the codes it can end with. People and AI agents read the same catalog (`skein list steps`).
- **Recorded.** Every run leaves a journal, the context after each step, every attempt's job and result, and masked logs.

## The three ideas

| Idea | Question it answers | V1 |
|---|---|---|
| **Kind** | When and how does a line run? Chosen by the line's keyword. | start (`START`), task (`GIVEN`, `WHEN`, `THEN`), wait (`WAIT`), watch (`WATCH`), scenario (`RUN`, `GO`, `RETURN`, `FAIL`) |
| **Executor** | Where does its code run? Chosen by tags: a line says what it needs, an executor instance says what it offers. | a local subprocess; in-process for tests |
| **Driver** | How does it reach the outside world? | declared capabilities, bound in `skein.toml` |

```mermaid
flowchart LR
    F["features/*.feature"] --> L["Language<br/>text to model"]
    T["skein.toml, .env"] --> P
    L --> P["Planner<br/>match, bind, check"]
    R["Registry<br/>steps, drivers, kinds, executors"] --> P
    P -->|"Plan"| E["Engine<br/>the run loop"]
    E --> K["Kinds"]
    K --> X["Executor"]
    X --> W["Worker<br/>job.json to result.json"]
    W --> D["Drivers"]
    E --> S[".runs/RUN-ID/<br/>journal, context, logs"]
```

## Quickstart

Skein is not on PyPI yet. In a virtual environment, run `pip install .` in a clone of this repository, then `cd examples/quickstart`.

The project has three files. `skein.toml` names the step folder:

```toml
[use]
steps = ["steps/"]
```

`steps/hello.py` defines one step:

```python
from skein import Result, then


@then("greet {name}", outputs={"greeting": str})
def greet(ctx, name):
    """Say hello to someone."""
    ctx.log.info("greeting %s", name)
    return Result(0, outputs={"greeting": f"Hello, {name}!"})
```

`features/hello.feature` uses it:

```gherkin
FEATURE: Hello
  SCENARIO: Main
    THEN greet {input.name}
```

Check the project, run the feature, and look at the step's result in the run folder:

```console
skein check
skein run features/hello.feature --input name=Ada
ls .runs/*/
cat .runs/*/steps/0001-greet/attempt-1/result.json
```
## Trying a feature one part at a time

With a paid model behind every line, running the whole feature again after a change to its last line wastes time and money. Four commands help ([docs/21](docs/21-run-controls.md)). A stop is a line number of the feature or a key (`kind`, `triage_ticket.kind`).

```console
skein run features/triage.feature --to kind     # run until line [kind] has run, then pause (exit 3)
skein resume last                               # go on from there
skein run features/triage.feature --pause       # one line at a time: Enter, c(ontinue), s(how), q(uit)
skein rerun last --from 14                      # a new run: reuse the old one up to line 14, run from there
skein show last                                 # what the run did, one row per line
skein show last kind --log                      # everything about one line: attempts, outputs, step.log
```

`rerun --from` refuses with `P035` when a line before line 14 changed since the old run: its old result would be wrong.

## Documentation

| File | Contents |
|---|---|
| [01 Concepts](docs/01-concepts.md) | every term, defined once |
| [02 Architecture](docs/02-architecture.md) | modules, layers, the import rule |
| [03 Execution](docs/03-execution.md) | one run from the command to the exit status; failure, wait, resume |
| [04 Feature language](docs/04-feature-language.md) | syntax, references, rules, plan checks |
| [05 Steps](docs/05-steps.md) | writing a step: fields, hooks, results, retry |
| [06 Kinds](docs/06-kinds.md) | keywords, base classes, the five kinds and their interface |
| [07 Executors](docs/07-executors.md) | the step job, the worker, local and inline executors |
| [08 Drivers](docs/08-drivers.md) | contracts, implementations, fakes, binding |
| [09 Data and context](docs/09-data-and-context.md) | the run context, frames, the journal |
| [10 Security](docs/10-security.md) | secrets, untrusted data, what V1 does not enforce |
| [11 Configuration, CLI, API](docs/11-config-cli-api.md) | `skein.toml`, commands, exit statuses, run folder |
| [12 Testing](docs/12-testing.md) | `skein.testing` and the test matrix |
| [13 Project structure](docs/13-project-structure.md) | the repository tree, file by file |
| [14 Roadmap](docs/14-roadmap.md) | phases and the build order of phase 1 |
| [15 Failure modes](docs/15-failure-modes.md) | what happens when each part breaks |
| [16 Placement](docs/16-placement.md) | tags, executor instances, the run store; how Docker, Temporal, Argo and Airflow fit |
| [17 Settings and services](docs/17-settings-and-services.md) | typed driver settings, the log service, `skein config` |
| [18 Interface and packages](docs/18-interface-and-packages.md) | the interface number, `skein lint`, `skein docs` |
| [19 Large sources](docs/19-large-sources.md) | outlines over large files, `Rows`, `Slice`, `Chunk` |
| [20 The language of 0.2.1](docs/20-language-0.2.1.md) | the record of the change to the language of 0.2.1, and how to migrate |
| [Decisions](docs/DECISIONS.md) | every problem of the first design and how this one removes it |
| [Tasks](tasks/README.md) | the step-by-step plan to build V1; coding agents start at [AGENTS.md](AGENTS.md) |

## Settings and the run log

A driver declares typed settings that Skein reads from `config/drivers/<binding>.yaml`, then the environment, then the defaults, and `skein config` shows where each value came from ([17](docs/17-settings-and-services.md)).
Every run also writes one structured JSONL log, `logs/<feature>/<run-id>.jsonl`, where each record says which step and driver it came from ([17](docs/17-settings-and-services.md#the-log-service)).

## Status

Version 0.3.0 adds run controls (`run --to`, `run --pause`, `rerun --from`, `show`) and command packages (`skein.commands`); 0.2.0 added driver settings, the run log, the interface number, `skein lint` and `skein docs`. V1 is implemented: the CLI and Python API, five kinds, local and inline executors, planning, journals, resume, dry run and test helpers. The sample package in [`examples/skein_sample/`](examples/skein_sample/) runs on fake drivers. Real drivers, a server and sandboxing remain outside this local proof of concept. See the [roadmap](docs/14-roadmap.md) and [`tasks/`](tasks/README.md) for scope and progress.

## License

Apache License 2.0. Skein, its step packages and its driver packages are all open source. See [LICENSE](LICENSE).
