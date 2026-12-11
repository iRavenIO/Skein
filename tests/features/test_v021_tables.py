"""Stage 13, T13.11: data tables under a step line."""

from pathlib import Path

from skein import Skein
from skein.registry.catalog import catalog_markdown
from skein.testing import plan_feature, run_feature
from tests.support.v021 import project, write


def test_a_step_receives_one_dict_per_row(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(
        root,
        "  THEN take the table\n"
        "    | field  | values             |\n"
        "    | status | replied, escalated |\n"
        "    | source | plain text         |\n"
        "    AS [taken]\n",
    )
    run = run_feature(path, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("taken") == {
        "count": 2,
        "first": {"field": "status", "values": "replied, escalated"},
    }


def test_reference_and_template_cells(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(
        root,
        "  THEN work hello\n    AS [made]\n"
        "  THEN take the table\n"
        "    | name  | value                 |\n"
        "    | whole | {made.value}          |\n"
        "    | mixed | say {made.value} twice |\n"
        "    | input | {input.x}             |\n"
        "    AS [taken]\n",
    )
    run = run_feature(path, {"x": "7"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("taken")["first"] == {"name": "whole", "value": "hello"}
    table = run.context.outputs["taken"] if run.context else {}
    assert table["count"] == 3


def test_a_row_field_cell_inside_an_outline(tmp_path: Path) -> None:
    root = project(tmp_path)
    (root / "data").mkdir()
    (root / "data/t.csv").write_text("issue,company\nlogin,Acme\nrefund,Bolt\n")
    path = write(
        root,
        "  RUN [Per ticket]\n    AS [tickets]\n"
        "\n  SCENARIO OUTLINE: Per ticket\n"
        "    THEN take the table\n"
        "      | what    | who              |\n"
        "      | {ticket.issue} | {ticket.company} |\n"
        "      AS [taken]\n"
        "    RETURN {taken.first}\n"
        "\n    PER [ticket] IN {input.tickets}\n",
    )
    run = run_feature(path, {"tickets": "data/t.csv"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("tickets")["results"] == [
        {"what": "login", "who": "Acme"},
        {"what": "refund", "who": "Bolt"},
    ]


def test_a_table_under_a_step_that_takes_none_is_p030(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(root, "  THEN work hello\n    | a |\n    | b |\n")
    assert [p.code for p in plan_feature(path, root=root)] == ["P030"]


def test_row_problems_end_to_end(tmp_path: Path) -> None:
    root = project(tmp_path)
    uneven = write(root, "  THEN take the table\n    | a | b |\n    | c |\n", "u.feature")
    assert [p.code for p in plan_feature(uneven, root=root)] == ["S077"]
    open_row = write(root, "  THEN take the table\n    | a | b\n", "o.feature")
    assert [p.code for p in plan_feature(open_row, root=root)] == ["S077"]
    both = write(root, '  THEN take the table\n    """\n    x\n    """\n    | a |\n', "b.feature")
    assert [p.code for p in plan_feature(both, root=root)] == ["S078"]


def test_the_catalog_shows_that_a_step_takes_a_table(tmp_path: Path) -> None:
    sk = Skein(project(tmp_path))
    entries = {e["name"]: e for e in sk.catalog()}
    assert entries["take_table"]["table"] is True and entries["work"]["table"] is False
    assert "- Takes a data table: yes" in catalog_markdown(sk.catalog())
