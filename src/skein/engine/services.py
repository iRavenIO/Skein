"""The services of a run: jobs that run beside its lines (docs/17 · Services of a run).

The engine starts them, tells each its address, looks after them, and gives a line that uses one
the driver to talk to it."""

from __future__ import annotations

import dataclasses
import logging
import time
from contextlib import suppress
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from skein.builtin.serve import serve
from skein.engine import snapshot
from skein.engine.beside import next_folder
from skein.env.settings import Resolved
from skein.executors.base import BaseExecutor
from skein.executors.inline import InlineExecutor
from skein.executors.local import LocalExecutor
from skein.model.job import StepJob
from skein.model.plan import PlannedService
from skein.model.protocols import Executor, Handle
from skein.model.result import Result
from skein.model.serialize import from_json, to_json
from skein.registry.services import address_of
from skein.sdk.contract import step_hash
from skein.sdk.services import make_service
from skein.storage.journal import JournalError
from skein.storage.services import (
    ADDRESS,
    BINDING,
    FAILED,
    FOLDER,
    READY,
    STARTING,
    STOPPED,
    read_json,
    state_path,
    write_json,
    write_state,
)

if TYPE_CHECKING:
    from skein.engine.runtime import EngineRuntime

NOT_READY = "service_not_ready"
ENDED = "service_failed"
LOOK_S = 1.0  # how often the engine looks after the services while it waits for something else
POLL_S = {"direct": 0.1, "sync": 0.5}  # the same while a line waits for one
TIMEOUT_S = 365 * 86400.0  # a service has no time limit of its own; it ends with the run


@dataclass
class Service:
    """A service and the job in which it runs now."""

    plan: PlannedService
    state: str = ""  # nothing yet, starting, ready, failed or stopped
    restarts: int = 0
    executor: Executor | None = None
    handle: Handle | None = None
    job: StepJob | None = None
    port: int = 0
    address: str | None = None
    binding: dict[str, Any] = field(default_factory=dict)
    why: str = ""  # why its last job ended

    @property
    def name(self) -> str:
        return self.plan.name


class Services:
    def __init__(self, rt: EngineRuntime) -> None:
        self.rt = rt
        self.all = {service.name: Service(service) for service in rt.plan.services}
        self.looked = 0.0
        self.beside: LocalExecutor | None = None

    # Start and end

    @property
    def live(self) -> bool:
        return any(service.handle is not None for service in self.all.values())

    def start(self) -> None:
        """Start every service that this engine has not started. One that an engine before this
        one started, and that still runs, goes on."""
        if self.rt.dry_run or not self.all:
            return
        waiting = [service for service in self.all.values() if not service.state]
        started = self._started_before() if waiting else {}
        for service in waiting:
            if not self._go_on(service, started.get(service.name)):
                self._submit(service)

    def _started_before(self) -> dict[str, dict[str, Any]]:
        """The last start of each service that did not end, from the journal."""
        found: dict[str, dict[str, Any]] = {}
        for record in self.rt.journal.read():
            if record["type"] == "service.started":
                found[record["service"]] = record
            elif record["type"] == "service.ended":
                found.pop(record["service"], None)
        return found

    def _go_on(self, service: Service, record: dict[str, Any] | None) -> bool:
        if record is None or service.plan.executor is None:
            return False
        job = from_json(StepJob, record["job"])
        executor = self._executor(service)
        if job.run_id != self.rt.layout.run_id or executor is None:
            return False
        handle = executor.find(job.job_id)
        if handle is None:
            return False
        service.executor, service.handle, service.job = executor, handle, job
        service.state, service.restarts = STARTING, int(record["restarts"])
        service.port = int(record["port"])
        self.rt.log(f"service {service.name} still runs", logging.INFO)
        return True

    def _executor(self, service: Service) -> Executor | None:
        """Where it runs. The jobs of the inline executor share this process and cannot be
        stopped, so with it a service is a process beside the engine."""
        found = self.rt.executors.get(service.plan.executor or "")
        if not isinstance(found, InlineExecutor):
            return found
        if self.beside is None:
            self.beside = LocalExecutor()
            self.beside.run_store, self.beside.environment = self.rt.store, found.environment
            self.beside.prepare(self.rt.run_info)
        return self.beside

    def _submit(self, service: Service) -> None:
        rt, name = self.rt, service.name
        service.state, service.address, service.binding = STARTING, None, {}
        service.handle = None
        try:
            executor = service.executor = self._executor(service)
            if executor is None:
                raise ValueError(f"no executor instance {service.plan.executor}")
            job, service.port = self._job(service, executor)
            service.job = job
            write_state(rt.store, name, STARTING, None, service.restarts)
            self._journal(service, None)
            rt.journal.sync()
            handle = service.handle = executor.submit(job)
            if handle.locator is not None:
                self._journal(service, handle.locator)
        except JournalError:
            raise
        except Exception as error:  # the service's own code, or a platform that refuses the job
            service.state = FAILED
            service.why = f"it did not start: {type(error).__name__}: {error}"
            with suppress(OSError):
                write_state(rt.store, name, FAILED, None, service.restarts)
            rt.log(f"service {name}: {service.why}")
            return
        self._say(f"service {name}: started")

    def _journal(self, service: Service, locator: str | None) -> None:
        assert service.job is not None and service.executor is not None
        self.rt.journal.append(
            "service.started",
            service=service.name,
            job_id=service.job.job_id,
            executor=getattr(service.executor, "name", ""),
            job=to_json(service.job),
            locator=locator,
            restarts=service.restarts,
            port=service.port,
        )

    def _job(self, service: Service, executor: Executor) -> tuple[StepJob, int]:
        rt, plan = self.rt, service.plan
        settings = rt.settings.get(address_of(plan.name)) or Resolved()
        named = settings.variables  # what its settings name
        secrets = list(settings.secret_env.values())
        secrets += (name for name, secret in named.items() if secret and name not in secrets)
        made = make_service(
            rt.registry.services[plan.name].cls, settings.values, without=[*settings.secret_env]
        )
        port = int(made.port)
        rt.execution += 1  # like a watcher: an execution that is no line
        folder = next_folder(rt.store, f"{FOLDER}/{service.name}")
        step = serve.to_def()
        given = {
            "name": plan.name,
            "use": plan.use,
            "settings": settings.values,
            "secret_settings": settings.secret_env,
            "restarts": service.restarts,
        }
        options: dict[str, Any] = {
            "executor": plan.executor,
            "logdir": folder,
            "store": {"url": rt.store.url, "access": getattr(executor, "access", "direct")},
            "project": snapshot.options_of(executor, rt),
            "settings": plan.settings,
        }
        job = StepJob(
            job_id=f"{rt.layout.run_id}/{rt.execution}/run/1",
            run_id=rt.layout.run_id,
            execution=rt.execution,
            attempt=1,
            phase="run",
            step=step.id,
            step_hash=step_hash(step),
            params={"service": given},
            inputs=[],
            error=None,
            drivers={},
            env={name: name for name in (*named, *secrets)},
            secret_names=secrets,
            workdir=f"{folder}/files",
            timeout_s=TIMEOUT_S,
            dry_run=False,
            options=options,
        )
        return job, port

    def stop(self) -> None:
        """The run ends, pauses or fails: end the services, and say so."""
        for service in self.all.values():
            if service.handle is None or service.executor is None:
                continue
            with suppress(Exception):  # a platform that does not answer ends no other service
                service.executor.cancel(service.handle)
            self._ended(service, "stopped")
            service.state = STOPPED
            with suppress(OSError):
                write_state(self.rt.store, service.name, STOPPED, service.address, service.restarts)
            self._say(f"service {service.name}: stopped")

    def _ended(self, service: Service, why: str) -> None:
        assert service.job is not None
        service.handle, service.why = None, why
        with suppress(OSError):
            self._settle(service, service.job)
        with suppress(JournalError):  # the services must stop also when the store does not answer
            self.rt.journal.append(
                "service.ended", service=service.name, job_id=service.job.job_id, why=why
            )

    def _settle(self, service: Service, job: StepJob) -> None:
        """Bring here what the job left, or send it to the store."""
        folder = str(job.options["logdir"])
        if job.options["store"]["access"] == "sync":
            self.rt.store.bring([folder])
        else:
            self.rt.store.publish(folder)

    # Look after them

    def look(self, now: bool = False) -> None:
        """What has changed since the last look. Not more often than once a second, unless a line
        waits: `now`."""
        if not self.live or (not now and time.monotonic() - self.looked < LOOK_S):
            return
        self.looked = time.monotonic()
        for service in self.all.values():
            if service.handle is not None:
                self._look_at(service)

    def _look_at(self, service: Service) -> None:
        executor, handle, job = service.executor, service.handle, service.job
        assert executor is not None and handle is not None and job is not None
        # The `wait_any` of the base class waits for the job, whatever the timeout.
        # Without its own, only the worker says that the service ended.
        asks = getattr(type(executor), "wait_any", None) is not BaseExecutor.wait_any
        found = executor.wait_any([handle], 0) if asks else None
        if found is not None:
            self._died(service, found[1])
            return
        if service.state != STARTING and asks:
            return
        folder = str(job.options["logdir"])
        if service.address is None:
            service.address = executor.address(handle, service.port)
            if service.address is not None:
                write_json(self.rt.store, f"{folder}/{ADDRESS}", {"address": service.address})
        data = self._read(state_path(service.name), job)
        if data is not None and data.get("state") == FAILED and not asks:
            executor.cancel(handle)
            self._died(service, Result(1, reason="error", message="the service ended"))
        elif data is not None and data.get("state") == READY and service.state == STARTING:
            binding = self._read(f"{folder}/{BINDING}", job)
            if binding is not None:
                service.state, service.binding = READY, binding
                service.address = data["address"]
                self._say(f"service {service.name}: ready at {service.address}")

    def _read(self, path: str, job: StepJob) -> dict[str, Any] | None:
        """A file that the worker of the service writes."""
        store = self.rt.store
        if job.options["store"]["access"] == "sync":
            store.forget_local(path)
        elif (store.root / path).is_file():
            store.publish(path)
        return read_json(store, path)

    def _died(self, service: Service, result: Result) -> None:
        why = f"{result.reason or 'ended'}: {result.message or 'it ended'}"
        self._ended(service, why)
        if service.restarts == 0:
            self.rt.log(
                f"service {service.name} ended ({why}); it is started again", logging.WARNING
            )
            self._say(f"service {service.name}: ended ({why}); started again")
            service.restarts = 1
            self._submit(service)
            return
        service.state = FAILED
        write_state(self.rt.store, service.name, FAILED, service.address, service.restarts)
        self.rt.log(f"service {service.name} ended again ({why})")
        self._say(f"service {service.name}: ended again ({why})")

    def _say(self, text: str) -> None:
        if self.rt.console:
            self.rt.console.engine(text)

    # For the lines

    @property
    def poll_s(self) -> float:
        """How long to wait before the next look, while a line waits."""
        used = [s.job.options["store"]["access"] for s in self.all.values() if s.job is not None]
        return max((POLL_S[access] for access in used), default=POLL_S["direct"])

    def used_by(self, job: StepJob) -> list[Service]:
        names = dict.fromkeys(driver.get("service") for driver in job.drivers.values())
        return [self.all[name] for name in names if name is not None]

    def _driver(self, given: dict[str, Any]) -> dict[str, Any]:
        if "service" not in given:
            return given
        service = self.all[given["service"]]
        assert service.job is not None
        made = service.job.params["service"]
        served = {"use": made["use"], "settings": made["settings"]}  # for the key of the cache
        contract = service.plan.contract
        capture = self.rt.capture(contract, service.binding.get("settings") or {})
        more = {**capture, "contract_name": contract, "served": served}
        return {**given, **service.binding, **more}

    def for_job(self, job: StepJob, waited_s: float) -> StepJob | Result | None:
        """The job with the drivers of its services; the result when it cannot run; None while
        one of them is not ready. `waited_s`: how long the line waits already."""
        used = self.used_by(job)
        if not used:
            return job
        self.start()  # only a START line that uses a service comes before the others start
        self.look(now=True)
        for service in used:
            if service.state in (FAILED, STOPPED):
                message = f"the service {service.name} does not run: {service.why}"
                return Result(1, reason=ENDED, message=message, retryable=False)
        late = next((s for s in used if s.state != READY), None)
        if late is None:
            drivers = {name: self._driver(given) for name, given in job.drivers.items()}
            return dataclasses.replace(job, drivers=drivers)
        if waited_s >= late.plan.ready_timeout_s:
            message = (
                f"the service {late.name} was not ready after {late.plan.ready_timeout_s:g} s; "
                f"its log is services/{late.name}"
            )
            return Result(1, reason=NOT_READY, message=message, retryable=False)
        return None
