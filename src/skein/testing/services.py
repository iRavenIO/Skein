"""`EchoService`: a service for tests, with a driver that talks to it."""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.error import URLError
from urllib.parse import quote, unquote
from urllib.request import urlopen

from skein.sdk.driver import Driver, DriverError, capability
from skein.sdk.settings import Settings, setting


class Echo(Driver):
    """The contract of `EchoService`."""

    @capability(read_only=True)
    def say(self, text: str) -> str:
        """Return the text."""
        raise NotImplementedError

    @capability(read_only=True)
    def who(self) -> int:
        """The id of the process that answers: a service that was started again has another."""
        raise NotImplementedError

    @capability()
    def end(self) -> None:
        """Make the service end, as if it died."""
        raise NotImplementedError


class EchoClient(Echo):
    """Talks to an `EchoService`."""

    class Config(Settings):
        base_url: str = setting(doc="Where the service answers.")

    config: Config

    def say(self, text: str) -> str:
        return str(self._get("say", text))

    def who(self) -> int:
        return int(self._get("who"))

    def end(self) -> None:
        self._get("end")

    def _get(self, what: str, text: str = "") -> Any:
        try:
            with urlopen(f"{self.config.base_url}/{what}/{quote(text, '')}", timeout=10) as found:
                return json.loads(found.read())
        except (URLError, OSError) as error:
            raise DriverError(f"echo does not answer: {error}") from error


class EchoService:
    """A small HTTP server that repeats what it is told. Its settings are switches for a test."""

    class Config(Settings):
        port: int = setting(doc="Where it listens, on 127.0.0.1. Take a free one per test.")
        slow_s: float = setting(0.0, doc="How long it is not ready after its start.")
        never_ready: bool = setting(False, doc="It runs and is never ready.")
        fail: bool = setting(False, doc="It dies when it starts.")

    config: Config
    contract = "skein.testing.services:Echo"

    def __init__(self) -> None:
        self.started = 0.0

    @property
    def port(self) -> int:
        return self.config.port

    def serve(self) -> None:
        if self.config.fail:
            raise RuntimeError("this service fails, as the test asks")
        self.started = time.monotonic()
        with ThreadingHTTPServer(("127.0.0.1", self.config.port), _Handler) as server:
            server.daemon_threads = True
            server.serve_forever(poll_interval=0.05)

    def ready(self) -> bool:
        early = time.monotonic() - self.started < self.config.slow_s
        if not self.started or early or self.config.never_ready:
            return False
        with urlopen(f"http://127.0.0.1:{self.config.port}/who/", timeout=5) as found:
            return bool(found.status == 200)

    def binding(self, address: str) -> dict[str, Any]:
        return {
            "use": "skein.testing.services:EchoClient",
            "settings": {"base_url": f"http://{address}"},
        }


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        _, what, text = self.path.split("/", 2)
        answer = {"say": unquote(text), "who": os.getpid(), "end": None}.get(what)
        data = json.dumps(answer).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        if what == "end":
            self.wfile.flush()
            threading.Thread(target=self.server.shutdown, daemon=True).start()

    def log_message(self, format: str, *args: Any) -> None:
        """No line per request."""


def free_port() -> int:
    """A port of this machine that nothing uses now."""
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        return int(found.getsockname()[1])
