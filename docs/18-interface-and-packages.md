# 18 · The interface, packages and their checks

Steps and drivers live in their own packages and repositories ([skein-drivers](https://github.com/iRavenIO/skein-drivers), [skein-steps](https://github.com/iRavenIO/skein-steps), and anyone else's). This document says what they may rely on, how a package says which version of it it was written for, how that is checked, and how each package gets its wiki pages.

## The interface

The **interface** is everything a step or driver package touches in the core. It has one number, `skein.INTERFACE`. Today it is **0**.

| Part | What is in it |
|---|---|
| Steps | the keyword decorators and base classes, their fields ([05 · Fields](05-steps.md#fields)), parameter and output types, `Result`, `File`, `Retry`, the methods a kind allows |
| `ctx` | every member in [05 · What ctx offers](05-steps.md#what-ctx-offers), with `StepLog` ([17](17-settings-and-services.md#the-api-steplog)) |
| Drivers | `Driver`, `capability` and its flags, `DriverError`, `DriverStore`, the services (`config`, `log`, `metrics`, `project_root`), `Settings` and `setting` |
| Testing | `fake()`, the fake script format, `contract_suite`, `run_feature` and the `Run` it returns |
| Packaging | the entry point groups `skein.steps` and `skein.drivers`, and `SKEIN_INTERFACE` (below) |
| The feature language | everything in [04](04-feature-language.md) a step pattern or example line uses |

Anything else in `skein` (the engine, the planner, the storage layout) is not part of the interface and may change in any release.

### What may change without a new interface number

Additions only: a new optional field with a default, a new `ctx` member, a new method on `StepLog`, a new optional argument, a new output type. A package written for interface 0 keeps working, unchanged, with every core release of interface 0.

### What needs a new interface number

Anything that can break a package that follows the rules: a removed or renamed name, a changed signature or default, a changed meaning, a new required field, a stricter check that existing correct packages fail.

## Versions follow the interface

| Interface | Core versions | Package versions |
|---|---|---|
| 0 | `0.x` | `0.x` |
| 1 | `1.x` | `1.x` |

The **major version is the interface number**, for the core and for every step and driver package. When the interface changes from 0 to 1:

1. the core sets `INTERFACE = 1` and releases `1.0.0`, with a migration section in `CHANGELOG.md`;
2. every package in skein-drivers and skein-steps is updated, sets `SKEIN_INTERFACE = 1` and releases `1.0.0`, in the same week;
3. a core of interface 1 refuses packages of interface 0 (`R008`), and the other way round. There is no mixing.

Package dependencies state the matching range: `skein>=0.2,<1` for interface 0.

## How a package declares it

The top-level `__init__.py` of every step or driver package:

```python
SKEIN_INTERFACE = 0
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
skein lint packages/*                # several
skein lint --json packages/files
```

`skein lint` imports the package from its folder (`<folder>/src` first when it exists), finds its steps and drivers through its `pyproject.toml` entry points, and checks every rule below. It exits with status 0 when there are no problems and 2 otherwise. Each problem names the file, the line, the rule and the fix, like a plan problem; `--json` prints a list of `{"folder", "problems": [{"code", "message", "file", "line", "hint"}]}`.

### Package rules

| Code | Rule |
|---|---|
| `L001` | `SKEIN_INTERFACE` exists in the top-level `__init__.py` and equals `skein.INTERFACE`. |
| `L002` | The major version in `pyproject.toml` equals the interface; `__version__` equals the `pyproject.toml` version. |
| `L003` | The package registers at least one entry point in `skein.steps` or `skein.drivers`, and each one loads. |
| `L004` | The `skein` dependency allows exactly the current interface's major versions (`<1` for interface 0). |
| `L005` | `README.md` exists and links to the package's wiki pages. |

### Step rules

| Code | Rule |
|---|---|
| `L010` | One step per module. |
| `L011` | A description, a description for every parameter (`params`), and at least one example. |
| `L012` | Every example line parses and matches the step's own pattern ([04](04-feature-language.md)). |
| `L013` | Every output has a type from [05 · Output types](05-steps.md#output-types). |
| `L014` | A step with outputs that a dry run would skip (any capability that is not read-only, or a `Wait`) has complete, typed `dry_outputs`. |
| `L015` | Every driver it declares is a contract registered by an installed package or by this one, and every capability it lists exists there. |
| `L016` | The module has a test: a file under `tests/` whose name contains the step's name. |

### Driver rules

| Code | Rule |
|---|---|
| `L020` | Every capability has a docstring and type hints on every parameter and the return value. |
| `L021` | Every implementation registered or exported by the package overrides every capability of its contract. |
| `L022` | Every `Config` field has a `doc`; secrets have no default. |
| `L023` | `fixtures/<contract name in lower case>.yaml` exists, loads as a fake script, and names only capabilities of the contract. |
| `L024` | The contract suite passes for the fake built from that fixture. (Implementations are tested by the package's own tests, which may need settings or mocks.) |
| `L025` | No module of the package imports another driver package. |
| `L026` | The contract module imports nothing outside the standard library, `skein`, and `typing` helpers: a contract never needs a provider SDK. |
| `L027` | Every implementation's `features` is a frozenset of text, and each of them is a feature of its contract ([08 · Features](08-drivers.md#features)). |

`L016` and `L024` are the only rules that look at tests or run code; all others read the package.

## `skein docs`: wiki pages

```console
skein docs packages/files --out wiki/          # write the pages
skein docs packages/* --out wiki/ --check      # exit 1 if a page is missing or out of date
```

`skein docs` writes one Markdown page per driver contract and per step, and `Home.md`, an index of every page with one line each. Pages are generated from the code, so they cannot drift from it. The output is the same on every machine: sorted, with no dates and no absolute paths.

| Page | Name | Holds |
|---|---|---|
| A driver | `driver-<binding name>.md` (`driver-files.md`) | the contract's docstring; each capability with signature, docstring, flags and whether it makes a step safe; each implementation with its `use` line, its settings (name, type, default, secret, doc, YAML key, environment variable) and its install extra; the fixture as an example fake script; the interface number |
| A step | `step-<name>.md` (`step-classify_rows.md`) | keyword and pattern; description; parameters; outputs; codes; drivers and capabilities; safe or not; retry and timeout; dry outputs; examples as a feature snippet; the package and the interface number |
| `Home.md` | | the drivers, then the steps by keyword, each with its one-line description and a link |

A package may add a hand-written page `wiki/<page>.extra.md`; `skein docs` appends it to the generated page under "Notes". Everything else in `wiki/` is generated: edit the code, not the page.

On GitHub, the `wiki/` folder is the wiki: it is read in the repository. (Publishing it to the GitHub Wiki tab is a later choice and needs no change here.)

## The checks in CI

Every step or driver repository runs the same pipeline on every push and pull request:

```mermaid
flowchart LR
    A["ruff · format · mypy"] --> B["pytest<br/>no network"]
    B --> C["skein lint packages/*<br/>the interface rules"]
    C --> D["skein docs --check<br/>wiki up to date"]
    D --> E["lock file<br/>public PyPI only"]
```

A pull request that adds or changes a step or driver passes all five, and its description follows the repository's pull request template.

## Where the code goes

| Module | Holds |
|---|---|
| `skein/__init__.py` | `INTERFACE = 0` |
| `registry/interface.py` | reading `SKEIN_INTERFACE`, `R008` |
| `lint/` | `skein lint`: `package.py`, `steps.py`, `drivers.py`, one function per rule |
| `wiki/` (`skein.wiki`) | `skein docs`: page builders and the check |

`skein.lint` and `skein.wiki` sit on one layer between `skein.cli` and `skein.testing`: they may use the registry (which holds the shared package loader, `registry/package.py`), the planner and the testing helpers, and only the CLI imports them. Each imports the package in a child process (`python -m skein.lint.worker`, `python -m skein.wiki.worker`), so a broken package cannot break the command.
