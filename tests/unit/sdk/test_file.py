from pathlib import Path

from skein.sdk.step import File


def test_file_reads(tmp_path: Path) -> None:
    path = tmp_path / "data.txt"
    path.write_text("hello")
    file = File(path)
    assert file.path == path
    assert file.name == "data.txt"
    assert file.read_text() == "hello"
    assert file.read_bytes() == b"hello"
