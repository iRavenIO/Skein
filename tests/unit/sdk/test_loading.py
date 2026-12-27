from pathlib import Path

from skein.sdk.loading import load_file, load_folder, load_symbol, project_module

STEP = '''from skein import Result, then


@then("{name} it")
def {name}(ctx):
    """Do it."""
    return Result(0)
'''


def folder(tmp_path: Path) -> Path:
    steps = tmp_path / "steps"
    steps.mkdir()
    for name in ("a", "b"):
        (steps / f"{name}.py").write_text(STEP.replace("{name}", name))
    return steps


def test_a_file_loads_under_the_same_module_name_as_in_its_folder(tmp_path: Path) -> None:
    steps = folder(tmp_path)
    from_folder, _ = load_folder(steps, tmp_path)
    (alone,), problems = load_file(steps / "a.py", tmp_path)
    assert not problems
    assert alone.to_def().id == from_folder[0].to_def().id
    assert alone.__module__ == project_module(steps / "a.py")


def test_only_the_named_file_is_loaded(tmp_path: Path) -> None:
    steps = folder(tmp_path)
    (steps / "b.py").write_text("raise RuntimeError('loaded')\n")
    classes, problems = load_file(steps / "a.py", tmp_path)
    assert [cls.name for cls in classes] == ["a"] and not problems


def test_a_broken_file_is_the_same_problem_as_in_its_folder(tmp_path: Path) -> None:
    steps = folder(tmp_path)
    (steps / "b.py").write_text("x = (\n")
    _, (alone,) = load_file(steps / "b.py", tmp_path)
    _, (in_folder,) = load_folder(steps, tmp_path)
    assert alone == in_folder
    assert alone.code == "R002"


def test_a_folder_of_an_earlier_project_does_not_hide_a_module(tmp_path: Path) -> None:
    """A folder without `__init__.py` is a package without a `__file__`. It belongs to its
    project all the same: the next project's module of that name is another one."""
    first, second = tmp_path / "first", tmp_path / "second"
    (first / "r01_parts/inner").mkdir(parents=True)
    (first / "r01_parts/inner/model.py").write_text("Model = 1\n")
    second.mkdir()
    (second / "r01_parts.py").write_text("Model = 2\n")
    assert load_symbol("r01_parts.inner.model:Model", first) == 1
    assert load_symbol("r01_parts:Model", second) == 2
    assert load_symbol("r01_parts.inner.model:Model", first) == 1
