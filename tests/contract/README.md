# Contract tests

Checks that the fake drivers of the sample satisfy their contracts. See the [tests overview](../README.md).

## Contents

| File | What it tests |
|---|---|
| `__init__.py` | Package marker. |
| `test_sample_contracts.py` | Runs `contract_suite` against a fake of each sample contract. |

## Use

```console
uv run pytest tests/contract -q
```

## Dependencies

- `skein.testing`, `skein.sdk` and `skein_sample.drivers`.

## Rules

- A new capability in a sample contract needs a case here if the suite does not reach it.
