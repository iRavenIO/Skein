# 06 · Kinds

A kind decides **when and how** a line runs. Verbs are not kinds: collect, classify, judge and assign are all `Then` steps of the task kind. A new kind is only for a new way of running, and only the core adds one.

## Keyword, base class, kind

Three things carry the same idea on three levels, and each lives in one place.

```mermaid
flowchart LR
    subgraph FEATURE["Feature file"]
        L["Wait for approval from {config.owners.lead}"]
    end
    subgraph SDK["skein.sdk · what authors import"]
        B["class Wait<br/>allows begin, check, on_failure, cleanup<br/>defaults: poll, timeout"]
        S["class WaitForApproval(Wait)<br/>pattern, drivers, outputs"]
        B --> S
    end
    subgraph KINDS["skein.kinds · the core"]
        K["WaitKind<br/>keywords: Wait<br/>check at plan time<br/>execute at run time"]
    end
    subgraph EXEC["Executor"]
        J["step jobs<br/>phase begin, then check, check, ..."]
    end
    L -- "first word picks the kind" --> K
    L -- "the rest matches a pattern" --> S
    K -- "decides which jobs, when" --> J
    S -- "is the code the jobs run" --> J
```

| Level | What | Where | Who writes it |
|---|---|---|---|
| **Keyword** | the first word of a line | declared by the kind (`Kind.keywords`) | the core |
| **Decorator and base class** | what a step of this keyword may define | `sdk/step.py`: `@when`/`When`, `@then`/`Then`, `@wait`/`Wait`, `@watch`/`Watch` | the core |
| **Step** | one sentence and its code: a decorated function, or a class when it has several methods | one file in `steps/` or a package | anyone |
| **Kind** | plan-time checks and run-time behaviour | `kinds/<kind>.py` | the core |

A step uses the decorator (or inherits from the base class) of its keyword and never mentions its kind. The engine never looks at a step's class; it asks the kind that owns the line's keyword. The executor sees neither: it gets step jobs.

## The five kinds

| Kind | Keywords | Base class | Where it may appear | How it runs | Outcome |
|---|---|---|---|---|---|
| start | `When` | `When` | first line of the first scenario; optional | one `run` job before `run.started`; read-only capabilities only | match, or `Result.skip`: the run is skipped |
| task | `Then` | `Then` | any scenario | `run` jobs with retries, then hook jobs | code 0, 1, or a declared 2–99 |
| wait | `Wait` | `Wait` | any scenario | `begin` once, then a `check` job every `poll` until done or the deadline; read-only or idempotent capabilities only | code 0 done; failure with reason `timeout` |
| watch | `Watch` | `Watch` | Background only | one `run` job per lifecycle event it lists | gate: allow or stop · others: logged only |
| scenario | `Go to:`, `Run`, `Each`, `Return`, `Fail with` | — | any scenario | in the engine, by moving frames; no job | jump, call, return or failure |

`And` and `But` are not keywords of a kind: the parser replaces them with the keyword of the line above.

The scenario kind has no base class and no step definitions; packages cannot add control lines.

## When steps

A `When` step decides whether this invocation is meant for this feature. It is a pure filter over the run inputs:

```python
from skein import when, Result


@when("a merge request is opened in {repo}",
      params={"repo": "the project path the event must belong to"})
def merge_request_opened(ctx, repo, event: str = "", project: str = ""):
    """Match a pipeline that runs for a newly opened merge request."""
    if event != "merge_request_event" or project != repo:
        return Result.skip(f"event {event!r} in {project!r}")
    return Result(0)
```

Parameters that are not in the pattern (`event`, `project`) are filled from run inputs of the same name. Inputs come from `--input` or from the `[inputs.env]` mapping of non-secret CI variables in `skein.toml`. In V1 nothing listens for events: CI starts `skein run`, and the `When` step filters.

## Wait steps

A wait step that only polls is a `@wait` function (the function is `check`). One that first has to ask for something needs `begin` too, so it is a class:

```python
from skein import Wait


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
| `only` | Limit to lines with these keywords. | `Then`, `Wait` |

- A **gate** (`blocking = True`) runs before each step, in Background order. Code 0 allows; anything else fails the line with reason `vetoed`. A gate that errors, hangs or is killed is retried like any safe step; if it still gives no answer the line is vetoed (fail closed).
- Every other watcher runs beside the work. Its result is logged and never enters the context. If it fails, hangs or is killed, that is logged and the run is not affected. Before the run ends the engine waits for running watchers up to their timeout, then kills them.
- A watcher gets a read-only view of the run context as `ctx.run` (inputs, config, outputs, metric totals, path) and the event as a parameter. It is the only kind of step that can read the context.
- A gate costs one job before every step. On the local executor that is one subprocess; use gates sparingly.

Lifecycle events: `run.started`, `scenario.started`, `step.before`, `step.retrying`, `step.failed`, `step.after`, `run.paused`, `run.resumed`, `run.finished`.

## The kind interface

```python
# model/protocols.py
class Kind(Protocol):
    name: str
    keywords: tuple[str, ...]            # the words that start a line of this kind

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        """Plan time. Called by the planner."""

    def execute(self, line: Line, frame: FrameView, rt: Runtime) -> Outcome:
        """Run time. Called by the engine. Never raises."""


class Runtime(Protocol):
    def run_job(self, job: StepJob) -> Result: ...     # journal, submit, wait, logs
    def resolve(self, binding: Binding, frame: FrameView) -> object: ...
    def commit(self, frame: FrameView, line: Line, result: Result) -> None: ...
    def emit(self, event: str, **data) -> bool: ...    # False when a gate said no
    def pause(self, until: datetime) -> bool: ...      # False when the run must exit and resume later
    def sleep(self, seconds: float) -> None: ...       # retry delays and polls; replaceable in tests
    def add_metrics(self, metrics: dict[str, float]) -> None: ...
    dry_run: bool
```

`Outcome` is `ok(result)`, `failed(reason, message)` or `paused()`, plus, for the scenario kind, the frame action to apply.

How the pieces meet without breaking the import rule ([02](02-architecture.md#the-import-rule)):

- The API asks the registry for the kinds, collects their `keywords` into a table, and hands the table to `language.parse(text, keywords)`. The language imports nothing.
- An sdk base class carries only the kind's **name** as a string (`Wait.kind_name = "wait"`). The sdk does not import `kinds/`.
- The planner and the engine look a kind up by the line's keyword and use it through the protocol.

The attempt loop (timeouts, retries, backoff, hook jobs) is one helper, `kinds/attempts.py`, used by the task, wait and watch kinds. Kinds know jobs and results; they do not know which executor runs a job.
