"""The exporter: follows the journal of a run and gives its spans to a tracer (docs/17 · Tracing).

`python -m skein.tracing --store <url> --run <id>`. The engine starts it beside itself, on the same
machine, and writes one line of JSON to its standard input. The journal is read where the engine
writes it; the records of calls come from the store, wherever the job ran."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from skein.env.masking import Masker
from skein.model.spans import Span
from skein.model.stores import StoreError
from skein.sdk.tracers import SpansLost, Tracer, load_tracer
from skein.storage.mirror import MirroredStore, StoreSettings
from skein.storage.spans import SpanReader, TracedRun, read_plan
from skein.storage.store import DirectoryStore, is_folder
from skein.worker.remote import open_remote

BATCH = 100  # the most spans of one export
EVERY_S = 1.0  # how long a span waits for others
POLL_S = 0.2  # how often the journal is read
CHECK_TEXTS = 20  # of what a tracer says about its settings
CHECK_CHARS = 300  # of one such text
FIRST_WAIT_S, MOST_WAIT_S = 0.5, 30.0  # between two tries of a failed export
LAST_S = 8.0  # how long the last spans are tried after the end of the run
AHEAD = 10 * BATCH  # with so many spans that wait, the journal is not read further
JOURNAL, REPORT, SPANS = "journal.jsonl", "tracing.json", "spans.jsonl"


class Tail:
    """The complete records that were added to the journal since the last look."""

    def __init__(self, path: Path) -> None:
        self.path, self.at = path, 0

    def read(self) -> list[dict[str, Any]]:
        try:
            with self.path.open("rb") as stream:
                stream.seek(self.at)
                data = stream.read()
        except FileNotFoundError:
            return []
        data = data[: data.rfind(b"\n") + 1]
        self.at += len(data)
        return [json.loads(line) for line in data.splitlines()]


@dataclass
class Sender:
    """Gives spans to the tracer, again and again when it fails, and remembers how far it came."""

    tracer: Tracer
    settings: Mapping[str, Any]
    store: DirectoryStore
    mask: Callable[[str], str]
    waiting: list[tuple[int, Span]] = field(default_factory=list)  # with the journal record
    sent: int = 0  # all spans of the records up to this one are sent
    failed: int = 0
    error: str = ""
    lost: int = 0  # spans that the tracer gave up for good
    lost_reason: str = ""  # the last one
    since: float = field(default_factory=time.monotonic)  # the last export
    next_try: float = 0.0
    wait: float = FIRST_WAIT_S

    def due(self, last: bool) -> bool:
        now = time.monotonic()
        if not self.waiting or now < self.next_try:
            return False
        return last or len(self.waiting) >= BATCH or now - self.since >= EVERY_S

    def send(self) -> None:
        """One export of the oldest spans."""
        batch = self.waiting[:BATCH]
        loss: SpansLost | None = None
        try:
            try:
                self.tracer.export([span for _, span in batch], self.settings)
            except SpansLost as error:
                loss = error
            self.store.publish(SPANS)
        except Exception as error:
            self.failed += 1
            self.error = self.mask(f"{type(error).__name__}: {error}")
            self.next_try = time.monotonic() + self.wait
            self.wait = min(2 * self.wait, MOST_WAIT_S)
            return
        if loss is not None and loss.count:
            self.lost += min(loss.count, len(batch))
            self.lost_reason = self.mask(loss.reason)
        del self.waiting[:BATCH]
        self.since, self.wait = time.monotonic(), FIRST_WAIT_S
        # The spans of one record can be in two exports: only what is before the rest is done.
        self.sent = self.waiting[0][0] - 1 if self.waiting else batch[-1][0]
        self.report()

    def report(self) -> None:
        data = {
            "seq": self.sent,
            "failed": self.failed,
            "unsent": len(self.waiting),
            "error": self.error or None,
            "lost": self.lost,
            "lost_reason": self.lost_reason or None,
        }
        self.store.write_bytes(REPORT, (json.dumps(data, ensure_ascii=False) + "\n").encode())


def follow(reader: SpanReader, tail: Tail, sender: Sender, ended: threading.Event) -> bool:
    """Send the spans until the run or its engine has ended; whether all were sent."""
    deadline = None
    while True:
        last = ended.is_set()  # before the journal is read, so nothing after it is missed
        if len(sender.waiting) < AHEAD:
            for record in tail.read():
                sender.waiting += ((record["seq"], span) for span in reader.feed(record))
        last = last or reader.ended
        if last and deadline is None:
            deadline = time.monotonic() + LAST_S
            sender.next_try = 0.0
        if sender.due(last):
            sender.send()
            continue
        if last and not sender.waiting:
            return True
        if deadline is not None and time.monotonic() >= deadline:
            return False
        ended.wait(POLL_S) if not last else time.sleep(POLL_S)


def open_run(url: str, run: str, folder: Path) -> DirectoryStore:
    """The files of the run: its folder on this machine, and with a remote store that too."""
    if is_folder(url):
        return DirectoryStore(folder)
    return MirroredStore(folder, open_remote(url, os.environ), url, StoreSettings.of(os.environ))


def sent_before(store: DirectoryStore) -> int:
    """The last journal record whose spans an exporter before this one has sent."""
    try:
        return int(json.loads(store.read_bytes(REPORT))["seq"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def export_run(url: str, run: str, given: Mapping[str, Any], ended: threading.Event) -> bool:
    mask = Masker(given["secrets"]).mask
    folder = Path(given["folder"])
    store = open_run(url, run, folder)
    after = sent_before(store)
    tracer, reason = load_tracer(given["use"])
    settings = {**given["settings"], "run_dir": str(folder)}
    if tracer is None:
        raise RuntimeError(reason)
    sender = Sender(tracer, settings, store, mask, sent=after)
    try:
        traced = TracedRun(plan=read_plan(store), **given["run"])
        reader = SpanReader(traced, store.read_bytes, mask, after)
        done = follow(reader, Tail(folder / JOURNAL), sender, ended)
    except Exception as error:
        sender.error = mask(f"{type(error).__name__}: {error}")
        sender.report()
        raise
    sender.report()
    return done


def said(error: BaseException) -> str:
    """The type and the text of an error, or the type when it has no text to give."""
    try:
        return f"{type(error).__name__}: {error}"
    except BaseException:
        return type(error).__name__


def end_with_the_parent() -> None:
    """Kill this process and what it has started when the pipe on stdin ends."""
    while os.read(0, 4096):
        pass
    if os.getpgrp() == os.getpid():
        os.killpg(0, signal.SIGKILL)  # this process too, maybe not at once
    else:
        os._exit(1)


def check_settings(use: str) -> None:
    """Answer what `problems` of the tracer says about the settings on stdin, and end. What the
    tracer writes itself goes nowhere. The answer is masked before it is cut, so no part of a
    secret is left at a cut."""
    given = json.loads(sys.stdin.readline())
    threading.Thread(target=end_with_the_parent, daemon=True).start()
    mask = Masker(given["secrets"])
    answer = os.fdopen(os.dup(1), "w", encoding="utf-8")
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    os.dup2(nowhere, 2)
    try:
        tracer, reason = load_tracer(use)
        if tracer is None:
            raise RuntimeError(reason)
        texts = getattr(tracer, "problems")(given["settings"])  # noqa: B009, not in `Tracer`
        if not isinstance(texts, list) or not all(isinstance(text, str) for text in texts):
            raise TypeError("problems must give a list of texts")
        kept = [mask.excerpt(text, CHECK_CHARS) for text in texts[:CHECK_TEXTS]]
        if len(texts) > CHECK_TEXTS:
            kept.append(f"and {len(texts) - CHECK_TEXTS} more")
    except BaseException as error:  # also `sys.exit`
        kept = [mask.excerpt(f"it cannot check its settings: {said(error)}", CHECK_CHARS)]
    answer.write(json.dumps(kept))
    answer.flush()
    os._exit(0)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m skein.tracing")
    parser.add_argument("--store", help="the address of the run store")
    parser.add_argument("--run", help="the id of the run")
    parser.add_argument("--check", metavar="TRACER", help="only check the settings of a tracer")
    args = parser.parse_args(argv)
    if args.check:
        check_settings(args.check)
    if not args.store or not args.run:
        parser.error("give --store and --run")
    given = json.loads(sys.stdin.readline())
    ended = threading.Event()

    def watch() -> None:
        sys.stdin.read()  # until the engine closes the pipe or is gone
        ended.set()

    threading.Thread(target=watch, daemon=True).start()
    try:
        done = export_run(args.store, args.run, given, ended)
    except StoreError as error:  # the traceback would show what the store raised
        print(f"skein tracing: {Masker(given['secrets']).mask(str(error))}", file=sys.stderr)
        return 1
    # A thread that the tracer left behind does not keep the process.
    sys.stdout.flush()
    os._exit(0 if done else 1)


if __name__ == "__main__":
    sys.exit(main())
