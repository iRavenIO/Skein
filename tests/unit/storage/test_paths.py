from pathlib import Path

import pytest

from skein.storage.paths import file_value, local_file
from skein.storage.store import DirectoryStore


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "project").mkdir()
    return (tmp_path / "project").resolve()


def test_a_path_given_as_text_gets_its_root(project: Path) -> None:
    outside = project.parent / "x.csv"
    assert file_value("data/a.csv", project) == {"$file": "data/a.csv", "root": "project"}
    assert file_value(str(project / "data/a.csv"), project) == {
        "$file": "data/a.csv",
        "root": "project",
    }
    assert file_value("../x.csv", project) == {"$file": str(outside), "root": "abs"}
    assert file_value(str(outside), project) == {"$file": str(outside), "root": "abs"}


def test_a_link_that_leaves_the_project_is_outside(project: Path) -> None:
    (project / "link").symlink_to(project.parent)
    found = file_value("link/x.csv", project)
    assert found == {"$file": str(project / "link/x.csv"), "root": "abs"}


def test_the_three_roots(project: Path) -> None:
    store = DirectoryStore(project / "runs/1")
    outside = str(project.parent / "x.csv")
    assert local_file({"$file": "a", "root": "project"}, project, store) == project / "a"
    assert local_file({"$file": "a", "root": "run"}, project, store) == project / "runs/1/a"
    assert local_file({"$file": outside, "root": "abs"}, project, store) == Path(outside)
    assert local_file({"source": "a", "root": "run"}, project, store, "source").name == "a"


@pytest.mark.parametrize(
    "value",
    [
        {"$file": "../a", "root": "project"},
        {"$file": "../a", "root": "run"},
        {"$file": "a", "root": "abs"},
        {"$file": "s3://b/k", "root": None},
        {"$file": "", "root": "project"},
        {"root": "project"},
    ],
)
def test_a_value_that_names_no_file_of_its_root(project: Path, value: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        local_file(value, project, DirectoryStore(project / "runs/1"))


def test_no_write_helper_takes_an_outside_path(project: Path) -> None:
    store = DirectoryStore(project / "runs/1")
    source = project.parent / "x.csv"
    source.write_text("a")
    with pytest.raises(ValueError, match="inside the run"):
        store.write_bytes(str(source), b"b")
    with pytest.raises(ValueError, match="inside the run"):
        store.clone(source, str(project.parent / "y.csv"))
    assert source.read_text() == "a"
