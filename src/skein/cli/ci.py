"""The output of `skein run` in CI: a section per line, folded in the job's log (docs/11 ·
CI sections). Only what the CLI prints changes; the run log does not."""

from __future__ import annotations

import time
from collections.abc import Mapping

from skein.look.run import Row
from skein.look.screen import CLEAR, one_line, write_codes
from skein.storage.logs import Console, Ending

MODES = ("off", "github", "gitlab", "auto")
_HEADER_TEXT = 60  # characters of the line's text in the header


def section_mode(chosen: str, environ: Mapping[str, str]) -> str:
    """`github`, `gitlab` or `off`; `auto` asks the environment of the job."""
    if chosen != "auto":
        return chosen
    if environ.get("GITHUB_ACTIONS") == "true":
        return "github"
    return "gitlab" if environ.get("GITLAB_CI") == "true" else "off"


class SectionConsole(Console):
    """A console that opens a section when a line starts and closes it when the next line
    starts or the run ends. Sections do not nest: the lines a `RUN` line calls follow its own
    section."""

    def __init__(self, mode: str) -> None:
        super().__init__(failure_follows=True)
        self.mode = mode
        self.open = ""  # the name of the open section
        self.times: dict[int, int] = {}

    def begin_line(self, number: int, keyword: str, text: str, row: Row | None = None) -> None:
        self.end_section()
        count = self.times[number] = self.times.get(number, 0) + 1
        # A line may run again, in a loop or a pass; GitLab needs a name of its own for each.
        self.open = f"skein_line_{number}" + (f"_{count}" if count > 1 else "")
        header = self.mask(f"line {number} · {one_line(' '.join(text.split()))[:_HEADER_TEXT]}")
        if self.mode == "github":
            self._write(f"::group::{header}")
        else:
            start = f"section_start:{int(time.time())}:{self.open}[collapsed=true]"
            write_codes(self.screen, f"{CLEAR}{start}\r{CLEAR}{header}")
        super().begin_line(number, keyword, text, row)

    def end_section(self) -> None:
        if not self.open:
            return
        if self.mode == "github":
            self._write("::endgroup::")
        else:
            write_codes(self.screen, f"{CLEAR}section_end:{int(time.time())}:{self.open}\r{CLEAR}")
        self.open = ""

    def ended(self, ending: Ending) -> None:
        self.end_section()
        super().ended(ending)


def console_for(chosen: str, environ: Mapping[str, str]) -> Console:
    """The console of one run."""
    mode = section_mode(chosen, environ)
    return Console(failure_follows=True) if mode == "off" else SectionConsole(mode)
