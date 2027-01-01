"""The page as the browser job reaches it: the service's parts (main.parts) over a store in a scratch folder, its page
served by uvicorn with the service's own settings over TLS on loopback, behind a stand-in for Tailscale Serve that
forwards each request as one tailnet node's, and a proxy that leads the browser's https://<NAME> there and refuses
every other address, so nothing the browser asks leaves the machine (docs/development/testing.md, the browser job).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import dataclasses
import datetime
import hashlib
import json
import socket
import tempfile
import threading
import time
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, NoReturn, TypeVar

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from test_control_approvals import Unit
from test_control_screens import Standing, _document, _fleet, _item

from claude_vm.control import names
from claude_vm.control.job import main as job_main
from claude_vm.control.job import status_read, verbs
from claude_vm.control.service import (
    admission,
    api,
    approvals,
    audit,
    health,
    holder,
    main,
    passkeys,
    push,
    setup,
    store,
)
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import session

NAME = "control.stand-in.ts.net"
ORIGIN = f"https://{NAME}"
PHONE, PHONE2, STRANGER = "100.64.0.7", "100.64.0.11", "100.64.0.13"
NODES = {PHONE: "nPHONE1", PHONE2: "nPHONE2", STRANGER: "nSTRANGER"}
ROOT = api.Caller(frozenset({passkeys.LINK}), 0, names.Role.ROOT)
# agent1's bridge, as admission states it for the agent's MCP server: a destroy it asks gives no names.
AGENT = api.Caller(frozenset({names.DESTROY}), 1000, names.Role.BRIDGE, "agent1", agent=True)
READ_JOB, OLDER_JOB = "3f9a0c1e7b2d4a58", "0a1b2c3d4e5f6071"
RUN_JOB, QUIET_JOB, HIDDEN_JOB = "5c6d7e8f9a0b1c2d", "6d7e8f9a0b1c2d3e", "7e8f9a0b1c2d3e4f"
# A create of app waiting for its sign-in (its chained start's attempt waiting, its page claude's), a create of beta
# that ended well and one of web that failed at configure, each with its events: the run screen's three ends.
WAIT_JOB, WAIT_START = "8f9a0b1c2d3e4f50", "9f0a1b2c3d4e5f60"
READY_JOB, FAILED_JOB = "a0b1c2d3e4f50617", "b1c2d3e4f5061728"
# A list of the fleet's repositories made four minutes before (github.repos), so New VM's list is answered at once.
LIST_JOB = "d3e4f5061728394a"
REPOSITORIES = ("agent-warehouse", "dotfiles", "my-app", "my-lib", "web")
ATTEMPT = "5a" * 16
CLAUDE_PAGE = "https://claude.ai/oauth/authorize?code=true&client_id=stand-in&state=" + "s" * 43
HANDLE = "9e1f" * 8
MARKUP = '<img src="/x"> said <b>bold</b>'
LONG_NAME = "ubuntu_noble_cloudimg_amd64_with_claude_code_the_vscode_server_and_the_fleets_own_tooling"
WAIT = 20.0
T = TypeVar("T")


async def _no_host(ctx: object, host: str, words: Sequence[str]) -> NoReturn:
    """A host opened for a destroy, which the browser job never reaches: the units it starts run no step."""
    raise AssertionError(f"the browser job opens no host, {host} least of all")


WORK: Final = MappingProxyType({**job_main.WORK, names.DESTROY: verbs.Destroy(opened=_no_host)})
"""The job's table, its destroy opening a host as card L46r's will, so the page's delete asks its approval (L85)."""


@dataclass
class Keys:
    """The key holder as the page meets it: sealed or not, the passphrases it was handed, no secret's names, each
    request it was asked besides (the updater's key files too), and each socket outside the scratch folder something
    tried to reach, which a test must never: the machine's own key holder's and updater's above all."""

    sealed: bool = False
    given: list[str] = field(default_factory=list[str])
    asked: list[tuple[str, ...]] = field(default_factory=list[tuple[str, ...]])
    reached: list[str] = field(default_factory=list[str])


@dataclass
class Served:
    """What a test drives: the address Serve forwards as, whether the proxy leads anywhere, the key holder, the parts,
    the jobs' folder, the proxy's address and the certificate's public key's SHA-256 for Chromium's flag."""

    loop: asyncio.AbstractEventLoop
    parts: main.Parts
    folder: Path
    proxy: str
    spki: str
    keys: Keys
    forwarding: Forwarding
    tunnels: Tunnels

    def run(self, made: Awaitable[T]) -> T:
        """made's result, awaited on the service's loop."""
        return asyncio.run_coroutine_threadsafe(_awaited(made), self.loop).result(WAIT)

    def session(self, device: str = "phone1", node: str = "nPHONE1") -> str:
        """A new session's token of device, made from node."""
        token = self.run(session.opened(self.parts.store, device, node))
        assert token is not None
        return token

    def link(self, name: str, node: str) -> dict[str, Any]:
        """root's first-passkey link of a device name on node, as `aw control` mints it."""
        answer = self.run(self.parts.api.dispatch(api.Request(passkeys.LINK, {"name": name, "node": node}), ROOT))
        assert "result" in answer, answer
        return dict(answer["result"])

    def rows(self, query: str, *values: object) -> list[tuple[Any, ...]]:
        return self.run(self.parts.store.read(lambda connection: connection.execute(query, values).fetchall()))

    def write(self, query: str, *values: object) -> None:
        self.run(self.parts.store.write(lambda connection: connection.execute(query, values)))

    def said(self, job: str, *events: Mapping[str, object]) -> None:
        """events appended to job's events.jsonl, each numbered after the last, as a job's run appends them."""
        path = self.folder / job / "events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        seq = len(path.read_text().splitlines()) if path.exists() else 0
        with path.open("a") as appended:
            for at, event in enumerate(events, seq + 1):
                appended.write(json.dumps({"seq": at, "time": int(time.time()), **event}) + "\n")

    def reading(self, job: str, ended: bool = False) -> None:
        """The schedule's read of every host, running as job, or ended now with what each host answered."""
        now = int(time.time())
        if not ended:
            given = json.dumps(status_read.arguments(dict.fromkeys(("nuc", "pve"), {})))
            self.write(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at)"
                " VALUES (?, ?, 'running', ?, ?, ?)",
                *(job, names.READ_STATUS, job, given, now),
            )
            return
        _documents(self.folder, job, now)
        self.write("UPDATE jobs SET state = 'succeeded', ended_at = ? WHERE id = ?", now, job)

    def cut(self, down: bool) -> None:
        """Every tunnel the proxy holds ended, and the proxy leading nowhere while down, as a phone off its tailnet."""
        self.loop.call_soon_threadsafe(self.tunnels.cut, down)

    def hush(self) -> None:
        """Each event stream open now kept open with nothing more of it sent, as iOS can leave one looking open."""
        self.loop.call_soon_threadsafe(self.forwarding.hush)

    def phone1(self) -> api.Caller:
        """phone1's caller, as the page's admission states it for a session of phone1's."""
        token = self.session()
        caller = self.run(self.parts.admission.page(session.digest(token) or b"", "nPHONE1"))
        assert caller is not None
        return caller

    def approval(self, typed: bool = False) -> str:
        """The page of a new approval of phone1's delete of alpha, or where typed of agent1's, which gives no names, so
        the page asks them typed."""
        asked = {"names": ["alpha"], "host": "pve", "request_id": f"r{time.monotonic_ns()}"}
        if not typed:
            asked[approvals.CONFIRM] = "alpha"
        caller = AGENT if typed else self.phone1()
        answer = self.run(self.parts.api.dispatch(api.Request(names.DESTROY, asked), caller))
        made = answer["error"]["data"][approvals.APPROVAL]
        return f"{approvals.PAGE}{made}"

    def answer(self, task: str, **given: str) -> None:
        """phone1's answers to a task of /setup's, kept."""
        asked = api.Request(setup.ANSWER, {"task": task, **given})
        answer = self.run(self.parts.api.dispatch(asked, self.phone1()))
        assert "result" in answer, answer


async def _awaited(made: Awaitable[T]) -> T:
    return await made


class Forwarding:
    """Tailscale Serve's part: each request handed on with Host localhost, X-Forwarded-Host the control VM's name and
    X-Forwarded-For the node's address, the client's own of each dropped; each path asked kept, in order; and each
    event stream's answer, which hush keeps open with nothing more of it sent."""

    def __init__(self, app: Callable[..., Awaitable[None]], address: str = PHONE) -> None:
        self.app = app
        self.address = address
        self.asked: list[str] = []
        self.streams: set[Stream] = set()

    def hush(self) -> None:
        for stream in self.streams:
            stream.hushed = True

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        self.asked.append(str(scope["path"]))
        dropped = (b"host", b"x-forwarded-for", b"x-forwarded-host")
        kept = [(key, value) for key, value in scope["headers"] if key not in dropped]
        given = [(b"host", b"localhost"), (b"x-forwarded-host", NAME.encode())]
        scope = {**scope, "headers": [*kept, *given, (b"x-forwarded-for", self.address.encode())]}
        if not str(scope["path"]).endswith("/events"):
            await self.app(scope, receive, send)
            return
        stream = Stream()
        self.streams.add(stream)

        async def sent(message: dict[str, Any]) -> None:
            if not (stream.hushed and message["type"] == "http.response.body"):
                await send(message)

        try:
            await self.app(scope, receive, sent)
        finally:
            self.streams.discard(stream)


@dataclass(eq=False)
class Stream:
    """One event stream's answer, and whether nothing more of it is sent."""

    hushed: bool = False


class Tunnels:
    """An HTTP proxy that takes CONNECT to NAME:443 alone, to the page's port, and refuses every other request."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.down = False
        self.held: set[asyncio.StreamWriter] = set()

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        asked = await reader.readline()
        while (await reader.readline()) not in (b"\r\n", b""):
            pass
        if self.down or not asked.startswith(f"CONNECT {NAME}:443 ".encode()):
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\ncontent-length: 0\r\n\r\n")
            writer.close()
            return
        theirs, ours = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        self.held |= {writer, ours}
        try:
            await asyncio.gather(_piped(reader, ours), _piped(theirs, writer))
        finally:
            self.held -= {writer, ours}

    def cut(self, down: bool) -> None:
        self.down = down
        for writer in list(self.held):
            writer.close()


async def _piped(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while chunk := await reader.read(1 << 16):
            writer.write(chunk)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        writer.close()


def _certificate(folder: Path) -> str:
    """A certificate for NAME alone, and its key, in folder; the base64 of its public key's SHA-256."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.datetime.now(datetime.UTC)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, NAME)])
    made = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(hours=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(NAME)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    (folder / "certificate").write_bytes(made.public_bytes(serialization.Encoding.PEM))
    pem, pkcs8 = serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8
    (folder / "key").write_bytes(key.private_bytes(pem, pkcs8, serialization.NoEncryption()))
    public = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return base64.b64encode(hashlib.sha256(public).digest()).decode()


def _put(connection: Any) -> None:
    """phone1, a computer on its node with an SSH key, so no link's device, editor1, an editor, and agent1, an agent;
    phone1's live link for a phone, phone3; two status reads of the fleet's two hosts; three runs of deploy the
    streams' tests follow; and the run screen's three: a failed create, a good one, and one whose sign-in waits (its
    start's attempt waiting); and a list of the repositories made four minutes before."""
    for name, kind, node in (("phone1", "computer", "nPHONE1"), ("editor1", "editor", None), ("agent1", "agent", None)):
        connection.execute(
            "INSERT INTO devices (name, kind, node, public_key, fingerprint, added_at, enrolled_by)"
            " VALUES (?, ?, ?, ?, ?, 0,"
            " (SELECT min(id) FROM devices WHERE kind = 'computer' AND ?2 IN ('agent', 'editor')))",
            (name, kind, node, f"ssh-ed25519 AAAA{name}", f"SHA256:{name}"),
        )
    link = (hashlib.sha256(b"phone3").digest(), int(time.time()), int(time.time()) + 3600, HANDLE)
    connection.execute(
        "INSERT INTO enrolments (digest, device, code, attempts, made_at, expires_at, kind, name, handle)"
        " VALUES (?, 1, 'KXTRMP', 0, ?, ?, 'phone', 'phone3', ?)",
        link,
    )
    given = json.dumps(status_read.arguments(dict.fromkeys(("nuc", "pve"), {})))
    now = int(time.time())
    for job, ended in ((OLDER_JOB, now - 7200), (READ_JOB, now - 120)):
        connection.execute(
            "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at)"
            " VALUES (?, ?, 'succeeded', ?, ?, ?, ?)",
            (job, names.READ_STATUS, job, given, ended - 30, ended),
        )
    for job in (RUN_JOB, QUIET_JOB, HIDDEN_JOB):
        connection.execute(
            "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, device)"
            " VALUES (?, 'deploy', 'running', ?, '{\"names\": [\"delta\"]}', ?, 1)",
            (job, f"r-{job}", now - 30),
        )
    placed = {verbs.HOSTED: "pve", verbs.MANY: True}
    for job, kind, state, given, began, ended in (
        (FAILED_JOB, names.DEPLOY, "failed", {"names": ["web"], verbs.HOSTED: "nuc", verbs.MANY: True}, 3000, 2900),
        (READY_JOB, names.DEPLOY, "succeeded", {"names": ["beta"], **placed}, 600, 450),
        (WAIT_JOB, names.DEPLOY, "running", {"names": ["app"], **placed, "then": "signin"}, 90, None),
        (WAIT_START, names.START_SIGNIN, "succeeded", {"attempt": ATTEMPT, "machine": "app"}, 60, 55),
        (LIST_JOB, names.LIST_GITHUB, "succeeded", {}, 250, 240),
    ):
        asked = f"signin:{WAIT_JOB}:1" if job == WAIT_START else f"r-{job}"
        connection.execute(
            "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at, device)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 1)",
            (job, kind, state, asked, json.dumps(given), now - began, None if ended is None else now - ended),
        )
    held = {"id": ATTEMPT, "machine": "app", "state": "waiting", "page": CLAUDE_PAGE}
    connection.execute(
        "INSERT INTO signins (id, machine, identity, state, job, held, said, created_at, expires_at)"
        " VALUES (?, 'app', ?, 'waiting', ?, ?, 'claude waits for its code', ?, ?)",
        (ATTEMPT, "agent-warehouse-" + "a1" * 16, WAIT_START, json.dumps(held), now - 60, now + 3600),
    )


def _stages(title: str, *keys: str) -> dict[str, object]:
    stages = [{"key": key, "label": key.capitalize()} for key in keys]
    return {"kind": "run.declared", "machine": None, "text": "", "data": {"title": title, "stages": stages}}


def _stage(key: str, at: float, outcome: str = "", **more: object) -> dict[str, object]:
    data = {"outcome": outcome, **more} if outcome else {}
    return {"kind": "stage", "machine": None, "text": key, "time": at, "data": data}


def _runs(folder: Path) -> None:
    """The three runs' events and the list's, each its time its own: half seconds, a skipped stage and one never
    begun among the good run's, so the script's rule and the server's are seen to agree on what rounds and what draws
    no time."""
    began = time.time() - 600
    ended = {"kind": "end", "machine": None, "text": "", "data": {"outcome": "succeeded"}}
    failed = {**ended, "text": "configure failed on web", "data": {"outcome": "failed"}}
    said = {
        READY_JOB: [
            {**_stages("Create beta", "provision", "configure", "ssh-config", "signin"), "time": began},
            _stage("provision", began + 0.25),
            _stage("provision", began + 38.75, "done"),
            _stage("configure", began + 40),
            _stage("configure", began + 144, "done"),
            _stage("ssh-config", began + 150, "skipped"),
            {**ended, "time": began + 150},
        ],
        FAILED_JOB: [
            {**_stages("Create web", "provision", "configure"), "time": began},
            _stage("provision", began + 1),
            _stage("provision", began + 31, "done"),
            _stage("configure", began + 32),
            _stage("configure", began + 95, "failed", why="apt's lock was held by unattended-upgrades"),
            {**failed, "time": began + 95},
        ],
        WAIT_JOB: [
            {**_stages("Create app", "provision", "configure", "signin"), "time": began},
            _stage("provision", began + 2),
            _stage("provision", began + 40, "done"),
            _stage("configure", began + 41),
            _stage("configure", began + 145, "done"),
            _stage("signin", began + 146),
        ],
        LIST_JOB: [
            {
                "kind": names.LIST_GITHUB,
                "machine": None,
                "text": f"{len(REPOSITORIES)} repositories listed.",
                "data": {
                    "names": list(REPOSITORIES),
                    "private": True,
                    "listed": len(REPOSITORIES),
                    "used": "login",
                    "refused": [],
                },
            },
            {**ended, "time": began + 2},
        ],
    }
    for job, events in said.items():
        (folder / job).mkdir()
        lines = [json.dumps({"seq": seq, "time": int(began), **event}) for seq, event in enumerate(events, 1)]
        (folder / job / "events.jsonl").write_text("".join(f"{line}\n" for line in lines))


def _room(now: int) -> dict[str, object]:
    """pve's room as its read reports it, for /hosts: its node read by the read's own capacity rows, a storage, the
    template built 40 days before, under a long name with no break, which a phone must wrap, and the VMs
    there that are not the fleet's."""
    from claude_vm.status import model

    gib = 1 << 30
    node = {"node": "pve", "status": "online", "maxcpu": 16, "cpu": 0.3, "maxmem": 64 * gib, "mem": 20 * gib}
    storage = {"storage": "local-lvm", "node": "pve", "type": "lvmthin", "used": 34 * gib, "total": 141 * gib}
    return {
        "capacity": model.status_clean(model.status_capacity([node], [], "", "")),
        "storages": [{**storage, "ours": 12 * gib, "provisioned": None, "shared": False}],
        "template": {"name": LONG_NAME, "node": "pve", "built": now - 40 * 86400},
        "others": {"count": 3, "vcpus": 6, "mem": 12 * gib, "running": 2, "nodes": ["pve"]},
    }


def _documents(folder: Path, job: str, at: int) -> None:
    fleet = _fleet()
    for host, read in fleet["hosts"].items():
        report = {**read["report"], "now": at}
        # Each VM made 12 days before now, as a VM's page's About says it.
        report["vms"] = [{**vm, "created": int(time.time()) - 12 * 86400} for vm in report["vms"]]
        if host == "pve":
            report["attention"] = [*report["attention"], _item("todo", "alpha", MARKUP)]
            report |= _room(int(time.time()))
        else:
            # web answers Proxmox and not SSH: no sign-in of its is read, the longest words a chip says.
            report["vms"] = [{**vm, "ssh": {"unreachable": "timed out"}} for vm in report["vms"]]
            report["attention"] = [*report["attention"], _item("unread", "web", "not read over SSH: timed out")]
        _document(folder, job, host, report)


@contextlib.contextmanager
def served() -> Iterator[Served]:
    """The service's page on its loop in a thread of its own, until the block ends."""
    keys = Keys()

    async def sealed(self: holder.Holder) -> bool:
        return keys.sealed

    async def unlock(self: holder.Holder, passphrase: str) -> None:
        keys.given.append(passphrase)
        keys.sealed = False

    async def held(self: holder.Holder) -> holder.Names | None:
        return holder.Names(frozenset())

    async def remove(self: holder.Holder, name: str) -> None:
        keys.asked.append(("remove", name))

    async def put(self: holder.Holder, name: str, value: str) -> None:
        keys.asked.append(("put", name))

    async def approved(self: holder.Holder, device: str, name: str) -> None:
        keys.asked.append(("approved", device, name))

    async def shelved(self: holder.Holder, job: str, name: str, value: str) -> None:
        keys.asked.append(("input", job, name))

    async def sent(files: Mapping[str, object]) -> None:
        keys.asked.append(("key files", *sorted(files)))

    async def unreported() -> None:
        keys.asked.append(("report",))

    async def pushed(request: push.Request) -> int:
        keys.asked.append(("push", request.url))
        return 201

    connect = asyncio.SelectorEventLoop.create_unix_connection

    async def guarded(self: asyncio.SelectorEventLoop, factory: Any, path: Any = None, **given: Any) -> Any:
        if path is None or not str(path).startswith(scratch):
            keys.reached.append(str(path))
            raise ConnectionRefusedError(f"the browser job reaches no socket of the machine's: {path}")
        return await connect(self, factory, path, **given)

    async def whois(address: str) -> str | None:
        return NODES.get(address)

    ready: list[Served] = []
    stop = threading.Event()
    started = threading.Event()
    failed: list[BaseException] = []

    async def life(folder: Path) -> None:
        spki = _certificate(folder)
        jobs = folder / "jobs"
        jobs.mkdir()
        async with await store.Store.open(folder / "store.sqlite") as opened:
            await opened.write(_put)
            _documents(jobs, READ_JOB, int(time.time()) - 120)
            _runs(jobs)
            trail = await audit.Trail.open(opened, str(folder / "journal"))
            key = ec.generate_private_key(ec.SECP256R1())
            made = main.parts(
                opened,
                trail,
                NAME,
                "3.1.0",
                Standing(),
                lambda grants: Unit(),
                WORK,
                folder=jobs,
                send=sent,
                key=key,
                pushes=pushed,
            )
            made.health.report = health.Cached(unreported, health.REPORT_FOR, time.monotonic)
            page = dataclasses.replace(made.page, whois=whois)
            forwarding = Forwarding(page_app.application(page))
            settings = main.config(forwarding)
            settings.ssl_certfile, settings.ssl_keyfile = str(folder / "certificate"), str(folder / "key")
            server = main._server(settings)
            listening = socket.socket()
            listening.bind(("127.0.0.1", 0))
            serving = asyncio.create_task(server.serve(sockets=[listening]))
            while not server.started:
                await asyncio.sleep(0.02)
            tunnels = Tunnels(listening.getsockname()[1])
            proxy = await asyncio.start_server(tunnels.handle, "127.0.0.1", 0)
            address = proxy.sockets[0].getsockname()
            loop = asyncio.get_running_loop()
            ready.append(Served(loop, made, jobs, f"http://{address[0]}:{address[1]}", spki, keys, forwarding, tunnels))
            started.set()
            await asyncio.to_thread(stop.wait)
            tunnels.cut(True)
            proxy.close()
            page.streams.close()
            server.should_exit = True
            await serving
            await made.jobs.aclose()
            await trail.aclose()

    def thread(folder: Path) -> None:
        try:
            asyncio.run(life(folder))
        except BaseException as error:
            failed.append(error)
            started.set()

    with pytest.MonkeyPatch.context() as patched, tempfile.TemporaryDirectory(prefix="aw-browser-") as scratch:
        patched.setattr(admission, "accounts", lambda: {})
        stand_ins = {"sealed": sealed, "unlock": unlock, "held": held, "remove": remove, "put": put}
        for name, stand_in in {**stand_ins, "approved": approved, "input": shelved}.items():
            patched.setattr(holder.Holder, name, stand_in)
        patched.setattr(asyncio.SelectorEventLoop, "create_unix_connection", guarded)
        running = threading.Thread(target=thread, args=(Path(scratch),), daemon=True)
        running.start()
        started.wait(WAIT)
        if failed or not ready:
            raise RuntimeError(f"the page did not start: {failed}")
        try:
            yield ready[0]
        finally:
            stop.set()
            running.join(WAIT)
