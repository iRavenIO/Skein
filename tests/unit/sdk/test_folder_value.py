from pathlib import Path

import pytest

import skein
from skein import Folder
from skein.sdk.patterns import accepts, compile_pattern, output_type_name
from skein.sdk.step import File


@pytest.fixture
def data(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    for name in ("b.txt", "a/z.txt", "a/b/c.txt", ".hidden", ".git/config", "a/.keep"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(name)
    (root / "empty").mkdir()
    return root


def test_a_folder_lists_its_files(data: Path) -> None:
    found = Folder.at(data)
    assert found.path == data
    assert found.files == ("a/b/c.txt", "a/z.txt", "b.txt")


def test_it_survives_json(data: Path) -> None:
    found = Folder.at(data)
    assert Folder.from_json(found.to_json()) == found
    assert found.to_json()["$type"] == "Folder"
    with pytest.raises(ValueError, match="Folder"):
        Folder.from_json({"$type": "Rows"})
    with pytest.raises(ValueError, match="files"):
        Folder.from_json({"$type": "Folder", "path": "x", "files": [1]})


def test_a_path_that_is_no_folder(data: Path) -> None:
    with pytest.raises(NotADirectoryError):
        Folder.at(data / "b.txt")


def test_the_type_name(data: Path) -> None:
    assert "Folder" in skein.__all__
    pattern = compile_pattern("read {dataset:folder}")
    assert pattern.match("read data/x") == {"dataset": "data/x"}
    assert accepts("folder", Folder) and not accepts("folder", File)
    assert output_type_name(Folder) == "Folder"
