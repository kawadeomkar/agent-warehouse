"""The service's entry: one process that takes the API's socket and the page's from systemd by name, never makes a
socket of its own, and serves the API's JSON-RPC and the page's application on one event loop
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import os
import re
import socket
import sys
from collections.abc import Awaitable, Callable, Generator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final, Protocol, override

from claude_vm.control import names
from claude_vm.control.service import api
from claude_vm.text import one_line

if TYPE_CHECKING:
    import asyncio
    import sqlite3
    from pathlib import Path

    import uvicorn
    from cryptography.hazmat.primitives.asymmetric import ec

    from claude_vm.control.job.github import Facts
    from claude_vm.control.job.main import Work
    from claude_vm.control.service import approvals
    from claude_vm.control.service.admission import Admission
    from claude_vm.control.service.approvals import Approvals, Machine
    from claude_vm.control.service.attention import Attention
    from claude_vm.control.service.audit import Trail
    from claude_vm.control.service.health import Health
    from claude_vm.control.service.holder import Holder, Names
    from claude_vm.control.service.jobs import Jobs, Plan, Starter
    from claude_vm.control.service.keyfiles import Ending, Keyfiles, Left, Send
    from claude_vm.control.service.notices import Notices
    from claude_vm.control.service.page.app import Page
    from claude_vm.control.service.page.guard import App
    from claude_vm.control.service.push import Send as Push
    from claude_vm.control.service.saves import Saves
    from claude_vm.control.service.schedule import Scheduler
    from claude_vm.control.service.signins import Signins
    from claude_vm.control.service.starter import Grants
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
MINT_ROW: Final = "github.mint."
CAP: Final = "agents_vm_cap"
CODE_SECONDS: Final = "claude_signin_code_seconds"
STATUS_ROWS: Final = "status."
IMAGES_ROWS: Final = "images."
MACHINE: Final = "machine"
UNOPENED: Final = "status.unopened"
UNOPENED_ERROR: Final = api.Error(api.LIVE, "the controller holds no fleet yet, so no host's settings are read")
GONE_ERROR: Final = api.Error(api.LIVE, "a status read landed every host of the fleet, and none lists this machine")
TOO_LARGE_ERROR: Final = api.Error(
    api.LIVE,
    "a VM of this size could never be made on this host: by its newest status read, the node its template is on, where"
    " a new VM is made, has fewer CPU threads or less memory in all than the size asks, whatever is free; ask fewer"
    " cores or less memory",
    ("host", "node", "threads", "memory"),
)
LEFT: Final = "left"
FRESH: Final = 3600
RECENT: Final = "recent"
PAUSE: Final = 1.0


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
    bulk: api.Bulk | None = None,
) -> None:
    """The API on the API's socket and page's application on the page's, on the running loop, until stop is set or the
    page's server ends; ready is called once both listen, and stopping, the page's streams ended, as the stop begins;
    a bulk channel's save sent by bulk. Neither socket's path is removed."""
    import asyncio

    from claude_vm.control.service.page import app

    server = _server(config(app.application(page)))
    listening = await api.serve(sockets[API], served, admit, bulk)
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


class Fleet(Protocol):
    """The controller's fleet as the service reads it (§16.11): its hosts, None where unread; a status read's settings
    (fresh, until card L46d); a request's machines; what the list and the agents' cap read; the App's identities; a
    renewal's facts and use (github_auth); its layer, own rows, folder and record's time (handed); a host's seed route;
    a machine's address, place and whether it is held, None where unknown, with no wait; a take kept (took), dropped
    (untook), read back (taken_kept); machines.yml made its copy (relist); changed, which waits for a change since."""

    async def hosts(self) -> Sequence[str] | None: ...

    async def fresh(self) -> Mapping[str, Mapping[str, object]]: ...

    async def machines(self, verb: str, arguments: Mapping[str, object]) -> Sequence[Machine]: ...

    async def whereabouts(self, arguments: Mapping[str, object]) -> approvals.Placed: ...

    async def approving(self) -> approvals.Fleet: ...

    async def agents_cap(self) -> int: ...

    async def code_seconds(self) -> int: ...

    async def minted(self) -> Sequence[str] | None: ...

    async def renewing(self) -> Facts: ...

    async def github_auth(self) -> bool: ...

    async def layer(self, kept: Mapping[str, object]) -> Mapping[str, object]: ...

    async def own(self) -> Mapping[str, object]: ...

    async def files(self) -> Mapping[str, object]: ...

    async def folder(self) -> Mapping[str, str]: ...

    async def handed(self) -> int | None: ...

    def seeded(self, host: str) -> bool: ...

    def address(self, machine: str) -> str | None: ...

    def place(self, identity: str) -> Mapping[str, object] | None: ...

    def holds(self, identity: str) -> bool | None: ...

    def took(self, identity: str) -> None: ...

    def untook(self, identity: str) -> None: ...

    def taken_kept(self, identity: str) -> bool: ...

    def road(self, machine: str) -> Mapping[str, object] | None: ...

    def listed(self, identity: str) -> Mapping[str, object] | None: ...

    async def relist(self, text: str) -> str: ...

    async def widens(self, text: str) -> tuple[str, ...]: ...

    async def listed_digest(self) -> str: ...

    async def changed(self) -> None: ...


class Unopened:
    """No fleet on the controller: no host and no machine known, nothing minted; a status read is refused (UNOPENED);
    the approvals list reads the fleet unread, so each request it lists waits for a person, and the agents' cap, at its
    default, counts each VM an agent's deploy names as one it makes; a renewal is handed no machine running; a job the
    kept rows alone as the layer, no row of the controller's own, no folder; no machine's address is known; a
    computer's machines.yml is refused (controls.UNOPENED); and nothing changes."""

    async def hosts(self) -> Sequence[str] | None:
        return None

    async def fresh(self) -> Mapping[str, Mapping[str, object]]:
        raise api.Refused(UNOPENED)

    async def machines(self, verb: str, arguments: Mapping[str, object]) -> Sequence[Machine]:
        return ()

    async def whereabouts(self, arguments: Mapping[str, object]) -> approvals.Placed:
        from claude_vm.control.service import approvals

        return approvals.Placed()

    async def approving(self) -> approvals.Fleet:
        from claude_vm.control.service import approvals

        return approvals.UNREAD

    async def agents_cap(self) -> int:
        from claude_vm.fleet import registry

        most = registry.row(CAP).default
        return most if isinstance(most, int) else 0

    async def code_seconds(self) -> int:
        from claude_vm.fleet import registry

        seconds = registry.row(CODE_SECONDS).default
        return seconds if isinstance(seconds, int) else 0

    async def minted(self) -> Sequence[str] | None:
        return None

    async def renewing(self) -> Facts:
        from claude_vm.control.job import github

        return github.UNREAD

    async def github_auth(self) -> bool:
        return True

    async def layer(self, kept: Mapping[str, object]) -> Mapping[str, object]:
        from claude_vm.control import layer

        return layer.of(None, kept)

    async def own(self) -> Mapping[str, object]:
        return {}

    async def files(self) -> Mapping[str, object]:
        from claude_vm.control import layer

        return layer.files(None)

    async def folder(self) -> Mapping[str, str]:
        return {}

    async def handed(self) -> int | None:
        return None

    def seeded(self, host: str) -> bool:
        return False

    def address(self, machine: str) -> str | None:
        return None

    def place(self, identity: str) -> Mapping[str, object] | None:
        return None

    def holds(self, identity: str) -> bool | None:
        return None

    def took(self, identity: str) -> None:
        return None

    def untook(self, identity: str) -> None:
        return None

    def taken_kept(self, identity: str) -> bool:
        return False

    def road(self, machine: str) -> Mapping[str, object] | None:
        return None

    def listed(self, identity: str) -> Mapping[str, object] | None:
        return None

    async def relist(self, text: str) -> str:
        from claude_vm.control.service import controls

        raise api.Refused(controls.UNOPENED)

    async def widens(self, text: str) -> tuple[str, ...]:
        return ()

    async def listed_digest(self) -> str:
        return ""

    async def changed(self) -> None:
        import asyncio

        await asyncio.Event().wait()


Granting = Callable[[str, Mapping[str, object]], "tuple[str, str] | None"]


def granting() -> Mapping[str, Granting]:
    """Each kind's grant by its method (starter.Grants for that method alone): the kind's own, a sign-in's for its
    machine by its name."""
    from claude_vm.control.job import (
        apikey,
        github,
        github_app,
        github_manifest,
        github_repos,
        images,
        keyed,
        prove,
        status_read,
        tailscale,
        take,
        verbs,
    )
    from claude_vm.control.service import backup

    return {
        names.START_SIGNIN: _signin_grant,
        names.COMPLETE_SIGNIN: _signin_grant,
        names.CANCEL_SIGNIN: _signin_grant,
        names.READ_STATUS: status_read.grant,
        names.CHECK_API_KEY: apikey.grant,
        names.RENEW_GITHUB: github.grant,
        names.MINT_GITHUB: github_app.grant,
        names.MAKE_GITHUB_APP: github_manifest.grant,
        names.COMPLETE_GITHUB_APP: github_manifest.grant,
        names.BUILD_IMAGES: images.grant,
        names.COLLECT_IMAGES: images.grant,
        names.READ_POOLS: images.grant,
        names.EXPORT_BACKUP: backup.grant,
        names.RETIRE_HANDED: backup.grant,
        names.DEPLOY: verbs.grant,
        names.DESTROY: verbs.grant,
        names.TAKE_MACHINE: take.grant,
        names.RETIRE_KEYED: keyed.grant,
        names.SCAN_MACHINE: prove.grant,
        names.PROVE_MACHINE: prove.grant,
        names.START_TAILSCALE: tailscale.grant,
        names.CHECK_TAILSCALE: tailscale.grant,
        names.LIST_GITHUB: github_repos.grant,
    }


def grants(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a job of method is opened with (starter.Grants): its kind's own, for the target its kind names; None
    for a method no kind grants."""
    found = granting().get(method)
    return None if found is None else found(method, arguments)


def _signin_grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    from claude_vm.control.service import signins

    identity = arguments.get(signins.IDENTITY)
    return (method, identity) if isinstance(identity, str) and identity else None


def mint_row(identity: str) -> str:
    """The name of the row that mints for the machine identity: MINT_ROW and the first 12 hex digits of its SHA-256."""
    return MINT_ROW + hashlib.sha256(identity.encode()).hexdigest()[:12]


def _units(granted: Grants) -> Starter:
    from claude_vm.control.service import starter

    return starter.Units(grants=granted)


@dataclass(frozen=True)
class Parts:
    """The service's parts on one store: its audit trail, its side of the key holder, the jobs and their units, the
    scheduler, the health record, the API with every operation, admission and the page; the sign-ins, the approvals,
    the attention list, the fleet they read, the key files' writer, the saves destroy jobs sealed, the notifications,
    and the service's own watches: each status read's end, which makes the list forget, and the fleet's changes."""

    store: Store
    trail: Trail
    keys: Holder
    jobs: Jobs
    scheduler: Scheduler
    health: Health
    api: api.Api
    admission: Admission
    page: Page
    signins: Signins
    approvals: Approvals
    attention: Attention
    fleet: Fleet
    keyfiles: Keyfiles
    saves: Saves
    notices: Notices
    watching: set[asyncio.Task[None]] = field(default_factory=set["asyncio.Task[None]"])


def parts(
    opened: Store,
    trail: Trail,
    name: str,
    release: str,
    fleet: Fleet | None = None,
    units: Callable[[Grants], Starter] = _units,
    work: Mapping[str, Work] | None = None,
    folder: Path | str = names.JOBS_STATE,
    send: Send | None = None,
    key: ec.EllipticCurvePrivateKey | None = None,
    pushes: Push | None = None,
) -> Parts:
    """The service's parts made and joined on the running loop, over the store opened and its trail, for the control
    VM's name and release, the fleet it reads (Unopened where none), the jobs, each with its folder under folder,
    started by units(grants) and done by the job's table (work), the key files sent by send (the updater's where None),
    a push signed by key and sent by pushes (none where either is None); nothing is started. Refused where an operation
    starts a kind the job's table has no work for or no grant is given for."""
    from claude_vm.control.job import (
        apikey,
        github,
        github_app,
        github_manifest,
        github_repos,
        images,
        keyed,
        prove,
        status_read,
        tailscale,
        take,
        verbs,
    )
    from claude_vm.control.job import main as job
    from claude_vm.control.service import (
        admission,
        approvals,
        attention,
        backup,
        controller,
        controls,
        credentials,
        health,
        holder,
        inbox,
        jobs,
        keyfiles,
        listing,
        lists,
        notices,
        passkeys,
        push,
        retention,
        retiring,
        road,
        saves,
        schedule,
        settings,
        setup,
        signins,
        starter,
    )
    from claude_vm.control.service.page import app as page_app
    from claude_vm.control.service.page import guard, stream
    from claude_vm.ssh import runner

    try:
        roles = admission.accounts()
    except (KeyError, ValueError) as error:
        raise Refused(f"The service's accounts are not as the controller's role makes them: {error}") from None
    read = Unopened() if fleet is None else fleet
    keys = holder.Holder(opened, fault=_fault("key holder"))
    placed = read.whereabouts
    streams = stream.Streams()
    told = notices.Notices(opened, trail.act, name, streams.watched, key, pushes, fault=_fault("notices"))
    approving = approvals.Approvals(
        opened, trail.job, read.machines, name, fleet=read.approving, placed=placed, told=told.asked
    )

    async def revoke(device: str) -> bool:
        return await admitted.revoke(device, marked=True)

    ceremonies = passkeys.Passkeys(opened, approving, trail.job, trail.act, revoke, keys.unlock, keys.sealed)
    starting = units(grants)

    async def fleet_machines() -> frozenset[str] | None:
        return (await read.approving()).machines

    capping = jobs.Cap(functools.partial(settings.cap, opened, read.agents_cap), fleet_machines)
    watching: set[asyncio.Task[None]] = set()

    scheduler = schedule.Scheduler(opened, keys.sealed, fault=_fault("schedule"))

    def closed(job_id: str, state: str) -> None:
        import asyncio

        told.ended(job_id, state)
        reread = _reread(made, scheduler, job_id, state)
        for each in (_untook(made, read, job_id), reread, _named(whole, job_id, state)):
            task = asyncio.create_task(each)
            watching.add(task)
            task.add_done_callback(watching.discard)

    made = jobs.Jobs(
        opened,
        starting,
        trail.job,
        folder,
        fault=_fault("jobs"),
        gate=approving.gate,
        cap=capping,
        ended=closed,
        handed=functools.partial(handed, read, opened),
    )

    async def cancel(job_id: str, by: str) -> bool:
        return await starting.cancel(job_id, by)

    held = signins.Signins(
        opened,
        made,
        trail.job,
        read.machines,
        fault=_fault("signins"),
        changing=approving,
        place=read.place,
        told=told.waiting,
    )
    listed = attention.Attention(
        opened,
        status_read.Documents(folder),
        keys.sealed,
        said=functools.partial(_said, made),
        limited=functools.partial(starter.limited, names.KEYS_SOCKET_UNIT),
        act=trail.act,
    )
    waiting = saves.Saves(opened, trail.act, folder, approving, kept=lambda: backup.due(scheduler, scheduler.clock()))
    backed = backup.Backups(opened, waiting.recipients, waiting, trail.act, folder=read.folder)
    swept = retention.Retention(opened, made.lasting, trail, folder)
    record = health.Health(opened, scheduler, keys.sealed, release, backed.record, swept=swept.record)
    shown = status_read.shown(opened, status_read.Documents(folder))

    async def documents() -> object:
        return await shown.handler({}, api.Caller(frozenset(), role=names.Role.SERVICE))

    flags = ("signin", "deliver", github.CHECK)
    renew = {**{each: api.Own("flag") for each in flags}, "names": api.Own("value", _vm_names)}
    mint = {MACHINE: api.Own("value", github.WORD.fullmatch, needed=True)}
    adopted = {MACHINE: api.Own("value", runner.LISTED_IDENTITY.fullmatch, needed=True)}
    proving = {**adopted, prove.KEY: api.Own("value", _host_key, needed=True)}
    kinds = (
        *held.operations(),
        _forgetting(status_read.operation(made, read.fresh), made, listed, watching),
        _narrowing(made.operation(names.RENEW_GITHUB, None, renewal(read, opened), renew), read, opened, scheduler),
        _placing(made.operation(names.MINT_GITHUB, None, github_app.PLAN, mint), read.place),
        _taking(
            _placing(made.operation(names.TAKE_MACHINE, None, take.PLAN, mint), read.place),
            made,
            read,
            watching,
            scheduler,
        ),
        _naming(_placing(made.operation(names.RETIRE_KEYED, None, keyed.PLAN, mint), read.place), read),
        _placing(made.operation(names.SCAN_MACHINE, None, prove.SCAN_PLAN, adopted), read.listed),
        _placing(made.operation(names.PROVE_MACHINE, None, prove.PROVE_PLAN, proving), read.listed),
        *(
            _naming(_placing(made.operation(kind, None, tailscale.PLAN, mint), read.place), read)
            for kind in tailscale.KINDS
        ),
        made.operation(names.MAKE_GITHUB_APP, None, github_manifest.PLAN, github_manifest.TAKES),
        made.operation(names.COMPLETE_GITHUB_APP, None, github_manifest.COMPLETE_PLAN),
        made.operation(names.CHECK_API_KEY, None, apikey.PLAN),
        _listing(made.operation(names.LIST_GITHUB, None, github_repos.PLAN), made, scheduler),
        *(
            made.operation(kind, None, images.plan(kind, read.seeded), images.ARGUMENTS[kind])
            for kind in (names.BUILD_IMAGES, names.COLLECT_IMAGES, names.READ_POOLS)
        ),
        _sizing(
            held.then(
                verbs.operation(
                    made,
                    read.hosts,
                    machines=read.machines,
                    repairs=listed.items,
                    listed=read.listed,
                    repaired=listed.made,
                )
            ),
            read.hosts,
            read.listed,
            documents,
            functools.partial(_sizes, opened, read),
        ),
        verbs.operation(made, read.hosts, names.DESTROY, waiting.recipients),
        backed.operation(made),
        backed.handback(made),
    )
    missing = sorted(set(made.plans) - set(job.WORK if work is None else work))
    if missing:
        raise Refused(f"The job's table has no work for {', '.join(missing)}, which an operation starts.")
    ungranted = sorted(set(made.plans) - set(granting()))
    if ungranted:
        raise Refused(f"No grant is given for {', '.join(ungranted)}, which an operation starts.")

    async def counted() -> int | None:
        return setup.machines(await documents())

    tasks = setup.Setup(opened, trail.act, keys.held, counted, keys.remove, notifies=told.on)
    left, ended = functools.partial(_left, trail), functools.partial(_ended, trail)
    writer = keyfiles.Keyfiles(opened, send or keyfiles.written, read.address, left, ended=ended)
    acting = controller.Controller(opened, approving, trail.job, writer, keys.push, name, fault=_fault("key holder"))
    page_calls = controls.Controls(
        opened,
        approving,
        trail.act,
        writer,
        read.address,
        counted=made.counted,
        freeing=made.freeing,
        unfile=keys.released,
    )

    async def fleet_opted(arguments: Mapping[str, object], caller: api.Caller) -> dict[str, object]:
        return {"opted": (await read.approving()).app is True}

    operations = (
        api.Operation(api.FLEET_OPTED, None, fleet_opted),
        _taken_read(read),
        controls.listed(trail.act, read.relist, approving, read.widens),
        made.follower(),
        made.canceller(cancel),
        scheduler.operation(),
        record.operation(),
        swept.operation(),
        shown,
        status_read.refresh(opened, scheduler),
        listing.operation(opened, folder),
        *lists.operations(keys.held, read.hosts),
        road.operation(opened, read.road, keys.host_key),
        *settings.operations(opened, approving, read.layer),
        credentials.operation(approving, keys.approved),
        credentials.removal(approving, keys.remove),
        *kinds,
        *approving.operations(made),
        *ceremonies.operations(),
        *acting.operations(),
        *page_calls.operations(),
        *waiting.operations(),
        *tasks.operations(),
        inbox.operation(approving.waiting, held.waiting, listed.items, tasks.listed),
        *told.operations(),
        *retiring.operations(
            opened, trail.act, keys.digest, audit=trail.job, owed=keys.owed, saves=waiting, listed=read.listed_digest
        ),
        retiring.lift(approving, opened, keys.owed),
        retiring.rekey(approving, opened, keys.owed, keys.rekey_approved),
    )
    served = api.Api(release, operations, _fault("operation"), trail.refused)
    admitted = admission.Admission(served, opened, roles, writer, revoked=keys.revoked, audit=trail.job)
    page = page_app.Page(
        name,
        served,
        admitted,
        made,
        keys,
        trail.act,
        guard.Whois(),
        fault=_fault("page"),
        passkeys=ceremonies,
        attention=listed,
        signins=held,
        code_seconds=functools.partial(settings.whole, opened, settings.CODE_SECONDS, read.code_seconds),
        hosts=read.hosts,
        held=keys.held,
        joins=acting,
        ready=credentials.ready(approving),
        streams=streams,
        renewed=listing.renewal(opened, folder),
        push_key=push.public(key) if key is not None and told.on else None,
    )
    parted = (served, admitted, page, held, approving, listed, read, writer, waiting, told, watching)
    whole = Parts(opened, trail, keys, made, scheduler, record, *parted)
    return whole


async def handed(read: Fleet, opened: Store) -> Mapping[str, object] | None:
    """What each job's inputs hold beside its own: the fleet's layer, kept read over it, the controller's own rows and
    the fleet's record and hosts' files a host is opened from (control/layer.py); None, said, where one cannot be
    read."""
    from claude_vm.control import layer
    from claude_vm.control.service import settings

    try:
        given = await read.layer(await opened.read(settings.kept))
        return {layer.INPUT: given, layer.OWN: await read.own(), layer.FILES: await read.files()}
    except layer.Unread as unread:
        print(f"{names.SERVICE}: fleet: {unread}", file=sys.stderr)
        return None


async def _left(trail: Trail, part: Left) -> None:
    """A part the key files left out, said on the service's log, the device and which part, and as an audit row of
    the device; never the part itself."""
    from claude_vm.control.service import keyfiles

    print(f"{names.SERVICE}: {keyfiles.REQUEST}: {one_line(part.device, None)}: {part.part}", file=sys.stderr)
    caller = api.Caller(frozenset(), role=names.Role.SERVICE)
    await trail.act(caller, keyfiles.REQUEST, LEFT, subject=part.device)


async def _ended(trail: Trail, part: Ending) -> None:
    """The jump's sessions the updater ended at a rewrite, or whose key it could not read, said on the service's log
    with the device and how many, and as an audit row of the device; never a key or an address."""
    from claude_vm.control.service import keyfiles

    said = f"{one_line(part.device, None) or '-'}: {part.outcome}: {part.sessions}"
    print(f"{names.SERVICE}: {keyfiles.REQUEST}: {said}", file=sys.stderr)
    caller = api.Caller(frozenset(), role=names.Role.SERVICE)
    await trail.act(caller, keyfiles.REQUEST, part.outcome, subject=part.device)


async def _said(made: Jobs, job: str) -> list[Mapping[str, object]]:
    return [notice.event async for notice in made.follow(job)]


def _host_key(text: str) -> bool:
    """Whether text is one public host key, "<type> <base64>", as hostkeys.parse takes it."""
    from claude_vm.ssh import hostkeys

    try:
        hostkeys.parse(text)
    except ValueError:
        return False
    return True


def _placing(operation: api.Operation, place: Callable[[str], Mapping[str, object] | None]) -> api.Operation:
    """operation, one that starts a job reaching the machine its MACHINE argument names by identity, given that
    machine's place (Fleet.place) as its PLACE argument; refused UNPLACED, the code the sign-ins' start registers, where
    the fleet gives none."""
    import dataclasses

    from claude_vm.control.service import signins

    async def asked(given: Mapping[str, object], caller: api.Caller) -> object:
        where = place(str(given.get(MACHINE)))
        if where is None:
            raise api.Refused(signins.UNPLACED)
        return await operation.handler({**given, signins.PLACE: dict(where)}, caller)

    return dataclasses.replace(operation, handler=asked)


def _vm_names(value: str) -> bool:
    """Whether value is VMs' names joined by commas, a renewal's narrowing (card L21l)."""
    from claude_vm.schema import patterns

    return all(patterns.full("vm_name", name) for name in value.split(","))


def _naming(operation: api.Operation, read: Fleet) -> api.Operation:
    """operation, one that starts a job reaching the machine its MACHINE argument names by identity, asked by the
    machine's name instead (card L21m): that name's one machine in the fleet (Fleet.machines, as a sign-in's start
    finds it); refused signin.no_machine where the fleet holds none or several."""
    import dataclasses

    from claude_vm.control.service import signins

    async def asked(given: Mapping[str, object], caller: api.Caller) -> object:
        name = str(given.get(MACHINE))
        found = [one for one in await read.machines("login", {"names": [name]}) if one.name == name]
        if len(found) != 1:
            raise api.Refused(signins.NO_MACHINE)
        return await operation.handler({**given, MACHINE: found[0].identity}, caller)

    return dataclasses.replace(operation, handler=asked)


def _narrowing(operation: api.Operation, read: Fleet, store: Store, scheduler: Scheduler) -> api.Operation:
    """operation, the renewal (names.RENEW_GITHUB), narrowed by its names (card L21l) to one machine of each name or
    none: refused signin.no_machine, as _naming refuses, where the fleet holds several machines of a name it gives
    (S1-1's P3), whose delivery would reach each. Names are a person's sign-in of their machines, kept first
    (credentials.sign), whatever their state and whatever becomes of this renewal, but a check's, which only looks."""
    import dataclasses
    import functools

    from claude_vm.control.job import github
    from claude_vm.control.service import credentials, jobs, signins

    async def asked(given: Mapping[str, object], caller: api.Caller) -> object:
        named = given.get("names")
        if isinstance(named, str):
            listed = list(dict.fromkeys(named.split(",")))
            found = await read.machines("login", {"names": listed})
            if any([one.name for one in found].count(name) > 1 for name in listed):
                raise api.Refused(signins.NO_MACHINE)
            if given.get(jobs.VALIDATE_ONLY) is not True and given.get(github.CHECK) is not True:
                signed = functools.partial(credentials.sign, [one.identity for one in found], scheduler.clock())
                await store.write(signed)
        return await operation.handler(given, caller)

    return dataclasses.replace(operation, handler=asked)


def _taking(
    operation: api.Operation, made: Jobs, read: Fleet, watching: set[asyncio.Task[None]], scheduler: Scheduler
) -> api.Operation:
    """operation, the take's start (names.TAKE_MACHINE, placed by _placing), refused take.GONE where the fleet holds
    its machine no more (Fleet.holds); one refused UNPLACED makes the status read due (_unplaced_read); each job it
    starts followed to its end, its machine kept as taken in the fleet's folder (Fleet.took) where the job said so
    (take.TAKEN) and succeeded (review 645's M3 and M5)."""
    import asyncio
    import dataclasses

    from claude_vm.control.job import take
    from claude_vm.control.service import jobs, signins

    hastened: dict[str, int] = {}

    async def asked(given: Mapping[str, object], caller: api.Caller) -> object:
        machine = str(given.get(MACHINE))
        if read.holds(machine) is False:
            raise api.Refused(take.GONE)
        try:
            answer = await operation.handler(given, caller)
        except api.Refused as refused:
            if refused.code == signins.UNPLACED:
                await _unplaced_read(scheduler, hastened, machine)
            raise
        job = answer.get("id") if isinstance(answer, Mapping) else None
        if isinstance(job, str) and given.get(jobs.VALIDATE_ONLY) is not True:
            task = asyncio.create_task(_took(made, read, job, machine))
            watching.add(task)
            task.add_done_callback(watching.discard)
        return answer

    return dataclasses.replace(operation, handler=asked, refusals={**operation.refusals, take.GONE: GONE_ERROR})


def _listing(operation: api.Operation, made: Jobs, scheduler: Scheduler) -> api.Operation:
    """operation, names.LIST_GITHUB's start (card B7): answered RECENT with the names of the newest job of the kind that
    succeeded under FRESH seconds ago by the scheduler's clock, that job and when it ended, nothing started, where its
    event holds names (github_repos.said); else the job started."""
    import dataclasses

    from claude_vm.control.service import jobs, signins

    async def asked(given: Mapping[str, object], caller: api.Caller) -> object:
        if given.get(jobs.VALIDATE_ONLY) is not True:
            found = await made.store.read(functools.partial(_newest, names.LIST_GITHUB, scheduler.clock() - FRESH))
            listed = None if found is None else await _names_said(made, found[0])
            if found is not None and listed is not None:
                return {"state": RECENT, signins.JOB: found[0], "names": list(listed), "listed_at": found[1]}
        return await operation.handler(given, caller)

    return dataclasses.replace(operation, handler=asked)


def _newest(kind: str, since: int, connection: sqlite3.Connection) -> tuple[str, int] | None:
    query = (
        "SELECT id, ended_at FROM jobs WHERE kind = ? AND state = 'succeeded' AND ended_at > ?"
        " ORDER BY ended_at DESC, rowid DESC LIMIT 1"
    )
    row = connection.execute(query, (kind, since)).fetchone()
    return None if row is None else (str(row[0]), int(row[1]))


async def _names_said(made: Jobs, job: str) -> tuple[str, ...] | None:
    """The names the job's last event of names.LIST_GITHUB holds; a loop of its own (test_aw_back_edges.py)."""
    from claude_vm.control.job import github_repos

    listed = None
    async for notice in made.follow(job):
        listed = github_repos.said(notice.event) if notice.event.get("kind") == github_repos.EVENT else listed
    return listed


def _sizing(
    operation: api.Operation,
    hosts: Callable[[], Awaitable[Sequence[str] | None]],
    listed: Callable[[str], Mapping[str, object] | None],
    documents: Callable[[], Awaitable[object]],
    sizes: Callable[[str], Awaitable[Mapping[str, object]]],
) -> api.Operation:
    """operation, deploy's (verbs.operation): its validate_only answer for an ask that may create a VM on a host (the
    whole chain or provision, not listed machines alone) carries the host's room (capacity.Room.said) and fits, and is
    refused capacity.TOO_LARGE where the node a new VM is made on (proxmox_node) could never hold the size: --cores
    and --memory, else the host's vm_cores and vm_memory_mb (sizes). That node unread refuses nothing (card B5)."""
    import dataclasses

    from claude_vm.control.job import verbs
    from claude_vm.control.service import capacity, jobs
    from claude_vm.engine import create, deploy

    async def asked(given: Mapping[str, object], caller: api.Caller) -> object:
        answer = await operation.handler(given, caller)
        if given.get(jobs.VALIDATE_ONLY) is not True or not isinstance(answer, Mapping):
            return answer
        if deploy.stage_of(given) not in (None, deploy.STAGE) or verbs._listed_alone(listed, given):
            return answer
        found, named = await hosts() or (), given.get(verbs.HOST)
        host = named if isinstance(named, str) else found[0] if len(found) == 1 else None
        if host is None or host not in found:
            return answer
        room = capacity.rooms(await documents()).get(host)
        if room is None:
            return answer
        try:
            size = create.Size.read(given.get("cores"), given.get("memory"), given.get("disk"))
        except ValueError:
            return answer
        kept = await sizes(host) if room.read else {}
        cores, memory, node = size.cores, size.memory_mb, kept.get(capacity.SIZED[2])
        cores = _whole(kept.get(capacity.SIZED[0])) if cores is None else cores
        memory = _whole(kept.get(capacity.SIZED[1])) if memory is None else memory
        fits, held = room.fits(node, cores, memory), room.node(node)
        if fits is False and held is not None:
            most = {"node": held.node, "threads": str(held.threads), "memory": str(int(held.memory))}
            raise api.Refused(capacity.TOO_LARGE, host=host, **most)
        return {**answer, capacity.CAPACITY: {**room.said(), "node": node if held else None, "fits": fits}}

    refusals = {**operation.refusals, capacity.TOO_LARGE: TOO_LARGE_ERROR}
    return dataclasses.replace(operation, handler=asked, refusals=refusals)


def _whole(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


async def _sizes(opened: Store, read: Fleet, host: str) -> Mapping[str, object]:
    """vm_cores, vm_memory_mb and proxmox_node for host, from the fleet's layer over the rows the controller keeps, as
    settings reads it (read.layer)."""
    import asyncio

    from claude_vm.control import layer
    from claude_vm.control.service import capacity, settings

    try:
        whole = await read.layer(await opened.read(settings.kept))
    except layer.Unread:
        return {}
    return await asyncio.to_thread(capacity.sized, whole, host)


def _taken_read(read: Fleet) -> api.Operation:
    """api.TAKEN: whether the fleet's folder keeps the machine as taken (Fleet.taken_kept), which the computer reads
    back before it records a take (review 649's L3)."""
    import asyncio

    from claude_vm import checks

    async def taken(given: Mapping[str, object], caller: api.Caller) -> dict[str, object]:
        return {"taken": await asyncio.to_thread(read.taken_kept, str(given[MACHINE]))}

    own = {MACHINE: api.Own("value", checks.HOST_KEY_ALIAS_RE.fullmatch, needed=True)}
    return api.Operation(api.TAKEN, None, taken, {}, own)


async def _took(made: Jobs, read: Fleet, job: str, machine: str) -> None:
    import asyncio

    from claude_vm.control.job import take

    try:
        said = await _machines_said(made, job, take.TAKEN)
        if machine in said and await made.state(job) == "succeeded":
            await asyncio.to_thread(read.took, machine)
    except Exception as error:
        _fault("takes")(job, error)


async def _machines_said(made: Jobs, job: str, kind: str) -> list[object]:
    """The machines of the events of kind the job said; a loop of its own (test_aw_back_edges.py)."""
    return [notice.event.get("machine") async for notice in made.follow(job) if notice.event.get("kind") == kind]


async def _untook(made: Jobs, read: Fleet, job: str) -> None:
    """Card L46r's Q10: each machine a destroy's job said deleted (its end, succeeded) that its approval named, kept no
    more as taken in the fleet's folder (Fleet.untook) once the job has closed (Jobs' ended), never before; another
    kind's job passed over, a fault said."""
    import asyncio

    try:
        if await made.kind(job) == names.DESTROY:
            asked = await asyncio.to_thread(_inputs, made.folder / job)
            await _untaken(read, _approved_of(asked), await _deleted_said(made, job))
    except Exception as error:
        _fault("takes")(job, error)


UNPLACED_READ_EVERY: Final = 300


async def _unplaced_read(scheduler: Scheduler, hastened: dict[str, int], machine: str) -> None:
    """Card L43's finding 32: the status read's row made due at once (Scheduler.due, as _reread makes it) for a take
    refused UNPLACED, so the read its wait waits for is under way; once a machine each UNPLACED_READ_EVERY seconds, by
    the scheduler's clock, so a machine left off is not read again and again through its take's wait. A fault said."""
    from claude_vm.control.job import status_read

    now = scheduler.clock()
    if machine in hastened and now - hastened[machine] < UNPLACED_READ_EVERY:
        return
    hastened[machine] = now
    try:
        await scheduler.due(status_read.ROW, now)
    except Exception as error:
        _fault("schedule")(machine, error)


REREAD_ENDED: Final = frozenset({names.DEPLOY, names.DESTROY})
REREAD_SUCCEEDED: Final = frozenset(
    {names.COMPLETE_SIGNIN, names.START_TAILSCALE, names.CHECK_TAILSCALE, names.RENEW_GITHUB, names.MINT_GITHUB}
)


async def _reread(made: Jobs, scheduler: Scheduler, job: str, state: str = "") -> None:
    """Review 725's M1 (card L88): the status read's row made due at once (Scheduler.due) once a job whose end changes
    what status shows has closed (Jobs' ended): a deploy's or a destroy's whatever its end, a VM made, started or
    deleted; a sign-in's, a join's or a delivery's that succeeded (REREAD_SUCCEEDED, card L21k); another, and a check
    of GitHub's login, passed over."""
    from claude_vm.control.job import github, status_read
    from claude_vm.control.service import schedule

    try:
        kind = await made.kind(job)
        if kind == names.RENEW_GITHUB and await made.store.read(functools.partial(_asks, job, github.CHECK)):
            return
        if kind in REREAD_ENDED or (kind in REREAD_SUCCEEDED and state == schedule.SUCCEEDED):
            await scheduler.due(status_read.ROW, scheduler.clock())
    except Exception as error:
        _fault("schedule")(job, error)


async def _named(made: Parts, job: str, state: str) -> None:
    """Card L43's fourth round: the rows put again (rows) once a pool read's job has succeeded, so the rows a pool's
    mark held are due once it names this controller; and once a renewal's has ended, whatever its end (live check F1),
    so the renewal's row goes with the run that found GitHub refusing the login and comes back with the sign-in that
    keeps a new one, whatever its delivery; and the row due at once as a sign-in ends, whose lock refused each renewal
    while it waited (card L8). Another kind or end is passed over, a fault said."""
    from claude_vm.control.job import github
    from claude_vm.control.service import schedule

    try:
        kind = await made.jobs.kind(job)
        if kind == names.RENEW_GITHUB or (state == schedule.SUCCEEDED and kind == names.READ_POOLS):
            await rows(made)
        if kind == names.RENEW_GITHUB and await made.store.read(functools.partial(_asks, job, "signin")):
            await made.scheduler.due(github.ROW, made.scheduler.clock())
    except Exception as error:
        _fault("rows")(job, error)


def _asks(job: str, argument: str, connection: sqlite3.Connection) -> bool:
    query = "SELECT 1 FROM jobs WHERE id = ? AND json_extract(arguments, ?)"
    return connection.execute(query, (job, f"$.{argument}")).fetchone() is not None


async def _marked(made: Parts) -> bool:
    """Whether every host's pool's mark is known to name this controller (card L43's fourth round): the status read's
    row is kept, put only once it was, or the newest pool read succeeded with no mark said to name none."""
    from claude_vm.control.job import images, status_read
    from claude_vm.control.service import schedule

    if status_read.ROW in await made.store.read(schedule.named):
        return True
    newest = await made.store.read(_newest_pool_read)
    if newest is None or newest[1] != schedule.SUCCEEDED:
        return False
    return not await _unread(made.jobs, newest[0], images.UNNAMED)


def _newest_pool_read(connection: sqlite3.Connection) -> tuple[str, str] | None:
    """The pool read's job that ended last started, its ID and state (a job's ID is random, never in order)."""
    query = "SELECT id, state FROM jobs WHERE kind = ? AND ended_at IS NOT NULL ORDER BY rowid DESC LIMIT 1"
    return connection.execute(query, (names.READ_POOLS,)).fetchone()


def _approved_of(asked: Mapping[str, object]) -> set[object]:
    """The identities of the machines a job's inputs say its approval named (verbs.APPROVED)."""
    from claude_vm.control.job import verbs

    given = asked.get(verbs.APPROVED)
    listed = given if isinstance(given, list) else []
    return {one.get("identity") for one in listed if isinstance(one, Mapping)}


async def _untaken(read: Fleet, approved: set[object], said: list[object]) -> None:
    """Each of said that approved holds kept no more as taken, once; a loop of its own (test_aw_back_edges.py)."""
    import asyncio

    for identity in dict.fromkeys(said):
        if isinstance(identity, str) and identity in approved:
            await asyncio.to_thread(read.untook, identity)


def _inputs(folder: Path) -> Mapping[str, object]:
    """The job's inputs, as the service wrote them (jobs.INPUTS); none where they are not a mapping."""
    import json

    from claude_vm.control.service import jobs

    found = json.loads((folder / jobs.INPUTS).read_text(encoding="utf-8"))
    return found if isinstance(found, dict) else {}


async def _deleted_said(made: Jobs, job: str) -> list[object]:
    """The machines whose end the job said succeeded (engine/destroy.py's _one); a loop of its own
    (test_aw_back_edges.py)."""
    return [notice.event.get("machine") async for notice in made.follow(job) if _succeeded(notice.event)]


def _succeeded(event: Mapping[str, object]) -> bool:
    data = event.get("data")
    return event.get("kind") == "end" and isinstance(data, dict) and data.get("outcome") == "succeeded"


def _forgetting(
    operation: api.Operation, made: Jobs, listed: Attention, watching: set[asyncio.Task[None]]
) -> api.Operation:
    """operation, a status read's, refused with UNOPENED where no fleet is, each job it starts followed to its end, and
    the attention list's marks whose items are gone forgotten once it succeeded with every host landed."""
    import asyncio
    import dataclasses

    from claude_vm.control.service import jobs

    async def asked(given: Mapping[str, object], caller: api.Caller) -> object:
        answer = await operation.handler(given, caller)
        job = answer.get("id") if isinstance(answer, Mapping) else None
        if isinstance(job, str) and given.get(jobs.VALIDATE_ONLY) is not True:
            task = asyncio.create_task(_forgot(made, listed, job))
            watching.add(task)
            task.add_done_callback(watching.discard)
        return answer

    refusals = {**operation.refusals, UNOPENED: UNOPENED_ERROR}
    return dataclasses.replace(operation, handler=asked, refusals=refusals)


async def _forgot(made: Jobs, listed: Attention, job: str) -> None:
    from claude_vm.control.job import status_read

    try:
        unread = await _unread(made, job, status_read.NOT_LANDED)
        if not unread and await made.state(job) == "succeeded":
            await listed.forget()
    except Exception as error:
        _fault("attention")(job, error)


async def _unread(made: Jobs, job: str, kind: str) -> list[object]:
    """The events of kind the job said; a loop of its own, out of the caller's try (test_aw_back_edges.py)."""
    return [notice async for notice in made.follow(job) if notice.event.get("kind") == kind]


async def _renewed_of(fleet: Fleet, store: Store) -> Facts:
    """What fleet reads for a renewal (Fleet.renewing), with the machines a person signed in to GitHub, as store keeps
    them: who is left out (Facts.left_out) of a renewal and of the App's mints alike."""
    import dataclasses

    from claude_vm.control.service import credentials

    signed = await store.read(credentials.signed)
    return dataclasses.replace(await fleet.renewing(), signed=tuple(sorted(signed)))


def renewal(fleet: Fleet, store: Store) -> Plan:
    """The renewal's plan (github.PLAN), its facts of the fleet (_renewed_of) in its inputs at its start, no machine
    for a check, which reaches none."""
    import dataclasses

    from claude_vm.control.job import github

    async def facts(arguments: Mapping[str, object]) -> Mapping[str, object]:
        read = github.UNREAD if arguments.get(github.CHECK) is True else await _renewed_of(fleet, store)
        return {github.FACTS: read.said()}

    return dataclasses.replace(github.PLAN, inputs=facts)


def renews(github_auth: bool, way: str | None, held: Names | None) -> bool:
    """Whether the renewal's row is kept (§16.11): the fleet signs gh in (github_auth), and what the key holder keeps
    (held) cannot be read, or GitHub refused no login it keeps (live check F1: each run would fail until a sign-in) and
    a login is kept or setup's GitHub way (way) is the sign-in that keeps one."""
    from claude_vm.control.keys.store import GITHUB_LOGIN
    from claude_vm.control.service import setup

    if not github_auth or held is None:
        return github_auth
    return GITHUB_LOGIN not in held.refused and (way == setup.SIGN_IN or GITHUB_LOGIN in held.kept)


async def _renewing(made: Parts) -> bool:
    from claude_vm.control.service import setup

    if not await made.fleet.github_auth():
        return False
    way = await made.store.read(setup.github_way)
    try:
        held = await made.keys.held()
    except Exception:
        held = None
    return renews(True, way, held)


async def rows(made: Parts) -> list[str]:
    """The scheduler's rows of each kind, put through its keep where missing or changed, due now: with the fleet's hosts
    read, the renewal's where it can succeed (renews, else it is dropped), and the status read's and each host's
    images' where there is a host and its pool's mark names this controller, else the pool read's alone until it does
    (_marked), none where there is no host; a mint's for each machine the App mints for but one left out (_renewed_of),
    a gone one's dropped with its sign-in (_unsigned); the export's due by a newer record (_exported). Names put."""
    from claude_vm.control.job import github, github_app, images, status_read

    scheduler, now = made.scheduler, made.scheduler.clock()
    put: list[str] = []
    hosts = await made.fleet.hosts()
    if hosts is not None and await _renewing(made):
        if await scheduler.keep(github.ROW, names.RENEW_GITHUB, {}, due_at=now, period=github.PERIOD):
            put.append(github.ROW)
    elif hosts is not None:
        await scheduler.remove(github.ROW)
    if hosts and await _marked(made):
        if await status_read.put(scheduler, now):
            put.append(status_read.ROW)
        put += await images.put(scheduler, now, hosts)
        await scheduler.remove(images.POOL_ROW)
    elif hosts:
        if await scheduler.keep(images.POOL_ROW, names.READ_POOLS, {}, due_at=now, period=images.POOL_PERIOD):
            put.append(images.POOL_ROW)
    elif hosts is not None:
        await scheduler.drop(STATUS_ROWS, [])
        await scheduler.drop(IMAGES_ROWS, [])
    minted = await made.fleet.minted()
    if minted is not None:
        left_out = (await _renewed_of(made.fleet, made.store)).left_out
        minted = [identity for identity in minted if identity not in left_out]
        for identity in minted:
            given = {MACHINE: identity}
            if await scheduler.keep(mint_row(identity), names.MINT_GITHUB, given, due_at=now, period=github_app.PERIOD):
                put.append(mint_row(identity))
        await scheduler.drop(MINT_ROW, [mint_row(identity) for identity in minted])
    if hosts:
        await _unsigned(made)
    await _exported(made)
    return put


async def _unsigned(made: Parts) -> None:
    """A person's sign-in of a machine to GitHub (credentials.sign) dropped once the fleet holds the machine no more
    (Fleet.holds)."""
    import functools

    from claude_vm.control.service import credentials

    gone = [one for one in sorted(await made.store.read(credentials.signed)) if made.fleet.holds(one) is False]
    if gone:
        await made.store.write(functools.partial(credentials.unsign, gone))


async def started(made: Parts) -> None:
    """The parts started, before the sockets are served: the key holder given the devices and kept, the key files sent
    where they differ from the store, the rows' starts the last run's stop cut short due again (Scheduler.remake), each
    job and sign-in's attempt it left open settled or watched again, the export's row and the rows put, then again at
    each change of the fleet, the attention list's gone marks forgotten, closed destroys' takes dropped again
    (_start_untook), the status read due (_start_reread), loop begun."""
    import asyncio

    from claude_vm.control.service import backup, keyfiles, retention

    try:
        await made.keys.push()
    except (OSError, api.Refused) as error:
        _fault("key holder")(error)
    made.keys.keep()
    try:
        await made.keyfiles.start()
    except (OSError, keyfiles.Unwritten) as error:
        _fault(keyfiles.REQUEST)(error)
    await made.scheduler.remake()
    await made.jobs.recover()
    await made.signins.recover()
    await backup.put(made.scheduler, made.scheduler.clock())
    await retention.put(made.scheduler, made.scheduler.clock())
    await rows(made)
    task = asyncio.create_task(_rowed(made))
    made.watching.add(task)
    task.add_done_callback(made.watching.discard)
    await _start_forgot(made)
    await _start_untook(made)
    await _start_reread(made)
    made.scheduler.start(made.api)


async def _start_forgot(made: Parts) -> None:
    """The gone marks forgotten as after a read: where no read succeeded, or the newest that did landed each host."""
    from claude_vm.control.service import attention

    newest = await made.store.read(attention.newest_read)
    if newest is None:
        await made.attention.forget()
    else:
        await _forgot(made.jobs, made.attention, newest[0])


async def _start_untook(made: Parts) -> None:
    """Q10's drop made again for each destroy's job closed whose inputs are kept: one the last run's stop cut short, or
    whose drop failed, is made now (review 707's L3); a drop made already changes nothing (taken.drop)."""
    import asyncio

    from claude_vm.control.service import jobs

    for job in await made.jobs.closed(names.DESTROY):
        if await asyncio.to_thread((made.jobs.folder / job / jobs.INPUTS).exists):
            await _untook(made.jobs, made.fleet, job)


async def _start_reread(made: Parts) -> None:
    """Review 728's L1 (card L88): the status read's row made due at once at each start, as _reread makes it at a job's
    close, so a read the last run's stop cut short is made now; a row missing is not made, a fault said."""
    from claude_vm.control.job import status_read

    try:
        await made.scheduler.due(status_read.ROW, made.scheduler.clock())
    except Exception as error:
        _fault("schedule")(error)


async def _rowed(made: Parts) -> None:
    """The rows put again each time the fleet may have changed, and the key files sent where they differ from the
    store's, outside any tick's operation, a fault of either said as started says it; each round PAUSE long at least,
    so that a change said at once or a fault neither ends the watch nor holds the loop."""
    import asyncio

    loop = asyncio.get_running_loop()
    while True:
        began = loop.time()
        try:
            await made.fleet.changed()
            await rows(made)
        except Exception as error:
            _fault("rows")(error)
        else:
            await _sent(made)
        await asyncio.sleep(max(0.0, began + PAUSE - loop.time()))


async def _exported(made: Parts) -> None:
    """The export made due now where the fleet's record naming the controller is newer than the newest export begun
    (backup.again; card L43's finding 29)."""
    from claude_vm.control.service import backup

    await backup.again(made.scheduler, made.store, await made.fleet.handed())


async def _sent(made: Parts) -> None:
    from claude_vm.control.service import keyfiles

    try:
        await made.keyfiles.start()
    except Exception as error:
        _fault(keyfiles.REQUEST)(error)


async def stopped(made: Parts) -> None:
    """The parts ended: the scheduler, the watches a status read made, the sign-ins' watches, the jobs', the pushes
    being sent, the key holder's connection and the trail."""
    import asyncio

    await made.scheduler.aclose()
    for task in list(made.watching):
        task.cancel()
    await asyncio.gather(*made.watching, return_exceptions=True)
    await made.signins.aclose()
    await made.jobs.aclose()
    await made.notices.aclose()
    await made.keys.aclose()
    await made.trail.aclose()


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
    from claude_vm.control.job import status_read
    from claude_vm.control.service import opened as fleet
    from claude_vm.control.service import push

    async with await _store() as opened:
        read = await fleet.at(opened, status_read.Documents(), environ=environ)
        key, unsigned = signing(environ)
        pushes = None if key is None else push.sent
        made = parts(opened, await _trail(opened), name, release, fleet=read, key=key, pushes=pushes)
        if unsigned:
            print(unsigned, file=sys.stderr)
        try:
            await started(made)
            ready = functools.partial(notify, "READY=1", environ)
            stopping = functools.partial(notify, "STOPPING=1", environ)
            await serve(made.api, made.admission.admit, made.page, sockets, stop, ready, stopping, made.saves.send)
        finally:
            await stopped(made)


def signing(environ: Mapping[str, str]) -> tuple[ec.EllipticCurvePrivateKey | None, str]:
    """The push's signing key, the unit's credential of names.PUSH_CREDENTIAL_NAME in the folder systemd names in
    environ, and ""; or None and the line that says why no push is made, where there is none or it is there but
    unread."""
    from pathlib import Path

    from claude_vm.control.service import push

    folder = environ.get("CREDENTIALS_DIRECTORY")
    if not folder or not (Path(folder) / names.PUSH_CREDENTIAL_NAME).exists():
        return None, f"{names.SERVICE}: no push is made: the push's signing key is not there"
    try:
        return push.loaded((Path(folder) / names.PUSH_CREDENTIAL_NAME).read_bytes()), ""
    except (OSError, push.Unfit) as error:
        return None, f"{names.SERVICE}: no push is made: the push's signing key cannot be read: {error}"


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
