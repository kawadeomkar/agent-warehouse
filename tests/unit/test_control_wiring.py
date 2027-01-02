"""The service's wiring, lib/claude_vm/control/service/main.py's parts, started and rows, and the job's table,
lib/claude_vm/control/job/main.py's works (docs/architecture/engine/11-control.md §16.11; card L46).

The service's one function makes every kind's operation, each job's grant, the sign-ins and the key files' writer,
and refuses to start where an operation starts a kind the job's table has no work for or no grant is given for, so a
missing kind is said at the start, never by a job. Each kind's own work against its stand-ins is its card's test; here
the joins are held: the operation, admission, the grant, the unit, the job's table and the kind's work, each kind
reaching its machines and hosts through the one reach, and the job's program as its unit runs it. An attempt a stopped
service left open is heard again at the next start, and the rows are put where missing alone, again at each change of
the fleet.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import dataclasses
import functools
import inspect
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import test_control_keyfiles
from test_control_job import _handed, _serving

from claude_vm.control import layer, names
from claude_vm.control.job import apikey, github, github_app, github_manifest, github_repos, images, status_read, verbs
from claude_vm.control.job import main as job
from claude_vm.control.job import units as job_units
from claude_vm.control.keys import service as keys
from claude_vm.control.names import Role
from claude_vm.control.service import (
    admission,
    api,
    approvals,
    audit,
    backup,
    controls,
    holder,
    jobs,
    keyfiles,
    main,
    retention,
    retiring,
    schedule,
    setup,
    signins,
    store,
)
from claude_vm.control.service.starter import Grants
from claude_vm.fleet import paths, sealed

NAME = "control.stand-in.ts.net"
RELEASE = "3.1.0"
IDENTITY = "f" * 40
ALIAS = "agent-warehouse-0123abcd-0123-4567-89ab-0123456789ab"
LISTED = "agent-warehouse-machine-pi"
PLACE = {
    "host": "lab", "name": "alpha", "address": "192.0.2.5", "vmid": 100,
    "hop_address": "192.0.2.1", "hop_account": "aw-hop", "hop_port": 22,
    "vm_ssh_route": "auto", "vm_ssh_options": {}, "network_proxy": "environment", "tls_ca_file": "",
    "hop_keys": [], "automation": "",
}  # fmt: skip
LISTED_PLACE = {"name": "pi", "address": "192.0.2.30", "user": "dev", "port": 22}
HOST_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDiN4f9MRQK2rmbAW1oyWLUf6tfX5oTqwuPykg0QlybF"
APP = {github_manifest.DIGEST: "d" * 64, github_manifest.PORT: 43210}
OTHER = "f" * 39 + "e"
ANOTHER = "e" * 40
WAITS = 20.0
STEP = 0.01
HELD = {
    "id": "b" * 32,
    "identity": IDENTITY,
    "machine": "alpha",
    "state": "waiting",
    "page": "https://claude.ai/oauth/authorize?z-" + "c" * 43,
    "full_page": "",
    "port": None,
    "again": False,
    "unit": "aw-signin-" + "a" * 32 + ".service",
    "invocation": "0f" * 16,
    "began": 12.5,
    "login": [1, 2, 3, 4],
}


def _caller(made: main.Parts) -> api.Caller:
    """The service's own caller, admitted to every method the service wires."""
    return api.Caller(frozenset(made.api.operations), role=Role.SERVICE)


@pytest.fixture
def short() -> Iterator[Path]:
    """A folder short enough for the key holder stand-in's socket."""
    with tempfile.TemporaryDirectory(prefix="l46-", dir="/tmp") as folder:
        yield Path(folder)


class Fleet:
    """The controller's fleet, stood in: one host, lab, the machine alpha, the machines the App mints for, each status
    read's settings as asked, and a change said by its event, each wait for one counted."""

    def __init__(self) -> None:
        self.hosted: list[str] | None = ["lab"]
        self.minting: list[str] | None = [IDENTITY]
        self.placed: dict[str, Mapping[str, object]] = {IDENTITY: PLACE}
        self.app = False
        self.asked = 0
        self.change = asyncio.Event()
        self.waited = 0
        self.untaken: list[str] = []
        self.signing = True
        self.record: int | None = None
        self.agents: tuple[str, ...] = ()
        self.gone: set[str] = set()

    async def hosts(self) -> Sequence[str] | None:
        return self.hosted

    async def fresh(self) -> Mapping[str, Mapping[str, object]]:
        self.asked += 1
        return {}

    async def machines(self, verb: str, arguments: Mapping[str, object]) -> Sequence[approvals.Machine]:
        named = arguments.get("names")
        return [approvals.Machine("alpha", IDENTITY, 100)] if named == ["alpha"] else []

    async def whereabouts(self, arguments: Mapping[str, object]) -> approvals.Placed:
        return approvals.Placed()

    async def approving(self) -> approvals.Fleet:
        return approvals.Fleet(self.app, frozenset({"alpha"}))

    async def agents_cap(self) -> int:
        return 5

    async def code_seconds(self) -> int:
        return 120

    async def minted(self) -> Sequence[str] | None:
        return self.minting

    async def renewing(self) -> github.Facts:
        # test: one VM read twice (review 642's L2), its identity handed once
        twice = (("beta", ALIAS, None), ("gamma", ALIAS, None))
        return github.Facts((("alpha", IDENTITY, self.placed.get(IDENTITY)), *twice), self.agents)

    async def github_auth(self) -> bool:
        return self.signing

    async def layer(self, kept: Mapping[str, object]) -> Mapping[str, object]:
        return layer.of(None, kept)

    async def own(self) -> Mapping[str, object]:
        return {}

    async def files(self) -> Mapping[str, object]:
        return layer.files(None)

    async def folder(self) -> Mapping[str, str]:
        return layer.folder(None)

    async def handed(self) -> int | None:
        return self.record

    def seeded(self, host: str) -> bool:
        return host == "lab"

    def address(self, machine: str) -> str | None:
        return None

    def place(self, identity: str) -> Mapping[str, object] | None:
        return self.placed.get(identity)

    def listed(self, identity: str) -> Mapping[str, object] | None:
        return LISTED_PLACE if identity == LISTED else None

    async def relist(self, text: str) -> str:
        raise api.Refused(controls.UNOPENED)

    async def widens(self, text: str) -> tuple[str, ...]:
        return ()

    async def listed_digest(self) -> str:
        return ""

    def holds(self, identity: str) -> bool | None:
        return False if identity in self.gone else None

    def took(self, identity: str) -> None:
        return None

    def untook(self, identity: str) -> None:
        self.untaken.append(identity)

    def road(self, machine: str) -> Mapping[str, object] | None:
        return None

    async def changed(self) -> None:
        self.waited += 1
        await self.change.wait()
        self.change.clear()


class Reach:
    """The one reach, stood in: each ask kept, by the kind that asked; a machine answered as another machine, the
    opt-in as on, and the rest with a refusal that names it."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, ...]] = []

    async def machine(
        self, ctx: job.Context, identity: str, name: str | None = None, place: Mapping[str, object] | None = None
    ) -> object:
        self.asked.append((ctx.method, "machine", identity, str(name)))
        return SimpleNamespace(machine=ANOTHER)

    async def opted(self, ctx: job.Context) -> bool:
        self.asked.append((ctx.method, "opted"))
        return True

    async def hosts(self, ctx: job.Context, host: str | None) -> Sequence[images.Opened]:
        return self._refused(ctx, "hosts", host)

    async def opened(self, ctx: job.Context, host: str, words: Sequence[str]) -> images.Opened:
        return self._refused(ctx, "opened", host)

    def home(self, ctx: job.Context) -> paths.Home:
        """A fleet's home of the job's own, handed no machines.yml and no alias file."""
        plain = paths.Home(Path("/nonexistent/wiring"), Path("/nonexistent/wiring/state"), Path("/nonexistent/k"), "x")
        return dataclasses.replace(plain, handed=paths.Handed("", "", "", lambda host: None))

    def _refused(self, ctx: job.Context, what: str, name: str | None) -> object:
        self.asked.append((ctx.method, what, str(name)))
        raise job.Refused(f"the stand-in reaches no {what}")


class Keyholder:
    """The key holder, stood in on one socket: the devices taken, its seal open (status, which a test may give names),
    each grant the units stand-in opened redeemed by its job, each job's inputs as the service put them, taken once,
    and no secret set."""

    def __init__(self) -> None:
        self.grants: dict[str, tuple[str, str, str]] = {}
        self.shelf: dict[tuple[str, str], str] = {}
        self.status: dict[str, object] = {"sealed": False}

    async def connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One connection served to its end; a peer that resets it ends it, as a stop ends the service's."""
        with contextlib.suppress(ConnectionError):
            await self._served(reader, writer)
        writer.close()

    async def _served(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        redeemed: tuple[str, str, str] | None = None
        while line := await reader.readline():
            request = json.loads(line)
            method, params = request["method"], request.get("params", {})
            said: dict[str, object] = {"error": {"data": {"code": "input.none"}}}
            if method in (keys.DEVICES_SET, keys.STATUS):
                said = {"result": self.status}
            elif method == keys.INPUT_PUT:
                self.shelf[params["job_id"], params["name"]] = params["value"]
                said = {"result": {}}
            elif method == "grant.redeem" and params["grant"] in self.grants:
                redeemed = self.grants[params["grant"]]
                said = {"result": dict(zip(("job_id", "kind", "target"), redeemed, strict=True))}
            elif method == "secret.get" and redeemed:
                said = {"error": {"data": {"code": "secret.unset"}}}
            elif method == "input.take" and redeemed and (redeemed[0], params["name"]) in self.shelf:
                said = {"result": {"value": self.shelf.pop((redeemed[0], params["name"]))}}
            writer.write(json.dumps({"jsonrpc": "2.0", "id": request["id"], **said}).encode() + b"\n")
            await writer.drain()


class Units:
    """The jobs' units, stood in: each job job/main.py's own Job, given the table work, in a task of this process,
    handed its folder as the starter hands it, then the grant grants names, which the key holder stand-in redeems; a
    start of the kind cut names waits before its grant, cutting set, until a stop cuts it, its connection then closed as
    the starter closes it; while lingering, a unit whose job has ended runs on, as its ExecStopPost= does."""

    def __init__(self, short: Path, held: Keyholder, work: Mapping[str, job.Work]) -> None:
        self.short = short
        self.held = held
        self.work = work
        self.grants: Grants = _ungranted
        self.opened: list[tuple[str, tuple[str, str] | None]] = []
        self.hosts: dict[str, tuple[str, ...]] = {}
        self.units: dict[str, tuple[asyncio.Task[int], asyncio.StreamWriter]] = {}
        self.cut = ""
        self.cutting = asyncio.Event()
        self.lingering = False

    def made(self, grants: Grants) -> Units:
        self.grants = grants
        return self

    async def start(
        self, ident: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        asked = self.grants(method, arguments)
        self.opened.append((method, asked))
        self.hosts[method] = hosts
        assert asked is not None, method
        service, connection = _handed()
        runtime = self.short / ident
        runtime.mkdir()
        made = job.Job(
            connection, f"aw-job@{ident}.service", invocation="0f" * 16, runtime=runtime, account=os.getuid() + 1,
            keys=self.short / "keys.sock", work=self.work, control=str(runtime / "cp"), home=str(runtime / "home"),
            environ={},
        )  # fmt: skip
        running = asyncio.create_task(made.run())
        handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            socket.send_fds(service, [job.framed({"id": ident})], [handle])
        finally:
            os.close(handle)
        _, handed = await asyncio.to_thread(job.received, service, job.HANDED)
        job.close_all(handed)
        reader, writer = await asyncio.open_unix_connection(sock=service)
        self.units[ident] = (running, writer)
        try:
            if method == self.cut:
                self.cutting.set()
                await asyncio.Event().wait()
            grant = secrets.token_hex(8)
            self.held.grants[grant] = (ident, *asked)
            writer.write(job.framed({"grant": grant}))
            await writer.drain()
            assert json.loads(await reader.readline()) == {"redeemed": True}
        except BaseException:
            writer.close()
            raise

    def busy(self) -> bool:
        return False

    async def alive(self, ident: str) -> bool:
        return ident in self.units and (self.lingering or not self.units[ident][0].done())

    async def aclose(self) -> None:
        for running, writer in self.units.values():
            with contextlib.suppress(Exception):
                await asyncio.wait_for(running, WAITS)
            writer.close()


def _ungranted(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    return None


@contextlib.asynccontextmanager
async def _service(
    tmp_path: Path,
    short: Path,
    units: Units,
    fleet: Fleet,
    monkeypatch: pytest.MonkeyPatch,
    sent: list[keyfiles.Files] | None = None,
) -> AsyncIterator[main.Parts]:
    """The service's parts as its unit makes them, over a store and a jobs folder of the test's own, its key holder
    the stand-in's socket and the key files kept in sent, each file's present text the last one sent; ended as its
    unit's stop ends them."""
    monkeypatch.setattr(admission, "accounts", lambda: {})
    monkeypatch.setattr(main, "PAUSE", STEP)
    folder = tmp_path / "jobs"
    folder.mkdir(exist_ok=True)
    kept_files = [] if sent is None else sent

    async def send(files: keyfiles.Files) -> None:
        kept_files.append(files)

    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        trail = await audit.Trail.open(kept, path=str(tmp_path / "no-journal"))
        made = main.parts(kept, trail, NAME, RELEASE, fleet, units.made, units.work, folder, send)
        made.keys.path = short / "keys.sock"
        made.keyfiles.read = lambda path: keyfiles.text(kept_files[-1][path]) if kept_files else None
        try:
            yield made
        finally:
            await main.stopped(made)


async def _ended(made: main.Parts, ident: str) -> str:
    for _ in range(int(WAITS / STEP)):
        state = await made.jobs.state(ident)
        if state in ("succeeded", "failed", "cancelled", "lost"):
            return state
        await asyncio.sleep(STEP)
    raise AssertionError(f"{ident} never ended: {await made.jobs.state(ident)}")


async def _why(made: main.Parts, ident: str) -> str:
    events = [notice.event async for notice in made.jobs.follow(ident)]
    return " ".join(str(event.get("text", "")) for event in events if event.get("kind") == "end")


# ------------------------------------------------------------------ the service's start ----


def test_a_kind_missing_from_the_job_s_table_or_its_grants_is_refused_when_the_service_starts_and_each_is_granted(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """parts refuses an operation whose kind the job's table or the grants lack, naming it, before anything is started;
    with both whole every kind's operation is there, the job's table, the grants and the kinds are one list, each kind's
    grant is its own for its target, the opt-in reaches the renewal and the mint, the retire's hold answers the fleet's
    listed_digest (review 748's L3), and with no reach each kind refuses before anything is read."""

    deploys: list[Mapping[str, object]] = []

    async def made(work: Mapping[str, job.Work]) -> main.Parts | str:
        units = Units(short, Keyholder(), work)
        try:
            async with _service(tmp_path, short, units, Fleet(), monkeypatch) as parts:
                deploying = parts.jobs.plans[names.DEPLOY].inputs
                assert deploying is not None, "a deploy's grant is opened with the VMs the fleet's read names"
                deploys.append(await deploying({verbs.HOSTED: "lab", "names": ["alpha"]}))
                return parts
        except main.Refused as refused:
            return str(refused)

    lacking = {kind: work for kind, work in job.WORK.items() if kind != names.MINT_GITHUB}
    said = asyncio.run(made(lacking))
    assert said == f"The job's table has no work for {names.MINT_GITHUB}, which an operation starts.", said
    granting = main.granting
    with monkeypatch.context() as patched:
        patched.setattr(main, "granting", lambda: {k: v for k, v in granting().items() if k != names.MINT_GITHUB})
        ungranted = asyncio.run(made(job.WORK))
    assert ungranted == f"No grant is given for {names.MINT_GITHUB}, which an operation starts.", ungranted
    whole = asyncio.run(made(job.WORK))
    assert isinstance(whole, main.Parts)
    assert asyncio.run(whole.approvals.fleet()) == approvals.Fleet(False, frozenset({"alpha"}))
    assert sorted(whole.jobs.plans) == sorted(job.WORK) == sorted(main.granting()) == sorted(names.JOB_KINDS)
    # Review 695's L3: production's inputs, run in the service, read the service's own attention list.
    deploying = whole.jobs.plans[names.DEPLOY].inputs
    assert isinstance(deploying, functools.partial) and deploying.args[1].__self__ is whole.attention
    vms = {verbs.NAMED_VMS: [{"name": "alpha", "identity": IDENTITY, "vmid": 100}], verbs.REPAIRS: []}
    assert deploys[-1] == vms, deploys
    # Card L44c (review 703's L2): the deploy's ask fixes its listed machines by the service fleet's own reader.
    asking = whole.api.operations[names.DEPLOY].handler
    asking = asking.args[0] if isinstance(asking, functools.partial) else asking
    reader = inspect.getclosurevars(asking).nonlocals["listed"]
    assert reader.__func__ is type(reader.__self__).listed
    for kind in (names.EXPORT_BACKUP, names.RETIRE_HANDED):
        reading = getattr(getattr(whole.jobs.plans[kind].inputs, "__self__", None), "folder", None)
        assert getattr(reading, "__func__", None) is Fleet.folder, kind
    holding = whole.api.operations[retiring.HOLD].handler
    holding = holding.args[0] if isinstance(holding, functools.partial) else holding
    answered = inspect.getclosurevars(holding).nonlocals["answered"]
    assert inspect.getclosurevars(answered).nonlocals["listed"].__func__ is Fleet.listed_digest
    assert set(keys.GRANTS) == set(names.JOB_KINDS)
    given = {
        signins.START: {signins.MACHINE: "alpha", signins.IDENTITY: IDENTITY},
        signins.COMPLETE: {signins.MACHINE: "alpha", signins.IDENTITY: IDENTITY, signins.ATTEMPT: "b" * 32},
        signins.CANCEL: {signins.MACHINE: "alpha", signins.IDENTITY: IDENTITY, signins.ATTEMPT: "b" * 32},
        names.READ_STATUS: {},
        names.CHECK_API_KEY: {},
        names.RENEW_GITHUB: {},
        names.MINT_GITHUB: {"machine": IDENTITY},
        names.MAKE_GITHUB_APP: {},
        names.COMPLETE_GITHUB_APP: {},
        names.BUILD_IMAGES: {images.HOST: "lab"},
        names.COLLECT_IMAGES: {},
        names.READ_POOLS: {},
        names.EXPORT_BACKUP: {},
        names.RETIRE_HANDED: {jobs.ASKER: "laptop"},
        names.DEPLOY: {verbs.HOSTED: "lab", "names": ["alpha"]},
        names.DESTROY: {verbs.HOSTED: "lab", "names": ["alpha"]},
        names.TAKE_MACHINE: {"machine": ALIAS},
        names.RETIRE_KEYED: {"machine": ALIAS},
        names.SCAN_MACHINE: {"machine": LISTED},
        names.PROVE_MACHINE: {"machine": LISTED, "key": "ssh-ed25519 AAAA"},
        names.START_TAILSCALE: {"machine": ALIAS},
        names.CHECK_TAILSCALE: {"machine": ALIAS},
        names.LIST_GITHUB: {},
    }
    targets = {kind: main.grants(kind, given[kind]) for kind in names.JOB_KINDS}
    assert targets == {
        signins.START: (signins.START, IDENTITY),
        signins.COMPLETE: (signins.COMPLETE, IDENTITY),
        signins.CANCEL: (signins.CANCEL, IDENTITY),
        names.READ_STATUS: (names.READ_STATUS, status_read.TARGET),
        names.CHECK_API_KEY: (names.CHECK_API_KEY, apikey.TARGET),
        names.RENEW_GITHUB: (names.RENEW_GITHUB, github.CONTROLLER),
        names.MINT_GITHUB: (names.MINT_GITHUB, IDENTITY),
        names.TAKE_MACHINE: (names.TAKE_MACHINE, ALIAS),
        names.RETIRE_KEYED: (names.RETIRE_KEYED, ALIAS),
        names.SCAN_MACHINE: (names.SCAN_MACHINE, LISTED),
        names.PROVE_MACHINE: (names.PROVE_MACHINE, LISTED),
        names.MAKE_GITHUB_APP: (names.MAKE_GITHUB_APP, github.CONTROLLER),
        names.COMPLETE_GITHUB_APP: (names.COMPLETE_GITHUB_APP, github.CONTROLLER),
        names.BUILD_IMAGES: (names.BUILD_IMAGES, "lab"),
        names.COLLECT_IMAGES: (names.COLLECT_IMAGES, images.CONTROLLER),
        names.READ_POOLS: (names.READ_POOLS, images.CONTROLLER),
        names.EXPORT_BACKUP: (names.EXPORT_BACKUP, backup.TARGET),
        names.RETIRE_HANDED: (names.RETIRE_HANDED, "laptop"),
        names.DEPLOY: (names.DEPLOY, "lab"),
        names.DESTROY: (names.DESTROY, "lab"),
        names.START_TAILSCALE: (names.START_TAILSCALE, ALIAS),
        names.CHECK_TAILSCALE: (names.CHECK_TAILSCALE, ALIAS),
        names.LIST_GITHUB: (names.LIST_GITHUB, github_repos.TARGET),
    }
    assert main.grants("deploy", {"names": ["alpha"]}) is None and main.grants(signins.START, {}) is None
    signed = {kind for kind, allowed in keys.GRANTS.items() if allowed.agent}
    assert signed == {
        signins.START,
        signins.COMPLETE,
        signins.CANCEL,
        names.RENEW_GITHUB,
        names.MINT_GITHUB,
        names.BUILD_IMAGES,
        names.DEPLOY,
        names.DESTROY,
        names.TAKE_MACHINE,
        names.RETIRE_KEYED,
        names.PROVE_MACHINE,
        names.START_TAILSCALE,
        names.CHECK_TAILSCALE,
    }
    reach = Reach()
    reaching = job.works(reach)
    opted = [getattr(reaching[kind], "opted", None) for kind in (names.RENEW_GITHUB, names.MINT_GITHUB)]
    assert (
        opted == [github.opted_in, reach.opted] and getattr(reaching[names.MINT_GITHUB], "again", None) == reach.opted
    )
    assert getattr(job.works()[names.MINT_GITHUB], "again", None) is github.opted_now


# ------------------------------------------------------------------ a job of each kind ----


@pytest.mark.anyio
async def test_the_service_runs_a_job_of_each_kind_to_its_end_each_granted_and_reaching_through_the_one_reach(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each operation that starts a job, asked of the service's API, starts it under its own grant through the units,
    and the job's table runs its kind's work, which reaches through the one reach: a sign-in its machine by the identity
    resolved at admission and the name asked, a code taken from the key holder first, a renewal none before gh has run
    (review 632's M2), so with no login kept it fails with its machine unreached and gh never run, a mint its machine by
    identity once opted in, a build its own host and a collection every host; a sign-in's and a mint's job each given
    its machine's place, a scan's and a proof's machines.yml's, a mint placed nowhere refused; a machine reached that is
    another fails the job; the App's making, of the controller, reads the fleet's layer it was handed and fails where
    the stand-ins hand it nothing, and its replace waits for an approval, which the service's own caller, of no device,
    is refused. A status read is given the settings the fleet works out at the ask; the attention list's mark of an item
    gone is forgotten only after a read that succeeded with every host landed. Each ends with what its work says over
    the stand-ins."""
    held, reach, fleet = Keyholder(), Reach(), Fleet()
    outcomes = iter([("succeeded", True), ("failed", False), ("succeeded", False)])

    async def read(ctx: job.Context) -> str:
        outcome, unread = next(outcomes)
        if unread:
            ctx.emit(status_read.NOT_LANDED, None, "not read", host="lab", document=status_read.document("lab"))
        return outcome if status_read.SETTINGS in ctx.arguments else "failed"

    async def listed(ctx: job.Context) -> str:
        raise job.Refused(f"the stand-in reaches no listed machine at {ctx.arguments[signins.PLACE]}")

    taking = github_manifest.Complete(take=0.05, step=0.01)
    stood = {names.READ_STATUS: read, names.COMPLETE_GITHUB_APP: taking}
    units = Units(short, held, {**job.works(reach), **stood, names.SCAN_MACHINE: listed, names.PROVE_MACHINE: listed})
    ended: dict[str, str] = {}
    async with (
        _serving(short / "keys.sock", held.connected),
        _service(tmp_path, short, units, fleet, monkeypatch) as made,
    ):
        made.signins.put = lambda ident, name, value: _put(held, ident, name, value)
        await made.store.write(
            lambda connection: connection.execute("INSERT INTO attention_marks VALUES ('template.repair', 'gone', 1)")
        )
        asked = (
            (signins.START, {signins.MACHINE: "alpha", jobs.REQUEST_ID: "r-start"}),
            (signins.COMPLETE, {signins.CODE: "a-code#a-state", jobs.REQUEST_ID: "r-complete"}),
            *((names.READ_STATUS, {jobs.REQUEST_ID: f"r-read-{each}"}) for each in range(3)),
            (names.RENEW_GITHUB, {jobs.REQUEST_ID: "r-renew"}),
            (names.MINT_GITHUB, {"machine": IDENTITY, jobs.REQUEST_ID: "r-mint"}),
            (names.MAKE_GITHUB_APP, {**APP, jobs.REQUEST_ID: "r-app"}),
            (names.COMPLETE_GITHUB_APP, {jobs.REQUEST_ID: "r-app-complete"}),
            (names.BUILD_IMAGES, {images.HOST: "lab", jobs.REQUEST_ID: "r-build"}),
            (names.COLLECT_IMAGES, {jobs.REQUEST_ID: "r-collect"}),
            (names.DEPLOY, {"names": ["alpha"], jobs.REQUEST_ID: "r-deploy"}),
            (names.SCAN_MACHINE, {"machine": LISTED, jobs.REQUEST_ID: "r-scan"}),
            (names.PROVE_MACHINE, {"machine": LISTED, "key": HOST_KEY, jobs.REQUEST_ID: "r-prove"}),
            (names.LIST_GITHUB, {jobs.REQUEST_ID: "r-repos"}),
        )
        attempt, marked, app_locks = "", list[int](), -1
        replacing = {**APP, github_manifest.REPLACE: True, jobs.REQUEST_ID: "r-replace"}
        unattended = await made.api.dispatch(api.Request(names.MAKE_GITHUB_APP, replacing), _caller(made))
        for method, params in asked:
            sent = {**params, signins.ATTEMPT: attempt} if method == signins.COMPLETE else dict(params)
            reply = await made.api.dispatch(api.Request(method, sent), _caller(made))
            result = reply.get("result")
            assert isinstance(result, dict), (method, reply)
            ident = str(result.get(signins.JOB, result.get("id")))
            ended[method] = f"{await _ended(made, ident)}: {await _why(made, ident)}"
            if method == names.READ_STATUS:
                marked.append(await _marks_after(made))
            if method == names.MAKE_GITHUB_APP:
                app_locks = await _locked(made, github_manifest.LOCK)
            if method == signins.START:
                attempt = str(result[signins.ATTEMPT])
                await _waiting_again(made, attempt)
        given = await made.store.read(
            lambda connection: connection.execute(
                "SELECT arguments FROM jobs WHERE kind = ?", (names.READ_STATUS,)
            ).fetchall()
        )
        placed = await made.store.read(
            lambda connection: connection.execute(
                "SELECT kind, arguments FROM jobs WHERE kind IN (?, ?, ?, ?, ?) ORDER BY rowid",
                (signins.START, signins.COMPLETE, names.MINT_GITHUB, names.SCAN_MACHINE, names.PROVE_MACHINE),
            ).fetchall()
        )
        fleet.placed.clear()
        unplaced = await made.api.dispatch(
            api.Request(names.MINT_GITHUB, {"machine": IDENTITY, jobs.REQUEST_ID: "r-mint-2"}), _caller(made)
        )
        job_caller = api.Caller(frozenset({api.FLEET_OPTED}), role=Role.JOB)
        opted = [(await made.api.dispatch(api.Request(api.FLEET_OPTED, {}), job_caller))["result"]]
        fleet.app = True
        opted.append((await made.api.dispatch(api.Request(api.FLEET_OPTED, {}), job_caller))["result"])
    await units.aclose()
    assert fleet.asked == 3 and marked == [1, 1, 0]
    # a scan and a proof placed by machines.yml (Fleet.listed), never as a VM (review 663's L4)
    assert [(kind, json.loads(arguments)[signins.PLACE]) for kind, arguments in placed] == [
        *((kind, PLACE) for kind in (signins.START, signins.COMPLETE, names.MINT_GITHUB)),
        *((kind, LISTED_PLACE) for kind in (names.SCAN_MACHINE, names.PROVE_MACHINE)),
    ]
    assert unplaced["error"]["data"] == {"code": signins.UNPLACED}, unplaced
    assert opted == [{"opted": False}, {"opted": True}]
    read_settings = {"hosts": {}, "deadline": status_read.DEADLINE}
    assert [json.loads(json.loads(arguments)[status_read.SETTINGS]) for (arguments,) in given] == [read_settings] * 3
    assert units.opened == [
        (signins.START, (signins.START, IDENTITY)),
        (signins.COMPLETE, (signins.COMPLETE, IDENTITY)),
        *[(names.READ_STATUS, (names.READ_STATUS, status_read.TARGET))] * 3,
        (names.RENEW_GITHUB, (names.RENEW_GITHUB, github.CONTROLLER)),
        (names.MINT_GITHUB, (names.MINT_GITHUB, IDENTITY)),
        (names.MAKE_GITHUB_APP, (names.MAKE_GITHUB_APP, github.CONTROLLER)),
        (names.COMPLETE_GITHUB_APP, (names.COMPLETE_GITHUB_APP, github.CONTROLLER)),
        (names.BUILD_IMAGES, (names.BUILD_IMAGES, "lab")),
        (names.COLLECT_IMAGES, (names.COLLECT_IMAGES, images.CONTROLLER)),
        (names.DEPLOY, (names.DEPLOY, "lab")),
        (names.SCAN_MACHINE, (names.SCAN_MACHINE, LISTED)),
        (names.PROVE_MACHINE, (names.PROVE_MACHINE, LISTED)),
        (names.LIST_GITHUB, (names.LIST_GITHUB, github_repos.TARGET)),
    ]
    # the renewal's grant opened with the machines of its facts alone, by identity, and no other's (review 640's H1)
    # (an identity of no VM's form, which no key is filed under, left out, and one read twice named once)
    assert {method: hosts for method, hosts in units.hosts.items() if hosts} == {names.RENEW_GITHUB: (ALIAS,)}
    assert reach.asked == [
        (signins.START, "machine", IDENTITY, "alpha"),
        (signins.COMPLETE, "machine", IDENTITY, "alpha"),
        (names.MINT_GITHUB, "opted"),
        (names.MINT_GITHUB, "machine", IDENTITY, "None"),
        (names.BUILD_IMAGES, "hosts", "lab"),
        (names.COLLECT_IMAGES, "hosts", "None"),
        (names.DEPLOY, "opened", "lab"),
    ]
    assert held.shelf == {}
    assert ended.pop(names.READ_STATUS).startswith("succeeded")
    another = {signins.START, signins.COMPLETE, names.MINT_GITHUB}
    said = {method: ("is not the one" if method in another else "the stand-in reaches no") for method in ended}
    said[names.RENEW_GITHUB] = github.UNKEPT
    said[names.MAKE_GITHUB_APP] = "input.none"
    said[names.COMPLETE_GITHUB_APP] = "no state with GitHub's code was handed"
    said[names.LIST_GITHUB] = github_repos.UNNAMED
    assert app_locks == 0 and unattended["error"]["data"]["code"] == approvals.UNATTENDED
    assert all(why.startswith("failed:") and said[method] in why for method, why in ended.items()), ended


@pytest.mark.anyio
async def test_the_key_job_is_asked_by_a_vm_s_name_and_started_for_the_one_vm_of_it_by_identity(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """retire.keyed asked by the VM's name, as Bridged asks it (review 697's L1): its job started under the grant of
    the one machine of that name, by identity, placed where it is; a name no machine has refused signin.no_machine, no
    job started. The renewal narrowed to a name two machines hold is refused the same (S1-1's P3), and one machine's
    name given twice started once."""
    held, fleet = Keyholder(), _Aliased()
    fleet.placed = {ALIAS: PLACE}

    async def stood(ctx: job.Context) -> str:
        raise job.Refused("the stand-in keys nothing")

    units = Units(short, held, {**job.works(Reach()), names.RETIRE_KEYED: stood, names.RENEW_GITHUB: stood})
    async with (
        _serving(short / "keys.sock", held.connected),
        _service(tmp_path, short, units, fleet, monkeypatch) as made,
    ):
        asked = {"machine": "alpha", jobs.REQUEST_ID: "r-keyed"}
        reply = await made.api.dispatch(api.Request(names.RETIRE_KEYED, asked), _caller(made))
        result = reply.get("result")
        assert isinstance(result, dict), reply
        ended = await _ended(made, str(result.get("id")))
        nobody = {"machine": "nobody", jobs.REQUEST_ID: "r-nobody"}
        refused = await made.api.dispatch(api.Request(names.RETIRE_KEYED, nobody), _caller(made))
        twinned = {"names": "twin", "deliver": True, jobs.REQUEST_ID: "r-twin"}
        unrenewed = await made.api.dispatch(api.Request(names.RENEW_GITHUB, twinned), _caller(made))
        assert unrenewed.get("error", {}).get("data") == {"code": signins.NO_MACHINE}, unrenewed
        again = {"names": "alpha,alpha", "deliver": True, jobs.REQUEST_ID: "r-again"}
        replied = await made.api.dispatch(api.Request(names.RENEW_GITHUB, again), _caller(made))
        renewed = replied.get("result")
        assert isinstance(renewed, dict), replied
        await _ended(made, str(renewed.get("id")))
        started, renewals = [await _kinds(made, kind) for kind in (names.RETIRE_KEYED, names.RENEW_GITHUB)]
    await units.aclose()
    assert ended == "failed" and refused["error"]["data"] == {"code": signins.NO_MACHINE}, refused
    assert [json.loads(each)["names"] for (each,) in renewals] == ["alpha,alpha"]
    keyed = [(json.loads(each)["machine"], json.loads(each)[signins.PLACE]) for (each,) in started]
    assert keyed == [(ALIAS, PLACE)]
    keyed_opened = [each for each in units.opened if each[0] == names.RETIRE_KEYED]
    assert keyed_opened == [(names.RETIRE_KEYED, (names.RETIRE_KEYED, ALIAS))]


async def _kinds(made: main.Parts, kind: str) -> list[tuple[str]]:
    return await made.store.read(
        lambda connection: connection.execute("SELECT arguments FROM jobs WHERE kind = ?", (kind,)).fetchall()
    )


class _Aliased(Fleet):
    """The fleet, its machine alpha known by an identity of a VM's form, as a key job's grant takes it, and twin a name
    two hosts hold; each name asked found again, as the opened fleet finds it (Opened.machines)."""

    async def machines(self, verb: str, arguments: Mapping[str, object]) -> Sequence[approvals.Machine]:
        held = {"alpha": [("alpha", ALIAS)], "twin": [("twin", "e" * 40), ("twin", "f" * 40)]}
        named = arguments.get("names")
        asked = named if isinstance(named, list) else []
        return [approvals.Machine(name, ident, 100) for each in asked for name, ident in held.get(each, [])]


async def _locked(made: main.Parts, resource: str) -> int:
    found = await made.store.read(
        lambda connection: connection.execute(
            "SELECT count(*) FROM job_locks WHERE resource = ?", (resource,)
        ).fetchone()
    )
    return int(found[0])


async def _marks_after(made: main.Parts) -> int:
    """How many attention marks are kept once every status read's watch has ended."""
    for _ in range(int(WAITS / STEP)):
        if not made.watching:
            break
        await asyncio.sleep(STEP)
    return await _marks(made)


async def _marks(made: main.Parts) -> int:
    found = await made.store.read(
        lambda connection: connection.execute("SELECT count(*) FROM attention_marks").fetchone()
    )
    return int(found[0])


async def _waiting_again(made: main.Parts, attempt: str) -> None:
    """The attempt its start's job ended, made waiting as a start that reached claude leaves it, for its complete."""
    for _ in range(int(WAITS / STEP)):
        if (await made.signins.read(attempt) or {}).get("state") in signins.ENDED:
            break
        await asyncio.sleep(STEP)
    await made.store.write(
        lambda connection: connection.execute(
            "UPDATE signins SET state = 'waiting', held = ?, ended_at = NULL, expires_at = NULL WHERE id = ?",
            (json.dumps({**HELD, "id": attempt}), attempt),
        )
    )


async def _put(held: Keyholder, ident: str, name: str, value: object) -> None:
    held.shelf[ident, name] = value.reveal()  # type: ignore[attr-defined]


# ------------------------------------------------------------------ the next start ----


@pytest.mark.anyio
async def test_an_attempt_a_stopped_service_left_starting_is_heard_by_recover_at_the_next_start(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sign-in's start whose service stops while its job runs leaves the attempt starting; the next service's start
    watches it again, and the job's waiting event, said after, moves it to waiting."""
    held = Keyholder()
    gate = asyncio.Event()

    async def start(ctx: job.Context) -> str:
        await gate.wait()
        ctx.emit(signins.EVENT, "alpha", "", attempt=ctx.arguments[signins.ATTEMPT], lasts=60, held=HELD)
        return "succeeded"

    units = Units(short, held, {**job.WORK, signins.START: start})
    async with _serving(short / "keys.sock", held.connected):
        async with _service(tmp_path, short, units, Fleet(), monkeypatch) as first:
            await main.started(first)
            reply = await first.api.dispatch(
                api.Request(signins.START, {signins.MACHINE: "alpha", jobs.REQUEST_ID: "r1"}), _caller(first)
            )
            attempt = str(reply["result"][signins.ATTEMPT])  # type: ignore[index]
            assert (await first.signins.read(attempt) or {})["state"] == "starting"
        async with _service(tmp_path, short, units, Fleet(), monkeypatch) as second:
            await main.started(second)
            gate.set()
            for _ in range(int(WAITS / STEP)):
                if (await second.signins.read(attempt) or {}).get("state") == "waiting":
                    break
                await asyncio.sleep(STEP)
            assert (await second.signins.read(attempt) or {}).get("state") == "waiting"
        await units.aclose()


@pytest.mark.anyio
async def test_a_closed_destroy_s_drop_of_the_vms_taken_is_made_again_at_the_next_start(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L46r (review 707's L3): the start drops from the VMs taken each VM a closed destroy's job said deleted
    that its approval named (main._start_untook), so a drop the last run's stop cut short, or that failed, is made; a
    destroy's job still open is left to its own close (Q10's never before; review 713's L-e)."""
    from claude_vm.pve.ownership import IDENTITY as PREFIX

    fleet, rows = Fleet(), list[tuple[str, str]]()
    gone, going = (f"{PREFIX}0b6c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c{each}" for each in (1, 2))
    for ident, state, identity in (("2026121612000002", "succeeded", gone), ("2026121612000003", "running", going)):
        folder = tmp_path / "jobs" / ident
        folder.mkdir(parents=True)
        machines = [{"name": "alpha", "identity": identity, "vmid": 100}]
        (folder / jobs.INPUTS).write_text(json.dumps({"method": names.DESTROY, jobs.MACHINES: machines}))
        end = {"seq": 1, "kind": "end", "machine": identity, "text": "", "data": {"outcome": "succeeded"}}
        (folder / jobs.EVENTS).write_text(json.dumps(end) + "\n")
        rows.append((ident, state))
    async with _service(tmp_path, short, Units(short, Keyholder(), job.WORK), fleet, monkeypatch) as made:
        await made.store.write(
            lambda connection: connection.executemany(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) VALUES (?, ?, ?, ?, '{}', 0)",
                [(ident, names.DESTROY, state, ident) for ident, state in rows],
            )
        )
        closed = await made.jobs.closed(names.DESTROY)
        # test: an open job's events are followed until it closes, so taking it would wait on it for good
        await asyncio.wait_for(main._start_untook(made), WAITS)
        early, fleet.untaken = fleet.untaken, []
        await made.store.write(lambda connection: connection.execute("UPDATE jobs SET state = 'succeeded'"))
        await main.started(made)
    assert (closed, early) == (["2026121612000002"], [gone])
    assert sorted(fleet.untaken) == sorted([gone, going])


class _Placing(Fleet):
    """The fleet of lab and far, its newest reads finding delta on far alone and its machines.yml listing pi: where a
    destroy's names lie, as Opened.whereabouts says it, of the host its arguments name (review 733's M1)."""

    async def machines(self, verb: str, arguments: Mapping[str, object]) -> Sequence[approvals.Machine]:
        return []

    async def whereabouts(self, arguments: Mapping[str, object]) -> approvals.Placed:
        hosted = arguments.get(verbs.HOSTED)
        elsewhere = frozenset({"delta"}) if hosted == "lab" else frozenset[str]()
        return approvals.Placed(hosted if isinstance(hosted, str) else "", elsewhere, frozenset({"pi"}))


@pytest.mark.anyio
async def test_a_destroy_of_another_host_s_vm_or_of_a_listed_machine_is_refused_by_where_it_is_and_said_so(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 733's M1 (card L88): through the service's parts, a destroy asked at lab of a VM far's read found is
    refused confirm.elsewhere, and one of a machine machines.yml lists confirm.listed, each with its facts from the
    fleet's whereabouts of the request's own arguments; the client says the first with its names and host."""
    from claude_vm.control.client import remote, transport
    from claude_vm.schema import printer
    from claude_vm.schema.words import Line

    fleet = _Placing()
    fleet.hosted = ["lab", "far"]
    caller = api.Caller(frozenset({names.DESTROY}), 1000, Role.BRIDGE, "laptop1")
    async with _service(tmp_path, short, Units(short, Keyholder(), job.WORK), fleet, monkeypatch) as made:
        await made.store.write(
            lambda connection: connection.execute(
                "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, enrolled_by)"
                " VALUES ('laptop1', 'computer', 'ssh-ed25519 laptop1', 'SHA256:laptop1', 0, NULL)"
            )
        )
        asked = [{"names": [one], verbs.HOST: "lab", "confirm": one, "request_id": one} for one in ("delta", "pi")]
        other, listed = [await made.api.dispatch(api.Request(names.DESTROY, one), caller) for one in asked]
    assert other["error"]["data"] == {"code": approvals.ELSEWHERE, "host": "lab", "names": "delta"}, other
    assert listed["error"]["data"] == {"code": approvals.LISTED_NAMED, "names": "pi"}, listed
    facts = {key: value for key, value in other["error"]["data"].items() if key != "code"}
    answered = transport.Answered(approvals.ELSEWHERE, other["error"]["message"], facts)
    line = Line("destroy", {"names": ["delta"]}, host_flag="")
    said = remote.refusal(answered, line, cast("Any", None), cast("Any", None))
    filled = {"command": line, "names": "delta", "be": "is", "them": "it", "host": "lab"}
    assert said == printer.said(remote.ELSEWHERE_NAMED, filled), said


@pytest.mark.anyio
async def test_each_start_makes_the_status_read_due_at_once_its_operation_and_period_kept(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 728's L1 (card L88): each start makes the status read's row due at once (main._start_reread), so a read
    the last run's stop cut short between a job's close and its _reread is made then; rows alone keep its due time."""
    fleet = Fleet()
    fleet.hosted = ["lab"]
    async with _service(tmp_path, short, Units(short, Keyholder(), job.WORK), fleet, monkeypatch) as made:
        made.scheduler.clock = lambda: 5000
        made.scheduler.start = lambda served: None  # type: ignore[method-assign]
        later = 5000 + status_read.PERIOD
        await made.scheduler.put(status_read.ROW, names.READ_STATUS, {}, due_at=later, period=status_read.PERIOD)
        await main.rows(made)
        kept = await made.store.read(functools.partial(_due, status_read.ROW))
        await main.started(made)
        due = await made.store.read(functools.partial(_due, status_read.ROW))
    assert (kept, due) == ((later, status_read.PERIOD), (5000, status_read.PERIOD))


@pytest.mark.anyio
@pytest.mark.parametrize("lingering", [False, True])
async def test_a_read_s_start_the_service_s_stop_cut_short_is_made_again_at_the_next_start_and_not_a_period_later(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch, lingering: bool
) -> None:
    """Found in CI's controller scenario: a service stopped while the pool read after an import was starting, its job
    admitted and given no grant yet, was answered at its next start with that job, failed as it never began, and read
    the pool a whole period later, so status had no host for up to three minutes. It is read again at that start, and
    the status read after it with no wait for the next minute's tick; or, the cut job's unit still at its end, once that
    job has closed, in the same second by the clock as the start that was cut too."""

    async def pools(ctx: job.Context) -> str:
        return "succeeded"

    async def begun(made: main.Parts) -> list[tuple[str, str]]:
        kinds = (names.READ_POOLS, names.READ_STATUS)
        query = "SELECT kind, state FROM jobs WHERE kind IN (?, ?) ORDER BY rowid"
        return await made.store.read(lambda connection: connection.execute(query, kinds).fetchall())

    held = Keyholder()
    units = Units(short, held, {**job.WORK, names.READ_POOLS: pools})
    units.cut = names.READ_POOLS
    async with _serving(short / "keys.sock", held.connected):
        async with _service(tmp_path, short, units, Fleet(), monkeypatch) as first:
            first.scheduler.clock = lambda: 5000
            await main.started(first)
            await asyncio.wait_for(units.cutting.wait(), WAITS)
        await asyncio.wait([running for running, _ in units.units.values()], timeout=WAITS)
        units.cut, units.lingering = "", lingering
        async with _service(tmp_path, short, units, Fleet(), monkeypatch) as second:
            second.scheduler.clock = lambda: 5000 if lingering else 5002
            second.scheduler.step = STEP if lingering else schedule.STEP
            await main.started(second)
            for _ in range(int(WAITS / STEP)):
                if second.scheduler.ticked_at is not None:
                    break
                await asyncio.sleep(STEP)
            during = [kind for kind, _ in await begun(second)] if lingering else [names.READ_POOLS]
            units.lingering = False
            for _ in range(int(WAITS / STEP)):
                if names.READ_STATUS in dict(await begun(second)):
                    break
                await asyncio.sleep(STEP)
            read = await begun(second)
        await units.aclose()
    assert during == [names.READ_POOLS], "a second pool read was started beside the one whose unit still ran"
    assert read[:2] == [(names.READ_POOLS, "failed"), (names.READ_POOLS, "succeeded")], read
    assert [kind for kind, _ in read[2:]] == [names.READ_STATUS], read


@pytest.mark.anyio
async def test_the_status_read_s_and_the_images_rows_wait_for_a_pool_read_that_finds_the_mark_naming_this_controller(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L43's fourth round (L19c, L66): a hand-over's import names the controller before the computer names the pool's
    mark, so the status read's and the images' rows wait, the pool read's alone kept, while a pool read finds a mark
    naming no control VM yet or fails, the rows put again at each change alike; once one finds each naming it, its close
    puts them due now, the pool read's gone.
    A status read's row kept is a mark read already, so a start after needs no pool read. The renewal's row goes with
    the close of the renewal that finds GitHub refusing the kept login, and comes back with the close of one that signed
    in anew, though a delivery after failed it (live check F1); the row is due at once as a sign-in ends, left
    unfinished or not, which refused each renewal while it held the lock (review L8-1's L1), never as another ends."""
    held, fleet = Keyholder(), Fleet()
    held.status = {"sealed": False, "secrets": {"github_login": {}}, "refused": []}
    renewals = iter([(["github_login"], "failed"), ([], "failed"), ([], "succeeded"), ([], "failed")])
    outcomes = iter([("succeeded", True), ("failed", False), ("succeeded", False)])

    async def pools(ctx: job.Context) -> str:
        outcome, unnamed = next(outcomes)
        if unnamed:
            ctx.emit(images.UNNAMED, "lab", images.WAITS.format(host="lab"))
        return outcome

    async def signed(ctx: job.Context) -> str:
        refused, outcome = next(renewals)
        held.status = {**held.status, "refused": refused}
        return outcome

    waiting = {images.POOL_ROW}
    hosts = {status_read.ROW, images.build_row("lab"), images.COLLECT_ROW}
    units = Units(short, held, {**job.WORK, names.READ_POOLS: pools, names.RENEW_GITHUB: signed})
    async with (
        _serving(short / "keys.sock", held.connected),
        _service(tmp_path, short, units, fleet, monkeypatch) as made,
    ):
        made.scheduler.clock = lambda: 5000
        put = await main.rows(made)
        renewing = [github.ROW in {name for name, *_ in await _schedules(made)}]
        held_rows = (waiting | hosts) & {name for name, *_ in await _schedules(made)}
        seen = [(None, sorted(set(put) & (waiting | hosts)), held_rows)]
        for request in ("p1", "p2", "p3"):
            reply = await made.api.dispatch(api.Request(names.READ_POOLS, {jobs.REQUEST_ID: request}), _caller(made))
            ended = await _ended(made, str(reply["result"]["id"]))
            await _watched(made, hosts if request == "p3" else set())
            again = sorted(set(await main.rows(made)) & (waiting | hosts))
            seen.append((ended, again, (waiting | hosts) & {name for name, *_ in await _schedules(made)}))
        due = await made.store.read(functools.partial(_due, status_read.ROW))
        await _pool_read(made, "0000000000000009", "failed")
        again = await main.rows(made)
        kept = (waiting | hosts) & {name for name, *_ in await _schedules(made)}
        renewed = []
        for request, row in (("r1", set()), ("r2", {github.ROW})):
            reply = await made.api.dispatch(api.Request(names.RENEW_GITHUB, {jobs.REQUEST_ID: request}), _caller(made))
            renewed.append(await _ended(made, str(reply["result"]["id"])))
            await _watched(made, row)
            renewing.append(github.ROW in {name for name, *_ in await _schedules(made)})
        await made.scheduler.put(github.ROW, names.RENEW_GITHUB, {}, due_at=5299, period=github.PERIOD)
        dues = []
        for request, asked in (("r3", {}), ("r4", {"signin": True})):
            params = {**asked, jobs.REQUEST_ID: request}
            reply = await made.api.dispatch(api.Request(names.RENEW_GITHUB, params), _caller(made))
            await _ended(made, str(reply["result"]["id"]))
            await _watched(made, {github.ROW})
            dues.append(await made.store.read(functools.partial(_due, github.ROW)))
    assert dues == [(5299, github.PERIOD), (5000, github.PERIOD)]
    assert (renewed, renewing) == (["failed", "failed"], [True, False, True])
    assert seen == [
        (None, [images.POOL_ROW], waiting),
        ("succeeded", [], waiting),
        ("failed", [], waiting),
        ("succeeded", [], hosts),
    ]
    assert due == (5000, status_read.PERIOD) and again == [] and kept == hosts


async def _watched(made: main.Parts, rows: set[str]) -> None:
    """Every task the jobs' close started ended, and rows the schedules hold, or WAITS spent."""
    for _ in range(int(WAITS / STEP)):
        names_held = {name for name, *_ in await _schedules(made)}
        if not made.watching and rows <= names_held:
            return
        await asyncio.sleep(STEP)


async def _pool_read(made: main.Parts, ident: str, state: str = "succeeded") -> None:
    """A pool read's job ended in state, no mark said to name none: succeeded, as a hand-over's end leaves it."""
    await made.store.write(
        lambda connection: connection.execute(
            "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
            "VALUES (?, ?, ?, ?, '{}', 1, 1)",
            (ident, names.READ_POOLS, state, f"r-{ident}"),
        )
    )
    (made.jobs.folder / ident).mkdir()
    (made.jobs.folder / ident / jobs.EVENTS).write_text("")


def _due(name: str, connection: sqlite3.Connection) -> tuple[int, int]:
    return connection.execute("SELECT due_at, period FROM schedules WHERE name = ?", (name,)).fetchone()


# ------------------------------------------------------------------ the rows and the list ----


@pytest.mark.anyio
async def test_the_start_sends_the_key_files_forgets_gone_marks_and_puts_the_rows_again_at_each_change_of_the_fleet(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The start sends both key files made from the store, a device's part left out said in an audit row, and the
    jump's sessions the updater ended of it and those it could not read in rows of their own, the writer the one
    admission rewrites by; it forgets a gone mark, and puts the rows of the fleet it reads: an empty fleet the
    renewal's and the export's alone, and each minted machine's, two machines alike but for their last letter each its
    own. At each change of the fleet after: a host's status read, build and collection rows put, due now, their due
    times kept where nothing changed; the minted machines unread change none; a machine gone from the opt-in loses its
    row; an empty fleet again drops the hosts' rows, and one that signs gh in nowhere the renewal's (X5), which comes
    back as it signs gh in again, and goes where setup's GitHub way keeps no login. The repair the newest build of a
    host said is on the attention list. Keeping the saves' keys makes the export's row due now, and so does a fleet's
    record naming the controller, at the change it lands with, where it was written after the newest export began."""
    fleet, sent = Fleet(), list[keyfiles.Files]()
    fleet.hosted, fleet.minting = [], [IDENTITY, OTHER]
    units = Units(short, Keyholder(), job.WORK)
    async with _service(tmp_path, short, units, fleet, monkeypatch, sent) as made:
        pasted = test_control_keyfiles.PASTED
        await made.store.write(lambda connection: test_control_keyfiles._put([pasted], connection))
        await made.store.write(
            lambda connection: connection.execute("INSERT INTO attention_marks VALUES ('template.repair', 'gone', 1)")
        )
        sending = made.keyfiles.send

        async def ending(files: keyfiles.Files) -> keyfiles.Ended:
            await sending(files)
            return keyfiles.Ended({f"SHA256:{pasted[0]}": 2}, 1)

        made.keyfiles.send = ending
        await main.started(made)
        sweep_said = (await made.api.dispatch(api.Request(retention.SWEEP, {}), _caller(made)))["result"]
        healthy = await made.health.record()
        left = await made.store.read(
            lambda connection: connection.execute(
                "SELECT operation, subject, outcome FROM audit WHERE operation = ?", (keyfiles.REQUEST,)
            ).fetchall()
        )
        marks = await _marks(made)
        empty = await _schedules(made)
        await _pool_read(made, "0000000000000002")
        fleet.hosted = ["lab"]
        await _changed(fleet)
        first = await _schedules(made)
        again = await main.rows(made)
        fleet.minting = None
        await _changed(fleet)
        named = await _schedules(made)
        ident = "0000000000000001"
        due = made.scheduler.clock()
        request = schedule.request_id(images.build_row("lab"), due)
        await made.store.write(
            lambda connection: connection.execute(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
                "VALUES (?, ?, 'succeeded', ?, '{\"host\":\"lab\"}', ?, ?)",
                (ident, names.BUILD_IMAGES, request, due, due),
            )
        )
        repair = {"kind": images.REPAIR, "machine": "lab", "text": "the template waits", "data": {"command": "aw x"}}
        (tmp_path / "jobs" / ident).mkdir()
        (tmp_path / "jobs" / ident / jobs.EVENTS).write_text(json.dumps({"seq": 1, **repair}) + "\n")
        listed = await made.attention.items()
        fleet.minting = []
        await _changed(fleet)
        kept = await _schedules(made)
        fleet.hosted = []
        await _changed(fleet)
        emptied = await _schedules(made)
        fleet.signing = False
        await _changed(fleet)
        unsigned = await _schedules(made)
        fleet.signing = True
        await _changed(fleet)
        signed = await _schedules(made)
        ways = []

        async def unkept() -> holder.Names:
            return holder.Names(frozenset())

        monkeypatch.setattr(made.keys, "held", unkept)
        for way in ("app", setup.SIGN_IN):
            answer = json.dumps({"answers": {"way": way}, "by": ""})
            await made.store.write(functools.partial(setup._keep, setup.GITHUB, answer, 1))
            await _changed(fleet)
            ways.append(await _schedules(made))
        later = made.scheduler.clock() + backup.PERIOD
        query = "UPDATE schedules SET due_at = ? WHERE name = ?"
        await made.store.write(lambda connection: connection.execute(query, (later, backup.ROW)))
        age, before = sealed.age(), made.scheduler.clock()
        await made.saves.keep([str(age.x25519.Identity.generate().to_public()) for _ in range(2)])
        query = "SELECT due_at FROM schedules WHERE name = ?"
        due = await made.store.read(lambda connection: connection.execute(query, (backup.ROW,)).fetchone())
        after = made.scheduler.clock()
        began = made.scheduler.clock()
        await made.store.write(
            lambda connection: connection.execute(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
                "VALUES ('0000000000000009', ?, 'succeeded', 'r9', '{}', ?, ?)",
                (names.EXPORT_BACKUP, began, began),
            )
        )
        moved = []
        for written in (began, began + 1):
            await made.store.write(
                lambda connection: connection.execute(
                    "UPDATE schedules SET due_at = ? WHERE name = ?", (later, backup.ROW)
                )
            )
            fleet.record = written
            await _changed(fleet)
            moved.append(
                await made.store.read(lambda connection: connection.execute(query, (backup.ROW,)).fetchone()[0])
            )
        landed = made.scheduler.clock()
    assert before <= due[0] <= after
    # test: card L43's finding 29: a record written as the newest export began leaves it; one written after re-arms it
    assert moved[0] == later and began <= moved[1] <= landed
    assert sent == [{names.AUTHORIZED_KEYS: (), names.JUMP_AUTHORIZED_KEYS: ()}]
    assert left == [
        (keyfiles.REQUEST, test_control_keyfiles.PASTED[0], main.LEFT),
        (keyfiles.REQUEST, test_control_keyfiles.PASTED[0], keyfiles.ENDED),
        (keyfiles.REQUEST, None, keyfiles.UNREAD),
    ]
    assert made.admission.rewrite is made.keyfiles
    assert marks == 0 and again == []
    mint, other = main.mint_row(IDENTITY), main.mint_row(OTHER)
    minted = [
        (row, names.MINT_GITHUB, f'{{"machine":"{one}"}}', github_app.PERIOD)
        for row, one in ((mint, IDENTITY), (other, OTHER))
    ]
    renewal = (github.ROW, names.RENEW_GITHUB, "{}", github.PERIOD)
    exported = (backup.ROW, names.EXPORT_BACKUP, "{}", backup.PERIOD)
    swept = (retention.ROW, retention.SWEEP, "{}", retention.PERIOD)
    hosts = [
        (status_read.ROW, names.READ_STATUS, "{}", status_read.PERIOD),
        renewal,
        exported,
        swept,
        (images.build_row("lab"), names.BUILD_IMAGES, '{"host":"lab"}', images.DAY),
        (images.COLLECT_ROW, names.COLLECT_IMAGES, "{}", images.HOUR),
    ]
    assert sorted(empty) == sorted([renewal, exported, swept, *minted])
    assert sorted(first) == sorted(named) == sorted([*hosts, *minted])
    assert sorted(kept) == sorted(hosts) and sorted(emptied) == sorted([renewal, exported, swept])
    # test: X5's item 8, a fleet with github_auth: false keeps no renewal, which would fail at each period
    assert sorted(unsigned) == sorted([exported, swept])
    # test: review 735's L3 and M3: github_auth on again puts the renewal back; setup's App way with no login kept
    # drops it, its sign-in way keeps it
    assert sorted(signed) == sorted(ways[1]) == sorted([renewal, exported, swept])
    assert sorted(ways[0]) == sorted([exported, swept])
    assert len(mint) <= 32 and mint.startswith(main.MINT_ROW) and mint != other
    repairs = [(item.machine, item.line["command"]) for item in listed if item.kind == images.REPAIR]
    assert repairs == [("lab", "aw x")]
    assert isinstance(sweep_said, dict) and sweep_said["folded"] == 0 and healthy["swept"] == sweep_said


@pytest.mark.anyio
async def test_a_person_s_sign_in_of_a_vm_an_agent_made_is_kept_until_the_vm_goes_for_the_app_and_each_renewal(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L13: no mint is scheduled for a VM an agent made, whoever else's are, until a renewal a person asked names
    it, whatever becomes of that renewal: one that names nobody, the controller's own sign-in among them, or another
    VM, or only looks or validates, signs none in. The
    sign-in is then in each renewal's facts, and lasts through the App off and on again and a setting that cannot be
    read; a VM gone takes it with it, so one of its identity come back is given nothing."""
    fleet = Fleet()
    # test: no renewal's row, whose own run, due as a sign-in ends, would hold the lock from the next one asked
    fleet.minting, fleet.agents, fleet.signing = [IDENTITY, OTHER], (IDENTITY,), False
    held, handed = Keyholder(), list[tuple[str, ...]]()

    async def stood(ctx: job.Context) -> str:
        handed.append(github.facts(ctx).signed)
        raise job.Refused("the stand-in renews nothing")

    units = Units(short, held, {**job.WORK, names.RENEW_GITHUB: stood})
    minted = []
    async with (
        _serving(short / "keys.sock", held.connected),
        _service(tmp_path, short, units, fleet, monkeypatch) as made,
    ):

        async def rows() -> set[str]:
            await _changed(fleet)
            return {row for row, kind, *_ in await _schedules(made) if kind == names.MINT_GITHUB}

        await main.started(made)
        named = {"names": "alpha"}
        looks = {**named, github.CHECK: True}, {**named, jobs.VALIDATE_ONLY: True}
        for at, asked in enumerate(({"deliver": True}, {"signin": True}, {"names": "ghost"}, *looks, named)):
            sent = {**asked, jobs.REQUEST_ID: f"r-{at}"}
            reply = await made.api.dispatch(api.Request(names.RENEW_GITHUB, sent), _caller(made))
            if jobs.VALIDATE_ONLY not in asked:
                await _ended(made, str(reply["result"]["id"]))
            minted.append(await rows())
        for minting in ([], None, [IDENTITY, OTHER]):
            fleet.minting = minting
            minted.append(await rows())
        fleet.gone, fleet.minting = {IDENTITY}, [OTHER]
        await rows()
        fleet.gone, fleet.minting = set(), [IDENTITY, OTHER]
        minted.append(await rows())
    await units.aclose()
    others, both = {main.mint_row(OTHER)}, {main.mint_row(OTHER), main.mint_row(IDENTITY)}
    assert minted == [*[others] * 5, both, set(), set(), both, others]
    assert handed == [(), (), (), (), (IDENTITY,)]


LOGIN = holder.Names(frozenset({"github_login"}))
REFUSED = holder.Names(frozenset({"github_login"}), frozenset({"github_login"}))
NONE_KEPT = holder.Names(frozenset({"tailscale_auth_key"}))


# test: review 735's M3, a renewal row only where it can succeed: a case per way of setup's GitHub task; live check F1,
# a refused login keeps none under the way that keeps the row with no login (SIGN_IN), nor with one kept (None)
@pytest.mark.parametrize(
    ("github_auth", "way", "held", "kept"),
    [
        (True, setup.SIGN_IN, NONE_KEPT, True),
        (True, "app", NONE_KEPT, False),
        (True, "public", NONE_KEPT, False),
        (True, None, NONE_KEPT, False),
        (True, "app", LOGIN, True),
        (True, "public", LOGIN, True),
        (True, None, LOGIN, True),
        (True, "public", None, True),
        (False, setup.SIGN_IN, LOGIN, False),
        (True, setup.SIGN_IN, REFUSED, False),
        (True, None, REFUSED, False),
    ],
)
def test_the_renewal_s_row_is_kept_only_where_a_login_is_kept_or_setup_signs_one_in(
    github_auth: bool, way: str | None, held: holder.Names | None, kept: bool
) -> None:
    """A login kept, or setup's sign-in way that keeps one, or a key holder that cannot say (sealed) keeps the row; the
    App's way and the public one keep none of the owner's login, nor does a task left unanswered; github_auth off
    keeps none whatever (X5), nor a login GitHub refused, whatever the way (live check F1)."""
    assert main.renews(github_auth, way, held) is kept


class Restless(Fleet):
    """A fleet whose first change raises and each after is said at once, each call counted."""

    async def changed(self) -> None:
        self.waited += 1
        if self.waited == 1:
            raise OSError("the fleet is unread")


@pytest.mark.anyio
async def test_the_start_outlives_a_send_refused_keeps_an_unread_host_s_dismissals_and_its_watch_a_restless_fleet(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A send of the key files the updater refuses is said and the start goes on to put the rows; a gone mark is kept
    where the newest read that succeeded left a host unread. The watch outlives a change that raises, puts the rows
    PAUSE apart where each change is said at once, and is cancelled at the stop; Unopened's change never comes."""
    fleet, ident = Restless(), "0000000000000002"
    units = Units(short, Keyholder(), job.WORK)

    async def refused(files: keyfiles.Files) -> None:
        raise keyfiles.Unwritten(keyfiles.OUT_OF_FORM)

    def read(connection: sqlite3.Connection) -> None:
        connection.execute(
            "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
            "VALUES (?, ?, 'succeeded', ?, '{}', 1, 1)",
            (ident, names.READ_STATUS, schedule.request_id(status_read.ROW, 1)),
        )
        connection.execute("INSERT INTO attention_marks VALUES ('template.repair', 'gone', 1)")

    async with _service(tmp_path, short, units, fleet, monkeypatch) as made:
        made.keyfiles.send = refused
        monkeypatch.setattr(main, "PAUSE", 0.1)
        await made.store.write(read)
        (tmp_path / "jobs" / ident).mkdir()
        unread = {"seq": 1, "kind": status_read.NOT_LANDED, "machine": None, "text": "lab is unread", "data": {}}
        (tmp_path / "jobs" / ident / jobs.EVENTS).write_text(json.dumps(unread) + "\n")
        await _pool_read(made, "0000000000000003")
        await main.started(made)
        watches = set(made.watching)
        await asyncio.sleep(0.45)
        calls, put, marks = fleet.waited, await _schedules(made), await _marks(made)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(main.Unopened().changed(), STEP)
    said = capsys.readouterr().err.splitlines()
    assert f"{names.SERVICE}: {keyfiles.REQUEST}: Unwritten" in said and f"{names.SERVICE}: rows: OSError" in said
    assert len(put) == 7 and marks == 1 and 2 <= calls <= 6, (put, marks, calls)
    assert len(watches) == 1 and made.watching == set() and all(task.cancelled() for task in watches)


async def _changed(fleet: Fleet) -> None:
    """The fleet's change said, and waited for until the service has put its rows and waits for the next."""
    waited = fleet.waited
    fleet.change.set()
    for _ in range(int(WAITS / STEP)):
        if fleet.waited > waited:
            return
        await asyncio.sleep(STEP)
    raise AssertionError("the service never put its rows again")


async def _schedules(made: main.Parts) -> list[tuple[str, str, str, int]]:
    return await made.store.read(
        lambda connection: connection.execute("SELECT name, operation, arguments, period FROM schedules").fetchall()
    )


# ------------------------------------------------------------------ the job's program ----


def test_the_job_s_program_run_as_its_unit_runs_it_answers_a_service_gone_with_its_one_refusal(tmp_path: Path) -> None:
    """The unit's own program, its module run as __main__ as `-m` runs it, its connection handed as descriptor 3 as
    systemd hands it, the service's end closed: it says its one refusal and exits 1, every line of its module run
    before its main."""
    service, connection = socket.socketpair()
    service.close()
    lib = str(Path(main.__file__).parents[3])
    run = f"import sys, runpy; sys.path.insert(0, {lib!r}); runpy.run_module({job_units.MAIN!r}, run_name='__main__')"
    command = [sys.executable, "-I", "-c", run, "--unit", "aw-job@0000000000000001.service"]
    environ = {"PATH": os.environ.get("PATH", ""), "LISTEN_FDS": "1", "INVOCATION_ID": "0f" * 16}
    with connection:
        done = subprocess.run(
            ["sh", "-c", 'exec 3<&0 0</dev/null; LISTEN_PID=$$ exec "$@"', "sh", *command],
            stdin=connection,
            capture_output=True,
            text=True,
            timeout=WAITS,
            env={**environ, "RUNTIME_DIRECTORY": str(tmp_path)},
            check=False,
        )
    assert (done.returncode, done.stderr) == (1, f"{names.JOB}: The service named no job.\n"), done


def test_each_module_run_as_a_program_runs_its_main_after_every_other_line() -> None:
    """A module of control/ that runs as a program has its __main__ block as its last statement, so nothing it defines
    is missing when main runs."""
    control = Path(main.__file__).parents[1]
    found = {}
    for path in sorted(control.rglob("*.py")):
        body = ast.parse(path.read_text(encoding="utf-8")).body
        last = [at for at, node in enumerate(body) if isinstance(node, ast.If) and "__main__" in ast.unparse(node.test)]
        if last:
            found[str(path.relative_to(control))] = last == [len(body) - 1]
    assert {"job/main.py", "service/main.py"} <= set(found) and all(found.values()), found
