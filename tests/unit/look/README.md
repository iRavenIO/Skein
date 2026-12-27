# unit/look

The look of what a command writes. The package under test is [src/skein/look](../../../src/skein/look/README.md).

| File | What it tests |
|---|---|
| `test_as_started.py` | A command to copy is the one that the person can run. |
| `test_command.py` | A command that a person copies stands on one line. |
| `test_said_once.py` | What a person reads of a failure: one form of the next command, short paths, one cause. |
| `test_screen.py` | When there is colour, the width of a terminal, the styles, the words of the states, the ellipsis. |
| `test_table.py` | Lined-up columns, what is cut in a narrow terminal, and that nothing is cut elsewhere. |
| `test_failures.py` | The three lines of a failure, in a terminal and elsewhere, and that each problem code has its reason. |
| `test_parser.py` | A mistake in the arguments, and `--color` before and after the command. |
| `test_run.py` | The view of a run: rows that are written over, what waits, a narrow terminal, a pipe with colour. |
| `test_say.py` | One sentence with its state, for a person and for a program. |
| `test_trace.py` | A person sees one line of a Python traceback: where the step stopped. |
| `support.py` | A stream that says it is a terminal, and screens of a given width. |

## Test

```console
uv run pytest tests/unit/look -q
```
