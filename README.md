<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/iRavenIO/Skein/main/docs/logo/skein-white.svg">
  <img src="https://raw.githubusercontent.com/iRavenIO/Skein/main/docs/logo/skein-ink.svg" alt="Skein" width="168">
</picture>

# Skein

Skein is a Python library that turns plain sentences into an AI workflow with models, tools and people in it, waits for days if it must, and goes on where it stopped.

```skein
FLOW: Hello
  SCENARIO: Main
    THEN greet {input.name}
```

```text
$ skein run flows/hello.skein --input name=Ada
flows/hello.skein  1 scenario, 1 line

ok       line 3  greet {input.name}  Main                                  0.2 s
         greeting Ada

passed   1 line in 0.3 s
         see it with: skein show 20261224-202031-fe18
```

You write the work as a flow, a text file with one step to a line, and Skein runs it. It is free, under the Apache License 2.0, and runs on macOS and Linux with Python 3.11 or later.

## Quickstart

You need Python 3.11 or later. In a virtual environment, run `pip install skein-core`. Get the example with `git clone https://github.com/iRavenIO/Skein`, then `cd Skein/examples/quickstart`.

The project has three files. The flow above is `flows/hello.skein`. `skein.toml` names the step folder:

```toml
[use]
steps = ["steps/"]
```

`steps/hello.py` defines the step that the line `THEN greet {input.name}` runs:

```python
from skein import Result, then


@then("greet {name}", outputs={"greeting": str})
def greet(ctx, name):
    """Say hello to someone."""
    ctx.log.info("greeting %s", name)
    return Result(0, outputs={"greeting": f"Hello, {name}!"})
```

Check the project, run the flow, and look at the step's result in the run folder:

```console
skein check
skein run flows/hello.skein --input name=Ada
ls .runs/*/
cat .runs/*/steps/0001-greet/attempt-1/result.json
```

## Next

| Repository | What it gives |
|---|---|
| [skein-tools](https://github.com/iRavenIO/skein-tools) | start a project with `skein init` |
| [skein-drivers](https://github.com/iRavenIO/skein-drivers) | drivers for real services |
| [skein-steps](https://github.com/iRavenIO/skein-steps) | steps that are ready to use |
| [skein-editor](https://github.com/iRavenIO/skein-editor) | help for `.skein` files in an editor |
| [skein-platform](https://github.com/iRavenIO/skein-platform) | stores and executors elsewhere |

Short answers to common problems are in [the questions of the wiki](https://github.com/iRavenIO/Skein/blob/main/wiki/Questions.md).

To have `skein init` anywhere, install the command once:

```console
uv tool install skein-core --with skein-tools
```

## What a flow can say

A **flow** is one workflow made of named **scenarios**. Each line is one of these:

| Line | What it does |
|---|---|
| A step line: `START`, `GIVEN`, `WHEN`, `THEN`, `WAIT`, `WATCH` | Runs a **step**: a Python function or class that says what it needs and what it returns. The words after the keyword find the step. |
| A control line: `RUN`, `GO`, `RETURN`, `FAIL` | Calls a scenario, jumps to one, or ends one. |
| An outline: `SCENARIO OUTLINE` with `PER [x] IN {source}` | Runs a scenario once for each item of a list or of a file. |
| `OTHERWISE` under a line or at the end of a scenario | Says [what is done instead](https://github.com/iRavenIO/Skein/blob/main/docs/20-language.md#otherwise-what-is-done-instead) when it fails, in the same run. |

The engine reads only the keywords and the marked places: `{…}` is a value, `[…]` is a name. This flow asks a person before a risky change goes on:

```skein
FLOW: Route new merge requests

  BACKGROUND:
    WATCH the budget before each step
    ON the run has [failed]
      GO and tell the team [Report the failure]

  SCENARIO: Main
    START a merge request is opened in {input.repo}
    THEN collect the changed files of {input.mr_iid}
    AND classify the risk of {collect.diff} as low, medium, high
      ON a change with a [high_risk]
        GO to a person [Ask for approval]
    GO and find reviewers [Assign reviewers]

  SCENARIO: Ask for approval
    WAIT for approval from {config.owners.lead}
      TIMEOUT 2 h
    GO and find reviewers [Assign reviewers]

  SCENARIO: Assign reviewers
    THEN assign 2 reviewers from {config.gitlab.group}
    AND comment {classify.reason} on {input.mr_iid}

  SCENARIO: Report the failure
    THEN notify the channel {config.team.channel} about {run.failure.step}
```

It runs on fake drivers in [`examples/skein_sample/`](https://github.com/iRavenIO/Skein/blob/main/examples/skein_sample/README.md). The other [examples](https://github.com/iRavenIO/Skein/blob/main/examples/README.md) show a store that several computers share, a server beside a flow, and a daily flow.

## Why

A pipeline that classifies, judges, fixes or asks a person has steps whose results are not fixed. The order around them must be. Skein gives that order three properties:

- **Checked before it runs.** Unknown lines, missing drivers, missing environment variables, unreachable data and unbounded loops are plan problems. A plan problem means nothing ran.
- **Declared, not discovered.** Every step states the capabilities it calls, the variables it may read, the outputs it returns and the codes it can end with. People and programs read the same catalog (`skein list steps`).
- **Recorded.** Every run leaves a journal, the context after each step, every attempt's job and result, and masked logs.

## The three ideas

| Idea | Question it answers | What there is |
|---|---|---|
| **Kind** | When and how does a line run? Chosen by the line's keyword. | start (`START`), task (`GIVEN`, `WHEN`, `THEN`), wait (`WAIT`), watch (`WATCH`), scenario (`RUN`, `GO`, `RETURN`, `FAIL`) |
| **Executor** | Where does its code run? Chosen by tags: a line says what it needs, an executor instance says what it offers. | a local subprocess; in-process for tests; others in packages |
| **Driver** | How does it reach the outside world? | declared capabilities, bound in `skein.toml` |

```mermaid
flowchart LR
    F["flows/*.skein"] --> L["Language<br/>text to model"]
    T["skein.toml, .env"] --> P
    L --> P["Planner<br/>match, bind, check"]
    R["Registry<br/>steps, drivers, kinds, executors"] --> P
    P -->|"Plan"| E["Engine<br/>the run loop"]
    E --> K["Kinds"]
    K --> X["Executor"]
    X --> W["Worker<br/>job.json to result.json"]
    W --> D["Drivers"]
    E --> S[".runs/RUN-ID/<br/>journal, context, logs"]
    class E main
    classDef main fill:#FF8A5C,stroke:#C4481A,color:#0C2029,stroke-width:2px
```

## Trying a flow one part at a time

With a paid model behind every line, running the whole flow again after a change to its last line wastes time and money. These commands help ([docs/21](https://github.com/iRavenIO/Skein/blob/main/docs/21-run-controls.md)). A stop is a line number of the flow or a key (`kind`, `triage_ticket.kind`).

```console
skein run flows/triage.skein --to kind     # run until line [kind] has run, then pause (exit 3)
skein resume last                          # go on from there
skein run flows/triage.skein --pause       # one line at a time: Enter, c(ontinue), s(how), q(uit)
skein rerun last --from 14                 # a new run: reuse the old one up to line 14, run from there
skein show last                            # what the run did, one row per line
skein show last kind --log                 # everything about one line: attempts, outputs, step.log
skein part start flows/triage.skein --to kind   # one part of a run for each CI job
```

A CI can run one flow in several jobs ([a run in parts](https://github.com/iRavenIO/Skein/blob/main/docs/21-run-controls.md#a-run-in-parts-skein-part)).

`rerun --from` refuses with `P035` when a line before line 14 changed since the old run: its old result would be wrong.

## Settings and the run log

A driver declares typed settings that Skein reads from `config/drivers/<binding>.yaml`, then the environment, then the defaults, and `skein config` shows where each value came from ([17](https://github.com/iRavenIO/Skein/blob/main/docs/17-settings-and-services.md)).
Every run also writes one structured JSONL log, `logs/<flow>/<run-id>.jsonl`, where each record says which step and driver it came from ([17](https://github.com/iRavenIO/Skein/blob/main/docs/17-settings-and-services.md#the-log-service)).

## Documentation

| File | Contents |
|---|---|
| [01 Concepts](https://github.com/iRavenIO/Skein/blob/main/docs/01-concepts.md) | every term, defined once |
| [05 Steps](https://github.com/iRavenIO/Skein/blob/main/docs/05-steps.md) | writing a step: fields, hooks, results, retry |
| [11 Configuration, CLI, API](https://github.com/iRavenIO/Skein/blob/main/docs/11-config-cli-api.md) | `skein.toml`, commands, exit statuses, run folder |
| [20 The flow language](https://github.com/iRavenIO/Skein/blob/main/docs/20-language.md) | the specification: every keyword, sub-line, mark, reference and problem code |
| [21 Run controls](https://github.com/iRavenIO/Skein/blob/main/docs/21-run-controls.md) | stops, `rerun`, `show`, command packages |

[All documents](https://github.com/iRavenIO/Skein/blob/main/docs/README.md) are listed in `docs/`.

## Test

```console
uv sync
make check
```

`make check` runs the linter, the type checks and every test except the speed test, which `make speed` runs. It needs no network.

## Status

The newest version is 0.11.2, with interface 1: a package of steps, drivers, executors or stores says that it is made for it ([what to change](https://github.com/iRavenIO/Skein/blob/main/docs/18-interface-and-packages.md#from-interface-0-to-1)). What each version brought is in the [changelog](https://github.com/iRavenIO/Skein/blob/main/CHANGELOG.md).

This repository has the engine, the command line, the Python API, the local and the inline executor, and test helpers. Drivers for real services, more steps and other executors are packages of their own. The [roadmap](https://github.com/iRavenIO/Skein/blob/main/docs/14-roadmap.md) says what is not built yet.

## License

Apache License 2.0. See [LICENSE](https://github.com/iRavenIO/Skein/blob/main/LICENSE).

The iRaven raven mark was drawn for iRaven. © iRaven. It is not covered by the Apache licence of the code.
