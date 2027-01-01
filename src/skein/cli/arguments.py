"""The arguments of `skein` and of each of its commands (docs/11 · CLI), and what `skein` alone
says."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from skein import INTERFACE, __version__, look
from skein.cli.ci import MODES
from skein.look.parser import Parser
from skein.look.say import Next, below
from skein.sdk.command import Command

STATUSES = ("submitted", "running", "passed", "failed", "skipped", "paused")
MIGRATIONS = ("extension", "flow", "requires", "with")
WHAT = "Skein runs the steps of a flow file and keeps what each step gave."
SENTENCES = {
    "run": "Run a flow, or every flow of a folder.",
    "resume": "Go on with a run that is paused or was interrupted.",
    "part": "Run a flow in parts, one command for each job of a CI.",
    "rerun": "Run a flow again from one line, with the earlier results of the lines before it.",
    "export": "Copy what a run returned into a folder.",
    "show": "Show what a run did, or all of one of its lines.",
    "config": "Show the settings of the project, and where each of them comes from.",
    "lint": "Check a package of steps or drivers.",
    "docs": "Write the pages of a package of steps or drivers.",
    "cache": "Remove the results that are kept for steps with a cache.",
    "once": "Show or change the records of ONCE: what was done and is not done again.",
    "runs": "List the runs of the project.",
    "plan": "Show the step of each line of a flow, and where it runs. Runs nothing.",
    "migrate": "Bring a project of an older Skein to the forms of today.",
    "scope": "List the names that a line of a flow can use.",
    "check": "Check every flow of the project. Runs nothing.",
    "uses": "List what the flows of a project use, as JSON. Runs nothing.",
    "catalog": "Write a page about every step of the project.",
    "describe": "Show one step: its values, its outputs and its drivers.",
    "step": "Run one line alone.",
    "list": "List the steps, drivers, kinds or executors of the project.",
}
# What a person sees in `skein --help`: the commands in groups, each in one line.
GROUPS = (
    (
        "run",
        {
            "run": "run a flow, or every flow of a folder",
            "resume": "go on with a run that is paused or was interrupted",
            "rerun": "run a flow again from one line, and keep what is before it",
            "part": "run a flow in parts, one for each job of a CI",
            "step": "run one line alone",
            "export": "copy what a run returned into a folder",
        },
    ),
    (
        "look",
        {
            "show": "show what a run did, or all of one of its lines",
            "runs": "list the runs of the project",
            "check": "check every flow of the project; runs nothing",
            "plan": "show the step of each line, and where it runs; runs nothing",
            "scope": "list the names that a line of a flow can use",
            "list": "list the steps, drivers, kinds or executors",
            "describe": "show one step: its values, its outputs and its drivers",
            "catalog": "show every step of the project",
        },
    ),
    (
        "project",
        {
            "config": "show each setting, and where it comes from",
            "uses": "list what the flows use: drivers, secrets, hosts, settings",
            "once": "show or change the records of what is done only once",
            "cache": "remove the results that are kept for steps with a cache",
            "lint": "check a package of steps or drivers",
            "docs": "write the pages of a package of steps or drivers",
            "migrate": "bring a project of an older Skein to the forms of today",
        },
    ),
)
# The word for a value and the sentence of an option, where a person reads others in a help. An
# empty sentence is that of the option.
TOLD = {
    "--color": ("WHEN", "colours: auto (in a terminal), always or never"),
    "--wait": ("MODE", "at a WAIT line: block or exit; follow, with --on: until the run ends"),
    "--input": ("NAME=VALUE", ""),
    "--env": ("FILE", ""),
    "--driver": ("NAME=fake:FILE", "answers of a driver from a file"),
    "--ci-sections": ("MODE", "fold the lines in the log of a CI job: off, github, gitlab or auto"),
}
FIRST = (  # what a new person needs, in this order
    ("skein check", "see whether the flows of this project are right"),
    ("skein list steps", "see the sentences that a flow can use"),
    ("skein run <flow>", "run a flow, such as flows/greet.skein"),
    ("skein show", "see what the last run did"),
)
NARROW = 64  # columns that a first command and what it does need beside each other
A_FLOW = "the path of a flow file"
A_RUN = "a run id or last"
A_LINE = "a line, by its number or its key"
ENV = "a file with variables, one NAME=value in each line"
INPUT = "an input of the flow, name=value"
TEXT = "an input of the flow, name=value, or name=@file for the text of a file"
WAIT = "what a WAIT line does; alone, with --on: follow the run until it ends"
TO = "pause after this line (number or key)"
EVERY = "pause after every line"
AS_JSON = "write JSON"
PROBLEMS = "the problems as one JSON object"
ROOT = "the project root, instead of looking for it"
PARTS = {
    "start": "start a run and pause it after a line",
    "next": "go on with the run of an earlier job",
    "end": "give the exit status of the whole run",
    "list": "show the parts of a flow",
}


def first_words() -> None:
    """What `skein` says without a command."""
    screen = look.err()
    screen.write("\n".join(screen.wrap(WHAT, 0)))
    screen.write()
    first: tuple[tuple[str, str], ...] = FIRST
    if screen.person:
        first = tuple((look.command(command), what) for command, what in FIRST)
    if screen.width is None or screen.width >= NARROW:
        rows = [(look.Cell(command, "name"), what) for command, what in first]
        screen.write("\n".join(look.table(screen, rows, indent=2)))
    else:
        for command, what in first:
            screen.write(f"  {screen.paint(command, 'name')}")
            screen.write("\n".join(f"    {line}" for line in screen.wrap(what, 4)))
    screen.write()
    if screen.person:
        screen.write("\n".join(below(screen, Next("All commands:", "skein --help"), 0)))
    else:
        screen.write("All commands: skein --help")


def parser_of(packages: Callable[[set[str]], Mapping[str, Command]]) -> Parser:
    """The parser with every command; `packages` gives those of command packages that can stand
    beside the built-in names."""
    parser = Parser(prog="skein", description=WHAT)
    parser.groups, parser.told = GROUPS, TOLD
    parser.add_color("auto")
    parser.add_argument(
        "--version",
        action="version",
        version=f"skein {__version__} (interface {INTERFACE})",
        help="show the version and the number of the interface",
    )
    commands = parser.add_subparsers(
        dest="command", title="commands", help="see what one takes: skein <command> --help"
    )
    nested = _built_in(_Commands(commands))
    for name, command in commands.choices.items():
        if name not in ("lint", "docs", "part"):  # package folders; `part` has it on each
            command.add_argument("--root", metavar="FOLDER", help=ROOT)
        command.add_color()
        command.told = TOLD
    for command in nested:
        command.add_color()
        command.told = TOLD
    for name, package in packages(set(commands.choices)).items():
        sub = commands.add_parser(name, help=package.help, description=package.help)
        package.arguments(sub)
        sub.add_color()
        sub.set_defaults(_command=package)
    return parser


class _Commands:
    """Adds a command with its sentence."""

    def __init__(self, commands: Any) -> None:
        self.commands = commands

    def add(self, name: str) -> Any:
        sentence = SENTENCES[name]
        return self.commands.add_parser(name, help=sentence, description=sentence)


def _built_in(commands: _Commands) -> list[Parser]:
    """Adds the commands of Skein; the answer is the commands of `once`."""
    _runs(commands)
    config = commands.add("config")
    config.add_argument("address", nargs="?", help="one driver or service, such as drivers.model")
    config.add_argument("--env", help=ENV)
    config.add_argument("--json", action="store_true", help=AS_JSON)
    config.add_argument("--probe", action="store_true", help="try the binding with real calls")
    lint = commands.add("lint")
    lint.add_argument("folder", nargs="+", help="a folder with a pyproject.toml")
    lint.add_argument("--json", action="store_true", help=AS_JSON)
    docs = commands.add("docs")
    docs.add_argument("folder", nargs="+", help="a folder with a pyproject.toml")
    docs.add_argument("--out", required=True, help="the folder for the pages")
    docs.add_argument(
        "--check", action="store_true", help="write nothing; exit 1 when a page is not as it was"
    )
    cache = commands.add("cache")
    cache.add_argument("action", choices=("clear",), help="remove all of them")
    once = commands.add("once")
    actions = once.add_subparsers(dest="action", required=True)
    sentence = "List the records."
    records = actions.add_parser("list", help=sentence, description=sentence)
    records.add_argument("--flow", metavar="NAME", help="only those of the flow with this name")
    records.add_argument("--lost", action="store_true", help="only those whose answer was lost")
    records.add_argument("--json", action="store_true", help=AS_JSON)
    for name, sentence, yes in (
        ("done", "Say that a thing was done, so that no later run does it.", "write it"),
        ("forget", "Remove records, so that a later run does the thing again.", "remove them"),
    ):
        action = actions.add_parser(name, help=sentence, description=sentence)
        action.add_argument(
            "which", metavar="record", help="the start of a hash, or one part of a key"
        )
        action.add_argument("--yes", action="store_true", help=f"{yes}, not only show them")
    runs = commands.add("runs")
    runs.add_argument("action", nargs="?", choices=("summary",), help="one row for each run named")
    runs.add_argument("ids", nargs="*", metavar="run-id|last", help="summary: these runs")
    runs.add_argument("--flow", metavar="PATH", help="summary: every run of this flow")
    runs.add_argument("--json", action="store_true", help="summary: the rows as JSON")
    runs.add_argument("--status", choices=STATUSES, help="only the runs with this status")
    _flows(commands)
    listing = commands.add("list")
    listing.add_argument(
        "category", choices=("steps", "drivers", "kinds", "executors"), help="what to list"
    )
    listing.add_argument("--json", action="store_true", help=AS_JSON)
    return [*actions.choices.values(), *_parts(commands)]


def _runs(commands: _Commands) -> None:
    """The commands that start a run, go on with one, or read one."""
    run = commands.add("run")
    run.add_argument("flow", help="the path of a flow file, or of a folder with --all")
    run.add_argument("--input", action="append", default=[], help=TEXT)
    run.add_argument("--env", help=ENV)
    run.add_argument(
        "--driver", action="append", default=[], help="name=fake:FILE, answers from a file"
    )
    waits = {"nargs": "?", "const": "follow", "choices": ("block", "exit", "follow")}
    run.add_argument("--wait", help=WAIT, **waits)
    run.add_argument("--on", metavar="INSTANCE", help="run the engine as a job on this executor")
    run.add_argument("--all", action="store_true", help="run every flow of the folder")
    run.add_argument(
        "--dry-run", action="store_true", help="run only the steps that change nothing"
    )
    run.add_argument(
        "--sample", type=int, metavar="N", help="only N passes of each PER line, the same each time"
    )
    run.add_argument("--max-parallel", type=int, metavar="N", help="the most jobs at the same time")
    run.add_argument("--no-cache", action="store_true", help="use no kept result of a step")
    run.add_argument("--json", action="store_true", help="one JSON object on stdout")
    run.add_argument(
        "--rehash", action="store_true", help="read each input file of a cached step again"
    )
    run.add_argument(
        "--strict", action="store_true", help="exit 5 when a step passed after a driver error"
    )
    run.add_argument("--to", metavar="STOP", help=TO)
    run.add_argument("--pause", action="store_true", help=EVERY)
    run.add_argument(
        "--ci-sections", choices=MODES, default="auto", help="fold the lines in the log of a CI job"
    )
    run.add_argument("--export", metavar="DIR", help="copy the returned values of a passed run")
    resume = commands.add("resume")
    resume.add_argument("run_id", nargs="?", help=A_RUN)
    resume.add_argument("--paused", action="store_true", help="every paused run, one check each")
    resume.add_argument("--force", action="store_true", help="also when the flow has changed")
    resume.add_argument(
        "--rerun-interrupted",
        action="store_true",
        help="run an interrupted step again, also one that is not safe to repeat",
    )
    resume.add_argument("--env", help=ENV)
    resume.add_argument("--wait", help=WAIT, **waits)
    resume.add_argument("--on", metavar="INSTANCE", help="go on with an engine that is a job there")
    resume.add_argument("--to", metavar="STOP", help=TO)
    resume.add_argument("--pause", action="store_true", help=EVERY)
    rerun = commands.add("rerun")
    rerun.add_argument("run_id", metavar="run", help=A_RUN)
    rerun.add_argument("--from", dest="frm", required=True, metavar="STOP", help=A_LINE)
    rerun.add_argument("--to", metavar="STOP", help=TO)
    rerun.add_argument("--pause", action="store_true", help=EVERY)
    rerun.add_argument("--no-cache", action="store_true", help="use no kept result of a step")
    rerun.add_argument("--env", help=ENV)
    rerun.add_argument("--wait", choices=("block", "exit"), help="what a WAIT line does")
    export = commands.add("export")
    export.add_argument("run_id", metavar="run", help=A_RUN)
    export.add_argument("dir", help="the folder for the files")
    export.add_argument(
        "--include", default="returns", metavar="LIST", help="the parts, with commas, or all"
    )
    export.add_argument("--archive", action="store_true", help="one .tar.gz instead of files")
    export.add_argument("--force", action="store_true", help="write over files that are there")
    show = commands.add("show")
    show.add_argument("run_id", metavar="run", nargs="?", default="last", help=A_RUN)
    show.add_argument("stop", nargs="?", help=A_LINE)
    show.add_argument("--pass", dest="pass_", type=int, metavar="N", help="only this pass of it")
    show.add_argument("--log", action="store_true", help="all of each step.log")
    show.add_argument("--json", action="store_true", help=AS_JSON)


def _parts(commands: _Commands) -> list[Parser]:
    """`skein part` and what it does; the answer is its commands."""
    part = commands.add("part")
    actions = part.add_subparsers(dest="action", required=True)
    for name, sentence in PARTS.items():
        action = actions.add_parser(
            name, help=sentence, description=f"{sentence[0].upper()}{sentence[1:]}."
        )
        if name in ("start", "list"):
            action.add_argument("flow", help=A_FLOW)
        else:
            action.add_argument("run_id", metavar="run", help=A_RUN)
        if name == "start":
            action.add_argument("--input", action="append", default=[], help=TEXT)
        if name in ("start", "next"):
            action.add_argument("--to", metavar="STOP", help=TO)
            action.add_argument(
                "--ci-sections", choices=MODES, default="auto", help=TOLD["--ci-sections"][1]
            )
        action.add_argument("--env", help=ENV)
        action.add_argument("--root", metavar="FOLDER", help=ROOT)
        answer = AS_JSON if name == "list" else "write the line of JSON in a terminal too"
        action.add_argument("--json", action="store_true", help=answer)
        if name != "list":
            action.add_argument("--dotenv", metavar="FILE", help="write run, state and exit here")
    return list(actions.choices.values())


def _flows(commands: _Commands) -> None:
    """The commands that read flows and steps, and `step`, which runs one line."""
    plan = commands.add("plan")
    plan.add_argument("flow", help=A_FLOW)
    plan.add_argument("--input", action="append", default=[], help=INPUT)
    plan.add_argument("--env", help=ENV)
    plan.add_argument("--lock", action="store_true", help="write skein.lock")
    plan.add_argument("--json", action="store_true", help=PROBLEMS)
    migrate = commands.add("migrate")
    migrate.add_argument(
        "what",
        choices=MIGRATIONS,
        help="extension: .feature to .skein; flow: FEATURE: to FLOW:; requires: tags to REQUIRES; "
        "with: WITH driver = binding to WITH [binding]",
    )
    migrate.add_argument("project", nargs="?", help="its folder, instead of this one")
    where = commands.add("scope")
    where.add_argument("flow", help=A_FLOW)
    where.add_argument("position", metavar="line[:column]", help="both are counted from 1")
    where.add_argument(
        "--text", action="store_true", help="the text of the flow comes from the input"
    )
    where.add_argument("--env", help=ENV)
    where.add_argument("--json", action="store_true", help=AS_JSON)
    check = commands.add("check")
    check.add_argument("folder", nargs="?", help="only the flows of this folder")
    check.add_argument("--text", metavar="flow", help="the text of this flow comes from the input")
    check.add_argument("--env", help=ENV)
    check.add_argument("--strict", action="store_true", help="check what step files import too")
    check.add_argument("--json", action="store_true", help=PROBLEMS)
    uses = commands.add("uses")
    uses.add_argument("project", nargs="?", help="its folder, instead of this one")
    uses.add_argument("--env", help=ENV)
    uses.add_argument(
        "--strict", action="store_true", help="fail when a host or a value cannot be known"
    )
    catalog = commands.add("catalog")
    catalog.add_argument(
        "--format", choices=("md", "json"), default="md", help="Markdown, the default, or JSON"
    )
    describe = commands.add("describe")
    describe.add_argument("text", help="the name of a step, or a line of a flow")
    step = commands.add("step")
    step.add_argument("line", help='with its keyword, such as "THEN the letter to ann is written"')
    step.add_argument("--input", action="append", default=[], help=TEXT)
    step.add_argument("--env", help=ENV)
