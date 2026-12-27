# 06 · Kinds

A kind decides **when and how** a line runs. Verbs are not kinds: collect, classify, judge and assign are all task steps (`THEN`, `GIVEN` or `WHEN`). A new kind is only for a new way of running, and only the core adds one.

## Keyword, base class, kind

Three things carry the same idea on three levels, and each lives in one place.

```mermaid
flowchart LR
    subgraph FLOW["Flow file"]
        L["WAIT for approval from {config.owners.lead}"]
    end
    subgraph SDK["skein.sdk · what authors import"]
        B["class Wait<br/>allows begin, check, on_failure, cleanup<br/>defaults: poll, timeout"]
        S["class WaitForApproval(Wait)<br/>pattern, drivers, outputs"]
        B --> S
    end
    subgraph KINDS["skein.kinds · the core"]
        K["WaitKind<br/>keywords: WAIT<br/>check at plan time<br/>execute at run time"]
    end
    subgraph EXEC["Executor"]
        J["step jobs<br/>phase begin, then check, check, ..."]
    end
    L -- "first word picks the kind" --> K
    L -- "the rest matches a pattern" --> S
    K -- "decides which jobs, when" --> J
    S -- "is the code the jobs run" --> J
    class K main
    classDef main fill:#FF8A5C,stroke:#C4481A,color:#0C2029,stroke-width:2px
```

| Level | What | Where | Who writes it |
|---|---|---|---|
| **Keyword** | the first word of a line | declared by the kind (`Kind.keywords`) | the core |
| **Decorator and base class** | what a step of this keyword may define | `sdk/step.py`: `@start`/`Start`, `@given`/`Given`, `@when`/`When`, `@then`/`Then`, `@wait`/`Wait`, `@watch`/`Watch` | the core |
| **Step** | one sentence and its code: a decorated function, or a class when it has several methods | one file in `steps/` or a package | anyone |
| **Kind** | plan-time checks and run-time behaviour | `kinds/<kind>.py` | the core |

A step uses the decorator (or inherits from the base class) of its keyword and never mentions its kind. The engine never looks at a step's class; it asks the kind that owns the line's keyword. The executor sees neither: it gets step jobs.

## The five kinds

| Kind | Keywords | Base class | Where it may appear | How it runs | Outcome |
|---|---|---|---|---|---|
| start | `START` | `Start` | the first root line, or the first line of the first scenario when there are no root lines (`K002`); optional | one `run` job before the `run.started` event; read-only capabilities only | match, or `Result.skip`: the run is skipped |
| task | `GIVEN`, `WHEN`, `THEN` | `Given`, `When`, `Then` | any scenario | `run` jobs with retries, then hook jobs | code 0, 1, or a declared 2–99 |
| wait | `WAIT` | `Wait` | any scenario | `begin` once, then a `check` job every `poll` until done or the deadline; read-only or idempotent capabilities only | code 0 or declared 2–99 done; code 1 failed; deadline failure has reason `timeout` |
| watch | `WATCH` | `Watch` | Background only | one `run` job per lifecycle event it lists | gate: allow or stop · others: logged only |
| scenario | `RUN`, `GO`, `RETURN`, `FAIL` | none | any scenario | in the engine, by moving frames; no job (an outline adds the jobs of two built-in steps) | jump, call, return or failure |

`AND` and `BUT` are not keywords of a kind: the parser replaces them with the keyword of the line above. `GIVEN`, `WHEN` and `THEN` mean the same to the engine, and any of them matches a step made with any of `@given`, `@when` and `@then`.

The scenario kind has no base class and no step definitions; packages cannot add control lines.

## The built-in step `pick`

The core has one step that a flow can use without a package: `WHEN pick {value}`, a task step that gives back one value, so that a route can test it ([20](20-language.md#pick)). It is in `skein.builtin`, and `skein list steps` and `skein catalog` show it.

## The built-in step `the line is skipped`

For the line `OTHERWISE` alone: the line above counts as skipped, with its failure as the reason, and the flow goes on ([20](20-language.md#otherwise-what-is-done-instead)).

## The built-in step `the line is done again`

For the line `OTHERWISE` under a line with `ONCE` and a value: after a lost answer the line stays failed in this run, and the next run does it again ([20](20-language.md#a-lost-answer)). The thing may then happen twice.

## Schedules

The core has two start steps for a flow that runs again and again. A flow can use them without a package:

```skein
FLOW: Watch the merge requests
  START every 5 minutes
  THEN …
```

| Line | Meaning |
|---|---|
| `START every {interval:duration}` | with this time between two starts, 1 minute or more (`P031`) |
| `START every day at {time}` | once a day at `HH:MM`, from `00:00` to `23:59`, in the time zone `[skein] timezone` of `skein.toml` (default `"UTC"`) |

Skein has no clock of its own. The line says when the flow is meant to start, and a [trigger writer](18-interface-and-packages.md#trigger-packages) makes a crontab line or the like from it. In a run, both steps always pass: `skein run` works at any time.

The core has the writer `crontab`. It gives one file, `deploy/skein.crontab`, with one line for each flow that has a schedule:

```text
CRON_TZ=UTC
*/5 * * * * cd /srv/shop && skein run flows/watch.skein
```

- It only makes the text. Installing it is for the person who runs the machine, for example with `crontab deploy/skein.crontab`, which replaces the crontab of that user.
- Cron has no memory of the last start, so an interval must divide an hour or a day (5 min, 2 h), or be 1 day or 7 days. The writer refuses others.
- `CRON_TZ` is the time zone of the project. Some versions of cron do not know it and use the time zone of the machine.
- Cron starts programs with a short `PATH`. When it does not find `skein`, set `PATH` in the crontab.
- The line of cron gives no inputs. Put what the flow reads into `[config]` or `[inputs.env]`.

A flow with a schedule often handles what is new since its last good run: `{last.started}` ([09](09-data-and-context.md#the-last-run)). [examples/schedule](../examples/schedule/README.md) shows both.

A `START` line may use a service of the flow (`SERVE`); the service then starts before it ([17](17-settings-and-services.md#what-the-engine-does)).

## Start steps

A `Start` step decides whether this invocation is meant for this flow. It is a pure filter over the run inputs:

```python
from skein import start, Result


@start("a merge request is opened in {repo}",
      params={"repo": "the project path the event must belong to"})
def merge_request_opened(ctx, repo, event: str = "", project: str = ""):
    """Match a pipeline that runs for a newly opened merge request."""
    if event != "merge_request_event" or project != repo:
        return Result.skip(f"event {event!r} in {project!r}")
    return Result(0)
```

Parameters that are not in the pattern (`event`, `project`) are filled from run inputs of the same name. Inputs come from `--input` or from the `[inputs.env]` mapping of non-secret CI variables in `skein.toml`. In V1 nothing listens for events: CI starts `skein run`, and the `START` step filters.

Extra parameters must have defaults. The planner lists them in `required_inputs`, but only a missing non-optional `{input.x}` reference is a problem. `START` runs once, without retries; any nonzero code fails the run. Its match commits outputs. The `run.started` journal record comes before the job, even for a skipped run; the watcher event follows only a match. A skipped run's explanation appears in `run.json` as `reason` and in `Run.reason`.

## Wait steps

A wait step that only polls is a `@wait` function (the function is `check`). One that first has to ask for something needs `begin` too, so it is a class:

```python
from skein import Wait, Result


class WaitForApproval(Wait):
    """Ask a person to approve and wait for the answer."""

    pattern = "for approval from {user}"
    drivers = {"chat": ["ask_approval", "approval_state"]}
    outputs = {"approved_by": str}
    codes = {2: "rejected"}
    poll = "30s"
    timeout = "1h"                      # total deadline; a line overrides it with Timeout

    def begin(self, ctx, user):
        ctx.drivers.chat.ask_approval(user, key=ctx.idempotency_key)

    def check(self, ctx, user):
        state = ctx.drivers.chat.approval_state(key=ctx.idempotency_key)
        if state == "pending":
            return False
        return Result(0 if state == "approved" else 2, outputs={"approved_by": user})
```

A `Wait` step may declare only capabilities that are read-only or idempotent (`ask_approval` with a key is idempotent; `approval_state` is read-only). So `begin` and `check` are both safe to repeat, and a wait can always be resumed. See [03](03-execution.md#6-waiting) for block and exit modes.

`begin` uses the step's retry policy. If it exhausts its attempts, hooks run and the line fails without a check. Both `begin` and `check` use `check_timeout` as the job timeout. Their job records and logs live in `steps/<NNNN>-<ref>/begin-<n>/` and `check-<n>/`; files stay in the execution's shared `files/` folder. A check's `ctx.attempt` is its poll number.

A returned `Result`, including code 1, finishes the line. `False` means pending and resets the count of check failures. Jobs with reason `error`, `timeout` or `crashed` retry on the next poll, up to three consecutive failures. The next poll runs at the earlier of now plus `poll` and the deadline. A check still pending at or after the deadline fails with reason `timeout`.

`WaitState` in `model/result.py` holds `deadline`, `checks`, `failures` and `next_check`. The runtime journals it after `begin` and after every check. `skein resume` defaults to exit mode, making one check per invocation unless `--wait block` is given. `[skein] wait` applies only to `skein run`.

## Watch steps

```python
from skein import watch, Result


@watch("the budget before each step", events=["step.before"], blocking=True)
def watch_budget(ctx, event):
    """Stop the run when the token budget is used up."""
    limit = int(ctx.run.config["budget"]["tokens"])
    if ctx.run.metrics.get("tokens", 0) >= limit:
        return Result.fail(f"token budget of {limit} is used up")
    return Result(0)
```

| Field | Meaning | Default |
|---|---|---|
| `events` | The lifecycle events the watcher runs on. | required |
| `blocking` | Wait for it and let it stop the step. Allowed only with `step.before`. | `False` |
| `only` | Limit line events (`step.*`) to these step keywords (`Then` stands for `GIVEN`, `WHEN` and `THEN`). Run events and `scenario.started` are not filtered. | `Then`, `Wait` |

- A **gate** (`blocking = True`) runs before each step, in Background order. Code 0 allows; anything else fails the line with reason `vetoed`. A gate that errors, hangs or is killed is retried like any safe step; if it still gives no answer the line is vetoed (fail closed).
- Every other watcher runs beside the work. Its result is logged and never enters the context. If it fails, hangs or is killed, that is logged and the run is not affected. Before the run ends the engine waits for running watchers up to their timeout, then kills them.
- A watcher gets a read-only view of the run context as `ctx.run` (inputs, config, outputs, metric totals, path) and the event as a parameter. It is the only kind of step that can read the context.
- A gate costs one job before every step. On the local executor that is one subprocess; use gates sparingly.

Lifecycle events: `run.started`, `scenario.started`, `step.before`, `step.retrying`, `step.failed`, `step.after`, `run.paused`, `run.resumed`, `run.finished`.

The `event` parameter is a dictionary with the event name in `name` and the event payload. `rt.emit` accepts `line` for keyword filtering and `at` for the frame snapshot; neither enters the payload. The snapshot lives in `steps/<NNNN>-<watcher>/run_view.json`, with run metric totals, read-only mappings and tuples for sequences.

Watcher jobs take execution numbers but write no `line.started`; `Run.executions` lists only lines. A vetoed line has no execution, hooks, `step.failed` or `step.after` event. `run.finished` reaches watchers after the last frame ends, before async watchers finish; skipped and paused runs emit none. Watcher results and metrics are journaled and logged only. Unfinished watchers are not resumed; gates run again when their line restarts. A dry run executes only read-only watchers.

## The kind interface

```python
# model/protocols.py
class Kind(Protocol):
    name: str
    keywords: tuple[str, ...]            # the words that start a line of this kind

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        """Plan time. Called by the planner."""

    def execute(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Outcome:
        """Run time. Called by the engine. Never raises."""


class Runtime(Protocol):
    dry_run: bool

    @property
    def veto_message(self) -> str: ...

    def definition(self, line: BoundLine) -> StepDef: ...
    def begin_line(self, line: BoundLine, frame: FrameView) -> None: ...
    def build_job(
        self, line: BoundLine, frame: FrameView, phase: str = "run",
        attempt: int = 1, error: dict[str, Any] | None = None,
    ) -> StepJob: ...
    def run_job(self, job: StepJob) -> Result: ...     # journal, submit, wait, logs
    def resolve(self, binding: Binding, frame: FrameView) -> object: ...
    def commit(self, frame: FrameView, line: BoundLine, result: Result) -> None: ...
    def emit(self, event: str, **data: Any) -> bool: ...  # False when a gate said no
    def submit_async(self, job: StepJob) -> None: ...
    def pause(self, until: datetime) -> bool: ...      # False when the run must exit and resume later
    def now(self) -> datetime: ...
    def wait_checked(self, state: WaitState) -> None: ...
    def resumed_wait(self) -> WaitState | None: ...
    def sleep(self, seconds: float) -> None: ...       # retry delays and polls; replaceable in tests
    def add_metrics(self, metrics: dict[str, float]) -> None: ...
    def log(self, message: str) -> None: ...
    def dry_capabilities(self, line: BoundLine) -> list[str]: ...
    def skip_dry(self, line: BoundLine, capabilities: list[str]) -> Result: ...
```

`Outcome` is `ok(result)`, `failed(Failure(reason, message))` or `paused()`. It has `status`, `is_ok`, `is_failed` and `is_paused`. The scenario kind puts a `FrameRequest` in `action`; the engine turns it into a frame action. `FrameView.ctx` has a setter so kinds can replace the context rather than mutate it.

How the pieces meet without breaking the import rule ([02](02-architecture.md#the-import-rule)):

- The planner passes `Registry.keyword_table()` to `language.parser.parse(text, keywords, path)`. The language imports the model, not steps or kinds.
- An sdk base class carries only the kind's **name** as a string (`Wait.kind_name = "wait"`). The sdk does not import `kinds/`.
- The planner and the engine look a kind up by the line's keyword and use it through the protocol.

The attempt loop (timeouts, retries, backoff, hook jobs) is one helper, `kinds/attempts.py`, used by the task, wait and watch kinds. Kinds know jobs and results; they do not know which executor runs a job.
