"""Why an error of the Python API stops a command, and what to do now. The API says what
happened; a person at the command line also needs these two lines (docs/11 · Failures)."""

from __future__ import annotations

import re

from skein import look
from skein.look.codes import CODES
from skein.look.failures import AGAIN, UNKNOWN

_CODE = re.compile(r"([A-Z]\d{3}) ")
_RUNS = "See the runs with: skein runs"

# What the text of the error has in it, why it stops the command, what to do.
REASONS = (
    (
        "no skein.toml in this folder",
        "A project is a folder with a skein.toml.",
        "Go to the folder of the project, or name it with --root.",
    ),
    (
        "skein.toml: ",
        "The settings of the project are in this file, and it cannot be read.",
        "Correct the file, then run the command again.",
    ),
    ("no runs in ", "No flow has run in this project yet.", "Run one: skein run <flow>"),
    ("no run ", "A run is named by its id, or by last.", _RUNS),
    (" runs end in ", "The end of an id names a run when only one has it.", _RUNS),
    (" cannot be read: ", "A file of the run is missing or damaged.", _RUNS),
    (
        "env file not found",
        "The values of this file are part of the settings.",
        "Correct the path after --env.",
    ),
    (
        "unknown driver",
        "--driver replaces a driver that the project has.",
        "See the drivers with: skein list drivers",
    ),
    (
        "no driver binding",
        "An address is a name under [drivers] in skein.toml.",
        "See every address with: skein config",
    ),
    (
        "is not bound to an implementation",
        "Only an implementation can be tried.",
        "Name one with use = in skein.toml.",
    ),
    (
        "has no probe",
        "Only the driver knows how to try its own connection.",
        "Run a flow that uses the driver, or add a probe to it.",
    ),
    (
        "the probe failed",
        "The driver ended with an error before it could answer.",
        "Check its settings with: skein config",
    ),
    (
        "cannot be exported; name",
        "--include takes the names of the parts of a run.",
        "Name one or more of these parts, with a comma between them.",
    ),
    (
        "is not empty; add --force",
        "The export could write over the files in it.",
        "Add --force, or name a new folder.",
    ),
    (
        "is not empty",
        "The export could write over the files in it.",
        "Name a folder that is new or empty.",
    ),
    (
        "exists; add --force",
        "The export would write over it.",
        "Add --force, or name another folder.",
    ),
    (
        "inside the run's own folder",
        "An export never changes the run it copies.",
        "Name a folder outside the run store.",
    ),
    (
        "is not a folder",
        "An export writes several files.",
        "Name a folder that is new or empty.",
    ),
    (
        "is gone; the run cannot be exported",
        "A file that the run made was removed after it.",
        "Run the flow again, then export the new run.",
    ),
    (
        "which ends with its process",
        "A memory:// store holds the files only as long as one process runs.",
        "Set [store] url to a folder or a remote store, then run the flow again.",
    ),
    (
        "cannot build the pages",
        "The pages are made from the steps and drivers of an installed package.",
        "Name the folder with its pyproject.toml, and install it first.",
    ),
)


def reasons(text: str) -> tuple[str, str]:
    """Why, and what to do now."""
    if (code := _CODE.match(text)) and code[1] in CODES:
        return CODES[code[1]]
    found = ((why, do) for part, why, do in REASONS if part in text)
    return next(found, (UNKNOWN, AGAIN))


def refused(error: object, command: str = "skein") -> None:
    """The error in three lines, on the error stream."""
    look.failure(f"{command}: {error}", *reasons(str(error)))
