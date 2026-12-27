# Quickstart example

The smallest Skein project: one flow, one step, no drivers. The [root README](../../README.md) walks through it.

## Contents

| Name | What it is |
|---|---|
| `skein.toml` | Names the step folder `steps/`. |
| `flows/` | `hello.skein`: one scenario with the line `THEN greet {input.name}`. |
| `steps/` | `hello.py`: the step `greet`. |

## Use

From this folder, with the repository environment (`uv sync` at the root):

```console
uv run skein check
uv run skein run flows/hello.skein --input name=Ada
uv run skein show last
```

```text
$ skein run flows/hello.skein --input name=Ada
flows/hello.skein  1 scenario, 1 line

ok       line 3  greet {input.name}  Main                                  0.2 s
         greeting Ada

passed   1 line in 0.2 s
         see it with: skein show 20261224-202032-a0d4
```

`show` prints `greeting: "Hello, Ada!"`. Each run writes a folder under `.runs/`.

## Dependencies

- Depends on the core in [src/skein](../../src/skein/README.md).
- `tests/smoke/test_quickstart.py` checks it against the quickstart section of the root README.

## Rules

- The root README shows these files: the flow and its output at the top, the other two under "Quickstart". They must stay equal. Change both together.

## Test

```console
cd ../..
uv run pytest tests/smoke/test_quickstart.py -q
```
