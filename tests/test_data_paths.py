"""The test data names no folder of the computer on which it was made."""

import re
from pathlib import Path

HOME = re.compile(rb"/(Users|home)/[^/\s\"']+/")


def test_no_home_folder_in_the_test_data() -> None:
    found = [
        str(path)
        for path in sorted((Path(__file__).parent / "data").rglob("*"))
        if path.is_file() and HOME.search(path.read_bytes())
    ]
    assert found == []
