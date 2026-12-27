"""A small model server and its driver. The model is a straight line, in place of a real one."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import URLError
from urllib.request import Request, urlopen

from skein import Driver, Settings, capability, setting
from skein.sdk import DriverError


class Trend(Driver):
    """What a trend model can do."""

    @capability(read_only=True)
    def next(self, history: list[float], count: int) -> list[float]:
        """The next `count` values after `history`."""
        raise NotImplementedError


class TrendClient(Trend):
    """Asks a `TrendServer`."""

    class Config(Settings):
        base_url: str = setting(doc="Where the server answers.")

    def next(self, history: list[float], count: int) -> list[float]:
        data = json.dumps({"history": history, "count": count}).encode()
        try:
            with urlopen(Request(self.config.base_url, data=data), timeout=10) as answer:
                return json.loads(answer.read())
        except (URLError, OSError) as error:
            raise DriverError(f"the trend server does not answer: {error}") from error


class TrendServer:
    """The service: it loads its model once and answers for the whole run."""

    class Config(Settings):
        port: int = setting(18931, doc="Where it listens, on this machine only.")

    contract = "trend:Trend"

    @property
    def port(self) -> int:
        return self.config.port

    def serve(self) -> None:
        # A real server would load its model here, which takes a while.
        with ThreadingHTTPServer(("127.0.0.1", self.port), _Handler) as server:
            server.serve_forever()

    def ready(self) -> bool:
        with urlopen(f"http://127.0.0.1:{self.port}/", timeout=5) as answer:
            return answer.status == 200

    def binding(self, address: str) -> dict:
        return {"use": "trend:TrendClient", "settings": {"base_url": f"http://{address}/"}}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self._answer("ready")

    def do_POST(self) -> None:
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        history, count = asked["history"], asked["count"]
        step = (history[-1] - history[0]) / max(len(history) - 1, 1)
        self._answer([round(history[-1] + step * n, 2) for n in range(1, count + 1)])

    def _answer(self, value: object) -> None:
        data = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        """No line per request."""
