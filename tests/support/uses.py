"""Test support for `skein uses`: drivers that say which of their parameters name a host."""

from __future__ import annotations

from skein import Driver, Settings, capability, setting


class Web(Driver):
    """A contract whose `url` names a host."""

    env = ["WEB_TOKEN:secret"]
    host_parameters = ("url",)

    @capability(read_only=True)
    def get(self, url: str) -> str:
        """Fetch an address."""
        raise NotImplementedError


class LocalWeb(Web):
    def get(self, url: str) -> str:
        return url


class Tracker(Driver):
    """A contract whose host is a setting of the implementation, and whose `action` is listed."""

    contract_values = ("action",)

    @capability()
    def act(self, action: str, subject: str) -> bool:
        """Do something at the outside."""
        raise NotImplementedError


class LocalTracker(Tracker):
    host_parameters = ("config.base_url",)

    class Config(Settings):
        base_url: str = setting(doc="Where the tracker lives.")
        token: str = setting(secret=True, doc="The access token.")

    def act(self, action: str, subject: str) -> bool:
        return True


class Plain(Driver):
    """A contract that says nothing about hosts."""

    @capability(read_only=True)
    def read(self, name: str) -> str:
        """Read something."""
        raise NotImplementedError


class LocalPlain(Plain):
    def read(self, name: str) -> str:
        return name


STEPS = '''
from skein import Result, then


@then("fetch {url}", drivers={"web": ["get"]}, outputs={"text": str})
def fetch(ctx, url):
    """Fetch an address."""
    return Result(0, outputs={"text": ctx.drivers.web.get(url)})


@then("fetch the page of {name}", drivers={"web": ["get"]})
def fetch_the_page(ctx, name):
    """Fetch an address that the step builds."""
    ctx.drivers.web.get(f"https://pages.example.com/{name}")


@then("do {action} to {subject}", drivers={"tracker": ["act"]})
def do(ctx, action, subject):
    """Act at the outside."""
    ctx.drivers.tracker.act(action, subject)


@then("read {name}", drivers={"plain": ["read"]})
def read(ctx, name):
    """Read something."""
    ctx.drivers.plain.read(name)
'''

TOML = """
[drivers.web]
use = "tests.support.uses:LocalWeb"

[drivers.tracker]
use = "tests.support.uses:LocalTracker"

[drivers.plain]
use = "tests.support.uses:LocalPlain"

[config]
gitlab_host = "gitlab.example.com"
team = "core"
"""

REVIEW = """FLOW: Review
  SCENARIO: Main
    THEN fetch https://Fixed.example.com:8443/api/items
    THEN fetch {config.gitlab_host}
    THEN fetch {input.address}
    THEN fetch https://{config.gitlab_host}/api/{input.id}
    THEN fetch https://api.example.com/items/{input.id}
    THEN fetch https://{input.tenant}.example.com/items
    THEN do review.post to {config.team}
    THEN do {input.action} to it
"""

OTHER = """FLOW: Other
  SCENARIO: Main
    THEN fetch the page of ann
    THEN read notes
    THEN read more
"""
