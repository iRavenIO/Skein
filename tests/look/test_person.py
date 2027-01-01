"""What a person sees in a terminal: the state first, lined-up columns, nothing wider than the
terminal. The plain lines are in `test_before.py`."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from skein.cli import main, views
from skein.look.screen import CODE, set_color
from tests.look.cases import CASES
from tests.look.picture import picture, plain, raw, screen_of
from tests.look.pictures import PICTURES, listed, now

BY_NAME = {case.name: case for case in CASES}
SAY = """from skein import Result, when


@when("say {word}", outputs={"word": str})
def say(ctx, word):
    return Result(0, outputs={"word": word})
"""
# The case, and what a line of its picture has at 80 columns.
PROBLEM = (
    r"^ {9}Closest patterns:\n {11}the letter to \{name\} is written\n"
    r" {11}the total of \{count\} orders is made\n {11}the parcel to \{name\} is sent\n"
    r" {9}Each step line is .*\n\nfailed   broken/words\.skein:5:3  D001"
)
SEEN = {
    "show-last": (r"^ok       line  5  total  +total: 30 +<n> s$", r"^passed   4 lines in <n> s$"),
    "show-failed": (r"^failed   line 3  greeting +<n> s$", r"^ +because: nobody has no address$"),
    "show-waiting": (
        r"^ok .*\n\nwaiting  line 5  answer\n {9}until .* at the latest$",
        r"^ +nothing runs while it waits; go on later with:( |\n +)skein resume <run 1>$",
    ),
    "show-line": (
        r"^ok       line  3  orders +<n> s$",
        r"^ {9}step: steps/shop.py:orders\n {11}file: \{input\.file\}\n"
        r" {9}attempt 1: passed in <n> s, code 0$",
        r"^ {11}log: 1 line\n {13}read 3 orders\n {9}outputs:\n {11}\{$",
    ),
    "show-line-not-run": (r"^line 11 did not run$",),
    "show-otherwise": (r"^settled  line 3  letter", r"^ +otherwise \(line: by_hand after failed"),
    "runs": (r"^state    run +flow +started$", r"^paused   <run 3>  flows/approve\.skein  \d+ \w+"),
    "runs-none": (r"^There are no runs yet\.$", r"^start one with: skein run <flow>$"),
    "runs-summary": (
        r"^state    run +flow +calls  errors  tokens +time$",
        r"^failed   <run 2> +flows/greet\.skein ",
    ),
    "once-list": (
        r"^done     <?\w+>?  shop / Send a parcel once / parcel +\d{6}-[0-9a-f]{4}  \d+ \w{3} ",
        r"^ {19}/ ann$",
    ),
    "once-list-none": (r"^There are no records of ONCE\.$",),
    "once-forget": (
        r"^found    ",
        r"^Nothing is removed\.\nremove it with: skein once forget \w+ --yes$",
    ),
    "once-forget-yes": (r"^removed  ", r"\n\nok       1 record removed$"),
    "config-one": (r"^drivers\.mail$", r"^  sender +shop@example\.com  from drivers/mail\.yaml$"),
    "config-missing": (r"^  \w+ +missing +",),
    "probe": (r"^ok       one by one  -", r"^failed   in one go   auth"),
    "plan-service": (r"^line 6   THEN the letter to ann", r"^ok       1 step, no problems$"),
    "check": (r"^ok       no problems$",),
    "check-warning": (
        r"^warning  warned/steps/second\.py:2:1  R009",
        r"\n\nok       1 warning, no",
    ),
    "scope": (r"^\{orders\.count\} +int$", r"^\[Write letters\] +outline$"),
    "list-steps": (
        r"^THEN +the letter to \{name\} is written +Write one letter",
        r"^WHEN +the total of \{count:int\} orders is made ",
    ),
    "list-drivers": (r"^mail  post:Post, from skein\.toml$", r"^  can +send$"),
    "list-kinds": (r"^task +GIVEN, WHEN, THEN$",),
    "list-executors": (r"^local +local  -$",),
    "describe": (
        r"^letter\n  THEN the letter to \{name\} is written\n  Write one letter\.$",
        r"^  parameter  type\n  name       str\n\n  output     type\n  letter     str\n  codes: 0",
        r"^  drivers: none\n  safe: yes$",
    ),
    "lint": (r"^ok       no problems in \.\./sample$",),
    "docs": (r"^ok       wrote \d+ pages to wiki$",),
    "docs-check": (r"^missing  Home\.md$",),
    "docs-check-same": (r"^ok       \d+ pages are as the package has them$",),
    "cache-clear": (r"^ok       the result cache is empty$",),
    "export": (r"^ok       exported 1 file to out$",),
    "export-nothing": (r"^skipped  nothing to export",),
    "migrate-flow": (r"^ok       renamed features/ to flows/$", r"\n\nok       \d changes\n\Z"),
    "run-pause": (
        r"^ok       line  3  the orders",
        r"^\nEnter next line   c to the end   s show the line   q quit",
    ),
    "run-outline": (r"^ok       line 14  .*Write letters 3 .*\n\npassed   4 lines in <n> s$",),
    "run-failed": (
        r"^failed   line 3  .* <n> s\n\nfailed   1 line in <n> s$",
        r"^ +see it with: skein show <run 1>\n\n {9}flows/greet\.skein:3:3  nobody has no",
    ),
    "run-failed-pass": (
        r"^failed   line 14    the letter .*  Write letters 2 .*\n +try 1 failed: nobody has no",
    ),
    "step": (r"^ok {15}the letter to \{input\.name\} is written +<n> s$",),
    "step-failed": (
        r"^failed   1 line in .*\n.*\n\n {9}THEN the letter to nobody is written"
        r"  nobody has no address$",
    ),
    "run-otherwise": (
        r"^ {9}try 1 failed: nobody has no address, so the letter is written by hand$",
        r"^passed   1 line in <n> s, 1 settled by OTHERWISE\n.*\n +see it with: .*\n\Z",
    ),
    "resume-last": (r"\n\nkept     line  3  the orders of \{input\.file\}\nok       line  5  ",),
    "rerun-from": (
        r"\n\nkept     line  3  the orders of \{input\.file\}\nok       line  5  ",
        r"^passed   4 lines in <n> s\n +kept from run <run 1>$",
    ),
    "run-parallel": (r"^ {9}parallel: line 5, 3 passes, 1 at once, <n> s saved$",),
    "run-waiting": (
        r"^ +read 3 orders\n\nwaiting  line 5  .*\n +until .* at the latest\n\npaused ",
        r"^ +see it with: .*\n +nothing runs while it waits; go",
    ),
    "run-problem": (PROBLEM,),
    "check-problem": (PROBLEM,),
    "plan": (r"^line 22 .*\n\nfailed   flows/orders\.skein:3:3  P012",),
    "unknown-command": (
        r"^failed   'go' is not a command of skein\n {9}see all of them with: skein --help\n\Z",
    ),
    "bare": (r"^  skein check +see whether",),
    "help-run": (
        r"^usage: skein run \[options\] flow$",
        r"^  --input NAME=VALUE +an input of the flow",
        r"^  --env FILE +a file.*\n  --driver NAME=fake:FILE +answers",
        r"^  --wait \[MODE\] +at a WAIT line: block or exit; follow, ",
        r"^  --ci-sections MODE +fold .* off, github,\n +gitlab or auto$",
    ),
}


@pytest.mark.parametrize("name", SEEN)
def test_a_person_sees_the_state_and_the_columns(name: str, tmp_path: Path) -> None:
    shown = plain(picture(BY_NAME[name], tmp_path, 80))
    for wanted in SEEN[name]:
        assert re.search(wanted, shown, re.MULTILINE), f"{wanted}\n{shown}"
    assert "\n\n\n" not in shown, f"two empty lines\n{shown}"
    assert shown == shown.strip("\n") + "\n", f"an empty line at the start or the end\n{shown}"


@pytest.mark.parametrize("name", ["runs", "runs-summary", "once-list"])
def test_an_id_is_whole_in_a_narrow_terminal(name: str, tmp_path: Path) -> None:
    text = plain(picture(BY_NAME[name], tmp_path, 40))
    assert re.search(r"<run 1>|\d{8}-\d{6}-[0-9a-f]{4}", text) and "…" not in text, text


def test_show_has_the_whole_time_in_a_narrow_terminal(tmp_path: Path) -> None:
    text = raw(BY_NAME["show-last"], tmp_path, 40).replace("\r", "")
    lines = [line for line in plain(text).splitlines() if line.startswith("ok ")]
    assert len(lines) == 4
    assert all(re.search(r" \d+\.\d s$", line) for line in lines), text


def test_a_name_and_its_value_are_whole_in_a_narrow_terminal(tmp_path: Path) -> None:
    text = plain(picture(BY_NAME["show-last"], tmp_path, 40))
    assert "…" not in text and max(map(len, text.splitlines())) <= 40, text
    value = '\n {9}orders\n {9}count: 3, names: \\["ann",\n {9}"bob", "cas"\\]\n'
    assert re.search(rf"^ok       line  3 +<n> s{value}", text, re.M), text
    assert "\n         write_letters.letter\n" in text, text


@pytest.mark.parametrize("width", [80, 120])
def test_a_value_goes_on_in_its_column_and_its_labels_are_dim(width: int, tmp_path: Path) -> None:
    lines = screen_of(raw(BY_NAME["show-last"], tmp_path, width))
    at = next(n for n, line in enumerate(lines) if "line  3" in line)
    first, second = lines[at : at + 2]
    assert "\x1b[2mcount:\x1b[0m 3, \x1b[2mnames:\x1b[0m [" in first, first
    shown = plain(first)
    assert len(shown) == 80 and shown[67:73] == " " * 6, shown
    assert second.index('"bob", "cas"]') == shown.index("count:"), second


def test_what_a_line_returned_is_plain_and_its_labels_are_dim(tmp_path: Path) -> None:
    text = "\n".join(screen_of(raw(BY_NAME["show-line"], tmp_path, 80)))
    assert "\x1b[2mstep:\x1b[0m steps/shop.py:orders" in text, text
    assert '\n             "count": 3,\n' in text, text


def test_the_first_commands_are_whole_in_a_narrow_terminal(tmp_path: Path) -> None:
    text = plain(picture(BY_NAME["bare"], tmp_path, 40))
    assert "  skein check\n    see whether the flows of this\n    project are right\n" in text


def test_the_help_names_each_command_once_and_fits(tmp_path: Path) -> None:
    text = plain(picture(BY_NAME["help"], tmp_path, 80))
    assert "{run," not in text and re.search(r"^run\n  run +run a flow", text, re.MULTILINE), text
    assert text.startswith("usage: skein [options] <command>\n"), text
    assert text.endswith("\nsee what one takes: skein <command> --help\n"), text
    assert max(len(line) for line in text.splitlines()) <= 80, text


@pytest.mark.parametrize("name", ["help", "help-run"])
def test_a_help_has_bold_heads_and_one_column_of_texts(name: str, tmp_path: Path) -> None:
    lines = screen_of(raw(BY_NAME[name], tmp_path, 80))
    assert lines[0].startswith("\x1b[1musage:\x1b[0m skein ") and lines[1] == ""
    assert "\x1b[1moptions\x1b[0m" in lines
    starts = {
        len(found[0]) for line in lines if (found := re.match(r"  \S+( \S+)*  +(?=\S)", line))
    }
    assert len(starts) == 1, lines
    assert all(len(plain(line)) <= 80 and not line.endswith(".") for line in lines[4:]), lines


def test_the_picture_in_the_middle_of_a_run(tmp_path: Path) -> None:
    lines = plain(now(BY_NAME["run-outline"], tmp_path, 80)).splitlines()
    assert lines[2].startswith("ok       line  3")
    running = next(n for n, line in enumerate(lines) if line.startswith("running  line  9  RUN"))
    assert all(line.startswith("ok       line 14    ") for line in lines[running + 1 :])
    assert len(lines) > running + 1


@pytest.mark.parametrize(
    "name",
    [
        "bare",
        "run-outline",
        "run-parallel",
        "run-failed",
        "run-waiting",
        "run-pause",
        "show-failed",
        "show-waiting",
        "runs",
        "show-last",
        "plan",
        "list-steps",
    ],
)
def test_a_narrow_terminal_breaks_no_line(name: str, tmp_path: Path) -> None:
    """Only a word that is longer than the line, such as a path or a run id, goes past its end,
    and a command that a person copies: it stands alone on its line."""
    text = re.sub(r"\x1b\[\d*[AJKm]|\r", "", raw(BY_NAME[name], tmp_path, 40))
    before = ""
    for line in text.splitlines():
        cut = r"^.{3,}skein (show|rerun|resume)$|^ +\d{8}-\d{6}"
        assert not re.search(cut, line), line  # a shell reads the next line only after a `\\`
        assert not (re.match(" +--", line) and re.search(r"skein .*[^\\]$", before)), text
        before = line
        if re.fullmatch(r" +skein (show|rerun|resume) [\d-]+-[0-9a-f]{4}( (--from )?\d+)?", line):
            continue
        *_, last = line.split() or [""]
        assert len(line) <= 40 or len(line) - len(last) <= 40, line


def test_the_columns_of_all_drivers_and_services_start_at_the_same_place(tmp_path: Path) -> None:
    shown = plain(picture(BY_NAME["config"], tmp_path, 80)).splitlines()
    rows = [re.split(r"(?<=\S)  +", line.strip()) for line in shown if line.startswith("  ")]
    assert len(rows) > 20 and all(len(row) == 3 for row in rows)
    lines = [line for line in shown if line.startswith("  ")]
    for column in (1, 2):
        starts = {line.rindex(row[column]) for line, row in zip(lines, rows, strict=True)}
        assert len(starts) == 1, "\n".join(shown)


def test_a_setting_is_whole_in_a_narrow_terminal(tmp_path: Path) -> None:
    text = plain(picture(BY_NAME["config"], tmp_path, 40))
    assert "…" not in text and max(map(len, text.splitlines())) <= 40, text
    assert "  sender\n    shop@example.com\n    from drivers/mail.yaml\n" in text
    rows = [line for line in text.splitlines() if line.endswith("  default")]
    assert len(rows) > 20 and len({line.rindex("default") for line in rows}) == 1, text


def test_what_somebody_has_set_is_plain_and_a_default_is_dim(tmp_path: Path) -> None:
    text = "\n".join(screen_of(raw(BY_NAME["config"], tmp_path, 80)))
    assert re.search(r"  shop@example\.com +from drivers/mail\.yaml$", text, re.M), text
    assert text.count("\x1b[2mdefault\x1b[0m") == text.count("default") > 20
    assert "\x1b[2mfrom" not in text


@pytest.mark.parametrize("width", [40, 80])
def test_a_key_and_a_sentence_are_never_cut(width: int, tmp_path: Path) -> None:
    for name in ("once-list", "plan"):
        text = plain(picture(BY_NAME[name], tmp_path / name, width))
        assert "…" not in text and max(map(len, text.splitlines())) <= width, text


def test_the_numbers_of_the_lines_of_a_plan_end_under_each_other(tmp_path: Path) -> None:
    text = plain(picture(BY_NAME["plan"], tmp_path, 80))
    assert re.search(r"^line  3  GIVEN", text, re.M) and re.search(r"^line 14  THEN", text, re.M)


def test_records_in_a_narrow_terminal_have_a_space_between_them(tmp_path: Path) -> None:
    lines = screen_of(raw(BY_NAME["runs"], tmp_path, 40))
    starts = [n for n, line in enumerate(lines) if "\x1b[1mflows/" in line]
    assert len(starts) == 3 and starts[0] == 0
    assert all(lines[n - 1] == "" for n in starts[1:]), lines


@pytest.mark.parametrize("width", [40, 80, 120])
def test_the_catalog_has_the_look_of_the_other_views(width: int, tmp_path: Path) -> None:
    lines = screen_of(raw(BY_NAME["catalog"], tmp_path, width))
    text = "\n".join(map(plain, lines))
    assert not re.search(r"^#|^- |\|--|`", text, re.M), text
    assert max(len(line) for line in text.splitlines()) <= width, text
    at = lines.index("\x1b[1mTask\x1b[0m  \x1b[2m5 steps\x1b[0m")
    rule = f"\x1b[2m{'─' * min(width, 80)}\x1b[0m"  # only a group has it, not a step
    assert lines[at - 2 : at] == ["", ""]
    assert lines[at + 1 : at + 4] == [rule, "", "\x1b[1mletter\x1b[0m"]
    assert lines.count(rule) == 4
    # What is the same for most steps is left out.
    assert "\x1b[2msafe: no\x1b[0m" in "\n".join(lines) and "safe: yes" not in text
    assert "codes: 0 ok, 1 failed, 3 large" in text and "drivers: none" not in text
    assert re.search(r"^  id: _skein_project_\w+….*:letter$", text, re.M), text


def test_settled_fits_the_column_of_states(tmp_path: Path) -> None:
    lines = plain(picture(BY_NAME["show-otherwise"], tmp_path, 80)).splitlines()
    first = next(line for line in lines if line.startswith("settled  "))
    end = next(line for line in lines if line.startswith("passed"))
    assert end.index("1 line") == first.index("line 3") == 9
    assert all(line[9] != " " for line in lines[2:] if line.startswith("   ")), "\n".join(lines)


def test_a_long_word_of_a_state_moves_all_that_stands_under_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    flow = "FLOW: f\n  WHEN say {input.word}\n"
    files = {"skein.toml": "", "steps/s.py": SAY, "flows/f.skein": flow}
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    monkeypatch.chdir(tmp_path)
    for name in ("CI", "NO_COLOR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(views.LOOK, "passed", "interrupted")  # no word of today is as long
    try:
        assert main(["run", "flows/f.skein", "--input", "word=hello"]) == 0
        capsys.readouterr()
        assert main(["show", "--color", "always"]) == 0
    finally:
        set_color()
    lines = CODE.sub("", capsys.readouterr().out).splitlines()
    first = next(line for line in lines if line.startswith("interrupted  "))
    end = next(line for line in lines if line.startswith("passed"))
    assert end.index("1 line") == first.index("line 2") == 13
    under = [line for line in lines[2:] if line.startswith("   ")]
    assert under and all(line[13] != " " for line in under), "\n".join(lines)


@pytest.mark.parametrize(("width", "end"), [(40, 40), (80, 80), (120, 80)])
def test_the_times_of_a_run_end_at_the_same_place(width: int, end: int, tmp_path: Path) -> None:
    lines = plain(picture(BY_NAME["run-outline"], tmp_path, width)).splitlines()
    rows = [line for line in lines if line.startswith("ok ")]
    assert len(rows) == 6 and {len(line) for line in rows} == {end}
    assert "…" not in "".join(lines)
    number = r"ok       line (14| [359]) +<n> s" if width == 40 else r"ok  .* (14    | [359]  )\S"
    assert all(re.match(number, line) for line in rows)


@pytest.mark.parametrize("name", ["run-failed", "run-waiting", "show-last", "show-failed"])
def test_the_time_ends_at_the_last_column_in_every_view(name: str, tmp_path: Path) -> None:
    shown = plain("\n".join(screen_of(raw(BY_NAME[name], tmp_path, 80))))
    rows = [line for line in shown.splitlines() if re.match(r"(ok|failed) +line", line)]
    assert rows and {len(line) for line in rows} == {80}, shown


@pytest.mark.parametrize(
    ("name", "word"),
    [("run-outline", "passed"), ("run-waiting", "paused"), ("show-failed", "failed")],
)
def test_one_word_is_bold_in_its_colour_that_of_the_result(
    name: str, word: str, tmp_path: Path
) -> None:
    lines = screen_of(raw(BY_NAME[name], tmp_path, 80))
    bold = [plain(line) for line in lines if re.match(r"\x1b\[1m\x1b\[3[123]m", line)]
    assert len(bold) == 1 and re.match(rf"{word}   \d lines? in ", bold[0]), lines


@pytest.mark.parametrize(
    ("name", "command"),
    [
        ("run-waiting", "skein resume "),
        ("show-waiting", "skein resume "),
        ("show-failed", "skein show "),
        ("run-to", "skein resume "),
    ],
)
def test_the_command_to_run_next_stands_last_and_plain(
    name: str, command: str, tmp_path: Path
) -> None:
    said = "\n".join(screen_of(raw(BY_NAME[name], tmp_path, 80))[-2:])
    form = rf" {{9}}\x1b\[2m[a-z][^\n]*:\x1b\[0m( |\n {{9}}){command}[\w -]+$"
    assert re.search(form, said), said


def test_a_failed_run_says_its_reason_once_and_failed_twice(tmp_path: Path) -> None:
    lines = screen_of(raw(BY_NAME["run-failed"], tmp_path, 80))
    assert "\n".join(lines).count("nobody has no address") == 1
    assert [plain(line)[:15] for line in lines if "\x1b[31m" in line] == [
        "failed   line 3",
        "failed   1 line",
    ]


@pytest.mark.parametrize(
    ("name", "end"),
    [
        ("check-problem", "failed   2 problems in 1 file"),
        ("run-problem", "failed   2 problems in 1 file"),
        ("plan-problem", "failed   2 problems in 1 file"),
        ("check", "ok       no problems"),
        ("plan-service", "ok       1 step, no problems"),
    ],
)
def test_what_checks_a_flow_ends_with_a_result(name: str, end: str, tmp_path: Path) -> None:
    lines = screen_of(raw(BY_NAME[name], tmp_path, 80))
    assert plain(lines[-1]) == end and re.match(r"\x1b\[1m\x1b\[3[12]m", lines[-1]), lines
    assert len(lines) == 1 or lines[-2] == ""


@pytest.mark.parametrize(
    ("name", "count"),
    [("cache-clear", 1), ("lint", 1), ("docs", 1), ("docs-check-same", 1), ("export", 1)]
    + [("migrate-flow", 6), ("once-forget-yes", 4)],
)
def test_the_word_of_a_result_is_bold_and_it_stands_last(
    name: str, count: int, tmp_path: Path
) -> None:
    lines = screen_of(raw(BY_NAME[name], tmp_path, 80))
    assert [line for line in lines if "\x1b[1m\x1b[32mok" in line] == [lines[-1]], lines
    assert (len(lines) == 1) == (count == 1), lines


def test_the_first_screen_and_the_help_end_with_a_command_in_one_form(tmp_path: Path) -> None:
    for name, last in (
        ("bare", "\x1b[2mall commands:\x1b[0m skein --help"),
        ("help", "\x1b[2msee what one takes:\x1b[0m skein <command> --help"),
    ):
        assert screen_of(raw(BY_NAME[name], tmp_path / name, 80))[-1] == last


def test_a_run_has_its_tail_where_the_key_needs_the_columns(tmp_path: Path) -> None:
    text = "\n".join(map(plain, screen_of(raw(BY_NAME["once-list"], tmp_path, 80))))
    assert re.search(r"  \d{6}-[0-9a-f]{4}  \d+ \w{3} ", text), text
    assert not re.search(r"\d{8}-\d{6}", text), text


def test_the_heading_and_the_result_count_the_same_thing(tmp_path: Path) -> None:
    lines = plain(picture(BY_NAME["run-outline"], tmp_path, 80)).splitlines()
    assert lines[0] == "flows/orders.skein  2 scenarios, 4 lines"
    assert "passed   4 lines in <n> s" in lines  # one of them ran for three names


@pytest.mark.parametrize("name", ["resume-last", "rerun-from", "run-parallel"])
def test_every_view_of_a_run_counts_the_lines_of_its_heading(name: str, tmp_path: Path) -> None:
    lines = plain(picture(BY_NAME[name], tmp_path, 80)).splitlines()
    (count,) = re.findall(r"\d+ lines", lines[0])
    assert f"passed   {count} in <n> s" in lines


def test_a_run_and_its_show_count_the_same_lines_when_one_waits(tmp_path: Path) -> None:
    for name in ("run-waiting", "show-waiting"):
        text = plain(picture(BY_NAME[name], tmp_path / name, 80))
        assert "\npaused   1 line in " in text, text


def test_a_sentence_that_has_room_is_whole(tmp_path: Path) -> None:
    lines = plain(picture(BY_NAME["run-outline"], tmp_path, 80)).splitlines()
    assert not [line for line in lines if "…" in line]
    assert any("line 14    the letter to {name} is written  Write letters 2 " in x for x in lines)


def test_a_plan_in_a_narrow_terminal_has_whole_numbers(tmp_path: Path) -> None:
    text = plain(picture(BY_NAME["plan"], tmp_path, 40))
    assert "line…" not in text
    assert re.search(
        r"^line 14  THEN the letter to .*\n +is written\n +name letter, runs on local$", text, re.M
    )


README = Path(__file__).parent / "after/README.md"


def test_the_readme_of_the_pictures_says_what_each_one_is_and_what_was_typed() -> None:
    text = README.read_text(encoding="utf-8")
    assert [line for line in listed() if line not in text] == []
    names = {path.name.rpartition("-")[0] for path in README.parent.glob("*.txt")}
    assert names == {line.split("`")[1] for line in listed()}


@pytest.mark.parametrize("width", [40, 80, 120])
def test_long_words_break_no_view(width: int, tmp_path: Path) -> None:
    for name in ("long-name", "long-sentence", "long-reason"):
        text = plain("\n".join(screen_of(raw(PICTURES[name].case, tmp_path / name, width))))
        assert "…" not in text and max(map(len, text.splitlines())) <= width, text
    joined = re.sub(r"\s+", " ", text)
    assert "Two of them have no label, and one is open. The office is closed until Monday" in joined


def test_a_run_of_thirty_lines_has_them_all_in_their_order(tmp_path: Path) -> None:
    text = plain("\n".join(screen_of(raw(PICTURES["long-run"].case, tmp_path, 80))))
    rows = [line for line in text.splitlines() if line.startswith("ok ")]
    numbers = [int(row[14:16]) for row in rows]
    assert len(numbers) == 30 and numbers == sorted(numbers)
    assert {len(row) for row in rows} == {80}
    assert "\npassed   30 lines in " in text


def test_a_plan_with_one_problem_ends_with_it_and_what_to_do(tmp_path: Path) -> None:
    lines = screen_of(raw(BY_NAME["plan"], tmp_path, 80))
    failed = next(line for line in lines if "P012" in line)
    assert re.match(r"\x1b\[1m\x1b\[31mfailed", failed), lines
    assert plain(lines[-1]).strip().startswith("run it with: skein plan "), lines
