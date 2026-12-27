"""Reading list files: `index` once, `read` any range of rows (docs/20 · Indexing)."""

from skein.rows.formats import FORMATS, format_of
from skein.rows.index import index
from skein.rows.read import read
from skein.rows.records import csv_records

__all__ = ["FORMATS", "csv_records", "format_of", "index", "read"]
