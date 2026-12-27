# unit/rows

Reading list files: CSV and TSV records, headers and quoting. The package under test is [src/skein/rows](../../../src/skein/rows/README.md).

| File | What it tests |
|---|---|
| `test_csv_records.py` | CSV and TSV records: fields with line breaks, TSV files, and a byte order mark that is removed. |
| `test_rows.py` | Indexing and reading list files: CSV with a header, quoted commas, TSV files and a dropped byte order mark (T13.1). |

## Test

```console
uv run pytest tests/unit/rows -q
```
