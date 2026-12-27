# tests/look

What each command of `skein` writes. The answers of before the new design are saved here, and a test compares the answers of today with them.

## Contents

| Name | What it is |
|---|---|
| `before/` | One file for each case: the exit code, the output and the error stream, with no terminal, as Skein wrote them before the new design. They are never made again; see the rules below for a new step of the core. |
| `cases.py` | The cases: every command in its usual cases and in its failures. |
| `capture.py` | Runs a case in a copy of `project/`. Run ids, folders and times become names such as `<run 1>`. |
| `save.py` | Writes the answers of all cases into a folder. |
| `picture.py` | Runs a case in a made-up terminal of a given width, and gives the lines that a person sees. |
| `pictures.py` | Writes these lines for each command into a folder, as in [after](after/README.md). |
| `project/` | The project the cases run in, small ones with one fault each, and `long/` with long names and sentences for the pictures. |
| `changes.md` | What is different from `before/`: one row for each change, with its reason. |
| `compare.py` | Finds the differences and the row that allows each of them. |
| `test_before.py` | Every command has a case, every difference has a row, and the JSON and the exit codes are the same. |
| `test_person.py` | What a person sees at 80 columns of each command that shows something, and that no line is wider than 40 columns in a terminal of 40, except a word that is longer. |

## Use

See what every command writes now:

```console
uv run python -m tests.look.save /tmp/look
diff -r tests/look/before /tmp/look
```

## Rules

- An output that a program reads changes only with a row in `changes.md` and a rule of the same name in `compare.py`.
- A file in `before/` does not change, with one exception: a new step of the core is written by hand into the lists of steps there, in the old form. A new case gets its file from the commit before the new design.

## Test

```console
uv run pytest tests/look -q
```
