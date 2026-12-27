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
| `OTHERWISE` | `@otherwise` | `Otherwise` | that of a task step ([below](#a-step-for-otherwise)) | `run`, `on_failure`, `cleanup` |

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

The flow line is `THEN comment {classify.reason} on {input.mr_iid}`. The pattern is the sentence **after** the keyword. The first paragraph of the docstring is the description. A function that returns nothing returns `Result(0)`.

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

The decorated function is the step's main method: `run` for `@start`, `@given`, `@when`, `@then`, `@watch` and `@otherwise`, and `check` for `@wait`.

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

The planner loads every step file of a project's step folder, so a file that does not import stops the run before any job (`R002`). A worker loads only the file of its job's step, with whatever that file imports.

## Helper modules

Step files share code through a module whose name starts with `_`, in the same folder. It is not a step file, and the project root is on `sys.path`, so a step imports it by the folder's name:

```python
# steps/_prices.py
VAT = 0.21

# steps/total.py
from steps._prices import VAT
```

A step file must not import another step file: it would be loaded twice, and its steps would exist twice. `skein check` and `skein plan` warn about it (`R009`). A change of a helper is a change of every step that imports it ([the result cache](#the-result-cache)).

## Fields

Every field is a keyword argument of the decorator and a class attribute of the base class, with a default. A step sets what it needs; a flow line overrides `retry`, `timeout` and the reference name for that one line.

| Field | Meaning | Default |
|---|---|---|
| `pattern` | The sentence after the keyword, with typed parameters. The decorator's first argument. | required |
| `description` | One sentence for the catalog. | the first paragraph of the docstring, its lines joined with spaces; required |
| `params` | Parameter name to a short description. | none |
| `examples` | Example lines for the catalog. | none |
| `name` | The default reference name. | function or class name in snake_case |
| `drivers` | Driver name to the capabilities the step calls. | none |
| `optional_drivers` | Names of `drivers` that a project need not bind. The step asks with `"decide" in ctx.drivers` and does without it, or fails with a message that says what to bind. | none |
| `once` | The natural key of what the step does, such as `"{to} {subject}"` ([below](#a-natural-key)). | none |
| `using` | How a `WITH` line with several bindings reads: a sentence with the name of each driver in `[ ]` ([below](#two-drivers-of-one-contract)). | none |
| `env` | Variable names it may read; `:secret` masks the value. | none |
| `outputs` | Name to type. Checked when the step returns. | none |
| `dry_outputs` | The outputs used in a dry run. | none |
| `codes` | Codes `2`–`99` and their names. | none |
| `retry` | Attempts, delay, backoff, max delay, `retry_on`, `unsafe_ok`. | safe: 3 attempts, 2 s, ×2, max 60 s · not safe: 1 attempt |
| `timeout` | Per attempt. For `Wait`: the total deadline. | `Then`, `Given`, `When`, `Otherwise`: 5 min · `Wait`: 1 h · `Start`, `Watch`: 60 s |
| `rules` | Validation rules of parameters ([below](#validation-rules)). | none |
| `schemas` | Name and JSON schema of what the step sends to `structured` of a driver; checked before a run ([below](#schemas)). | `{}` |
| `cache` | Reuse the result of a safe line ([below](#the-result-cache)). | `False` |
| `needs` | Tags: what the place that runs this step must offer ([16](16-placement.md)). Never numbers, images or clusters. | none |
| `default_needs` | Include the project's default tags. Set to `False` to opt out. | `True` |

`Wait` adds `poll` (30 s) and `check_timeout` (60 s). `Watch` adds `events`, `blocking` and `only`; see [06](06-kinds.md).

A step without a description is a plan problem. The keyword, description, parameters, outputs, codes and capabilities are what `skein list steps` and `skein catalog` print, for people and for AI agents alike.

The catalog groups steps by kind (start, task, wait, watch, otherwise), then by name, and shows keywords in capitals. Without `examples`, it shows the keyword of the decorator, in capitals, and the pattern as an example line. An example that does not start with the keyword of its step, in capitals, is a lint problem (`L012`).

### Two drivers of one contract

A step may need two bindings of one contract: one model writes, another checks. It gives each driver a name of its own, and a `using` sentence that says which is which:

```python
@then(
    "a checked answer to {question}",
    drivers={"writer": ["complete"], "judge": ["complete"]},
    using="[writer] writes and [judge] checks",
)
```

The line of the flow uses the words of that sentence, with a binding in each mark ([20](20-language.md#with-which-driver-a-line-uses)):

```skein
    WHEN a checked answer to {ticket.issue}
      WITH [model] writes and [model_smart] checks
```

Every name in the sentence must be in `drivers`, once, and words must stand between two names; otherwise the step does not load. A driver that the sentence leaves out keeps the binding of its own name. The sentence is part of the step's contract: a change of it is a change of the step.

### Parameter types

| In the pattern | Python type | A literal in the line | A reference in the line |
|---|---|---|---|
| `{x}` | `str` | text up to the next fixed word | any value, as text |
| `{n:int}`, `{n:float}` | `int`, `float` | `42` | a number |
| `{d:duration}` | `timedelta` | `10 s`, `2 h`, `5 minutes` | a duration, a number of seconds, or such a text |
| `{xs:list}` | `list[str]` | `low, medium, high` | a list |
| `{f:file}` | `File` | a path | a `File` output |
| `{fs:files}` | `list[File]` | a glob | a list of `File` |
| `{d:folder}` | `Folder` | a path to a folder | a `Folder` output |
| `{v:json}` | any JSON value | none | any value, unchanged |
| `{v:any}` | text or any value | text up to the next fixed word | any value, unchanged |
| `{r:rows}` | `Rows` | none | a `Rows` output |
| `{s:slice}` | `Slice` | none | the variable of a `PER` over `Rows` |
| `{c:chunk}` | `Chunk` | none | the variable of a `PER` over a `File` with `IN CHUNKS OF` |

#### Two sentences that fit

A package can have a sentence and a longer form of it:

```text
{text} is classified as one of {labels:any}
{text} is classified as one of {labels:any} at {min_confidence:float}
```

A line such as `WHEN {ticket.text} is classified as one of bug, billing at 0.7` fits both. The longer one is meant: its fixed words are those of the other, in the same order, and more. When no sentence extends all the others, the line is the problem `P001`. A free text that holds the extra words picks the longer sentence too; put such a text in a value, such as `{input.question}`.

#### The same sentence in two packages

The packages for two services can have the same sentence, such as `THEN the issue {title} is opened in {project}`. The order of `[use] steps` does not choose between packages. The line does:

```skein
  THEN the issue Printer broken is opened in support
    WITH [gitlab]
```

1. The step whose drivers take the bindings of the `WITH` lines is meant ([20](20-language.md#with-which-driver-a-line-uses)).
2. When that does not decide, the longer sentence is, as inside one package.
3. When that does not decide either, the line is the problem `P052`, which names the steps.

A step in a folder of the project that stands before the packages in `[use] steps` answers the line before any package is asked ([Overriding a package step](#overriding-a-package-step)).

The doc string, if the step accepts one, arrives as the parameter `text`, with its references filled. A data table arrives as the parameter `table`, a `list[dict[str, Any]]` with one dict per row ([04](04-flow-language.md#data-tables)); a step that has no `table` parameter takes none (`P030`).

A path given as text for `file`, `files` and `folder` may be anywhere the user can read, and one for `file` and `files` may be a URI ([19](19-large-sources.md#remote-storage-s3)); a relative one starts at the project root ([09](09-data-and-context.md#file-values)). Earlier `File` outputs keep their run-root paths. The planner expands literal globs in sorted order. Numeric references cannot be booleans.

A `Folder` has `path` and `files`: the relative paths of the files in it and below, sorted, as text with `/`. Files and folders whose name starts with a dot are left out. `Folder.at(path)` makes one.

### Output types

`str`, `int`, `float`, `bool`, `list[...]`, `dict`, `File`, `list[File]`, `Folder`, `Rows`, and `object` for any JSON value. A step writes files into `ctx.workdir` and returns them as `File` outputs; the context stores only the path. There is no separate artifact namespace.

`Rows`, `Slice` and `Chunk` ([19](19-large-sources.md#values)) are imported from `skein`. A step returns a `Rows` value (the `files` driver's `index` makes one, and so does the built-in `IndexRows` job for a list file); a `PER` line makes the `Slice` and `Chunk` values. Their paths are local to the job: `source` is a path or a URI, `index` a `File`. A `Rows` source is a file or a URI; its index must be in the run store.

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
| `required` | the value is present and not empty (`None`, `""`, `[]` and `{}` are empty). Without it, an empty value passes every other rule: an output with the rule string `number` may be `None`. |
| `text`, `int`, `number`, `bool`, `list`, `dict` | the type. `number` accepts an `int` and gives a `float`. |
| `date:<format>` | text that is a date in `<format>`, which uses `Y`, `m`, `d`, `H`, `i`, `s`; other characters stand for themselves. |
| `email`, `url` | text with one `@` and a dot after it; text that starts with `http://` or `https://` and has a host |
| `in:a,b,c` | one of the values |
| `min:n`, `max:n` | for text and lists the length, for numbers the value |
| `regex:<pattern>` | `re.fullmatch`; it must be the last rule, and its pattern is everything after `regex:`, `\|` included |
| `convert` | before the other checks, change a value that can be changed: trim text; `"12"` to `12` for `int`; an `int` or numeric text to `float` for `number`; `true`, `false`, `yes`, `no`, `1`, `0` to `bool`; a value of `in` in other letter case to the declared value; a date in ISO 8601, `Y/m/d`, `d-m-Y` or `d.m.Y` to the declared format |

A parameter that breaks its rules fails the line before the step runs, with reason `failed`: running again cannot help, so it is not retried. An output that breaks them fails the line after the step ran, with reason `error`, and nothing is committed; a safe step is retried, since a model may answer correctly the second time. The message lists every broken rule of every value: `issue: required; status: not one of replied, escalated`. A literal parameter is checked at plan time (`P031`). A rule string that does not parse raises `TypeError` when the step class is defined. `skein.sdk.rules` holds `parse`, `check` and `type_name`; `StepDef.rules` and `StepDef.output_rules` are part of the step hash, and the catalog and the wiki pages show the rule text.

## Schemas

A step that asks a model for JSON declares the schema it sends:

```python
JUDGEMENT = {"type": "object", "properties": {"score": {"type": "integer"}}, "required": ["score"]}


@then(
    "judge {text}",
    drivers={"model": ["structured"]},
    schemas={"judgement": JUDGEMENT},
    outputs={"score": int},
)
def judge(ctx, text):
    """Judge a text."""
    answer = ctx.drivers.model.structured(text, JUDGEMENT, name="judgement")
    return Result(0, outputs={"score": answer.data["score"]})
```

- `skein check`, `skein plan` and the start of a run give each schema to the `precheck` of the driver class the step is bound to ([08](08-drivers.md#checks-before-a-call)). They use no network and no settings. A schema it refuses is `P039`, before any job.
- Behind a fake, the class that `contract` names is asked, so its limits are found too.
- A step whose own source calls `structured` and declares no `schemas` is the warning `R010` of `check` and `plan`. A step that builds its schema from its parameters declares the fixed part.
- The schemas are part of the step's contract: changing one changes the step's hash ([18](18-interface-and-packages.md)).

## The result cache

A step that is safe to repeat and whose answer depends only on its parameters (a model call, a pure transformation) can ask for its results to be reused: `@then("…", cache=True, …)`. `cache=True` on a line that is not safe is `P032`.

- **Key**: the SHA-256 of the canonical JSON of five parts:
  - the step hash;
  - the identity of the step's code (below);
  - the job's parameters, where every file-like value is replaced by a hash of its content: a `File` by the SHA-256 of its bytes; a `Folder` by the relative path and SHA-256 of each file; a `Rows` by its `sha256`, `count`, `format` and `header`; a `Slice` by those and `start` and `stop`; a `Chunk` by the SHA-256 of its bytes; a `$row` by the row's JSON;
  - for each driver, its binding name, `use` and non-secret settings (not its `options`: give what changes an answer as a setting);
  - the values of the non-secret variables the step reads.

  Secrets are never part of the key.
- **Code**: a change of a step's code is a miss. For a project step, the key has the hash of its file and of every file under the project root that it imports, directly or not, also inside a function; files of a virtual environment do not count. The code that runs is the code that is hashed: Skein compiles the files of a project from their source and reads and writes no `.pyc` of them; packages of a virtual environment keep theirs. For a step of an installed package, it has the distribution's name and version, and for an editable install also the hash of each `.py` file of the package. The code is not part of the step hash, so a changed step does not stop `resume`. A file that a step opens itself is not seen: give it to the step as a `file` or `folder` parameter.
- **Why it missed**: when the same step with the same parameters had a cached result before, `skein show` prints the first part that changed: `cache miss: code changed (steps/answer.py)`, `input changed (data/)`, `settings changed (model)` or `environment changed`. `--json` has it as `cache_miss`.
- **Input files** are hashed once, when the run starts: the hash of a file, and of each file of a folder, that a cached step reads from an input, a config value or a path in the flow. `<runs>/.cache/fingerprints.jsonl` remembers the hash of each file with its size and modification time, so an unchanged file is not read again in a later run. A file whose time changed but whose content did not keeps its results. `skein run --rehash` ignores what was remembered and reads every input again; use it after a change that kept the size and the time. The hashes are in the jobs, not in the plan: a changed input does not change the plan.
- **Store**: `<runs>/.cache/<key[:2]>/<key>/` holds `result.json`, `key.json` (the hash of each part of the key) and `files/`, written by the worker after a successful attempt (code 0, not a dry run), atomically: a temporary folder, then a rename.
- **Hit**: the worker finds the key before running the step, copies the files into the job's workdir, rewrites `File` outputs, and returns the stored result with `cached: true`. The step does not run, no driver is built, the result has no metrics. `result.json` and the run log's `step.finished` record carry `cached: true`. A broken entry is a miss.
- **On or off**: `[skein] cache = true` by default; `skein run --no-cache` turns it off for one run; `run_flow(..., cache=False)` is the default in tests. `skein cache clear` removes `<runs>/.cache/`, with the remembered hashes. A step that returns a `Rows` or `Folder` value is not cached.

## Methods

| Method | On | When it runs | Required |
|---|---|---|---|
| `run(ctx, **params)` | `Start`, `Given`, `When`, `Then`, `Watch`, `Otherwise` | every attempt | yes |
| `begin(ctx, **params)` | `Wait` | once, before the first check | no |
| `check(ctx, **params)` | `Wait` | every poll; returns `True` when done, or a `Result` | yes |
| `on_failure(ctx, error)` | `Given`, `When`, `Then`, `Wait`, `Otherwise` | once, after the last failed attempt | no |
| `cleanup(ctx)` | `Given`, `When`, `Then`, `Wait`, `Otherwise` | once per line execution, after success or failure | no |

Each method runs as its own job ([03](03-execution.md#3-executing-one-step-line)). Keep nothing on `self` between them. Write `on_failure` and `cleanup` so that running them twice is harmless: after a crash, resume runs an unfinished hook again. Defining a method the base class does not allow (for example `check` on a `Then` step) is an error when the step is loaded.

Steps cannot define `__init__`. A concrete class with a pattern must have its main method, which it may inherit. The `error` argument is a dictionary with `reason`, `message`, `code` and `attempt`. Hooks have a 60 s timeout. Except for a fallback that `on_failure` returns ([below](#results-and-codes)), their results and metrics cannot change the line's result or the run totals.

## What `ctx` offers

| Member | Meaning |
|---|---|
| `ctx.drivers.<name>` | The bound driver. Only the declared capabilities can be called; any other call raises. `"<name>" in ctx.drivers` says whether an optional one is bound. |
| `ctx.log` | A `StepLog` ([17](17-settings-and-services.md#the-api-steplog)): `debug`, `info`, `warning`, `error`, `exception` and `bind`, with `%` arguments and keyword fields. Goes to `step.log` and, prefixed, to the console when the job ends, and as a record to `step.jsonl`. Masked. |
| `ctx.workdir` | `steps/<NNNN>-<ref>/files/`, shared by this line execution's jobs. |
| `ctx.metrics.add(name, number)` | Counters such as `tokens` or `cost_usd`. The engine sums them into the run context. |
| `ctx.run_id`, `ctx.attempt`, `ctx.dry_run` | Facts about this job. |
| `ctx.idempotency_key` | A key that is the same for every attempt of this line execution and different for every other. Pass it to systems that accept one. |
| `ctx.once_key` | For a line with `ONCE` and a value: the hash of what is done once, the same in every run ([20](20-language.md#once-do-a-thing-once-over-all-runs)). Else `None`. |
| `ctx.failure` | For a step that runs under `OTHERWISE`: why the line above failed ([below](#a-step-for-otherwise)). Else `None`. |
| `ctx.env[name]` | A declared environment variable. |

A step cannot read the run context. Everything it needs arrives as a parameter, so the flow file shows the full data flow and the planner can check it. (`Watch` steps are the one exception: they observe the run; see [06](06-kinds.md#watch-steps).)

## A step for `OTHERWISE`

A line can say what is done instead when it fails ([20](20-language.md#otherwise-what-is-done-instead)). A task step may stand there as it is: a step that looks something up serves as a line and as an `OTHERWISE`. A step that makes sense only there is written with `@otherwise`, or as a subclass of `Otherwise`, with the fields of `@then`:

```python
from skein import otherwise, Result, Skip

ANSWERS = {"billing": "We look into your invoice.", "login": "Use the reset link."}


@otherwise("the standard answer for {label} is taken", outputs={"text": str, "sure": bool})
def standard_answer(ctx, label: str) -> Result | Skip:
    """Take the fixed answer of a label when the model gave none."""
    ctx.log.warning("no answer after %d attempts: %s", ctx.failure.attempts, ctx.failure.message)
    if label not in ANSWERS:
        return Skip(f"no standard answer for {label}")
    return Result(0, outputs={"text": ANSWERS[label], "sure": False})
```

| Field | Meaning |
|---|---|
| `ctx.failure.step` | the name of the line that failed: its `AS` name, else the name of its step |
| `ctx.failure.reason` | why, such as `timeout`, `unavailable`, `failed` or `interrupted` |
| `ctx.failure.message` | the text of the failure |
| `ctx.failure.unknown` | true when the attempt has ended and nobody knows whether the thing happened. It is false when another run may still work on the same thing: the reason is `interrupted` then |
| `ctx.failure.attempts` | how many attempts were made; 0 when the step of the line never ran |

- `Skip("why")` says that nothing has to be done: the line counts as skipped, with no outputs. Only the main method of a step under `OTHERWISE` may return it.
- A result under `OTHERWISE` is never taken from the result cache, nor put into it.
- A test runs such a step with a failure that it makes up: `skein.testing.run_step` ([12](12-testing.md#a-step-without-a-flow)).
- Under a line with `ONCE`, `ctx.once_key` is the hash of the key of that line. A step can look the thing up by it.
- The core has two such steps: `the line is skipped` ([06](06-kinds.md#the-built-in-step-the-line-is-skipped)) and, only under `ONCE`, `the line is done again` ([06](06-kinds.md#the-built-in-step-the-line-is-done-again)).

A step that looks whether a thing happened, for a [lost answer](20-language.md#a-lost-answer):

```python
from skein import otherwise, Result


@otherwise(
    "the mail to {address} is looked up in the outbox",
    drivers={"email": ["search_sent"]},
    outputs={"id": str},
)
def look_up_mail(ctx, address: str) -> Result:
    """Say whether the mail went out, when its answer was lost."""
    if not ctx.failure.unknown:
        return Result(1)  # a real failure: this step cannot help
    found = ctx.drivers.email.search_sent(to=address, key=ctx.once_key)
    return Result(0, outputs={"id": found["id"]}) if found else Result(1)
```

## A natural key

A step can say what makes one of its actions the same as another:

```python
@then("the mail {subject} is sent to {to}", drivers={"mail": ["send"]}, once="{to} {subject}")
def send(ctx, subject, to):
    """Send a mail."""
    ctx.drivers.mail.send(to, subject)
```

A line with `ONCE` and no value under this step is then done once for each value of the template ([20](20-language.md#once-do-a-thing-once-over-all-runs)). A value on the line wins. A line without `ONCE` is not changed by it.

- The template names parameters of the pattern, or `{text}`, the doc string.
- A parameter that is no plain value (`file`, `folder`, `json`, `list`, …) stands alone, as in `once="{data}"`. A file then counts by its content.
- Put a word or a mark between two parameters when their values can hold spaces, so that two actions never have the same text.

## Results and codes

```python
Result(0, outputs={...})            # ok
Result(2, outputs={...})            # a declared outcome, here "high_risk"
Result.fail("the diff is empty")    # code 1, a deliberate failure; not retried by default
Result.skip("not a merge request")  # START steps only: the run is skipped
Result.fallback({...}, "model refused")  # code 0 with a safe value instead of an answer
```

- `0` ok, `1` failed, `2`–`99` only if declared in `codes`.
- An undeclared code, an exception, a timeout or a worker crash is a failure with reason `error`, `timeout` or `crashed`.
- A driver error the step does not catch is a failure whose reason is the error's kind, for example `rate_limit` or `refusal` ([08](08-drivers.md#errors)).
- Outputs are checked against `outputs`: a missing name or a wrong type is a failure with reason `error`.
- Outputs are small values. Together they may not exceed `max_output_bytes` as JSON (default 1 MiB); return a `File` for anything large.

`Result.skip` has code 0, `skipped=True` and its explanation in `message`. A check that returns `False` becomes `Result(0, pending=True)` and commits no outputs. Failed, pending, skipped, `begin` and hook results cannot supply outputs, except a fallback from `on_failure`.

`Result.fallback(outputs, reason)` lets the line go on when the step has no real answer. Its outputs are checked like any other; it is never stored in the result cache; the metric `fallbacks` counts it; `skein show` marks the line `fallback (<reason>)`; and `ON [fallback]` can route on it. `on_failure` may return it too: after the last failed attempt the line then passes with those outputs instead of failing. The reason is in `message`, and `result.is_fallback` is true.

A dry run skips every `Wait` and any task with a capability that is not read-only. Such a line with outputs needs complete, correctly typed `dry_outputs`, or planning reports `P028`. Skipped dry-run lines run no hooks.

## Retry

| Situation | Retried by default |
|---|---|
| exception, timeout, worker crash, on a safe step | yes, up to `attempts` |
| the same, on a step that is not safe | no: 1 attempt |
| an error marked not retryable: `DriverError(retryable=False)`, a wrong output, an oversized output | never |
| `Result.fail(...)` (code 1) | no, unless `retry_on` includes `"failed"` |
| a declared code `2`–`99` | never |

A driver may already have made a failed call again before the step fails ([08](08-drivers.md#retries-of-a-call)). The two kinds of retries are independent, and the worst case is their product: 3 × 3 = 9 tries with the defaults.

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
