# unit/language

The flow language: the lexer, the parser, references, outline sizes, `ALLOW` and `RETURN`. The package under test is [src/skein/language](../../../src/skein/language/README.md).

| File | What it tests |
|---|---|
| `conftest.py` | Shared fixtures of the language tests. |
| `fixtures/` | Pairs of a `.skein` flow and its `.json` model. `test_golden.py` and `test_robustness.py` read them. |
| `test_allow.py` | `ALLOW {5%} FAILURES` under a `PER` line: both forms, a line without it, and bad values. |
| `test_doc_string_parts.py` | Doc strings: plain text stays text, and references and escapes are read. |
| `test_golden.py` | The documented flows match their golden models. The fixtures are the examples of the docs. |
| `test_keywords_v070.py` | `ONCE`, `NEEDS`, `REQUIRES`, `SERVE` and `OTHERWISE` are keywords and reserved words. |
| `test_lexer.py` | The lexer: levels, text and locations of lines, comments and blank lines that are dropped, and tags. |
| `test_otherwise.py` | `OTHERWISE`: its places under a line and at the end of a scenario, its settings, and the problem codes S082, S034 and S031. |
| `test_parser.py` | The parser: step keywords, `WATCH` in a background section, and `AND` and `BUT` that take the keyword above. |
| `test_parser_v070.py` | The lines of `ONCE`, `NEEDS`, `REQUIRES` and `SERVE`. |
| `test_pass_sizes.py` | `IN BATCHES OF` and `IN CHUNKS OF` under `PER`: sizes are powers of 1024, and a size that is not one is rejected. |
| `test_references.py` | References such as `{name.output}`: every form, several references and spans in one line, and reference errors. |
| `test_return_named.py` | `RETURN ... AS`: one value, one named value, and two named values. |
| `test_robustness.py` | Text that once broke the lexer or the parser, such as misindented doc strings and fences. |
| `test_sublines.py` | Which sub-lines may stand under which keywords. The docs table and the parser table agree. |

## Test

```console
uv run pytest tests/unit/language -q
```
