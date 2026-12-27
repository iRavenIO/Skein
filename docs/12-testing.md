# 12 · Testing

## skein.testing

Shipped with the library, generic, and free of any real system:

| Tool | What it does |
|---|---|
| `run_flow(path, inputs, drivers=…, sample=None, cache=False)` | Plans and runs a flow on the `inline` executor in a temporary runs folder. Returns the run. `Run.outputs(key)` takes the key of a line: its name in the root scope, `<scenario>.<name>` elsewhere ([04](04-flow-language.md#names-and-references)). |
| `run_step(step, params, drivers, failure=…)` | Runs one step without a flow and gives its `Result`, also with a failure that is made up ([below](#a-step-without-a-flow)). |
| `fake(Contract, answers=… \| from_yaml=…)` | Builds an implementation of any driver contract that answers from a script and records calls. |
| `contract_suite(Contract, make, samples=None)` | One test class that every implementation of a contract must pass, the real one and the fake. |
| `parts_conformance(flow, inputs, root)` | Proves that a run in parts is the same run ([below](#a-run-in-parts)). |
| `plan_flow(path, inputs)` | Plans only; returns the problems. |
| `driver_for_test(cls, root, settings=…, environ=…)` | Builds a driver implementation outside a run with its settings and services set, for unit tests of a driver package ([17](17-settings-and-services.md#testing)). |
| pytest plugin | Loaded through the `pytest11` entry point. `skein_project` returns a function that copies a project without `.runs`, `__pycache__` or `.git` into the test's temporary folder. |
| A remote store | `skein.testing.MemoryStore` is the store of `memory://<name>`: it keeps the objects in the memory of the process. `MemoryStore.root(url)` gives them (`objects`), with switches: `fail_next_put` (true, or a part of the key), `delay` (seconds) and `conditional`. With `SKEIN_TEST_STORE=memory://suite` in the environment, the pytest plugin gives every run of a suite such a store, and its runs folder becomes the local side. |
| `store_contract(make_root)` | A test class that every run store must pass ([18](18-interface-and-packages.md#store-packages)). |
| `executor_contract(make_executor, …)` | A test class that every executor must pass ([07](07-executors.md#executor-packages)). |
| `service_contract(make_service, ready_s=60)` | A test class that every service must pass ([17](17-settings-and-services.md#services-of-a-run)). `make_service` gives a service with its `config` set and a port that nothing else uses. |
| `tracer_contract(make_tracer, settings=…, broken=…)` | A test class that every tracer must pass ([18](18-interface-and-packages.md#tracer-packages)). `settings` are the values of its `Config` with which it can send, `broken` values with which it cannot. |
| `trigger_contract(make_trigger, starts=…)` | A test class that every trigger writer must pass ([18](18-interface-and-packages.md#trigger-packages)). `starts` are `START` lines that it accepts. |
| `EchoService` | A small HTTP service with the switches `slow_s`, `never_ready` and `fail`, and the driver `skein.testing.services:EchoClient` with `say`, `who` and `end`, which makes the service die. |
| Jobs elsewhere | `skein.testing.RemoteTestExecutor`, type `remote-test`: its workers share only the run store with the engine. With `SKEIN_TEST_EXECUTOR=remote-test` beside `SKEIN_TEST_STORE=memory://suite`, the pytest plugin runs the jobs of a suite this way. |

Use `assert run.status == "passed", run.explain()` for failures with the run's path and the failing attempt's log. `contract_suite` calls capabilities with sample values from their parameter annotations and checks return types one level into containers. For a contract whose `precheck` refuses such values, `samples={"structured": {"schema": {...}}}` gives the values of some parameters; it may also be the path of a fixture with a `samples:` mapping, which `skein lint` (`L024`) reads as well.

`run_flow` accepts `root=`, `dry_run=` and `settings=` (setting values as if they were in YAML files); the `Run` it returns has `log`, the records of the run log. Its temporary runs folder stays after the call so a test can inspect it; delete that folder when finished. `plan_flow` also accepts `root=`.

With `SKEIN_TEST_EXECUTOR`, these keep their executors: a run with driver objects or with an executor object, which live in the process of the test, and a test with the mark `@pytest.mark.own_executor`. The mark is for tests about the result cache, which a worker with access `sync` does not have, about files that jobs share, and tests that patch code or the clock in their own process. After each run, the files of the run are brought into its local folder, so that a test can read them.

On the command line, `--driver gitlab=fake:fixtures/gitlab.yaml` gives the same fake to a real run on the local executor. A fake keeps each `$sequence` position in its driver store so it continues across jobs.

## A test

```python
from skein.testing import run_flow, fake
from skein_sample.drivers import GitLab, Model, Chat


def test_high_risk_asks_for_approval():
    gitlab = fake(GitLab, from_yaml="fixtures/gitlab.yaml")
    model = fake(Model, answers={"classify": {"label": "high", "reason": "touches payments", "tokens": 120}})
    chat = fake(Chat, answers={"ask_approval": "request-1", "approval_state": "approved"})

    run = run_flow(
        "flows/route-new-mr.skein",
        inputs={"repo": "pet-shop", "mr_iid": 42, "event": "merge_request_event", "project": "pet-shop"},
        drivers={"gitlab": gitlab, "model": model, "chat": chat},
    )

    assert run.status == "passed", run.explain()
    assert run.path == ("Main", "Ask for approval", "Assign reviewers")
    assert run.outputs("classify")["risk"] == "high"
    assert ("post_note", {"mr": 42, "text": "touches payments"}) in gitlab.calls
```

## A step without a flow

`run_step` runs the main method of a step for `GIVEN`, `WHEN`, `THEN` or `OTHERWISE` once, as a worker does. It is the way to test what a step under `OTHERWISE` does with a failure, without a line that fails:

```python
from skein.testing import run_step

from steps.answers import standard_answer


def test_the_standard_answer() -> None:
    lost = {"reason": "interrupted", "unknown": True, "attempts": 3}
    result = run_step(standard_answer, {"label": "login"}, failure=lost)
    assert result.outputs["sure"] is False


def test_a_label_without_an_answer() -> None:
    result = run_step(standard_answer, {"label": "other"})
    assert result.skipped and result.message == "no standard answer for other"
```

| Argument | Meaning |
|---|---|
| `step` | the step: what `@then` or `@otherwise` made, or a class |
| `params` | the value of each parameter by name, `table` and `text` included |
| `drivers` | an object for each driver that the step declares, such as a `fake`; an optional driver may be left out |
| `failure` | what `ctx.failure` says: any of `step` (else `line`), `reason` (else `failed`), `message`, `unknown` and `attempts`. An `@otherwise` step always has one; any other step has none unless it is given |
| `environ` | the environment variables that the step declares; the variables of the process are not used |
| `root` | the project folder, else the current folder |

The outputs, their types and their rules are checked as in a run, and an error becomes a result with code 1 and a reason. A file that the step gives back is a `File` that the test can read. A wrong call, such as a missing parameter or driver, is a `ValueError`. There are no further attempts, no hooks and no result cache.

## A run in parts

`parts_conformance(flow, inputs, root)` runs a flow of the project `root` whole, and then with `skein part`: each part is a new process in a new folder, to which only `.runs` is carried. Each run has a store of its own, whatever `[store] url` says. It raises `AssertionError` when the two runs differ in the context, the outputs of a line or their files, the order of the passes, the status or a record of `ONCE`. Times, ids and paths are not compared. It answers with the number of jobs. Both runs call the real steps and drivers, so use fakes.

```python
from skein.testing import parts_conformance


def test_the_flow_can_be_split() -> None:
    assert parts_conformance("flows/release.skein", {"version": "1.2.0"}, root=".") > 1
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

The core, the five kinds, both executors, the journal, and a sample package `skein_sample` with driver contracts (`GitLab`, `Model`, `Chat`), steps and flows, all running on fakes:

| Keyword | Sample step patterns |
|---|---|
| `Start` | a merge request is opened in {repo} |
| `Then` | collect the changed files of {mr:int}; classify the risk of {diff:file} as {levels:list}; list the checks in {f:file}; score the check {check}; sum {values:json}; fix the failing checks; judge the fix with the rubric; assign {n:int} reviewers from {group}; comment {text} on {mr:int}; notify the channel {channel} about {text}; post the checklist on {mr:int} (with a data table) |
| `Wait` | {d:duration}; until {f} exists; for approval from {user} |
| `Watch` | every step; the budget before each step |

Sample flows: route new merge requests, readiness score, fix loop, wait demo, failure demo.

The sample assignment targets merge request 42 with generated reviewers. Fix requests a scripted patch with an empty check list; judge uses sample fix text and the doc-string rubric. These steps do not read hidden run context.

## The test matrix

Every row is one flow test unless marked (smoke).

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
| 29 | resume with a changed flow | edit the flow, then resume | refused without `--force` |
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
| 65 | every record of the run log has every base field | a flow of several lines: each record, core, step and driver, has all the base fields of [17](17-settings-and-services.md#records); the ids are unique; the step and driver records carry the line, scenario and frame |

### The language of 0.2.1

See [20](20-language.md) and [04](04-flow-language.md). Each row is a test in `tests/features/test_v021_matrix.py`.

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

### Version 0.4.0

Each row is a test in the file `tests/features/test_v040_<name>.py`.

| # | Name | Case | Expected |
|---|---|---|---|
| 76 | `broken_sibling` | a step file that breaks after planning | the lines of the other steps still run |
| 77 | `linked_root` | a linked `flows/` folder | the project is the one the link stands in |
| 78 | `fake_contract` | a fake for a binding without `contract` | it takes the contract of the class in `use` |
| 79 | `secrets_reached` | a run that stops before the model line | it needs no key |
| 80 | `fake_settings` | a fake for a binding without its settings | the run passes; the settings are not resolved |
| 81 | `error_kinds` | a driver error of the kind `refusal` | no retry; the reason of the failure is `refusal` |
| 82 | `call_retry` | a call that fails once and may be repeated | it is made again in the same attempt |
| 83 | `fallback` | `Result.fallback` | the line goes on with the safe value |
| 84 | `input_outside` | an input outside the project | the step reads it |
| 85 | `fingerprint_cache` | an input that is touched, then changed | the cache is kept, then missed |
| 86 | `folder` | a `folder` parameter | the step gets the files of the folder |
| 87 | `cache_code` | a cached step whose code changes | the cache misses |
| 88 | `helpers` | `steps/_<name>.py` | two step files share its code |
| 89 | `row_template` | row fields inside a longer text | the worker fills the text |
| 90 | `docstring_template` | references in a doc string | each pass gets its own text |
| 91 | `pick` | `pick` of a row field | a route tests the value |
| 92 | `return_named` | `RETURN {a} AS [x] AND {b} AS [y]` | the caller reads both values |
| 93 | `allow` | `ALLOW {n} FAILURES` | the run passes with exit status 5 |
| 94 | `export` | `skein export` | the returned values are in the folder |
| 95 | `csv_multiline` | a CSV field with a line break | the pass reads the whole field |
| 96 | `uri_input` | an input that is a URI | its fingerprint is in the cache key |
| 97 | `schemas` | a declared schema that the driver refuses | `P039` before any job |
| 98 | `calls` | driver calls | each is recorded; the totals are in the metrics |
| 99 | `extends` | `extends` between two bindings | one key serves both |
| 100 | `run_inputs` | `run://last/…` as an input | the run reads what the earlier run returned |
| 101 | `project_settings` | `config/schema.py` | a value comes from the file, the environment or the default |
| 102 | `input_changed` | an input that changes during the run | the run fails with `input_changed` |
| 103 | `resume_old` | a paused run of 0.3.0 | it resumes and finishes |

### Version 0.5.0

| # | Name | Case | Expected |
|---|---|---|---|
| 104 | `per_parallel` | 8 passes with `IN PARALLEL {4}` | at most 4 jobs run at the same time, and the outputs keep the order of the items |
| 105 | `parallel_scenarios` | two scenarios with `IN PARALLEL`, a third with `AFTER` | the two overlap; the third starts after both and reads their outputs |
| 106 | `max_concurrent` | 6 passes at a time that call a binding with `max_concurrent: 2` | at most 2 calls at a time; the records say how long the others waited |
| 107 | `parallel_controls` | `--to` a line in a pass of an outline with `IN PARALLEL` | the first pass that commits it stops the run; the running job of the other pass finishes; `resume` continues both |
| 108 | `with_binding` | `WITH [binding]`, and the `using` sentence of a step with two models | each driver of the step has the binding that the line names |
| 109 | `needs` | `GO` to a scenario with `NEEDS`, with a row and a quoted text | the scenario reads both; the caller has no other way to give them |
| 110 | `requires` | `REQUIRES` with a tag that no executor offers | `P022`, and nothing runs |
| 111 | `once` | a flow with `ONCE` for each ticket runs twice | one mail or issue for each ticket, and the same outputs; the line with `ONCE` and no value runs in both |
| 112 | `once_scenario` | an outline with `ONCE` under its title runs over a list, then over the longer list | only the new item is handled; the values of the others are those of the first run |
| 113 | `serve` | two lines use a service that `SERVE` asks for | it starts once, both lines get its answer, and it is stopped with the run |
| 114 | `tracing` | the same flow with `[tracing] use = "file"` | one span for each call, under its attempt, line, branch and run, with the trace id of the run |
| 115 | `last_started` | a flow with `{last.started}` runs twice | the second run handles what came since the start of the first |
| 116 | `triggers` | the crontab writer and a flow with `START every day at 07:30` | the text has the line of cron for that flow; nothing is written |
