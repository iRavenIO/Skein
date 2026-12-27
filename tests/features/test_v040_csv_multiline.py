"""An outline over a CSV file whose fields hold line breaks (docs/19)."""

from pathlib import Path

from skein import Skein


def test_row_95_a_pass_reads_the_whole_field(tmp_path: Path) -> None:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/s.py").write_text(
        "from skein import Result, then\n\n\n"
        '@then("read {text}", outputs={"text": str})\n'
        "def read(ctx, text):\n"
        '    """Read."""\n'
        '    return Result(0, outputs={"text": text})\n'
    )
    (tmp_path / "t.csv").write_text('id,text\n1,one\n2,"two\n\nlines, here"\n3,three\n')
    (tmp_path / "f.skein").write_text(
        "FLOW: F\n  SCENARIO: Main\n    RUN [Items]\n      AS [all]\n\n"
        "  SCENARIO OUTLINE: Items\n    THEN read {t.text}\n      AS [r]\n"
        "    RETURN {r.text}\n    PER [t] IN {input.tickets}\n"
    )
    run = Skein(tmp_path).run("f.skein", inputs={"tickets": "t.csv"})
    assert run.status == "passed", run.explain()
    assert run.outputs("all")["results"] == ["one", "two\n\nlines, here", "three"]
