# 08 · Drivers

A driver is a step's way to reach the outside world. It has two parts that are kept apart on purpose.

| Part | What it is | Does I/O |
|---|---|---|
| **Contract** | A class that lists capabilities: name, signature, flags. | no |
| **Implementation** | A subclass of the contract. The real one, a caching one, a fake. | yes |

The planner needs only contracts. That is why the core, its tests and phase 1 can exist before any real driver does.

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

The contract keeps `env`, as before: it names variables the step may read. An implementation that needs its own values declares a `Config` instead (next section).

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
Before a capability runs, the worker sets `self.config`, `self.log`, `self.metrics` and `self.project_root` on the driver ([17](17-settings-and-services.md#services-on-a-driver)).
A driver without a `Config` works as before, and a driver never calls another driver.

`@capability()` with no flags means: changes something, and is not safe to repeat. `read_only=True` implies idempotent.

## Errors

A driver raises `DriverError(message, retryable=True)`. A step may catch it and return a `Result`; if it does not, the line fails with reason `error`. `retryable=False` (a missing object, a rejected request) tells the engine not to retry, even on a safe step.

Import `DriverError` from `skein.sdk.driver`.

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
- `--driver gitlab=fake:fixtures/mr42.yaml` on the command line replaces a binding for one run; the contract is taken from the binding it replaces.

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

The core ships the generic `fake()` (built in `skein.sdk`, exported from `skein.testing`); it ships no fake of any particular system. A fake script is YAML with one `answers:` mapping from capability name to a value, to `{$sequence: [...]}` for successive calls, or to `{$raise: "message"}`. One contract suite (`skein.testing.contract_suite`) runs against every implementation of a contract, the real one and the fake.

A fake stores each sequence's position under `$sequence:<name>` in the driver store, so it continues across jobs and resume. It repeats the last answer when the sequence ends. `$raise` produces a retryable `DriverError`. A mapping answers a dataclass return type, and mappings inside a list, a dict, an optional or another dataclass become dataclasses too (`list[Passage]` is a list of mappings in the script). Calls also go to the masked `calls.jsonl` in the binding's state folder. The contract suite uses sample arguments from parameter annotations and checks return types, one level into containers.

## What "the only way out" means in V1

It is a contract, enforced in two real ways and not in a third:

| Enforced | How |
|---|---|
| A step can call only the capabilities it declared. | `ctx.drivers` exposes nothing else. |
| A step gets only the credentials of the drivers it declared. | The local executor passes only the declared environment variables. |
| **Not enforced in V1:** a step's Python code opening a socket or a file by itself. | It needs a sandbox; that comes with the Docker executor and its network tags. |

`skein check --strict` flags step modules that import `socket`, `subprocess`, `requests`, `httpx` or `urllib` directly, as a review aid.
