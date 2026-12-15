"""The service's entry: one process that takes the API's socket and the page's from systemd by name, never makes a
socket of its own, and serves the API's JSON-RPC and the page's application on one event loop
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import contextlib
import functools
import os
import re
import socket
import sys
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, override

from claude_vm.control import names
from claude_vm.control.service import api
from claude_vm.text import one_line

if TYPE_CHECKING:
    import asyncio

    import uvicorn

    from claude_vm.control.service.admission import Admission, Device
    from claude_vm.control.service.audit import Trail
    from claude_vm.control.service.health import Health
    from claude_vm.control.service.holder import Holder
    from claude_vm.control.service.jobs import Jobs
    from claude_vm.control.service.page.app import Page
    from claude_vm.control.service.page.guard import App
    from claude_vm.control.service.schedule import Scheduler
    from claude_vm.control.service.store import Store

API: Final = names.API_SOCKET_UNIT
PAGE: Final = names.PAGE_SOCKET_UNIT
FIRST: Final = 3
GRACE: Final = 5
CONCURRENCY: Final = 64
EVENT_MOST: Final = 16_384
STEP: Final = 0.05
NAME: Final = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")
RELEASE: Final = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,63}")


class Refused(Exception):
    """The service cannot start as it was started; its message says why, in the service's own words."""


def take(environ: Mapping[str, str], pid: int, first: int = FIRST) -> dict[str, socket.socket]:
    """The two sockets systemd handed this process (LISTEN_PID, LISTEN_FDS, LISTEN_FDNAMES), by their socket
    units' names, from descriptor first on; Refused, each descriptor left as it was, for any other set."""
    named = environ.get("LISTEN_FDNAMES", "").split(":")
    if environ.get("LISTEN_PID") != str(pid) or environ.get("LISTEN_FDS") != str(len(named)):
        raise Refused("systemd handed the service no sockets.")
    if sorted(named) != sorted((API, PAGE)):
        raise Refused(f"systemd hands the service {API} and {PAGE}, and nothing else.")
    taken: dict[str, socket.socket] = {}
    for offset, name in enumerate(named):
        try:
            handed = socket.socket(fileno=first + offset)
        except OSError:
            handed = None
        else:
            taken[name] = handed
        if handed is None or handed.family != socket.AF_UNIX or handed.type != socket.SOCK_STREAM:
            for each in taken.values():
                each.detach()
            raise Refused(f"{name} is no stream socket of the file system's.")
        handed.set_inheritable(False)
    return taken


def config(app: App) -> uvicorn.Config:
    """uvicorn's settings for the page: HTTP/1.1 by h11 alone, no WebSocket, no lifespan, no proxy headers taken, no
    access log and no log settings of its own."""
    import uvicorn

    return uvicorn.Config(
        app,
        http="h11",
        ws="none",
        lifespan="off",
        proxy_headers=False,
        server_header=False,
        access_log=False,
        log_config=None,
        timeout_graceful_shutdown=GRACE,
        limit_concurrency=CONCURRENCY,
        h11_max_incomplete_event_size=EVENT_MOST,
    )


def _server(settings: uvicorn.Config) -> uvicorn.Server:
    import uvicorn

    class Server(uvicorn.Server):
        @override
        @contextlib.contextmanager
        def capture_signals(self) -> Generator[None]:
            yield

    return Server(settings)


async def serve(
    served: api.Api,
    admit: api.Admit,
    page: Page,
    sockets: Mapping[str, socket.socket],
    stop: asyncio.Event,
    ready: Callable[[], None] = lambda: None,
    stopping: Callable[[], None] = lambda: None,
) -> None:
    """The API on the API's socket and page's application on the page's, on the running loop, until stop is set or the
    page's server ends; ready is called once both listen, and stopping, the page's streams ended, as the stop begins.
    Neither socket's path is removed."""
    import asyncio

    from claude_vm.control.service.page import app

    server = _server(config(app.application(page)))
    listening = await api.serve(sockets[API], served, admit)
    serving = asyncio.create_task(server.serve(sockets=[sockets[PAGE]]))
    try:
        while not server.started and not serving.done():
            await asyncio.sleep(STEP)
        if not serving.done():
            ready()
            stopped = asyncio.create_task(stop.wait())
            await asyncio.wait({serving, stopped}, return_when=asyncio.FIRST_COMPLETED)
            stopped.cancel()
    finally:
        stopping()
        page.streams.close()
        server.should_exit = True
        listening.close()
        listening.close_clients()
        await serving
        await listening.wait_closed()


def _fault(where: str) -> Callable[..., None]:
    def said(*given: object) -> None:
        parts = (names.SERVICE, where, *(str(each) for each in given[:-1]), type(given[-1]).__name__)
        print(": ".join(parts), file=sys.stderr)

    return said


async def _key_files_unwritten(devices: Sequence[Device]) -> None:
    raise Refused("The updater takes no request that writes the key files.")


async def _no_backup() -> None:
    return None


@dataclass(frozen=True)
class Parts:
    """The service's parts on one store: its audit trail, its side of the key holder, the jobs and their units, the
    scheduler, the health record, the API with every operation, admission and the page."""

    store: Store
    trail: Trail
    keys: Holder
    jobs: Jobs
    scheduler: Scheduler
    health: Health
    api: api.Api
    admission: Admission
    page: Page


def parts(opened: Store, trail: Trail, name: str, release: str) -> Parts:
    """The one place the service's parts are made and joined, on the running loop, over the store opened and its
    trail, for the control VM's name and the release; nothing is started."""
    from claude_vm.control.service import admission, health, holder, jobs, schedule, starter
    from claude_vm.control.service.page import app as page_app
    from claude_vm.control.service.page import guard

    try:
        roles = admission.accounts()
    except (KeyError, ValueError) as error:
        raise Refused(f"The service's accounts are not as the controller's role makes them: {error}") from None
    keys = holder.Holder(opened, fault=_fault("key holder"))
    made = jobs.Jobs(opened, starter.Units(), trail.job, fault=_fault("jobs"))
    scheduler = schedule.Scheduler(opened, keys.sealed, fault=_fault("schedule"))
    record = health.Health(opened, scheduler, keys.sealed, release, _no_backup)
    operations = (made.follower(), scheduler.operation(), record.operation())
    served = api.Api(release, operations, _fault("operation"), trail.refused)
    admitted = admission.Admission(served, opened, roles, _key_files_unwritten, revoked=keys.revoked)
    page = page_app.Page(name, served, admitted, made, keys, trail.act, guard.Whois(), fault=_fault("page"))
    return Parts(opened, trail, keys, made, scheduler, record, served, admitted, page)


async def run(name: str, release: str, sockets: Mapping[str, socket.socket], environ: Mapping[str, str]) -> None:
    """The service's parts made on the running loop and served until SIGTERM or SIGINT; READY=1 sent to systemd once
    both sockets listen, STOPPING=1 as the stop begins."""
    import asyncio
    import signal

    from claude_vm.control.job.main import notify

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for number in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(number, stop.set)
    async with await _store() as opened:
        made = parts(opened, await _trail(opened), name, release)
        try:
            try:
                await made.keys.push()
            except (OSError, api.Refused) as error:
                _fault("key holder")(error)
            made.keys.keep()
            await made.jobs.recover()
            made.scheduler.start(made.api)
            ready = functools.partial(notify, "READY=1", environ)
            stopping = functools.partial(notify, "STOPPING=1", environ)
            await serve(made.api, made.admission.admit, made.page, sockets, stop, ready, stopping)
        finally:
            await made.scheduler.aclose()
            await made.jobs.aclose()
            await made.keys.aclose()
            await made.trail.aclose()


async def _store() -> Store:
    import sqlite3

    from claude_vm.control.service import store

    try:
        return await store.Store.open()
    except (store.Unusable, sqlite3.DatabaseError, OSError) as error:
        raise Refused(f"The service's store cannot be used: {error}") from None


async def _trail(opened: Store) -> Trail:
    import sqlite3

    from claude_vm.control.service import audit

    try:
        return await audit.Trail.open(opened, fault=_fault("audit"))
    except sqlite3.DatabaseError as error:
        raise Refused(f"The service's audit trail cannot be read: {error}") from None


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] = os.environ) -> int:
    """The unit's main process: `--name <the control VM's full name> --release <its release>`, its sockets taken from
    systemd; 1, said on standard error, where it cannot start."""
    import asyncio

    words = list(sys.argv[1:] if argv is None else argv)
    try:
        if len(words) != 4 or words[0] != "--name" or words[2] != "--release":
            raise Refused("The service is started as `--name <the control VM's full name> --release <its release>`.")
        if not NAME.fullmatch(words[1]) or not RELEASE.fullmatch(words[3]):
            raise Refused("The control VM's name or the release is not of its form.")
        asyncio.run(run(words[1], words[3], take(environ, os.getpid()), environ))
    except Refused as refused:
        print(f"{names.SERVICE}: {one_line(str(refused), None)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
