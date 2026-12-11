# 12 · Testing

## skein.testing

Shipped with the library, generic, and free of any real system:

| Tool | What it does |
|---|---|
| `run_feature(path, inputs, drivers=…, sample=None, cache=False)` | Plans and runs a feature on the `inline` executor in a temporary runs folder. Returns the run. `Run.outputs(key)` takes the key of a line: its name in the root scope, `<scenario>.<name>` elsewhere ([04](04-feature-language.md#names-and-references)). |
| `fake(Contract, answers=… \| from_yaml=…)` | Builds an implementation of any driver contract that answers from a script and records calls. |
| `contract_suite(Contract, make)` | One test class that every implementation of a contract must pass, the real one and the fake. |
| `plan_feature(path, inputs)` | Plans only; returns the problems. |
| `driver_for_test(cls, root, settings=…, environ=…)` | Builds a driver implementation outside a run with its settings and services set, for unit tests of a driver package ([17](17-settings-and-services.md#testing)). |
| pytest plugin | Loaded through the `pytest11` entry point. `skein_project` returns a function that copies a project without `.runs`, `__pycache__` or `.git` into the test's temporary folder. |

Use `assert run.status == "passed", run.explain()` for failures with the run's path and the failing attempt's log. `contract_suite` calls capabilities with sample values from their parameter annotations and checks return types one level into containers.

`run_feature` accepts `root=`, `dry_run=` and `settings=` (setting values as if they were in YAML files); the `Run` it returns has `log`, the records of the run log. Its temporary runs folder stays after the call so a test can inspect it; delete that folder when finished. `plan_feature` also accepts `root=`.

On the command line, `--driver gitlab=fake:fixtures/gitlab.yaml` gives the same fake to a real run on the local executor. A fake keeps each `$sequence` position in its driver store so it continues across jobs.

## A test

```python
from skein.testing import run_feature, fake
from skein_sample.drivers import GitLab, Model, Chat


def test_high_risk_asks_for_approval():
    gitlab = fake(GitLab, from_yaml="fixtures/gitlab.yaml")
    model = fake(Model, answers={"classify": {"label": "high", "reason": "touches payments", "tokens": 120}})
    chat = fake(Chat, answers={"ask_approval": "request-1", "approval_state": "approved"})

    run = run_feature(
        "features/route-new-mr.feature",
        inputs={"repo": "pet-shop", "mr_iid": 42, "event": "merge_request_event", "project": "pet-shop"},
        drivers={"gitlab": gitlab, "model": model, "chat": chat},
    )

    assert run.status == "passed", run.explain()
    assert run.path == ("Main", "Ask for approval", "Assign reviewers")
    assert run.outputs("classify")["risk"] == "high"
    assert ("post_note", {"mr": 42, "text": "touches payments"}) in gitlab.calls
```

## Three levels

```mermaid
flowchart LR
    U["Unit tests<br/>tests/unit/MODULE/<br/>one module, no processes"] --> F["Feature tests<br/>tests/features/<br/>whole runs, inline executor, fakes"]
    F --> S["Smoke tests<br/>tests/smoke/<br/>the real CLI, local executor, subprocesses"]
```

Smoke tests exist because the inline executor does not exercise environment isolation, timeouts by signal, or crash handling.

`tests/conftest.py` replaces retry sleeps and records their delays. Crash tests in rows 27 and 28 kill the engine and the worker's process group, as a machine crash would. Killing only the engine leaves the worker alive, so resume waits for it.

## What phase 1 builds

The core, the five kinds, both executors, the journal, and a sample package `skein_sample` with driver contracts (`GitLab`, `Model`, `Chat`), steps and features, all running on fakes:

| Keyword | Sample step patterns |
|---|---|
| `Start` | a merge request is opened in {repo} |
| `Then` | collect the changed files of {mr:int}; classify the risk of {diff:file} as {levels:list}; list the checks in {f:file}; score the check {check}; sum {values:json}; fix the failing checks; judge the fix with the rubric; assign {n:int} reviewers from {group}; comment {text} on {mr:int}; notify the channel {channel} about {text}; post the checklist on {mr:int} (with a data table) |
| `Wait` | {d:duration}; until {f} exists; for approval from {user} |
| `Watch` | every step; the budget before each step |

Sample features: route new merge requests, readiness score, fix loop, wait demo, failure demo.

The sample assignment targets merge request 42 with generated reviewers. Fix requests a scripted patch with an empty check list; judge uses sample fix text and the doc-string rubric. These steps do not read hidden run context.

## The test matrix

Every row is one feature test unless marked (smoke).

### Flow

| # | Case | Setup | Expected |
|---|---|---|---|
| 1 | happy path | route MRs, low risk | passed; path Main, Assign reviewers |
| 2 | route on a code | route MRs, high risk | path goes through Ask for approval |
| 3 | route on an output | readiness, total under 60 | path goes to Fix |
| 4 | first route wins | two routes match | the upper one is taken |
| 5 | capped loop passes | judge accepts on pass 2 | passed after 2 passes |
| 6 | capped loop runs out | judge never accepts | line fails with `loop_cap` after 3 jumps; failed |
| 7 | call returns | `RUN [S]`, S jumps to T, T ends | control continues after the `RUN` line |
| 8 | once per item | readiness with 3 checks | 3 passes in order; `results` is `[8, 5, 9]` |
| 9 | a pass fails | pass 2 fails, `STOP ON FAILURE` | pass 3 does not run; the line fails |
| 10 | a failed pass is recorded | pass 2 fails | 3 passes; `results` has a `None` entry; `failed` is 1; `rejected.jsonl` has its record |
| 11 | same step twice | two lines, one with `AS` | both outputs readable |
| 12 | not matched | the `START` step returns skip | skipped; exit 0; nothing else ran |

### Failure

| # | Case | Setup | Expected |
|---|---|---|---|
| 13 | retry on error | a safe step raises once | retried; passed |
| 14 | no retry when not safe | Comment raises | 1 attempt; `on_failure`, `cleanup`; global handler; failed |
| 15 | no retry on `Result.fail` | a safe step returns fail | 1 attempt |
| 16 | timeout (smoke) | a step sleeps past its timeout | killed; `cleanup` still runs; reason `timeout` |
| 17 | worker crash (smoke) | a step calls `os._exit(9)` | reason `crashed`; retried if safe |
| 18 | local handler | `ON [failed]` and its `GO` under the line | recovery scenario runs; passed |
| 19 | global handler | no local handler | handler runs once; failed; exit 1 |
| 20 | handler fails | the handler's own step fails | the run ends failed; no loop |
| 21 | gate says no | budget used up | the step does not run; reason `vetoed`; no hooks |
| 22 | hook fails | `cleanup` raises | logged; the result is unchanged |
| 23 | bad output | a step returns a wrong type | failure with reason `error` |
| 51 | error that is not retryable | a safe step's driver raises `DriverError(retryable=False)` | 1 attempt; failure path |
| 52 | oversized output | a step returns 2 MiB of text | reason `error`; the hint names `File`; not retried |
| 53 | async watcher fails | `WATCH every step` raises | logged; the run passes |
| 54 | gate fails | the budget gate raises every time | retried, then the line is vetoed; failure path |
| 57 | a kind raises | a kind's `execute` is patched to raise | the line fails with reason `error`; the handler runs; exit 1, not 4 |

### Waiting and resume

| # | Case | Setup | Expected |
|---|---|---|---|
| 24 | wait, block mode | wait 2 s | countdown; passed |
| 25 | wait times out | a file that never comes, deadline 3 s | reason `timeout`; failed |
| 26 | wait, exit mode | approval not given | exit 3; `resume` after approval continues; passed |
| 27 | resume after a crash, safe | kill the engine during a safe step (smoke) | the step runs again; passed |
| 28 | resume after a crash, not safe | kill the engine during Comment (smoke) | reason `interrupted`; failure path; Comment ran once |
| 29 | resume with a changed feature | edit the feature, then resume | refused without `--force` |
| 55 | resume finds a finished job | remove the last `attempt.finished` from the journal of a step that is not safe | `result.json` is used; the step does not run again; passed |
| 56 | two engines | `resume` while another engine holds the lock | refused; exit 2 |

### Planning

| # | Case | Expected |
|---|---|---|
| 30 | unknown line | exit 2; the three closest patterns of that keyword are shown |
| 31 | two patterns in one source | exit 2 |
| 32 | local step shadows a package step | the local step runs |
| 33 | installed but unused package with a clashing pattern | no effect |
| 34 | missing driver binding, missing capability, missing env, no executor for a tag | exit 2 each; all reported together |
| 35 | reference never produced | exit 2 |
| 36 | reference produced on some paths, no `?` | exit 2; with `?` it plans |
| 37 | duplicate reference name; reserved name | exit 2 |
| 38 | jump back without a cap | exit 2 |
| 50 | a scenario that calls itself through `Run`, directly or through another | exit 2 |
| 58 | placement: two executor instances; a step with `needs`; a project default tag; a `[steps.<name>]` table that replaces a step's tags | each line is planned on the expected instance; `skein plan` prints it |
| 39 | retry on a step that is not safe | exit 2 |
| 40 | step without a description | exit 2 |
| 48 | a line without a keyword; `Watch` in a scenario; `And` as a first line | exit 2 |
| 49 | the same sentence as a `Then` step and a `Wait` step | each keyword finds its own step |

### Safety

| # | Case | Expected |
|---|---|---|
| 41 | secret in a log | masked in the console and in `step.log` |
| 42 | secret in an output | masked in `result.json` and the context; a warning |
| 43 | undeclared capability | calling it raises inside the step |
| 44 | undeclared env (smoke) | the variable is not in the subprocess |
| 45 | output with braces and keywords | passed on as text; the next line is unchanged |
| 59 | a job is self-contained | copy only a finished job's `job.json` and its `inputs` to an empty store and run the worker there: the same result |
| 46 | dry run | steps with changing capabilities are skipped and listed; path is computed from `dry_outputs` |
| 47 | dry run without `dry_outputs` | exit 2 before anything runs |

### Large sources

See [19](19-large-sources.md).

| # | Case | Expected |
|---|---|---|
| 60 | an outline over Rows passes slices and holds no rows | 2 500 rows in batches of 1 000: three `Slice` passes, the last of 500 rows; ten million rows use no more engine memory than ten |
| 61 | an outline over a File passes chunks | 150 MB in chunks of 64 MB: three `Chunk` passes, the last of 22 MB; the first `call` record carries the size and `mtime_ns` |
| 62 | a byte source is cloned where free and checked otherwise | with a clone, a change of the original is not read; without one, the chunks name the original with its size and `mtime_ns`, for the check on every read (the `files` driver makes it) |
| 63 | results of an outline are capped | passes of 300 KiB with `max_output_bytes` of 1 MiB fail the line at pass 4 with `error` |

### Settings and the run log

See [17](17-settings-and-services.md).

| # | Case | Expected |
|---|---|---|
| 64 | settings resolve from file, environment, default | a driver with a required setting, an optional one and a secret: the file wins over the environment, the environment over the default; the secret comes only from the environment; `skein config` shows each source |
| 65 | every record of the run log has every base field | a feature of several lines: each record, core, step and driver, has all the base fields of [17](17-settings-and-services.md#records); the ids are unique; the step and driver records carry the line, scenario and frame |

### The language of 0.2.1

See [20](20-language-0.2.1.md) and [04](04-feature-language.md). Each row is a test in `tests/features/test_v021_matrix.py`.

| # | Case | Expected |
|---|---|---|
| 66 | root lines | the run starts at the first root line; `path` starts with `(root)` |
| 67 | continuation | a step sentence over three lines matches its pattern |
| 68 | `ON` with `[!name]` and `[name = value]` | the first route that holds is taken |
| 69 | outline over a CSV input | one pass per row; `{x.column}` reaches the step |
| 70 | a failed pass | the next pass runs; `failed` is 1; `rejected`, written by a job, has its record |
| 71 | scopes | the same `AS` name in two scenarios; `{scenario.name.output}` reads the other one |
| 72 | data table | the step receives one dict per row |
| 73 | rules | a broken output rule fails the line and commits nothing |
| 74 | cache | the second run does not call the step and has the same outputs |
| 75 | `SAMPLE` | the same items on every run |
