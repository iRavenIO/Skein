# skein.look

The look of what a command writes: colour, the word of a state, tables and failures.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | The names that command packages use. |
| `screen.py` | `Screen`, `out` and `err`: whether an output is a terminal, how wide it is, whether it shows colour. The only file with an escape code. |
| `table.py` | `table` and `Cell`: lines whose columns stand under each other, cut at the width of the terminal. `wraps` names the column that goes on below itself instead. |
| `failures.py` | `failure`, `problem` and `problems`: a failure on the error stream. A program gets three lines; a person reads what to do before the reason. |
| `say.py` | `say`: one sentence with its state, such as `ok  exported 1 file to out`. `ended`: how the whole ended, with its word in bold and the command to run next last. `done`: the same for a command with one line, also for a program. `heading`: a title, and with `group` one that stands over others. `Next`: the command to run next. |
| `command.py` | `command`: a `skein` command as the person can run it, such as with `uv run`. |
| `parser.py` | `Parser`: the argument parser of `skein`, its commands and the worker, with `--color`. A person sees a help in groups; a program gets the text of `argparse`. |
| `trace.py` | The one line that a person sees for the frames of a Python traceback. |
| `run.py` | `RunView`: what is done, what goes on now and what waits in a run. In a terminal it writes over its own lines. |
| `codes.py` | `CODES`: for each problem code why it stops the work, and what to do when the problem does not say it. `FAILURES`: why a line failed, for each reason. |

## Use

```console
uv run python -c 'from skein import look; look.failure("no such shop", "The name is not in shops.toml.", "Add it.")'
```

Prints the three lines. [docs/11](../../../docs/11-config-cli-api.md#the-look-of-the-output) says when there is colour.

## Dependencies

- Imports: `skein.model`.
- Imported by: `skein.storage`, `skein.cli`, `skein.worker`, and command packages such as `skein-tools`.

## Rules

- What a row is about (a sentence, a key, a flow) is never cut. A long text goes on under its own column.
- A command to copy is never dim. `Screen.next` gives it the one form of every view: what it is for, dim and in lower case, and the command on the same line, or on the next one when it does not fit.
- A text and a time end at column 80 at most (`Screen.measure`), and no text stands in the column of the times. Below 60 columns (`Screen.narrow`) the texts of a row stand below its state and its time.
- The word of a result is bold, and no other coloured word is.
- No other module of the core has an escape code or asks whether a stream is a terminal.
- Bold for what matters, dim for the rest. Colour only on `ok`, `passed`, `waiting`, `paused` and `failed`, and only the named colours of the terminal. A coloured word is bold only in the line of a result.
- One empty line between two groups, none inside one. `Screen.gap` writes it when it is not there yet.
- A command to copy is never cut or broken.
- An output that is not a terminal is read by programs: nothing in it is cut, and its lines change only with a row in [tests/look/changes.md](../../../tests/look/changes.md).
- The names in `__all__` are part of interface 1 ([docs/18](../../../docs/18-interface-and-packages.md)).
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set the layer; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/look -q
```
