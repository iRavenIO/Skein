# docs

The specification of Skein. It says what the code in [src/skein](../src/skein/README.md) must do. To learn what Skein is, start with the [root README](../README.md), then read the files here in number order.

## Contents

| File | Title |
|---|---|
| `01-concepts.md` | [01 · Concepts](01-concepts.md) |
| `02-architecture.md` | [02 · Architecture](02-architecture.md) |
| `03-execution.md` | [03 · Execution](03-execution.md) |
| `04-flow-language.md` | [04 · Flow language](04-flow-language.md) |
| `05-steps.md` | [05 · Steps](05-steps.md) |
| `06-kinds.md` | [06 · Kinds](06-kinds.md) |
| `07-executors.md` | [07 · Executors](07-executors.md) |
| `08-drivers.md` | [08 · Drivers](08-drivers.md) |
| `09-data-and-context.md` | [09 · Data and context](09-data-and-context.md) |
| `10-security.md` | [10 · Security](10-security.md) |
| `11-config-cli-api.md` | [11 · Configuration, CLI and Python API](11-config-cli-api.md) |
| `12-testing.md` | [12 · Testing](12-testing.md) |
| `13-project-structure.md` | [13 · Project structure](13-project-structure.md) |
| `14-roadmap.md` | [14 · Roadmap](14-roadmap.md) |
| `15-failure-modes.md` | [15 · Failure modes](15-failure-modes.md) |
| `16-placement.md` | [16 · Placement and data across backends](16-placement.md) |
| `17-settings-and-services.md` | [17 · Settings and services](17-settings-and-services.md) |
| `18-interface-and-packages.md` | [18 · The interface, packages and their checks](18-interface-and-packages.md) |
| `19-large-sources.md` | [19 · Large sources: outlines over rows and over bytes](19-large-sources.md) |
| `20-language.md` | [20 · The flow language](20-language.md) |
| `21-run-controls.md` | [21 · Run controls and command packages](21-run-controls.md) |
| `DECISIONS.md` | [Decisions](DECISIONS.md) |
| `logo/` | The logo for a light and for a dark ground. Both are copies: never change them here. |

## Use

Find where a problem code or a keyword is defined, for example:

```console
grep -n 'P035' docs/*.md
```

## Dependencies

- The code and the tests follow these files.
- `tests/docs/`, `tests/test_docs_examples.py`, `tests/unit/test_docs_examples.py` and `tests/test_matrix_complete.py` read them.

## Rules

- The documents decide. If code and documents disagree, the code is wrong.
- [20-language.md](20-language.md) is the whole specification of the language. No other document may name a keyword or a code that does not exist.
- A flow is a `skein` block, and every one must parse. An output is a `text` block.
- Every row of the test matrix in [12-testing.md](12-testing.md) has a test.
- A decision taken during implementation goes into [DECISIONS.md](DECISIONS.md).

## Test

```console
uv run pytest tests/docs tests/test_docs_examples.py tests/unit/test_docs_examples.py tests/test_matrix_complete.py -q
```

## Not finished

[14-roadmap.md](14-roadmap.md) lists the phases after the current one.
