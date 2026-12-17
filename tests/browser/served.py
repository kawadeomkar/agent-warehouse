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
from collections.abc import Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

import pytest
from test_control_screens import _document, _fleet, _item

from claude_vm.control import names
from claude_vm.control.job import status_read
from claude_vm.control.service import admission, api, audit, holder, main, passkeys, store
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import session

NAME = "control.stand-in.ts.net"
ORIGIN = f"https://{NAME}"
PHONE, PHONE2 = "100.64.0.7", "100.64.0.11"
NODES = {PHONE: "nPHONE1", PHONE2: "nPHONE2"}
ROOT = api.Caller(frozenset({passkeys.LINK}), 0, names.Role.ROOT)
READ_JOB, OLDER_JOB = "3f9a0c1e7b2d4a58", "0a1b2c3d4e5f6071"
RUN_JOB = "5c6d7e8f9a0b1c2d"
MARKUP = '<img src="/x"> said <b>bold</b>'
WAIT = 20.0
T = TypeVar("T")


@dataclass
class Keys:
    """The key holder as the page meets it: sealed or not, the passphrases it was handed, no secret's names."""

    sealed: bool = False
    given: list[str] = field(default_factory=list[str])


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

    def cut(self, down: bool) -> None:
        """Every tunnel the proxy holds ended, and the proxy leading nowhere while down, as a phone off its tailnet."""
        self.loop.call_soon_threadsafe(self.tunnels.cut, down)


async def _awaited(made: Awaitable[T]) -> T:
    return await made


class Forwarding:
    """Tailscale Serve's part: each request handed on with Host localhost, X-Forwarded-Host the control VM's name and
    X-Forwarded-For the node's address, the client's own of each dropped."""

    def __init__(self, app: Callable[..., Awaitable[None]], address: str = PHONE) -> None:
        self.app = app
        self.address = address

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            dropped = (b"host", b"x-forwarded-for", b"x-forwarded-host")
            kept = [(key, value) for key, value in scope["headers"] if key not in dropped]
            given = [(b"host", b"localhost"), (b"x-forwarded-host", NAME.encode())]
            scope = {**scope, "headers": [*kept, *given, (b"x-forwarded-for", self.address.encode())]}
        await self.app(scope, receive, send)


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
    """phone1, a computer on its node with an SSH key, so no link's device; two status reads of the fleet's two hosts;
    a run of deploy."""
    connection.execute(
        "INSERT INTO devices (name, kind, node, public_key, fingerprint, added_at)"
        " VALUES ('phone1', 'computer', 'nPHONE1', 'ssh-ed25519 AAAA', 'SHA256:phone1', 0)"
    )
    given = json.dumps(status_read.arguments(dict.fromkeys(("nuc", "pve"), {})))
    now = int(time.time())
    for job, ended in ((OLDER_JOB, now - 7200), (READ_JOB, now - 120)):
        connection.execute(
            "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at)"
            " VALUES (?, ?, 'succeeded', ?, ?, ?, ?)",
            (job, names.READ_STATUS, job, given, ended - 30, ended),
        )
    connection.execute(
        "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, device)"
        " VALUES (?, 'deploy', 'running', 'r-run', '{\"names\": [\"delta\"]}', ?, 1)",
        (RUN_JOB, now - 30),
    )


def _documents(folder: Path) -> None:
    fleet = _fleet()
    for host, read in fleet["hosts"].items():
        report = {**read["report"], "now": int(time.time()) - 120}
        if host == "pve":
            report["attention"] = [*report["attention"], _item("todo", "alpha", MARKUP)]
        _document(folder, READ_JOB, host, report)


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
            _documents(jobs)
            trail = await audit.Trail.open(opened, str(folder / "journal"))
            made = main.parts(opened, trail, NAME, "3.1.0", folder=jobs)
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
        patched.setattr(holder.Holder, "sealed", sealed)
        patched.setattr(holder.Holder, "unlock", unlock)
        patched.setattr(holder.Holder, "held", held)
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
