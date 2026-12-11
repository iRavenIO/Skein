"""Stage 13, T13.7: the root, scopes and keys, end to end."""

from pathlib import Path

from skein.testing import run_feature
from tests.support.v021 import journal, project, write


def test_the_run_starts_at_the_root_and_names_are_local_to_scenarios(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(
        root,
        "  START begin go\n"
        "  THEN work one\n    AS [first]\n"
        "  RUN [A]\n    AS [ra]\n"
        "  RUN [B]\n    AS [rb]\n"
        "  THEN work {a.answer.value}-{b.answer.value}\n    AS [joined]\n"
        "\n  SCENARIO: A\n    THEN work from-a\n      AS [answer]\n"
        "\n  SCENARIO: B\n    THEN work from-b\n      AS [answer]\n",
    )
    run = run_feature(path, root=root)
    assert run.status == "passed", run.explain()
    assert run.path == ("(root)", "A", "B")
    assert run.outputs("first") == {"value": "one"}
    assert run.outputs("a.answer") == {"value": "from-a"}
    assert run.outputs("b.answer") == {"value": "from-b"}
    assert run.outputs("joined") == {"value": "from-a-from-b"}
    commits = [r["reference"] for r in journal(run) if r["type"] == "commit"]
    assert commits == ["begin", "first", "a.answer", "b.answer", "joined"]
