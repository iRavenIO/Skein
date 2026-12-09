"""Contracts for the sample workflow's scripted services."""

from dataclasses import dataclass

from skein import Driver, capability


@dataclass(frozen=True)
class Classification:
    label: str
    reason: str
    tokens: int


@dataclass(frozen=True)
class Score:
    value: int
    tokens: int


@dataclass(frozen=True)
class Verdict:
    accepted: bool
    reason: str
    tokens: int


class GitLab(Driver):
    """Merge requests of a GitLab project."""

    @capability(read_only=True)
    def changed_files(self, mr: int) -> list[str]:
        """The paths a merge request changes."""

    @capability(read_only=True)
    def diff(self, mr: int) -> str:
        """The patch of a merge request."""

    @capability(idempotent=True)
    def assign_reviewers(self, mr: int, users: list[str]) -> list[str]:
        """Assign users as reviewers and say who was assigned."""

    @capability()
    def post_note(self, mr: int, text: str) -> str:
        """Write a note on a merge request and give its id."""


class Model(Driver):
    """A chat model that classifies, scores, judges and proposes fixes."""

    @capability(read_only=True)
    def classify(self, text: str, labels: list[str]) -> Classification:
        """Put a text into one of the given labels."""

    @capability(read_only=True)
    def score(self, check: str) -> Score:
        """Score one check."""

    @capability(read_only=True)
    def judge(self, text: str, rubric: str) -> Verdict:
        """Say whether a text meets a rubric."""

    @capability(read_only=True)
    def propose_fix(self, checks: list[str]) -> str:
        """Propose a patch for the failing checks."""


class Chat(Driver):
    """A chat service that posts messages and asks for approval."""

    @capability()
    def post(self, channel: str, text: str) -> str:
        """Post a message in a channel and give its id."""

    @capability(idempotent=True)
    def ask_approval(self, user: str, key: str) -> str:
        """Ask a person to approve; the key makes a repeat call harmless."""

    @capability(read_only=True)
    def approval_state(self, key: str) -> str:
        """Say whether the approval is pending, approved or rejected."""
