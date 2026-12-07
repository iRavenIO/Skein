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
    @capability(read_only=True)
    def changed_files(self, mr: int) -> list[str]: ...

    @capability(read_only=True)
    def diff(self, mr: int) -> str: ...

    @capability(idempotent=True)
    def assign_reviewers(self, mr: int, users: list[str]) -> list[str]: ...

    @capability()
    def post_note(self, mr: int, text: str) -> str: ...


class Model(Driver):
    @capability(read_only=True)
    def classify(self, text: str, labels: list[str]) -> Classification: ...

    @capability(read_only=True)
    def score(self, check: str) -> Score: ...

    @capability(read_only=True)
    def judge(self, text: str, rubric: str) -> Verdict: ...

    @capability(read_only=True)
    def propose_fix(self, checks: list[str]) -> str: ...


class Chat(Driver):
    @capability()
    def post(self, channel: str, text: str) -> str: ...

    @capability(idempotent=True)
    def ask_approval(self, user: str, key: str) -> str: ...

    @capability(read_only=True)
    def approval_state(self, key: str) -> str: ...
