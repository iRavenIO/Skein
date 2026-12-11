# 05 · Steps

A step is one file. It gets all of its data through its parameters and reaches the outside world only through its declared drivers.

A step is written the way its line reads: **a decorator named after the keyword, on a function**. A class is needed only when a step has more than one method.

| Keyword | Decorator | Base class | Kind that runs it | Methods |
|---|---|---|---|---|
| `START` | `@start` | `Start` | start | `run` |
| `GIVEN` | `@given` | `Given` | task | `run`, `on_failure`, `cleanup` |
| `WHEN` | `@when` | `When` | task | `run`, `on_failure`, `cleanup` |
| `THEN` | `@then` | `Then` | task | `run`, `on_failure`, `cleanup` |
| `WAIT` | `@wait` | `Wait` | wait | `begin`, `check`, `on_failure`, `cleanup` |
| `WATCH` | `@watch` | `Watch` | watch | `run` |

`Given` and `When` are subclasses of `Then`: the three make task steps, and **any of the three keywords matches any of the three decorators**. The writer of the step chooses the one that reads best (`@given` for what is there, `@when` for an action, `@then` for a result); `StepDef.keyword` keeps the word of the decorator for the catalog, and matching uses `StepDef.kind`. A step never names its kind. The keyword belongs to a kind, and how the kind runs the step is in [06](06-kinds.md).

## A step: the decorator

```python
# steps/comment.py
from skein import then


@then("comment {text} on {mr:int}", drivers={"gitlab": ["post_note"]})
def comment(ctx, text: str, mr: int):
    """Post a note on a merge request."""
    ctx.drivers.gitlab.post_note(mr, text)
```

The feature line is `THEN comment {classify.reason} on {input.mr_iid}`. The pattern is the sentence **after** the keyword. The docstring is the description. A function that returns nothing returns `Result(0)`.

Every field is a keyword argument of the decorator:

```python
# steps/classify.py
from skein import then, Result, Retry, File


@then(
    "classify the risk of {diff:file} as {levels:list}",
    params={"diff": "the patch to read", "levels": "the allowed labels, lowest first"},
    examples=["THEN classify the risk of {collect.diff} as low, medium, high"],
    drivers={"model": ["classify"]},
    env=["MODEL_API_KEY:secret"],
    outputs={"risk": str, "reason": str},
    dry_outputs={"risk": "low", "reason": "dry run"},
    codes={2: "high_risk"},
    retry=Retry(attempts=3, delay="2s", backoff=2.0),
    timeout="60s",
)
def classify(ctx, diff: File, levels: list[str]) -> Result:
    """Classify the risk of a diff into one of the given levels."""
    answer = ctx.drivers.model.classify(diff.read_text(), labels=levels)
    ctx.metrics.add("tokens", answer.tokens)
    code = 2 if answer.label == levels[-1] else 0
    return Result(code, outputs={"risk": answer.label, "reason": answer.reason})
```

The decorated function is the step's main method: `run` for `@start`, `@given`, `@when`, `@then` and `@watch`, and `check` for `@wait`.

## A step with more than one method: the class

Hooks, and the `begin` of a `Wait` step, do not fit in one function. Then the step is a class that inherits from the keyword's base class, with the same fields as class attributes:

```python
# steps/classify.py
from skein import Then, Result, File


class Classify(Then):
    """Classify the risk of a diff into one of the given levels."""

    pattern = "classify the risk of {diff:file} as {levels:list}"
    drivers = {"model": ["classify"]}
    outputs = {"risk": str, "reason": str}
    codes = {2: "high_risk"}

    def run(self, ctx, diff: File, levels: list[str]) -> Result:
        ...

    def on_failure(self, ctx, error) -> None:
        ctx.log.error("classify gave up: %s (%s)", error["message"], error["reason"])
```

The two forms build the same thing. A decorator creates a step class from the function (the function stays reachable as `classify.fn` for unit tests), so the registry, the planner and the engine see no difference, and a decorated step can be subclassed like any other.

## Fields

Every field is a keyword argument of the decorator and a class attribute of the base class, with a default. A step sets what it needs; a feature line overrides `retry`, `timeout` and the reference name for that one line.

| Field | Meaning | Default |
|---|---|---|
| `pattern` | The sentence after the keyword, with typed parameters. The decorator's first argument. | required |
| `description` | One sentence for the catalog. | the docstring's first line; required |
| `params` | Parameter name to a short description. | none |
| `examples` | Example lines for the catalog. | none |
| `name` | The default reference name. | function or class name in snake_case |
| `drivers` | Driver name to the capabilities the step calls. | none |
| `env` | Variable names it may read; `:secret` masks the value. | none |
| `outputs` | Name to type. Checked when the step returns. | none |
| `dry_outputs` | The outputs used in a dry run. | none |
| `codes` | Codes `2`–`99` and their names. | none |
| `retry` | Attempts, delay, backoff, max delay, `retry_on`, `unsafe_ok`. | safe: 3 attempts, 2 s, ×2, max 60 s · not safe: 1 attempt |
| `timeout` | Per attempt. For `Wait`: the total deadline. | `Then`, `Given`, `When`: 5 min · `Wait`: 1 h · `Start`, `Watch`: 60 s |
| `rules` | Validation rules of parameters ([below](#validation-rules)). | none |
| `cache` | Reuse the result of a safe line ([below](#the-result-cache)). | `False` |
| `needs` | Tags: what the place that runs this step must offer ([16](16-placement.md)). Never numbers, images or clusters. | none |
| `default_needs` | Include the project's default tags. Set to `False` to opt out. | `True` |

`Wait` adds `poll` (30 s) and `check_timeout` (60 s). `Watch` adds `events`, `blocking` and `only`; see [06](06-kinds.md).

A step without a description is a plan problem. The keyword, description, parameters, outputs, codes and capabilities are what `skein list steps` and `skein catalog` print, for people and for AI agents alike.

The catalog groups steps by kind (start, task, wait, watch), then by name, and shows keywords in capitals. Without `examples`, it shows the keyword of the decorator, in capitals, and the pattern as an example line. An example that does not start with the keyword of its step, in capitals, is a lint problem (`L012`).

### Parameter types

| In the pattern | Python type | A literal in the line | A reference in the line |
|---|---|---|---|
| `{x}` | `str` | text up to the next fixed word | any value, as text |
| `{n:int}`, `{n:float}` | `int`, `float` | `42` | a number |
| `{d:duration}` | `timedelta` | `10 s`, `2 h` | a duration |
| `{xs:list}` | `list[str]` | `low, medium, high` | a list |
| `{f:file}` | `File` | a path inside the project | a `File` output |
| `{fs:files}` | `list[File]` | a glob inside the project | a list of `File` |
| `{v:json}` | any JSON value | — | any value, unchanged |
| `{r:rows}` | `Rows` | — | a `Rows` output |
| `{s:slice}` | `Slice` | — | the variable of a `PER` over `Rows` |
| `{c:chunk}` | `Chunk` | — | the variable of a `PER` over a `File` with `IN CHUNKS OF` |

The doc string, if the step accepts one, arrives as the parameter `text`. A data table arrives as the parameter `table`, a `list[dict[str, Any]]` with one dict per row ([04](04-feature-language.md#data-tables)); a step that has no `table` parameter takes none (`P030`).

Text values from inputs or config for `file` and `files` are project-root paths. Earlier `File` outputs keep their run-root paths. The planner expands literal globs in sorted order and rejects paths or matched symlinks that leave the project root. Numeric references cannot be booleans.

### Output types

`str`, `int`, `float`, `bool`, `list[...]`, `dict`, `File`, `list[File]`, `Rows`. A step writes files into `ctx.workdir` and returns them as `File` outputs; the context stores only the path. There is no separate artifact namespace.

`Rows`, `Slice` and `Chunk` ([19](19-large-sources.md#values)) are imported from `skein`. A step returns a `Rows` value (the `files` driver's `index` makes one, and so does the built-in `IndexRows` job for a list file); a `PER` line makes the `Slice` and `Chunk` values. Their paths are local to the job: `source` is a path or a URI, `index` a `File`. A `Rows` source must be in the project or the run store, or a URI, and its index in the run store.

## Validation rules

A step declares rules for its parameters and its outputs. The worker checks them; the step code does not.

```python
@then(
    "the answer to {issue} is written from {evidence:file}",
    rules={"issue": "required|text|max:20000"},
    outputs={
        "status": "required|in:replied,escalated|convert",
        "response": "required|text|max:4000",
        "file": File,
    },
)
```

`rules` maps a parameter to a rule string. An `outputs` value is a type, as before, or a rule string; a rule string is rules separated by `|`. The type of an output with a rule string comes from its type rule (`text`, `date`, `email`, `url` and `in` give `str`; `int` gives `int`; `number` gives `float`; `bool`, `list`, `dict` give themselves); a rule string without a type rule gives `str`.

| Rule | Checks |
|---|---|
| `required` | the value is present and not empty (`None`, `""`, `[]` and `{}` are empty). Without it, an empty value passes every other rule. |
| `text`, `int`, `number`, `bool`, `list`, `dict` | the type. `number` accepts an `int` and gives a `float`. |
| `date:<format>` | text that is a date in `<format>`, which uses `Y`, `m`, `d`, `H`, `i`, `s`; other characters stand for themselves. |
| `email`, `url` | text with one `@` and a dot after it; text that starts with `http://` or `https://` and has a host |
| `in:a,b,c` | one of the values |
| `min:n`, `max:n` | for text and lists the length, for numbers the value |
| `regex:<pattern>` | `re.fullmatch`; it must be the last rule, and its pattern is everything after `regex:`, `\|` included |
| `convert` | before the other checks, change a value that can be changed: trim text; `"12"` to `12` for `int`; an `int` or numeric text to `float` for `number`; `true`, `false`, `yes`, `no`, `1`, `0` to `bool`; a value of `in` in other letter case to the declared value; a date in ISO 8601, `Y/m/d`, `d-m-Y` or `d.m.Y` to the declared format |

A parameter that breaks its rules fails the line before the step runs, with reason `failed`: running again cannot help, so it is not retried. An output that breaks them fails the line after the step ran, with reason `error`, and nothing is committed; a safe step is retried, since a model may answer correctly the second time. The message lists every broken rule of every value: `issue: required; status: not one of replied, escalated`. A literal parameter is checked at plan time (`P031`). A rule string that does not parse raises `TypeError` when the step class is defined. `skein.sdk.rules` holds `parse`, `check` and `type_name`; `StepDef.rules` and `StepDef.output_rules` are part of the step hash, and the catalog and the wiki pages show the rule text.

## The result cache

A step that is safe to repeat and whose answer depends only on its parameters (a model call, a pure transformation) can ask for its results to be reused: `@then("…", cache=True, …)`. `cache=True` on a line that is not safe is `P032`.

- **Key**: the SHA-256 of the canonical JSON of the step hash; the job's parameters, where every file-like value is replaced by a hash of its content (a `File` by the SHA-256 of its bytes, a `Rows` by its `sha256`, `count`, `format` and `header`, a `Slice` by those and `start` and `stop`, a `Chunk` by the SHA-256 of its bytes, a `$row` by the row's JSON); and for each driver its binding name, `use` and non-secret settings. Secrets are never part of the key.
- **Store**: `<runs>/.cache/<key[:2]>/<key>/` holds `result.json` and `files/`, written by the worker after a successful attempt (code 0, not a dry run), atomically: a temporary folder, then a rename.
- **Hit**: the worker finds the key before running the step, copies the files into the job's workdir, rewrites `File` outputs, and returns the stored result with `cached: true`. The step does not run, no driver is built, the result has no metrics. `result.json` and the run log's `step.finished` record carry `cached: true`. A broken entry is a miss.
- **On or off**: `[skein] cache = true` by default; `skein run --no-cache` turns it off for one run; `run_feature(..., cache=False)` is the default in tests. `skein cache clear` removes `<runs>/.cache/`. A step that returns a `Rows` value is not cached.

## Methods

| Method | On | When it runs | Required |
|---|---|---|---|
| `run(ctx, **params)` | `Start`, `Given`, `When`, `Then`, `Watch` | every attempt | yes |
| `begin(ctx, **params)` | `Wait` | once, before the first check | no |
| `check(ctx, **params)` | `Wait` | every poll; returns `True` when done, or a `Result` | yes |
| `on_failure(ctx, error)` | `Given`, `When`, `Then`, `Wait` | once, after the last failed attempt | no |
| `cleanup(ctx)` | `Given`, `When`, `Then`, `Wait` | once per line execution, after success or failure | no |

Each method runs as its own job ([03](03-execution.md#3-executing-one-step-line)). Keep nothing on `self` between them. Write `on_failure` and `cleanup` so that running them twice is harmless: after a crash, resume runs an unfinished hook again. Defining a method the base class does not allow (for example `check` on a `Then` step) is an error when the step is loaded.

Steps cannot define `__init__`. A concrete class with a pattern must have its main method, which it may inherit. The `error` argument is a dictionary with `reason`, `message`, `code` and `attempt`. Hooks have a 60 s timeout. Their results and metrics cannot change the line's result or the run totals.

## What `ctx` offers

| Member | Meaning |
|---|---|
| `ctx.drivers.<name>` | The bound driver. Only the declared capabilities can be called; any other call raises. |
| `ctx.log` | A `StepLog` ([17](17-settings-and-services.md#the-api-steplog)): `debug`, `info`, `warning`, `error`, `exception` and `bind`, with `%` arguments and keyword fields. Goes to `step.log` and, prefixed, to the console when the job ends, and as a record to `step.jsonl`. Masked. |
| `ctx.workdir` | `steps/<NNNN>-<ref>/files/`, shared by this line execution's jobs. |
| `ctx.metrics.add(name, number)` | Counters such as `tokens` or `cost_usd`. The engine sums them into the run context. |
| `ctx.run_id`, `ctx.attempt`, `ctx.dry_run` | Facts about this job. |
| `ctx.idempotency_key` | A key that is the same for every attempt of this line execution and different for every other. Pass it to systems that accept one. |
| `ctx.env[name]` | A declared environment variable. |

A step cannot read the run context. Everything it needs arrives as a parameter, so the feature file shows the full data flow and the planner can check it. (`Watch` steps are the one exception: they observe the run; see [06](06-kinds.md#watch-steps).)

## Results and codes

```python
Result(0, outputs={...})            # ok
Result(2, outputs={...})            # a declared outcome, here "high_risk"
Result.fail("the diff is empty")    # code 1, a deliberate failure; not retried by default
Result.skip("not a merge request")  # START steps only: the run is skipped
```

- `0` ok, `1` failed, `2`–`99` only if declared in `codes`.
- An undeclared code, an exception, a timeout or a worker crash is a failure with reason `error`, `timeout` or `crashed`.
- Outputs are checked against `outputs`: a missing name or a wrong type is a failure with reason `error`.
- Outputs are small values. Together they may not exceed `max_output_bytes` as JSON (default 1 MiB); return a `File` for anything large.

`Result.skip` has code 0, `skipped=True` and its explanation in `message`. A check that returns `False` becomes `Result(0, pending=True)` and commits no outputs. Failed, pending, skipped, `begin` and hook results cannot supply outputs.

A dry run skips every `Wait` and any task with a capability that is not read-only. Such a line with outputs needs complete, correctly typed `dry_outputs`, or planning reports `P028`. Skipped dry-run lines run no hooks.

## Retry

| Situation | Retried by default |
|---|---|
| exception, timeout, worker crash, on a safe step | yes, up to `attempts` |
| the same, on a step that is not safe | no: 1 attempt |
| an error marked not retryable: `DriverError(retryable=False)`, a wrong output, an oversized output | never |
| `Result.fail(...)` (code 1) | no, unless `retry_on` includes `"failed"` |
| a declared code `2`–`99` | never |

Whether a step is safe is computed from the capabilities it declares ([08](08-drivers.md)). Asking for retries on a step that is not safe, in the class or with a `Retry` sub-line, is a plan problem unless the step sets `unsafe_ok=True` in its `Retry(attempts=..., delay=..., unsafe_ok=True)`.

A `RETRY` sub-line sets attempts and a fixed delay (backoff 1, max delay equal to the delay). It keeps the step's `retry_on` policy. `START` runs once without retries; `Wait` check failures follow [06](06-kinds.md#wait-steps).

## Overriding a package step

Subclass it in the project and keep the pattern. This works for steps written with a decorator too:

```python
# steps/classify.py
from skein_steps_review import Classify

class MyClassify(Classify):
    def on_failure(self, ctx, error):
        ctx.log.error("classify failed in pet-shop: %s", error["message"])
```

Because `steps/` is listed before the package in `[use] steps`, the local class answers the line.

To change only where a packaged step runs or its limits, no code is needed: a `[steps.<name>]` table in `skein.toml` sets `needs`, `timeout` and `retry` for that step ([16](16-placement.md#where-a-lines-tags-come-from)).
