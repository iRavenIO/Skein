# 08 · Drivers

A driver is a step's way to reach the outside world. It has two parts that are kept apart on purpose.

| Part | What it is | Does I/O |
|---|---|---|
| **Contract** | A class that lists capabilities: name, signature, flags. | no |
| **Implementation** | A subclass of the contract. The real one, a caching one, a fake. | yes |

The planner needs only contracts. That is why the core and its tests need no real driver.

## A contract and an implementation

```python
# skein_drivers_gitlab/contract.py
from skein import Driver, capability


class GitLab(Driver):
    """Read and change merge requests."""

    env = ["GITLAB_URL", "GITLAB_TOKEN:secret"]

    @capability(read_only=True)
    def changed_files(self, mr: int) -> list[str]:
        """The paths changed by a merge request."""

    @capability(idempotent=True)
    def assign_reviewers(self, mr: int, users: list[str]) -> list[str]:
        """Set the reviewers. Setting the same reviewers twice changes nothing."""

    @capability()
    def post_note(self, mr: int, text: str) -> str:
        """Add a comment. Calling it twice adds two comments."""
```

```python
# skein_drivers_gitlab/http.py
from skein import Settings, setting


class GitLabHTTP(GitLab):
    class Config(Settings):
        url: str = setting(doc="The GitLab server, for example https://gitlab.example.com.")
        token: str = setting(secret=True, doc="A token with the api scope.")
        timeout_s: float = setting(30.0, doc="Seconds before one request gives up.")

    def changed_files(self, mr):
        changes = self._get(f"/merge_requests/{mr}/changes", self.config.url, self.config.token)
        return [c["new_path"] for c in changes["changes"]]
    ...
```

The contract keeps `env`, as before: it names variables the step may read. An implementation that needs its own values declares a `Config` instead ([Settings and services](#settings-and-services)). A setting of it can list variables that the project chooses ([17](17-settings-and-services.md#variables-of-a-binding)).

## Checks before a call

**A check that does not need the provider lives in the contract.** A contract may override `precheck`. The core calls it before every capability call, with the name of the capability and every parameter of the call, defaults included:

```python
class Model(Driver):
    def precheck(self, capability, params):
        if capability == "structured" and params["schema"].get("type") != "object":
            raise DriverError("the schema must be an object", kind="invalid_request")

    @capability(idempotent=True, answer_schema="schema")
    def structured(self, prompt: str, schema: dict[str, Any]) -> Completion:
        """Answer a prompt with JSON that matches a schema."""
```

- It runs for the real driver and for a fake, so a test with a fake fails where the real run would. An implementation does not call it.
- `super().structured(...)` inside an implementation does not run it a second time.
- `self.config` is `None` on a fake: a check uses the parameters only.
- `skein check` and `skein plan` call it for the schemas a step declares ([05](05-steps.md#schemas)), on a class without settings and with only `schema` and `name` in the parameters. A check that needs another parameter reads it with `params.get(...)`.
- `answer_schema` names the parameter that holds a JSON schema for the answer. A fake checks its scripted answer against that schema: the `data` of the answer when it is a dataclass with that field, else the whole answer. It knows `type` (also a list, with `null`), `enum`, `required`, `properties` and `items`; a mismatch is a `DriverError` of kind `invalid_request` that names the path.

## Features

Not every implementation of a contract can do everything its contract allows: one model provider takes images, another does not. A contract lists the optional features it knows, and each implementation the ones it offers:

```python
class Model(Driver):
    features = frozenset({"images", "structured"})   # what the contract knows
    ...

class TextModel(Model):
    features = frozenset({"structured"})             # what this implementation offers
```

- `Driver.features` is a `frozenset[str]`, empty by default. A fake is a subclass of the contract, so it offers every feature of its contract.
- A step reads the features of the driver it is bound to as `ctx.drivers.<name>.features`. It is not a capability: a step needs no declaration to read it, and it does not open the way to undeclared capabilities.
- A call that needs a feature the implementation lacks raises `DriverError(retryable=False)` before it does anything, with a message that names the implementation and the feature. Nothing is ignored in silence.
- `skein lint` rule `L027` checks that every implementation's `features` is a frozenset of text and a subset of its contract's ([18](18-interface-and-packages.md#skein-lint-checking-a-package)). The wiki page of a driver lists the features of each implementation.

## Settings and services

An implementation declares typed settings in a nested `Config` class; the core reads them from `config/drivers/<binding>.yaml`, then the environment, then the defaults ([17](17-settings-and-services.md#settings)).
Before a capability runs, the worker sets `self.config`, `self.log`, `self.metrics`, `self.project_root` and `self.once_key` on the driver ([17](17-settings-and-services.md#services-on-a-driver)). `self.once_key` is `ctx.once_key` of the job: a driver of a service that takes an idempotency key sends it when it is not `None`.
A driver without a `Config` works as before, and a driver never calls another driver.

`@capability()` with no flags means: changes something, and is not safe to repeat. `read_only=True` implies idempotent.

## Secrets a driver makes

Some services want a short-lived token that the driver gets for a key, such as the installation token of a GitHub App. The core cannot know this token, so the driver tells it:

```python
token = self._ask_for_token()
self.secret(token)              # before the token is used, printed or logged
```

- From then on the job masks the token like a secret from the environment, in every [form](10-security.md#secrets): in the log, the output of the process and its children, the outputs and the message of the step, the call records, the errors and the driver store. What was written before the call is not changed.
- Outside a run it does nothing, so a unit test of the driver needs no preparation. `skein config <binding> --probe` masks the token too.
- Call it once for each new token. Each job has a masker of its own. A driver object that serves several jobs, as in tests, gives each of them the tokens it made before.
- The driver store masks as well: a token in `self.store` comes back as `***`. Keep a token in the object, and get a new one in the next job.
- A value of fewer than 4 characters is not masked, as for every secret.
- `secret`, `excerpt`, `hide_secret`, `hide_with` and `job_excerpt` are names of `Driver`; `hide_secret`, `hide_with` and `job_excerpt` are for the worker. No contract may use them for a capability.

## Text of a service in a message

To show the answer of a service in an error or a log line, use `self.excerpt(text, limit=300)`. It masks first, then makes one line of the text, and shortens it then.

```python
raise DriverError(f"the service answered {status}: {self.excerpt(body)}", kind="unavailable")
```

- It takes a `str` and returns a `str`. Decode bytes first.
- It gives one line without control characters. Each run of white space and control characters becomes one space: C0, DEL, C1, U+2028, U+2029, the signs that turn the direction of writing and half a surrogate pair. Letters of every language stay, and U+200C and U+200D, which some words and joined emoji need.
- A secret that such a character, or another unseen one such as U+200B, cuts in two is masked as well.
- It puts `***` in place of every secret, cleans the text and then shortens it. The result has at most `limit` characters, and `...` after them when the text goes on. It never ends inside a `***` or inside an escape of JSON, so it may be a little shorter.
- It always replaces the secret settings of the driver and what `self.secret` was given. Outside a job, as in a test or a script, it replaces only those.
- In a job, the driver object that the worker gives to the step also replaces every secret that the job masks, in every form: those of all drivers and of the step, and those made during the run. The driver gets the result only, never the list of secrets.
- A driver object that you build by hand inside another one replaces its own secrets only. Shorten the text with the `self.excerpt` of the outer driver.
- Give it the whole text. It masks only as much of a long text as it needs.
- A package that calls it names the first version of the core that has it in its dependencies: `skein-core>=0.11.3`. The interface version stays 1.

## Errors

A driver raises `DriverError(message, retryable=None, kind=None, retry_after_s=None, data=None)`. A step may catch it and return a `Result`; if it does not, the line fails and its **reason is the kind** of the error:

| Kind | Retryable by default | Example |
|---|---|---|
| `rate_limit` | yes | HTTP 429 |
| `timeout` | yes | a read timeout |
| `unavailable` | yes | HTTP 5xx, an overloaded service |
| `auth` | no | HTTP 401, 403 |
| `not_found` | no | HTTP 404, an object that does not exist |
| `invalid_request` | no | HTTP 400, 409, 422, a rejected schema |
| `refusal` | no | a model that declines to answer |

- With a kind only, `retryable` follows the table. With `retryable` only, `False` gives `invalid_request` and `True` gives `unavailable`. With neither, the error is `unavailable` and retryable. An unknown kind is a `ValueError`.
- `retryable=False` tells the engine not to retry, even on a safe step. For `retry_on`, a driver error of any kind is an `error`.
- `retry_after_s` is the wait the provider asked for.
- `data` holds facts about the failure for the step that catches the error, as `error.data`: `{"status": 404}`, or `{"sent": False}` when the connection was never made and nothing can have happened. Without it, `error.data` is empty. Set `sent` to `False` only when it is certain: after a `timeout` or `unavailable` without it, a line with `ONCE` counts as [perhaps done](20-language.md#a-lost-answer) and is not done again by itself, unless the step only read so far. `data` is also in the [call record](#call-records), masked. Values that are not JSON become their `repr` there.
- `ModelRefusal(message)` is a `DriverError` of kind `refusal`.
- The metrics of a run count the calls that failed, by kind: `driver_errors.refusal`. The run summary and `skein show` print them.

Import `DriverError` and `ModelRefusal` from `skein.sdk`; `ModelRefusal` is in `skein` too.

## Retries of a call

The core makes a failed call again when it may pass: the capability is `idempotent` (or `read_only`) and the error is retryable and of kind `rate_limit`, `timeout` or `unavailable`. A driver writes no retry loop of its own. Every binding has two settings, which no `Config` declares (`skein lint` rule `L028`):

| Setting | Default | Meaning |
|---|---|---|
| `call_retries` | 3 | how often one call is tried; 1 turns retries off |
| `call_retry_max_wait_s` | 60 | the longest wait between two tries |

The wait is `retry_after_s` of the error when the provider gave one, else a random time up to 1 s, 2 s, 4 s and so on. Each retry is one warning in the step's log and counts in the metric `driver_retries`. `precheck` runs once, before the first try. A capability that is tried again calls another one of its driver without a second loop: there is one loop per call.

Retries of a call and [retries of a step](05-steps.md#retry) are independent. **The worst case is their product**: 3 × 3 = 9 tries with the defaults. `call_retries: 1` turns off the first kind, `Retry(attempts=1, ...)` the second.

A scripted fake, a driver object with its own config and a driver used outside a run are tried once.

## Calls at the same time

Lines that run in parallel ([20](20-language.md#sub-lines-of-per)) can call one service at the same moment. The setting `max_concurrent` of a binding limits that. It is 0 by default, which is no limit, and like `call_retries` no `Config` declares it.

```yaml
# config/drivers/model.yaml
max_concurrent: 2
```

Before a call, the core takes one of the binding's slots: a lock file `<run store>/.slots/<binding>/<k>.lock` with the process id in it. It gives the slot back after the call, the retries included. All runs with the same runs folder share the slots. They are files of one machine, also for workers with access `sync`: with a remote store ([16](16-placement.md)), each machine has its own slots, and the limit holds for each of them. The slot of a process that is gone is taken over. When a call had to wait, `extra.waited_s` of its record says how long. The wait counts for the time limit of the step.

A driver should call no other limited binding inside a call: two such calls could wait for each other. A scripted fake has no limit.

## The trace of a call

A service behind a driver may keep traces of its own. `self.trace` tells it where a call stands in the trace of the run:

```python
def ask(self, text):
    headers = {}
    if self.config.send_trace and self.trace:
        headers["traceparent"] = self.trace.traceparent
    return self._post(text, headers)
```

| Field | Meaning |
|---|---|
| `trace_id` | the trace of the run |
| `span_id` | this call, as in its [record](#call-records); all tries of one call have the same |
| `traceparent` | both, as the value of the [standard header](https://www.w3.org/TR/trace-context/) |

- `self.trace` is `None` outside a call and outside a job.
- It works in the thread of the call. Two calls at the same time each see their own.
- It does not ask whether the run is [traced](17-settings-and-services.md#tracing).
- A driver sends it only when a setting says so, and the setting is off by default. The id of a run is nobody else's business.

## Call records

Every capability call a step makes is one line in `calls.jsonl`, next to the `step.log` of the job:

| Field | Meaning |
|---|---|
| `binding`, `capability` | what was called |
| `started`, `duration_s` | when, in UTC, and for how long, retries included |
| `outcome`, `kind` | `ok` or `error`; the kind of the error, `error` for an exception that is not a `DriverError` |
| `error_data` | the `data` of the `DriverError`; empty for a call that passed and for any other exception |
| `retries` | how many more tries the core made |
| `input_tokens`, `output_tokens` | what the driver told with `usage`, over all tries; null when it told nothing |
| `dropped` | optional settings the provider did not accept |
| `extra` | anything else the driver told; `waited_s`: the wait for a [slot](#calls-at-the-same-time) |
| `line`, `branch` | the flow line; the branch is null outside parallel branches |
| `result_bytes` | the size of the answer: text and bytes as they are, anything else as JSON; null for a call that failed and for an answer without a JSON form |
| `flags` | `read_only` and `idempotent` of the capability, each true or false |
| `once` | the hash of the [`ONCE`](20-language.md) record of the job, as `self.once_key`; null without one |
| `otherwise`, `failure` | for a call of a step that runs under [`OTHERWISE`](20-language.md#otherwise-what-is-done-instead): the name of the step, and why the line failed (`step`, `reason`, `message`, `unknown`, `attempts`); else null |
| `tries` | for a call that was made more than once: each try with `started`, `duration_s` and `kind`, which is null for the one that worked |
| `content` | the file of the run with the request and the answer, when the run is [traced](17-settings-and-services.md#tracing) and the binding says `capture: full`; else null |
| `span_id`, `parent_span_id` | the call, and the span of the line's execution, which hangs under the span of its branch (`traceparent` and `parent_span_id` in `job.json`, [16](16-placement.md#3-the-run-store)) |

A driver tells what a call used as soon as the provider says so, also when the call then fails:

```python
def structured(self, prompt, schema):
    response = self._post(prompt, schema)
    self.usage(input_tokens=response.input, output_tokens=response.output, request=response.id)
    if response.refused:
        raise ModelRefusal("the model declined")
```

- `usage` adds the tokens of several tries; outside a call it is a `RuntimeError`. It works in the thread of the call.
- A capability that calls another one of the same driver is one call, the one the step made.
- The metrics of the line get `driver_calls`, `driver_errors.<kind>`, `driver_retries`, `input_tokens` and `output_tokens`. A worker that was stopped, by a timeout for example, returns no metrics; its finished calls are still in `calls.jsonl`.
- A line that passed (code 0) although one of its calls failed is marked `with driver errors` by [`skein show`](21-run-controls.md#skein-show-run-stop) and counted in the metric `driver_error_lines`. With `skein run --strict` such a run has exit status 5.
- Secrets are masked in the records.

## What a project uses

`skein uses` lists the hosts a project reaches and the values it gives to a contract ([11](11-config-cli-api.md#what-a-project-uses)). Only the driver knows which of its parameters mean that, so it says so in two class attributes:

```python
class Http(Driver):
    host_parameters = ("url",)          # these parameters of my capabilities name a host

    @capability(read_only=True)
    def get(self, url: str) -> str: ...


class Tracker(Driver):
    contract_values = ("action",)       # list the values of this parameter under the contract

    @capability()
    def act(self, action: str, subject: str) -> bool: ...


class HostedTracker(Tracker):
    host_parameters = ("config.base_url",)   # the host is this setting of the binding

    class Config(Settings):
        base_url: str = setting(doc="Where the tracker lives.")
```

| Attribute | Meaning |
|---|---|
| `host_parameters` | A tuple of names. A plain name is a parameter of a capability whose value is an address or a host. `config.<field>` is a setting of the implementation that holds one; it is listed as `drivers.<binding>.<field>`. `()` says that the driver reaches no host. `None`, the default, says nothing: `skein uses` then reports the binding as unknown. |
| `contract_values` | A tuple of parameters of capabilities. The literal values that lines give them are listed under the name of the contract. Empty by default. |

- A contract sets them for every implementation. An implementation may set its own, as `HostedTracker` does, because its settings are its own. A fake has those of its contract.
- They are read from a line through the step: the step must have a parameter with the same name as the parameter of the capability. A step that gives the driver another value than the line gave it must not use that name.
- They are not part of the contract that `implements` compares, and they change no hash.

## From capabilities to a safe step

```mermaid
flowchart LR
    A["Step declares<br/>drivers = gitlab: post_note"] --> B{"Every declared capability<br/>read-only or idempotent?"}
    B -- yes --> S["Safe step<br/>3 attempts by default<br/>re-run on resume"]
    B -- no --> U["Not safe<br/>1 attempt<br/>never re-run on resume"]
```

A step never states this itself. It follows from what the step declares, and the worker lets a step call only what it declared.

## Binding

A step names a driver (`"gitlab"`). `skein.toml` says which implementation that name means in this project:

```toml
[drivers.gitlab]
use = "skein_drivers_gitlab:GitLabHTTP"

[drivers.gitlab_public]                 # a second binding of the same contract
use = "skein_drivers_gitlab:GitLabHTTP"
env = { GITLAB_URL = "PUBLIC_GITLAB_URL", GITLAB_TOKEN = "PUBLIC_GITLAB_TOKEN" }

[drivers.model]
use = "drivers.model:CachedModel"       # a class in the project's own drivers/ folder
```

- There is no search order for drivers. A name is bound explicitly or it is a plan problem.
- To change a driver's behaviour, subclass the implementation in the project and point `use` at the subclass.
- `With gitlab = gitlab_public` under a line uses another binding for that one line. The planner checks that it implements the same contract.
- A binding can be a fake: `use = "fake:fixtures/mr42.yaml"` together with `contract = "skein_sample.drivers:GitLab"`.
- `--driver gitlab=fake:fixtures/mr42.yaml` on the command line replaces a binding for one run; the contract is taken from the binding it replaces: its `contract`, or the contract of the class its `use` names. Only a binding written as a fake in `skein.toml` needs `contract`.

`--driver name=use` requires an existing binding name. Tests can pass `driver_objects` keyed by binding name; planning uses each object's contract in place of the configured contract. Implementations receive the binding's `options` as constructor keyword arguments. A subclass cannot redeclare a capability with different safety flags.

## State

A driver object lives for one step job. It keeps nothing in memory from step to step. For anything that should last for the run, a driver has `self.store`, a small key-value store on disk under `.runs/<run-id>/driver-state/<name>/`:

```python
class CachedModel(HTTPModel):
    def classify(self, text, labels):
        key = self.store.key(text, labels)
        classify = super().classify
        return self.store.get_or(key, lambda: classify(text, labels))
```

The store holds JSON only and is masked like everything else in the run folder.

`<name>` is the binding name, including a binding selected by `With`. `DriverStore` provides `key`, `get`, `put` and `get_or`. It hashes keys into file names and writes values by atomic replacement. `get_or` distinguishes cached JSON null from a missing file.

## Fakes

`skein.testing.fake()` builds an implementation from any contract. It answers from a script, records every call, and never touches the network:

```python
from skein.testing import fake
from skein_drivers_gitlab import GitLab

gitlab = fake(GitLab, answers={"changed_files": ["src/pay.py"]})
gitlab = fake(GitLab, from_yaml="fixtures/mr42.yaml")
gitlab.calls            # [("changed_files", {"mr": 42}), ...]
```

The core ships the generic `fake()` (built in `skein.sdk`, exported from `skein.testing`); it ships no fake of any particular system. A fake script is YAML with one `answers:` mapping from capability name to a value, to `{$sequence: [...]}` for successive calls, or to `{$raise: "message"}`. A `samples:` mapping beside it (capability → parameter → value) gives the contract suite the parameters that the contract's `precheck` needs. One contract suite (`skein.testing.contract_suite`) runs against every implementation of a contract, the real one and the fake.

A fake stores each sequence's position under `$sequence:<name>` in the driver store, so it continues across jobs and resume. It repeats the last answer when the sequence ends. `$raise` produces a retryable `DriverError`. A mapping answers a dataclass return type, and mappings inside a list, a dict, an optional or another dataclass become dataclasses too (`list[Passage]` is a list of mappings in the script). Calls also go to the masked `calls.jsonl` in the binding's state folder. The contract suite uses sample arguments from parameter annotations and checks return types, one level into containers.

## What "the only way out" means

It is a contract, enforced in two real ways and not in a third:

| Enforced | How |
|---|---|
| A step can call only the capabilities it declared. | `ctx.drivers` exposes nothing else. |
| A step gets only the credentials of the drivers it declared. | The local executor passes only the declared environment variables. |
| **Not enforced by the core:** a step's Python code opening a socket or a file by itself. | It needs a sandbox; an executor that isolates a job, such as `docker` of the platform, and its network tags give one. |

`skein check --strict` flags step modules that import `socket`, `subprocess`, `requests`, `httpx` or `urllib` directly, as a review aid.
