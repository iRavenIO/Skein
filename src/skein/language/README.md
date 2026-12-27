# skein.language

Turns the text of a flow file into the model. It does not match steps and does not run anything.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Package docstring only. |
| `lexer.py` | `lex`: text to logical lines. |
| `parser.py` | `parse`: logical lines to a `Feature`, with every problem collected. |
| `keywords.py` | Keywords, marks, conditions, durations and sizes. |
| `marks.py` | The marks of `WITH`, `ONCE`, `REQUIRES`, `NEEDS` and `SERVE`. |
| `references.py` | Parses `{...}` references. |
| `errors.py` | `SyntaxProblem` with file, line and column. |

## Use

```console
uv run python -c 'from skein.language.lexer import lex; lines, problems = lex("FLOW: Hello\n  SCENARIO: Main\n    THEN greet {input.name}\n"); print(len(lines), problems)'
```

Prints `3 []`.

## Dependencies

- Imports: `skein.model`.
- Imported by: `skein.planner`, `skein.sdk`.

## Rules

- [docs/20](../../../docs/20-language.md) is the specification of the language. If the code and the document disagree, the code is wrong.
- A syntax error is a problem with a place in the file, not an exception for the caller.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/language -q
```
