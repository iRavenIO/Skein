# 18 · The interface, packages and their checks

Steps and drivers live in their own packages and repositories ([skein-drivers](https://github.com/iRavenIO/skein-drivers), [skein-steps](https://github.com/iRavenIO/skein-steps), and anyone else's). This document says what they may rely on, how a package says which version of it it was written for, how that is checked, and how each package gets its wiki pages.

## The interface

The **interface** is everything a package touches in the core. It has one number, `skein.interface` (also `skein.INTERFACE`). Since 0.9.0 it is **1**, and it is frozen: **a later version adds; it never removes a part or changes what one means.**

| Part | What is in it |
|---|---|
| Steps | the keyword decorators and base classes, their fields ([05 · Fields](05-steps.md#fields)), parameter and output types, `Result`, `Skip`, `File`, `Retry`, the methods a kind allows |
| `ctx` | every member in [05 · What ctx offers](05-steps.md#what-ctx-offers), with `StepLog` ([17](17-settings-and-services.md#the-api-steplog)) |
| Drivers | `Driver`, `capability` and its flags, `DriverError`, `DriverStore`, the services (`config`, `log`, `metrics`, `project_root`), `host_parameters` and `contract_values` ([08](08-drivers.md#what-a-project-uses)), `Settings` and `setting` |
| Protocols | what each other kind of package implements, with every method: `Kind` and the `Runtime` it gets, `Executor` and `Handle`, `RemoteStore` and `RemoteRoot`, `Source`, `Command`, `Service`, `Trigger`, `Tracer` |
| Testing | `fake()`, the fake script format, `run_flow` and the `Run` it returns, and the contract suites ([12](12-testing.md)) |
| Packaging | the entry point groups `skein.steps`, `skein.drivers`, `skein.kinds`, `skein.executors`, `skein.commands`, `skein.sources`, `skein.stores`, `skein.tracers` and `skein.triggers`, and `SKEIN_INTERFACE` (below) |
| Files | the fields of `job.json`, `result.json` and a record of `calls.jsonl`; where the files of a [run store](16-placement.md#3-the-run-store) are, with the journal segments and the lock of the engine |
| Commands | the JSON that `check`, `plan`, `run`, `show` and `runs summary` print ([11](11-config-cli-api.md)) |
| Problem codes | each code and what it says ([20](20-language.md)) |
| The flow language | everything in [04](04-flow-language.md) and [20](20-language.md) |

Anything else in `skein` (the engine, the planner, what the modules hold inside) is not part of the interface and may change in any release. The names that the Editor reads (in `skein.language` and `skein.planner.dataflow`, listed in [tests/unit/test_editor_names.py](../tests/unit/test_editor_names.py)) are not part of interface 1 and may change in any release.

[tests/unit/interface_1.txt](../tests/unit/interface_1.txt) lists the names, the arguments and the fields. `tests/unit/test_interface_1.py` compares them with the code and fails when one is gone or different. What a name means has its own tests and documents.

### What may change without a new interface number

Additions only: a new optional field with a default, a new `ctx` member, a new method on `StepLog`, a new optional argument, a new output type, a new problem code, a new field in a file or in printed JSON. A package must therefore ignore a field that it does not know. A new method of a protocol is optional: the core asks whether the package has it. A package written for interface 1 keeps working, unchanged, with every core release of interface 1.

What was added since 0.9.0. A package that needs one of these depends on that version of the core, such as `skein-core>=0.9.1,<2`:

| Since | Addition | For |
|---|---|---|
| 0.9.1 | `StartLine.secrets` | [trigger writers](#trigger-packages) |
| 0.9.1 | `skein.contract` on the span of every call, not only of a fake; `contract_name` for each driver in `job.json` | [tracers](#tracer-packages) |
| 0.9.1 | the exception `skein.sdk.tracers.SpansLost` | [tracers](#tracer-packages) |
| 0.9.2 | `--driver <service>=fake:FILE` for a service whose `contract` is a property | [services](17-settings-and-services.md#a-fake-in-place-of-a-service) |
| 0.9.2 | `setting(variables=True)` in the `Config` of a service | [services](17-settings-and-services.md#variables-of-a-service) |
| 0.9.2 | `accepted` and `starts` of the answer of `Skein.triggers` | [trigger writers](#trigger-packages) |
| 0.10.0 | `settled` in `run.json`, `Run.settled` and the JSON of `skein run` and `skein show`; `otherwise` of an execution; `otherwise` and `failure` of a call record | [settled failures](11-config-cli-api.md#settled-failures) |
| 0.10.0 | `@otherwise`, `Otherwise`, `Skip` and `ctx.failure`; `failure` in the `job.json` of such a step; `skein.testing.run_step` | [steps](05-steps.md#a-step-for-otherwise) |
| 0.10.0 | `lost` and `skipped` in a record of `ONCE`; `Skein.done_once` and `Skein.once_of_others` | [once records](09-data-and-context.md#once-records) |
| 0.10.0 | `skein.look`: `out`, `err`, `Screen`, `Cell`, `table`, `failure`, `problem`, `problems` and `say`. `Screen.command` writes a command to copy; `table(..., wraps=1)` lets one column go on below itself. `Screen.next` writes the command to run next behind the words that say what it is for; `failure(..., ends=False)` says that a result line follows | [command packages](11-config-cli-api.md#the-look-of-the-output) |
| 0.10.0 | the argument `text` of `Skein.check` and `Skein.scope_at`; `file` and `line` of each step in `skein list steps --json` | [editors](11-config-cli-api.md#a-text-that-is-not-saved) |
| 0.11.0 | `Skein.parts` with `Parts` and `Part`; `skein part`; `[ci] together` in `skein.toml` | [a run in parts](21-run-controls.md#a-run-in-parts-skein-part) |
| 0.11.0 | `skein.testing.parts_conformance` | [testing](12-testing.md#a-run-in-parts) |
| 0.11.0 | `skein.look.command`: a command of `skein` as the person can run it | [command packages](11-config-cli-api.md#the-look-of-the-output) |
| 0.11.3 | `Driver.excerpt` | [drivers](08-drivers.md#text-of-a-service-in-a-message) |
| 0.12.0 | `Driver.trace` | [drivers](08-drivers.md#the-trace-of-a-call) |

### What needs a new interface number

Anything that can break a package that follows the rules: a removed or renamed name, a changed signature or default, a changed meaning, a new required field, a stricter check that existing correct packages fail.

## Versions and the interface

| Interface | Core versions | What a package writes in its dependencies |
|---|---|---|
| 0 | 0.2.0 to 0.8.2 | `skein-core>=0.2,<0.9` |
| 1 | from 0.9.0 | `skein-core>=0.9,<2` |

The interface and the versions are separate numbers. Core 1.0 still has interface 1. Another interface would come with a new major version of the core, 2.0 at the earliest. A package counts its own versions as it likes.

A core refuses a package of another interface (`R008`). There is no mixing.

### From interface 0 to 1

What a package of interface 0 has to do:

1. Write `SKEIN_INTERFACE = 1` in its top-level `__init__.py`.
2. Depend on `skein-core>=0.9,<2`.
3. Take away what stands in the way: a setting named `call_retries`, `call_retry_max_wait_s`, `max_concurrent` or `capture` (`L028`), and flow examples in the language of before 0.7.0 (`skein migrate`, [11](11-config-cli-api.md)).
4. Run `skein lint`, its tests, and `skein docs`: each page names the interface.

## How a package declares it

The top-level `__init__.py` of every step or driver package:

```python
SKEIN_INTERFACE = 1
__version__ = "0.1.0"
```

When the registry loads an entry point of `skein.steps` or `skein.drivers`, it imports the entry point's top-level package and compares `SKEIN_INTERFACE` with `skein.INTERFACE`.

| Problem | Code |
|---|---|
| `SKEIN_INTERFACE` is missing, or differs from the core's | `R008`, naming the package, both numbers and what to upgrade |

A project's own `steps/` and `drivers/` folders are not packages and are not checked.

## `skein lint`: checking a package

```console
skein lint packages/files            # a package folder: its pyproject.toml and src/
skein lint packages/*                # several; a README.md in packages/ is left out
skein lint --json packages/files
```

`skein lint` imports the package from its folder (`<folder>/src` first when it exists), finds what it registers through its `pyproject.toml` entry points, and checks every rule below. It exits with status 0 when there are no problems and 2 otherwise. Each problem names the file, the line, the rule and the fix, like a plan problem; `--json` prints a list of `{"folder", "problems": [{"code", "message", "file", "line", "hint"}]}`.

### Package rules

| Code | Rule |
|---|---|
| `L001` | `SKEIN_INTERFACE` exists in the top-level `__init__.py` and equals `skein.INTERFACE`. For a package of interface 0 the hint says what to change. |
| `L002` | `__version__` equals the version in `pyproject.toml`. |
| `L003` | The package registers at least one entry point in a [group](#entry-point-groups), and each one loads. A [library](#a-library) registers none. |
| `L004` | The `skein-core` dependency allows only versions with the current interface: from 0.9 or later, to below 2 or earlier, such as `skein-core>=0.9,<2`. |
| `L005` | `README.md` exists and links to the package's wiki pages. |

### Entry point groups

| Group | An entry point names |
|---|---|
| `skein.steps` | a module with a step |
| `skein.drivers` | the contract class of a driver |
| `skein.executors` | the class of an executor ([07](07-executors.md)); its name is the `type` of an instance |
| `skein.stores` | the class of a [run store](#store-packages); its name is the scheme of the store's URL |
| `skein.triggers` | the class of a [trigger writer](#trigger-packages) |
| `skein.tracers` | the class of a [tracer](#tracer-packages); its name is what `[tracing] use` names |

A package may register in several groups. `L003` loads each entry point, and the rows from `skein.executors` on must give a class (`module:Class`). Whether the class does what its group asks is for the tests of the package.

### Store packages

The run store is a folder (`file://`), or a plugin for the scheme of `[store] url` in `skein.toml`. A package registers the plugin in the group `skein.stores`. The entry point's name is the scheme:

```toml
[project.entry-points."skein.stores"]
s3 = "skein_stores_s3:S3Store"
```

The plugin follows `RemoteStore`, and what it opens follows `RemoteRoot`. Both are in `skein.sdk`:

```python
class RemoteStore(Protocol):
    scheme: str
    def open(self, url: str, settings: Mapping[str, Any]) -> RemoteRoot: ...

class RemoteRoot(Protocol):
    conditional: bool                       # whether put(..., if_absent=True) is atomic
    def get(self, key: str) -> bytes: ...   # KeyError when there is no such object
    def put(self, key: str, data: bytes, *, if_absent: bool = False) -> bool: ...
                                            # False when if_absent and the object exists
    def list(self, prefix: str) -> list[str]: ...   # keys in order
    def delete(self, key: str) -> None: ...         # no error when absent
    def download(self, key: str, to: Path) -> None: ...   # streamed, for large objects
    def upload(self, path: Path, key: str) -> None: ...
```

- A key is relative to the URL's prefix, has `/` between its parts, and may hold spaces and any letter.
- `list` gives every key that starts with the text, whatever the number, so it reads all pages.
- `download` raises `KeyError` when there is no such object. The folder of the target exists.
- A request that fails for another reason raises `StoreError` (from `skein.sdk`) with a message that a person can act on. It holds no secret.
- `settings` are those of the driver binding that `[store] binding` names, with its secrets. Without that key, the binding with the name of the scheme counts, if there is one; else the settings are empty.
- A store that cannot do the condition of `put` has `conditional = False`, and may ignore it. Then Skein cannot promise that only one engine works on a run, and says so.
- A plugin only moves bytes. The core owns the local folder, the names of the keys and the order of the writes.
- Two packages for one scheme, or a plugin that cannot be loaded, give a warning, and the scheme counts as unknown.

`store_contract` tests a store. `make_root` opens it; each call gives a root for the same place, as several engines and workers would have it:

```python
from skein.testing import store_contract
from skein_stores_s3 import S3Store


def make_root():
    return S3Store().open("s3://bucket/test", {"endpoint_url": "http://127.0.0.1:9000"})


TestS3Store = store_contract(make_root)
```

The tests write below a prefix of their own and delete what they wrote. They cover `get`, `put` and its condition (also from eight threads at once), the order of `list` and a list of 1100 keys, `delete`, `download` and `upload` of a file of 17 MiB and of an empty one, keys with odd characters, and `KeyError` for a key that is not there.

### Executor packages

A package registers the class of an executor in the group `skein.executors`. What it must write, and its contract suite, is in [07](07-executors.md#executor-packages).

### Trigger packages

Nothing listens inside Skein. A platform starts a flow (cron, a CI system), and a trigger writer turns the `START` lines of a project into the configuration of its platform. A package registers one in the group `skein.triggers`; the entry point's name is the name of the writer:

```toml
[project.entry-points."skein.triggers"]
gitlab-ci = "skein_drivers_gitlab.triggers:GitLabCI"
```

`skein.sdk.triggers` has the protocol and what a writer gets:

```python
class Trigger(Protocol):
    name: str
    def accepts(self, start: StartLine) -> bool: ...
    def write(self, starts: Sequence[StartLine], project: ProjectInfo) -> dict[str, str]: ...
    def listen(self, starts: Sequence[StartLine], on_event: Callable[[dict], None]) -> None: ...
```

| Name | Meaning |
|---|---|
| `StartLine` | `flow`: the path of the flow from the project root. `step`: the name of its start step, and `step_id`: `module:Name`. `params`: the parameters that are known without a run, from the line and from `[config]`; an interval is in seconds. A parameter that only a run knows, and a secret, is left out. `secrets`: the names of the variables that can hold a secret of the flow, [below](#the-secrets-of-a-start-line). |
| `ProjectInfo` | `name`, `root` (an absolute path) and `timezone` of the project |
| `accepts` | whether the platform can start the flow as the line says |
| `write` | the files for the lines it accepted: path from the project root -> content. It touches no file, and the same lines give the same files in every order. |
| `listen` | for a later version; nothing calls it. Raise `NotImplementedError`. |
| `cron_of(start)` | a [schedule of the core](06-kinds.md#schedules) as the five fields of cron, for a writer whose platform reads those; None when cron cannot say it |

`Skein.triggers(names=None)` asks every installed writer, or the ones named, and gives the files as a `dict`. Its `refused` has the `START` lines that no installed writer accepts, and its `problems` has an `R011` for each. A writer that fails, or gives a path outside the project or one that another writer gave, is `R012`. The command `skein trigger init` is in [skein-tools](https://github.com/iRavenIO/skein-tools).

A line that one writer refuses and another accepts is not in `refused`. Two more parts of the answer show it: `accepted` has the lines that each writer took, by its name, and `starts` has all `START` lines that could be read. For the writer `github-actions`, which starts a schedule every 5 minutes at most:

```python
files = Skein(".").triggers(["github-actions"])
missed = [start for start in files.starts if start not in files.accepted["github-actions"]]
[start.flow for start in missed]  # ["flows/look-often.skein"], which has START every 2 minutes
```

`accepted` has only the writers that were asked. One that took no line has an empty tuple. One that cannot be loaded, or fails when it is asked, is not in it and is an `R012`. A writer that took a line and then fails to write it is in `accepted` and is an `R012` too, so read `problems` first.

#### The secrets of a start line

Some platforms give a job only the secrets that its file names, as GitHub Actions does. `StartLine.secrets` has those names, sorted, for example `("SIGN_KEY", "SKEIN_DRIVERS__MODEL__API_KEY")`:

- the secrets of the steps, drivers and services that a line of the flow uses, and the secret settings of the project that a line reads;
- those of the run store, of the tracer, and of the bindings that read the URIs in the flow.

There is never a value in it. The names follow from the project and not from the machine, so the files are the same whether or not a variable is set there. For that reason a name can also be one that a run does without:

- an optional secret setting;
- either variable of a binding with [`extends`](17-settings-and-services.md#one-binding-from-another): its own, or that of the binding it extends;
- a secret that a line reads on an executor instance which has it from its own platform.

A platform may give an empty text for a secret that nobody defined: a secret setting counts that as not set.

`trigger_contract` tests a writer. `starts` are lines that it accepts; without them, two schedules of the core:

```python
from skein.sdk.triggers import StartLine
from skein.testing import trigger_contract

TestGitLabCI = trigger_contract(
    GitLabCI, starts=[StartLine("flows/review.skein", "merge_request_opened", {"repo": "shop"})]
)
```

### Tracer packages

A tracer sends the [spans of a run](17-settings-and-services.md#tracing) somewhere. A package registers one in the group `skein.tracers`; the entry point's name is what `[tracing] use` names:

```toml
[project.entry-points."skein.tracers"]
otlp = "skein_tracing_otlp:Otlp"
```

`skein.sdk.tracers` has the protocol and the span:

```python
class Tracer(Protocol):
    name: str
    def export(self, spans: Sequence[Span], settings: Mapping[str, Any]) -> None: ...

@dataclass(frozen=True)
class Span:
    trace_id: str
    span_id: str
    parent_span_id: str | None  # None for the run
    kind: str                   # run, branch, line, attempt, call, retry
    name: str
    start: str                  # ISO 8601, UTC
    end: str
    status: str                 # ok, error
    attributes: dict[str, Any]  # JSON; the core has masked it
```

- The class is made without arguments, once in each exporter process. A nested `Config` declares its settings, as in a driver.
- `settings` has the values of `Config`, secrets too, and `run_dir`, the folder of the run on this machine.
- `export` returns when the spans are sent. An exception means that none of them counts as sent. The core tries again and waits longer each time, so a tracer has no retry loop of its own. The same span can come twice, with the same id.
- `export` raises `SpansLost(reason, count)` when the batch is done and `count` of its spans were not taken, for good. The core goes on with the next spans, and the run ends with a warning such as "3 spans were lost: …". See the example below.
- Inner spans come before the ones around them, since a span is sent when it ends.
- The text of an exception is masked and stands in the run log.
- The class may have `problems(self, settings) -> list[str]`: what is wrong with these settings and can be known before a run, such as an address without `http://`. An empty list means nothing. `skein check` reports each text as a problem at `[tracing]` and ends with 2. `skein run` prints them in one line of warning before the first step, goes on, and keeps its exit status.
- `problems` gets the values of `Config`, secrets too, and no `run_dir`. A secret without a value is not in them: say nothing about it. It is not called while the settings themselves have another problem. It sends nothing and does not wait for the network.
- `problems` runs in a process of its own, which gets the settings through a pipe, and what it prints is thrown away. Anything but a list of texts, also an error or `sys.exit`, is the problem "it cannot check its settings: …". After 10 s the process is stopped: `skein check` then warns that it could not check, which is no problem, and `skein run` says so and goes on. It also ends when `skein` itself is ended. Only the first 20 texts are kept, with "and N more", and each is cut at 300 characters after it is masked.
- Every text is masked. In an address that is all before the last `@`, the query and the fragment. A tracer without the method works as before; the interface stays 1.

Raise `SpansLost` only for an answer that would be the same the next time, such as a backend that took a part of the batch, or refused it as wrong or too large. For a backend that is away or busy, raise anything else:

```python
from skein.sdk.tracers import SpansLost

class Otlp:
    name = "otlp"

    def export(self, spans, settings):
        status, rejected, message = send(spans, settings)  # no connection: its exception goes on
        if status in (400, 413):
            raise SpansLost(f"{status}: {message}", len(spans))
        if status != 200:
            raise ConnectionError(f"{status}: {message}")
        if rejected:
            raise SpansLost(message, rejected)
```

`tracer_contract` tests a tracer. `settings` are values with which it can send, such as the address of a receiver in the test; with `broken`, values with which it cannot, the suite also checks that it says so:

```python
from skein.testing import tracer_contract

TestOtlp = tracer_contract(
    Otlp, settings={"endpoint": RECEIVER}, broken={"endpoint": "http://127.0.0.1:1"}
)
```

### A library

A package that holds only shared code for other packages, such as the base class of generated drivers, has no step and no driver to register. It says so in its `pyproject.toml`:

```toml
[tool.skein]
library = true
```

`L003` then asks for no entry point, and refuses one in the [groups](#entry-point-groups). The other package rules hold as they are. Without the mark a forgotten entry point is an `L003`. A driver package may import a library: `L025` is about packages that register a driver.

### Step rules

| Code | Rule |
|---|---|
| `L010` | One step per module. |
| `L011` | A description, a description for every parameter (`params`), and at least one example. |
| `L012` | Every example line parses and matches the step's own pattern ([04](04-flow-language.md)). |
| `L013` | Every output has a type from [05 · Output types](05-steps.md#output-types), `object` and `Folder` included. |
| `L014` | A step with outputs that a dry run would skip (any capability that is not read-only, or a `Wait`) has complete, typed `dry_outputs`. |
| `L015` | Every driver it declares is a contract registered by an installed package or by this one, and every capability it lists exists there. |
| `L016` | The module has a test: a file under `tests/` whose name contains the step's name. |

### Driver rules

| Code | Rule |
|---|---|
| `L020` | Every capability has a docstring and type hints on every parameter and the return value. |
| `L021` | Every implementation registered or exported by the package overrides every capability of its contract. |
| `L022` | Every `Config` field has a `doc`; a secret has no default other than `None`. |
| `L023` | `fixtures/<contract name in lower case>.yaml` exists, loads as a fake script, and names only capabilities of the contract. |
| `L024` | The contract suite passes for the fake built from that fixture, with the `samples` of the fixture. (Implementations are tested by the package's own tests, which may need settings or mocks.) |
| `L025` | No module of the package imports another driver package, except one whose contract it implements. |
| `L026` | The contract module imports nothing outside its own package, the standard library, `skein`, and `typing` helpers: a contract never needs a provider SDK. |
| `L027` | Every implementation's `features` is a frozenset of text, and each of them is a feature of its contract ([08 · Features](08-drivers.md#features)). |
| `L028` | No `Config` declares `call_retries`, `call_retry_max_wait_s`, `max_concurrent` or `capture`: every binding has them ([08](08-drivers.md#retries-of-a-call)). |

`L016` and `L024` are the only rules that look at tests or run code; all others read the package.

Each package is checked in a process of its own, which may take 120 s (`L003` when it takes longer). The size of a contract is no reason for that: a generated contract with 2000 capabilities takes about 2 s. `L024` runs the suite on one fake, so a `$sequence` of the fixture gives its first answer.

## `skein docs`: wiki pages

```console
skein docs packages/files --out wiki/          # write the pages
skein docs packages/* --out wiki/ --check      # exit 1 if a page is missing or out of date
```

`skein docs` writes one Markdown page for each thing that the package registers, and `Home.md`, an index of every page with one line each. Pages are generated from the code, so they cannot drift from it. The output is the same on every machine: sorted, with no dates and no absolute paths.

| Page | Name | Holds |
|---|---|---|
| A driver | `driver-<binding name>.md` (`driver-files.md`) | the contract's docstring; each capability with signature, docstring, flags and whether it makes a step safe; each implementation with its `use` line, its settings (name, type, default, secret, doc, YAML key, environment variable) and how to install it, with its extra; the fixture as an example fake script; the interface number |
| A step | `step-<name>.md` (`step-classify_rows.md`) | keyword and pattern; description; parameters; outputs; codes; drivers and capabilities; safe or not; retry and timeout; dry outputs; examples as a `skein` block; the package and the interface number |
| An executor, a store, a tracer, a trigger writer | `executor-<name>.md`, `store-<name>.md`, `tracer-<name>.md`, `trigger-<name>.md` (`store-s3.md`) | the docstring of the class; the package, the entry point group and the interface number; the lines of `skein.toml` that name it; how to install it; the settings of a tracer. What an executor or a store takes beside that belongs in the docstring |
| `Home.md` | | the drivers, the steps by keyword, then the others, each with a link and the first sentence of its docstring |

The install line is one command, `uv add <name>`, with the extra of the implementation if it has one. A package with a classifier `Private ::` is not on PyPI, so its line is `uv add "<name> @ git+<repository>#subdirectory=<folder>"`. The repository is `Repository` under `[project.urls]`, or else the `origin` of the package's repository.

The text of docstrings is shown with two changes. A relative link becomes plain text. A version at the end of the first paragraph is left out when it is not a plain number.

A driver page starts with the first paragraph of the contract's docstring. The rest comes under "About". A page longer than 400 KB is split: it becomes an index, with a page `driver-<name>--<group>.md` for each group. The groups are the lines `- group: capability, capability` of the contract's docstring.

A package may add a hand-written page `wiki/<page>.extra.md`; `skein docs` puts it before the first `##` heading of the generated page, under "Notes" unless it starts with a heading of its own. Everything else in `wiki/` is generated: edit the code, not the page.

On GitHub, the `wiki/` folder is the wiki: it is read in the repository.

## The checks

Every step or driver repository has the same checks. `make check` runs them, and it is the gate before a push:

```mermaid
flowchart LR
    A["ruff · format · mypy"] --> B["pytest<br/>no network"]
    B --> C["skein lint packages/*<br/>the interface rules"]
    C --> D["skein docs --check<br/>wiki up to date"]
    D --> E["lock file<br/>public PyPI only"]
```

A change that adds or changes a step or driver passes all five. In the repositories of iRavenIO GitHub runs them on every pull request.

## Where the code goes

| Module | Holds |
|---|---|
| `skein/__init__.py` | `INTERFACE = 1` |
| `registry/interface.py` | reading `SKEIN_INTERFACE`, `R008` |
| `sdk/stores.py`, `registry/stores.py` | loading a store plugin; the settings it gets |
| `sdk/triggers.py`, `api/triggers.py`, `builtin/crontab.py` | the protocol of a trigger writer; `Skein.triggers`; the writer `crontab` |
| `sdk/tracers.py`, `builtin/file_tracer.py` | the protocol of a tracer; the tracer `file` |
| `lint/` | `skein lint`: `package.py`, `steps.py`, `drivers.py`, one function per rule |
| `wiki/` (`skein.wiki`) | `skein docs`: page builders and the check |

`skein.lint` and `skein.wiki` sit on one layer between `skein.cli` and `skein.testing`: they may use the registry (which holds the shared package loader, `registry/package.py`), the planner and the testing helpers, and only the CLI imports them. Each imports the package in a child process (`python -m skein.lint.worker`, `python -m skein.wiki.worker`), so a broken package cannot break the command.
