"""The key holder's relay and OpenSSH's agent behind it, lib/claude_vm/control/keys/relay.py
(docs/architecture/engine/11-control.md §16.11).

A job reaches the fleet key only as signatures: the agent, the keys account's, holds the key, and a job's connection
reaches it only through the relay, which forwards request identities, sign request and extension, answers anything else
with failure, so a job can never add, remove or lock a key, and writes each signature as a line of the release log
naming the job's unit and grant. Only a job's account, from its own unit under the jobs slice, holding a grant whose
kind may sign, is forwarded anything. The key holder hands the key to the agent on ssh-add's standard input at an
unlock, with one -h for each host filed (a wildcard loads nothing, X13), again when a host is filed, and empties it at a
lock and at every start that comes up sealed, since the agent outlives a key holder that failed. The programs are the
system's real ssh-agent, ssh-add, sshd and ssh, each in the test's own folders: no ~/.ssh is read and no agent of the
account's.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import dataclasses
import gc
import json
import os
import pwd
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from claude_vm.control import names
from claude_vm.control.keys import relay, service, store
from claude_vm.control.keys.relay import Agent, Relay
from claude_vm.control.keys.service import Allowed, Holder, Peer
from claude_vm.control.names import Role
from claude_vm.control.service import api
from claude_vm.secret import Secret
from claude_vm.ssh import runner

SYSTEM = os.pathsep.join(("/usr/bin", "/bin", "/usr/sbin", "/sbin"))
SSH, KEYGEN, SSHD, AGENT, ADD = (
    shutil.which(name, path=SYSTEM) for name in ("ssh", "ssh-keygen", "sshd", "ssh-agent", "ssh-add")
)
OPENSSH = pytest.mark.skipif(
    sys.platform != "linux" or not (SSH and KEYGEN and SSHD and AGENT and ADD),
    reason="OpenSSH's programs in the system's folders, and SO_PEERCRED, where the key holder runs",
)
ME = os.getuid()
DEPLOY = "l11.deploy"
KINDS = {DEPLOY: Allowed(frozenset(), agent=True), names.READ_STATUS: service.GRANTS[names.READ_STATUS]}
SERVICE = Peer(101, Role.SERVICE)
ROOT = Peer(0, Role.ROOT)
PASSPHRASE = "made up passphrase l11"
REMOVE_ALL = 19


def _unit(job_id: str) -> str:
    return names.JOB_UNIT.replace("@", f"@{job_id}")


def _group(job_id: str) -> str:
    return f"/aw.slice/{names.JOBS_SLICE}/{_unit(job_id)}"


def _alias() -> str:
    return f"agent-warehouse-{uuid.uuid4()}"


def _key(folder: Path, name: str) -> str:
    """A new Ed25519 key in folder as name and name.pub: its public line."""
    argv = [KEYGEN, "-q", "-t", "ed25519", "-N", "", "-C", f"l11-{name}", "-f", str(folder / name)]
    subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=30)
    return (folder / f"{name}.pub").read_text().strip()


def _filed(alias: str, public: str) -> str:
    kind, blob = public.split()[:2]
    return f"{alias} {kind} {blob}\n"


def _listed(agent: Path) -> list[str]:
    """The fingerprints the agent at agent lists."""
    done = subprocess.run([ADD, "-l"], env={"SSH_AUTH_SOCK": str(agent)}, capture_output=True, text=True, timeout=30)
    return [line.split()[1] for line in done.stdout.splitlines()] if done.returncode == 0 else []


def _wire(*strings: bytes) -> bytes:
    return b"".join(len(each).to_bytes(4, "big") + each for each in strings)


def _message(kind: int, *strings: bytes, tail: bytes = b"") -> bytes:
    body = bytes([kind]) + _wire(*strings) + tail
    return len(body).to_bytes(4, "big") + body


async def _said(path: Path, message: bytes) -> bytes:
    """All the relay at path answers message on a connection of its own, read to its end once the caller's own end is
    written: by then the relay has written the connection's line."""
    reader, writer = await asyncio.open_unix_connection(str(path))
    try:
        writer.write(message)
        await writer.drain()
        writer.write_eof()
        return await asyncio.wait_for(reader.read(), 10)
    except (ConnectionResetError, BrokenPipeError):
        return b""
    finally:
        writer.close()


async def _answer(reader: asyncio.StreamReader) -> bytes:
    size = int.from_bytes(await asyncio.wait_for(reader.readexactly(4), 10), "big")
    return await asyncio.wait_for(reader.readexactly(size), 10)


async def _call(holder: Holder, peer: Peer, method: str, **params: object) -> dict[str, object]:
    return await holder.dispatch(api.Request(method, params), peer)


async def _ok(holder: Holder, peer: Peer, method: str, **params: object) -> dict[str, object]:
    reply = await _call(holder, peer, method, **params)
    assert "result" in reply, reply
    result = reply["result"]
    assert isinstance(result, dict)
    return result


def _code(reply: dict[str, object]) -> object:
    error = reply.get("error")
    assert isinstance(error, dict), reply
    return error["data"]["code"]


async def _redeemed(
    holder: Holder, job_id: str = "job-1", kind: str = DEPLOY, target: str = "lab", **more: str
) -> service.Grant:
    """A grant of kind for target (and more, as the open takes it) opened for job_id's unit and redeemed from it, in
    this process."""
    unit = _unit(job_id)
    opened = await _ok(holder, SERVICE, "grant.open", job_id=job_id, kind=kind, target=target, unit=unit, **more)
    peer = Peer(103, Role.JOB, _group(job_id))
    await _ok(holder, peer, "grant.redeem", grant=opened["grant"])
    assert peer.grant is not None
    return peer.grant


def _holder(folder: Path, **given: object) -> Holder:
    holder = Holder({ME: Role.JOB}, folder, group=lambda pid: _group("job-1"), kinds=KINDS, **given)
    holder.store = store.Store.create(folder, {})
    return holder


def _log(holder: Holder) -> list[dict[str, object]]:
    return [json.loads(line) for line in (holder.folder / service.LOG).read_text().splitlines()]


@pytest.fixture
def short() -> Iterator[Path]:
    """A folder short enough for a Unix socket's path."""
    folder = Path(tempfile.mkdtemp(prefix="l11-", dir="/tmp"))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def agent(short: Path) -> Iterator[Path]:
    """A real ssh-agent of the test's own, its socket in short: ended after the test."""
    sock = short / "agent"
    started = subprocess.Popen([AGENT, "-D", "-a", str(sock)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 10
        while not sock.exists():
            assert started.poll() is None and time.monotonic() < deadline, "ssh-agent did not start"
            time.sleep(0.02)
        yield sock
    finally:
        started.terminate()
        started.wait(10)


@contextlib.asynccontextmanager
async def _serving(served: Relay, short: Path) -> AsyncIterator[Path]:
    path = short / "relay"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.bind(str(path))
        sock.listen()
        server = await served.serve(sock)
        try:
            yield path
        finally:
            server.close()
            server.abort_clients()
            await server.wait_closed()


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _answers(port: int) -> bool:
    with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
        return connection.recv(64).startswith(b"SSH-")
    return False


@contextlib.contextmanager
def _sshd(folder: Path, account: str, authorized: str) -> Iterator[int]:
    """An sshd of the test's own on loopback, run as this account, taking authorized alone: its port."""
    (folder / "authorized_keys").write_text(authorized + "\n")
    port = _free_port()
    config = [
        f"Port {port}",
        "ListenAddress 127.0.0.1",
        f"HostKey {folder / 'host'}",
        f"AuthorizedKeysFile {folder / 'authorized_keys'}",
        f"PidFile {folder / 'sshd.pid'}",
        f"AllowUsers {account}",
        "PubkeyAuthentication yes",
        "PasswordAuthentication no",
        "KbdInteractiveAuthentication no",
        "UsePAM no",
        "StrictModes no",
        "PermitTTY no",
        "PerSourcePenalties no",
        "",
    ]
    (folder / "sshd_config").write_text("\n".join(config))
    checked = subprocess.run([SSHD, "-t", "-f", str(folder / "sshd_config")], capture_output=True, timeout=30)
    if b"PerSourcePenalties" in checked.stdout + checked.stderr:
        config.remove("PerSourcePenalties no")
        (folder / "sshd_config").write_text("\n".join(config))
    with open(folder / "sshd.log", "wb") as out:
        daemon = subprocess.Popen(
            [SSHD, "-D", "-e", "-f", str(folder / "sshd_config")],
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    try:
        deadline = time.monotonic() + 15
        while not _answers(port):
            assert daemon.poll() is None and time.monotonic() < deadline, (folder / "sshd.log").read_text()
            time.sleep(0.05)
        yield port
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(daemon.pid, signal.SIGTERM)
        daemon.wait(10)


@OPENSSH
@pytest.mark.anyio
async def test_a_job_s_ssh_signs_through_the_relay_for_a_filed_host_alone_and_each_signature_is_a_line(
    tmp_path: Path, short: Path, agent: Path
) -> None:
    """K-6 and c04 of X13: the key is held to the hosts filed (one -h each); an sshd whose key is not filed gets a
    session-bind and no signature, and once it is filed and the key added again, a second ssh-add replacing the hosts,
    the job's ssh logs in with one signature, its line naming the job's unit and grant, the key's fingerprint and the
    host key's its hostbound request names (review 473, L11)."""
    folder = tmp_path / "ssh"
    folder.mkdir(mode=0o700)
    public, host, other = _key(folder, "fleet"), _key(folder, "host"), _key(folder, "other")
    fleet = (folder / "fleet").read_text()
    (folder / "fleet").unlink()
    first, second = _alias(), _alias()
    known = folder / "fleet_known_hosts"
    known.write_text(_filed(first, other))
    (folder / "trusted").write_text(_filed(second, host))
    holder = _holder(tmp_path / "keys")
    grant = await _redeemed(holder)
    loaded = Agent(known, agent)
    assert await asyncio.to_thread(loaded.load, Secret(fleet)) == (first,)
    account = pwd.getpwuid(ME).pw_name
    with _sshd(folder, account, public) as port:
        async with _serving(Relay(holder, agent), short) as path:

            def ssh() -> int:
                return _signed(port, second, folder / "fleet.pub", folder / "trusted", path)[0]

            assert await asyncio.to_thread(ssh) == 255
            refused = [line["verb"] for line in _log(holder) if str(line["verb"]).startswith("agent")]
            assert "agent.extension" in refused and "agent.sign" not in refused
            with known.open("a") as more:
                more.write(_filed(second, host))
            assert await asyncio.to_thread(loaded.load, Secret(fleet)) == (first, second)
            assert await asyncio.to_thread(ssh) == 0
    signed = [line for line in _log(holder) if line["verb"] == "agent.sign"]
    blob = base64.b64decode(public.split()[1])
    printed = subprocess.run(
        [KEYGEN, "-l", "-f", str(folder / "fleet.pub")], capture_output=True, text=True, timeout=30
    )
    assert relay.fingerprint(blob) == printed.stdout.split()[1]
    named = relay.fingerprint(base64.b64decode(host.split()[1]))
    fields = ("unit", "grant", "job_id", "key", "host", "answer")
    assert [tuple(line[field] for field in fields) for line in signed] == [
        (_unit("job-1"), grant.digest, "job-1", relay.fingerprint(blob), named, 14)
    ]
    assert fleet.strip() not in (holder.folder / service.LOG).read_text()


@OPENSSH
@pytest.mark.anyio
async def test_only_three_kinds_are_forwarded_and_the_agent_keeps_its_key_unlocked(
    tmp_path: Path, short: Path, agent: Path
) -> None:
    """c05 of X13: an add, a remove, a remove-all, a lock, every other type and an extension but the two ssh sends is
    answered with failure, and after them the agent still lists its key; a sign request is forwarded and its line
    written whatever the agent answers (a key held to hosts signs on no unbound connection); a frame past the cap ends
    the connection, whose refusals are one line. Once a lock that could not empty the agent has sealed the store, the
    agent still holding the key, nothing is forwarded (review 473, M1)."""
    folder = tmp_path / "ssh"
    folder.mkdir(mode=0o700)
    public, other = _key(folder, "fleet"), _key(folder, "other")
    known = folder / "fleet_known_hosts"
    known.write_text(_filed(_alias(), other))
    holder = _holder(tmp_path / "keys")
    grant = await _redeemed(holder)
    await asyncio.to_thread(Agent(known, agent).load, Secret((folder / "fleet").read_text()))
    held = _listed(agent)
    blob = base64.b64decode(public.split()[1])
    others = [kind for kind in range(256) if kind not in (11, 13, 27)]
    async with _serving(Relay(holder, agent), short) as path:
        reader, writer = await asyncio.open_unix_connection(str(path))
        for kind in others:
            writer.write(_message(kind) if kind == REMOVE_ALL else _message(kind, b"a password", blob))
            await writer.drain()
            assert await _answer(reader) == bytes([5]), kind
        writer.write(_message(relay.IDENTITIES))
        await writer.drain()
        listed = await _answer(reader)
        assert (listed[0], int.from_bytes(listed[1:5], "big")) == (12, 1)
        writer.write(_message(relay.SIGN, blob, b"data", tail=b"\x00\x00\x00\x00"))
        writer.write(_message(relay.EXTENSION, b"query"))
        writer.write(_message(relay.EXTENSION, b"add-smartcard@openssh.com"))
        await writer.drain()
        assert [(await _answer(reader))[0] for _ in range(3)] == [5, 5, 5]
        writer.write((relay.MOST + 1).to_bytes(4, "big"))
        await writer.drain()
        assert await asyncio.wait_for(reader.read(), 10) == b""
        writer.close()
        holder.agent = Agent(known, short / "none")
        assert _code(await _call(holder, SERVICE, "lock")) == "agent.kept"
        assert holder.store is not None and holder.store.sealed and _listed(agent) == held
        assert await _said(path, _message(relay.IDENTITIES)) == relay.FAILURE
    assert len(held) == 1 and _listed(agent) == held
    lines = _log(holder)
    refused = [line for line in lines if line["verb"] == relay.REFUSED]
    assert [(line["refused"], line["messages"], line["grant"], line["unit"]) for line in refused] == [
        ("type,extension,frame", {"type": len(others), "extension": 1, "frame": 1}, grant.digest, _unit("job-1")),
        ("sealed", {"sealed": 1}, None, _unit("job-1")),
    ]
    assert refused[0]["types"] == others
    assert [(line["verb"], line["answer"]) for line in lines if line["verb"] in ("agent.sign", "agent.extension")] == [
        ("agent.sign", 5),
        ("agent.extension", 5),
    ]
    assert [(line["key"], line["host"]) for line in lines if line["verb"] == "agent.sign"] == [
        (relay.fingerprint(blob), None)
    ]


@pytest.mark.anyio
async def test_the_relay_forwards_nothing_but_to_a_job_s_own_unit_holding_a_grant_that_may_sign(
    tmp_path: Path, short: Path
) -> None:
    """c06 of X13, with the grant: another account, a job outside any unit or in a unit that is no job's, and a job
    whose unit holds no grant, one not yet redeemed (review 473, L3), or one of a kind that may not sign (the status
    read job's, whose probe key is its own), is forwarded nothing. The agent's socket here is none, so a forward would
    end the connection; a caller refused at its accept is closed with its message unread, which the kernel says as a
    reset. Each refused connection is one line."""
    holder = _holder(tmp_path / "keys")
    await _redeemed(holder, "job-2")
    await _redeemed(holder, "job-3", names.READ_STATUS)
    await _ok(holder, SERVICE, "grant.open", job_id="job-4", kind=DEPLOY, target="lab", unit=_unit("job-4"))
    callers = {
        "service": (Role.SERVICE, _group("job-1"), "account"),
        "none": (None, _group("job-1"), "account"),
        "outside": (Role.JOB, None, "unit"),
        "user manager": (Role.JOB, f"/user.slice/user-1.slice/user@1.service/{_unit('job-1')}", "unit"),
        "no grant": (Role.JOB, _group("job-1"), "grant"),
        "status read": (Role.JOB, _group("job-3"), "grant"),
        "unredeemed": (Role.JOB, _group("job-4"), "grant"),
    }
    said = {}
    async with _serving(Relay(holder, short / "none"), short) as path:
        for name, (role, group, _) in callers.items():
            holder.accounts = {ME: role} if role is not None else {}
            holder.group = lambda pid, group=group: group
            said[name] = await _said(path, _message(relay.IDENTITIES))
    gone, failed = b"", relay.FAILURE
    assert said == {name: gone if why != "grant" else failed for name, (_, _, why) in callers.items()}
    assert [line["refused"] for line in _log(holder) if line["verb"] == relay.REFUSED] == [
        why for _, _, why in callers.values()
    ]


@pytest.mark.anyio
async def test_a_signature_whose_line_cannot_be_written_is_never_sent_on_and_is_a_fault(
    tmp_path: Path, short: Path
) -> None:
    """Review 473, L1 and L2: the sign's line is written before the agent's answer is sent on, so a release log that
    cannot be written (a folder where its file is) sends the caller nothing; and that failure is the key holder's fault,
    where only the caller's leaving is passed over. The agent answers every message with failure after a collection:
    once its caller has sent its end, a handler waiting on the agent is reached from nothing but itself, so the relay
    holds it (L76: destroyed while pending under load, the fault list empty)."""
    faults: list[tuple[str, str]] = []
    holder = _holder(tmp_path / "keys")
    holder.fault = lambda method, error: faults.append((method, type(error).__name__))
    await _redeemed(holder)
    (holder.folder / service.LOG).unlink(missing_ok=True)
    (holder.folder / service.LOG).mkdir()
    asked, collected = asyncio.Event(), asyncio.Event()

    async def answered(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(asyncio.IncompleteReadError, ConnectionError):
            while True:
                await reader.readexactly(int.from_bytes(await reader.readexactly(4), "big"))
                asked.set()
                await collected.wait()
                writer.write(relay.FAILURE)
                await writer.drain()
        writer.close()

    fake = await asyncio.start_unix_server(answered, path=str(short / "fake"))
    try:
        served = Relay(holder, short / "fake")
        async with _serving(served, short) as path:
            message = _message(relay.SIGN, b"key", b"data", tail=b"\x00\x00\x00\x00")
            saying = asyncio.ensure_future(_said(path, message))
            await asyncio.wait_for(asked.wait(), 10)
            gc.collect()
            collected.set()
            said = await saying
    finally:
        fake.close()
        fake.abort_clients()
        await fake.wait_closed()
    assert (said, faults, served.handling) == (b"", [(relay.REFUSED, "IsADirectoryError")], set())


@pytest.mark.skipif(service.PEERPIDFD is None, reason="SO_PEERPIDFD, Linux's")
def test_a_peer_whose_process_ended_before_its_unit_was_read_is_no_unit_s(short: Path) -> None:
    """Review 473, L9: the pid SO_PEERCRED gives is the connecting process's at its connect, which another process may
    take once that one has ended; with the peer's pidfd, a peer that ended before its pidfd was taken, or while its unit
    was read, is no unit's, and a live one is the unit read."""
    connect = "import socket, sys; socket.socket(socket.AF_UNIX).connect(sys.argv[1]); sys.stdin.read()"
    found: dict[str, str | None] = {}
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.bind(str(short / "peer"))
        sock.listen()
        sock.settimeout(10)
        for case in ("before", "while read"):
            argv = [sys.executable, "-I", "-c", connect, str(short / "peer")]
            with subprocess.Popen(argv, stdin=subprocess.PIPE) as child:
                connection, _ = sock.accept()

                def ended(pid: int, child: subprocess.Popen[bytes] = child) -> str:
                    child.kill()
                    child.wait(10)
                    return _group(str(pid))

                with connection:
                    if case == "before":
                        ended(child.pid)
                        found[case] = service.peer_group(connection, lambda pid: _group(str(pid)))
                    else:
                        found[case] = service.peer_group(connection, ended)
    mine, theirs = socket.socketpair()
    with mine, theirs:
        found["live"] = service.peer_group(mine, lambda pid: _group(str(pid)))
    assert found == {"before": None, "while read": None, "live": _group(str(os.getpid()))}


@pytest.mark.anyio
async def test_a_start_s_load_waits_for_an_unlock_or_a_lock_under_way(tmp_path: Path) -> None:
    """Review 473, L7: started() takes the key holder's one lock, as an unlock, a lock and agent.load do, so a sealed
    start's -D never lands after an unlock's add."""
    loads: list[Secret | None] = []

    class Recorded(Agent):
        def load(self, key: Secret | None) -> tuple[str, ...]:
            loads.append(key)
            return ()

    holder = _holder(tmp_path / "keys", agent=Recorded(tmp_path / "known", tmp_path / "agent"))
    async with holder._serial():
        started = asyncio.create_task(holder.started())
        for _ in range(5):
            await asyncio.sleep(0)
        assert not started.done() and loads == []
    assert await started is True and loads == [None]


def _quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each slot wrapped by a stand-in for age's passphrase, whose scrypt takes seconds: the identity and the secret."""
    from claude_vm.fleet import sealed

    monkeypatch.setattr(store, "_wrapped", lambda identity, secret: json.dumps([str(identity), secret.reveal()]))

    def unwrapped(wrapped: str, secret: Secret) -> object:
        identity, given = json.loads(wrapped)
        return sealed.age().x25519.Identity.from_str(identity) if given == secret.reveal() else None

    monkeypatch.setattr(store, "_unwrapped", unwrapped)


@OPENSSH
@pytest.mark.anyio
async def test_the_key_is_the_agent_s_while_unsealed_alone(
    tmp_path: Path, agent: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """c03, c08 and c10 of X13: a sealed start empties an agent a failed key holder left holding the key; an unlock
    hands the key put while sealed to the agent on ssh-add's standard input; a host filed and agent.load replace its
    hosts, the key held once; a new key put while unsealed is the agent's, the old one gone (review 473, L5 and L6); a
    lock empties the agent (ssh-add -D, which SIGUSR1 is not on 9.6)."""
    _quick(monkeypatch)
    folder = tmp_path / "keys"
    store.Store.create(folder, {store.PASSPHRASE: Secret(PASSPHRASE)})
    ssh = tmp_path / "ssh"
    ssh.mkdir(mode=0o700)
    public, host = _key(ssh, "fleet"), _key(ssh, "host")
    fleet = (ssh / "fleet").read_text()
    known = ssh / "fleet_known_hosts"
    known.write_text(_filed(_alias(), host))
    holder = Holder({}, folder, agent=Agent(known, agent))
    assert holder.store is not None and holder.store.sealed
    assert holder.store.put(store.FLEET_KEY, Secret(fleet)) == 1
    await asyncio.to_thread(Agent(known, agent).load, Secret(fleet))
    key = relay.fingerprint(base64.b64decode(public.split()[1]))
    assert _listed(agent) == [key]
    assert await holder.started() is True and _listed(agent) == []
    assert await _ok(holder, SERVICE, "unlock", slot=store.PASSPHRASE, secret=PASSPHRASE) == {"sealed": False}
    assert _listed(agent) == [key]
    with known.open("a") as more:
        more.write(_filed(_alias(), host))
    assert await _ok(holder, SERVICE, "agent.load") == {} and _listed(agent) == [key]
    renewed = relay.fingerprint(base64.b64decode(_key(ssh, "renewed").split()[1]))
    put = await _ok(holder, ROOT, "secret.put", name=store.FLEET_KEY, value=(ssh / "renewed").read_text())
    assert put == {"version": 2} and _listed(agent) == [renewed]
    assert await _ok(holder, SERVICE, "lock") == {"sealed": True} and _listed(agent) == []
    assert _code(await _call(holder, SERVICE, "agent.load")) == "store.sealed"
    assert await holder.started() is True and _listed(agent) == []


@pytest.mark.anyio
async def test_an_unlock_or_a_lock_whose_agent_did_not_follow_says_so_and_the_store_still_does(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The store unseals and seals whatever the agent does; an unlock whose agent did not take the key says the store
    is unsealed without it (review 473, L8), an agent.load says the agent did not take it, and a lock that could not
    empty the agent says the key may still be held, each failure given to fault."""
    _quick(monkeypatch)
    folder = tmp_path / "keys"
    store.Store.create(folder, {store.PASSPHRASE: Secret(PASSPHRASE)})
    faults: list[tuple[str, str]] = []
    holder = Holder({}, folder, fault=lambda method, error: faults.append((method, type(error).__name__)))
    holder.agent = Agent(short / "known", short / "none")
    unlocked = await _call(holder, SERVICE, "unlock", slot=store.PASSPHRASE, secret=PASSPHRASE)
    assert _code(unlocked) == "unlock.unloaded" and holder.store is not None and not holder.store.sealed
    assert _code(await _call(holder, SERVICE, "agent.load")) == "agent.unloaded"
    assert _code(await _call(holder, SERVICE, "lock")) == "agent.kept"
    assert holder.store is not None and holder.store.sealed
    assert faults == [("unlock", "Unloaded"), ("agent.load", "Unloaded"), ("lock", "Unloaded")]


def test_the_key_goes_on_ssh_add_s_standard_input_never_in_its_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """K-5 of X13: ssh-add -q - takes the key on its standard input with no terminal, in a session of its own, on
    both releases, so no file of the key is written and it is in no command's words; no key or no host filed is -D.
    An agent that holds a key but the one given, its public half read from the key, is emptied first (review 473,
    L5)."""
    given: list[tuple[list[str], dict[str, object]]] = []
    blob = _wire(b"ssh-ed25519", b"k" * 32)
    held = [""]

    def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        given.append((argv, kwargs))
        listed = held[0].encode() if argv[1:] == ["-L"] else b""
        return subprocess.CompletedProcess(argv, 0 if listed or argv[1:] != ["-L"] else 1, listed, b"")

    monkeypatch.setattr(subprocess, "run", run)
    first, second = _alias(), _alias()
    known = tmp_path / "known_hosts"
    known.write_text(f"{first},{second} ssh-ed25519 AAAA\n")
    data = relay.MAGIC + _wire(b"none", b"none", b"") + (1).to_bytes(4, "big") + _wire(blob, b"the private half")
    key = f"-----BEGIN {store.ARMOR}\n{base64.b64encode(data).decode()}\n-----END {store.ARMOR}\n"
    loaded = Agent(known, tmp_path / "agent.sock")
    own = f"ssh-ed25519 {base64.b64encode(blob).decode()} l11-fleet\n"
    adds: list[list[tuple[list[str], object]]] = []
    for held[0] in ("", own, own + "ssh-ed25519 AAAAother l11-old\n"):
        assert loaded.load(Secret(key)) == (first, second)
        adds.append([(argv[1:], kwargs["input"]) for argv, kwargs in given])
        given.clear()
    assert loaded.load(None) == ()
    known.write_text("")
    assert loaded.load(Secret(key)) == ()
    listed, emptied = (["-L"], b""), (["-q", "-D"], b"")
    add = (["-q", "-h", first, "-h", second, "-H", str(known), "-"], key.encode())
    assert adds == [[listed, add], [listed, add], [listed, emptied, add]]
    assert [argv[1:] for argv, _ in given] == [["-q", "-D"]] * 2
    argv, kwargs = given[0]
    assert argv[0] == "ssh-add" and all(each[0][0] == "ssh-add" for each in given)
    assert kwargs["start_new_session"] is True and "stdin" not in kwargs
    environ = {"SSH_AUTH_SOCK": str(tmp_path / "agent.sock"), "SSH_ASKPASS_REQUIRE": "never", "PATH": relay.PATH}
    assert kwargs["env"] == environ
    assert [each[1]["input"] for each in given] == [b""] * 2


def test_the_hosts_filed_are_each_identity_named_in_the_known_hosts_file_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The key holder's own file, in its state directory, read as a regular file of its own or root's alone, without
    blocking on a FIFO or following a link (review 473, M2)."""
    first, second, third = _alias(), _alias(), _alias()
    lines = [
        f"{first} ssh-ed25519 AAAA",
        f"{second},{first} ssh-ed25519 AAAA",
        f"  {third} ecdsa-sha2-nistp256 AAAA",
        f"@revoked {_alias()} ssh-ed25519 AAAA",
        "@cert-authority agent-warehouse-* ssh-ed25519 AAAA",
        f"# {_alias()} ssh-ed25519 AAAA",
        f"[{_alias()}]:2222 ssh-ed25519 AAAA",
        "|1|c2FsdA==|aGFzaA== ssh-ed25519 AAAA",
        "agent-warehouse-* ssh-ed25519 AAAA",
        f"{first.upper()} ssh-ed25519 AAAA",
        "pve.example ssh-ed25519 AAAA",
        "",
    ]
    known = tmp_path / "known_hosts"
    known.write_text("\n".join(lines))
    assert relay.filed(known) == (first, second, third)
    assert relay.filed(tmp_path / "none") == ()
    assert Agent().known_hosts == Path(names.KEYS_STATE) / "known_hosts"
    (tmp_path / "link").symlink_to(known)
    os.mkfifo(tmp_path / "fifo")
    refused: list[str] = []

    def read(path: Path) -> None:
        with contextlib.suppress(relay.Unloaded):
            relay.filed(path)
            return
        refused.append(path.name)

    reading = threading.Thread(target=read, args=(tmp_path / "fifo",), daemon=True)
    reading.start()
    reading.join(5)
    with contextlib.suppress(OSError):
        os.close(os.open(tmp_path / "fifo", os.O_WRONLY | os.O_NONBLOCK))
    for path in (tmp_path / "link", tmp_path):
        read(path)
    with monkeypatch.context() as patched:
        patched.setattr(os, "geteuid", lambda: ME + 1)
        read(known)
    known.write_bytes(b"#" * (relay.KNOWN_HOSTS_MOST + 1))
    read(known)
    assert refused == ["fifo", "link", tmp_path.name, "known_hosts", "known_hosts"]


@dataclasses.dataclass
class Loading:
    """OpenSSH's agent, stood in: the hosts each load was given the key for, from known_hosts; failing where fails."""

    known_hosts: Path
    loads: list[tuple[str, ...]] = dataclasses.field(default_factory=list)
    fails: bool = False

    def load(self, key: Secret | None) -> tuple[str, ...]:
        if self.fails:
            raise relay.Unloaded("ssh-add ended with exit 1: no agent")
        self.loads.append(() if key is None else relay.filed(self.known_hosts))
        return self.loads[-1]


@pytest.mark.anyio
async def test_a_vm_s_host_key_is_filed_once_by_a_kind_that_files_taken_out_again_and_another_refused(
    tmp_path: Path,
) -> None:
    """L46b: a build's or a deploy's grant files a VM's host key under its identity, once, for the fleet key, the agent
    given the key again at each filing; the same key again is no change, another key for the host or the key for
    another host refused with the file left as it was; a name that is no VM's identity (a Proxmox host's) is never
    filed; a build or a destroy takes a host out (review 623's M3), a deploy only one its own grant filed (review
    683's L1, L2), its own once written though the agent's load failed (review 686's M-B); a kind that may not, a
    sealed store or an agent that did not take the key refuse; each is a line of the release log naming the host."""
    folder, alias = tmp_path / "keys", _alias()
    loading = Loading(folder / "known_hosts")
    holder = Holder({ME: Role.JOB}, folder, group=lambda pid: _group("job-1"), agent=loading)  # type: ignore[arg-type]
    holder.store = store.Store.create(folder, {})
    holder.store.put(store.FLEET_KEY, Secret(service._ed25519()))
    ssh = tmp_path / "ssh"
    ssh.mkdir()
    host, other = _key(ssh, "host"), _key(ssh, "other")
    filing = [kind for kind, allowed in service.GRANTS.items() if allowed.file]
    assert filing == [names.PROVE_MACHINE, names.BUILD_IMAGES, names.DEPLOY]
    assert all(allowed.agent for allowed in service.GRANTS.values() if allowed.file)
    unfiling = [kind for kind, allowed in service.GRANTS.items() if allowed.unfile]
    assert unfiling == [names.PROVE_MACHINE, names.BUILD_IMAGES, names.DESTROY]
    build = await _redeemed(holder, "job-1", names.BUILD_IMAGES)
    assert build.peer is not None
    assert await _ok(holder, build.peer, "host.file", host=alias, key=host) == {"filed": True}
    assert await _ok(holder, build.peer, "host.file", host=alias, key=host) == {"filed": False}
    filed = (folder / "known_hosts").read_text()
    assert filed == _filed(alias, host) and loading.loads == [(alias,), (alias,)]
    assert os.stat(folder / "known_hosts").st_mode & 0o777 == 0o600
    refused = [
        (alias, other, "host.differs"),
        (_alias(), host, "host.elsewhere"),
        ("pve", other, "arguments"),
        ("192.0.2.10", other, "arguments"),
        ("agent-warehouse-machine-pi", other, "arguments"),
        (alias.upper(), other, "arguments"),
        (_alias(), f"{alias} {other}", "arguments"),
        (_alias(), "ssh-ed25519 AAAA", "arguments"),
    ]
    for name, key, code in refused:
        assert _code(await _call(holder, build.peer, "host.file", host=name, key=key)) == code, name
    assert (folder / "known_hosts").read_text() == filed and loading.loads == [(alias,), (alias,)]
    holder.grants.clear()
    read = await _redeemed(holder, "job-1", names.READ_STATUS)
    assert read.peer is not None
    unfiled, later, sealed = _alias(), _alias(), _alias()
    assert _code(await _call(holder, read.peer, "host.file", host=unfiled, key=other)) == "grant.refused"
    assert _code(await _call(holder, read.peer, "host.unfile", host=alias)) == "grant.refused"
    # A filing whose load failed is filed: the same filing again gives the agent the key for it (review 623's L1).
    loading.fails = True
    assert _code(await _call(holder, build.peer, "host.file", host=later, key=other)) == "agent.unloaded"
    loading.fails = False
    assert await _ok(holder, build.peer, "host.file", host=later, key=other) == {"filed": False}
    assert loading.loads[-1] == (alias, later)
    assert await _ok(holder, build.peer, "host.unfile", host=later) == {"unfiled": True}
    assert await _ok(holder, build.peer, "host.unfile", host=later) == {"unfiled": False}
    assert (folder / "known_hosts").read_text() == filed and loading.loads[-2:] == [(alias,), (alias,)]
    assert os.stat(folder / "known_hosts").st_mode & 0o777 == 0o600
    assert _code(await _call(holder, build.peer, "host.unfile", host="pve")) == "arguments"
    # A listed machine's identity is host.released's, the service's alone: no job's grant takes it out (review 638).
    (folder / "known_hosts").write_text(filed + "agent-warehouse-machine-pi ssh-ed25519 AAAApi\n")
    assert _code(await _call(holder, build.peer, "host.unfile", host="agent-warehouse-machine-pi")) == "arguments"
    assert "agent-warehouse-machine-pi" in (folder / "known_hosts").read_text()
    (folder / "known_hosts").write_text(filed)
    holder.store = store.Store.load(folder)
    assert _code(await _call(holder, build.peer, "host.file", host=sealed, key=other)) == "store.sealed"
    assert _code(await _call(holder, build.peer, "host.unfile", host=alias)) == "store.sealed"
    said = [
        (line["verb"], line["kind"], line["name"], line.get("refused"), line.get("filed", line.get("unfiled")))
        for line in _log(holder)
        if line["verb"] in ("host.file", "host.unfile")
    ]

    def _named(name: str) -> str | None:
        return name if runner.is_identity(name) else None

    put_by, out_by = ("host.file", names.BUILD_IMAGES), ("host.unfile", names.BUILD_IMAGES)
    assert said == [
        (*put_by, alias, None, True),
        (*put_by, alias, None, False),
        *((*put_by, _named(name), code, None) for name, _, code in refused),
        ("host.file", names.READ_STATUS, unfiled, "grant.refused", None),
        ("host.unfile", names.READ_STATUS, alias, "grant.refused", None),
        (*put_by, later, "agent.unloaded", None),
        (*put_by, later, None, False),
        (*out_by, later, None, True),
        (*out_by, later, None, False),
        (*out_by, None, "arguments", None),
        (*out_by, "agent-warehouse-machine-pi", "arguments", None),
        (*put_by, sealed, "store.sealed", None),
        (*out_by, alias, "store.sealed", None),
    ]
    holder.grants.clear()
    holder.store, own = store.Store.create(tmp_path / "again", {}), _alias()
    holder.store.put(store.FLEET_KEY, Secret(service._ed25519()))
    deploy = await _redeemed(holder, "job-1", names.DEPLOY, "lab")
    assert deploy.peer is not None
    assert await _ok(holder, deploy.peer, "host.file", host=own, key=other) == {"filed": True}
    assert await _ok(holder, deploy.peer, "host.file", host=alias, key=host) == {"filed": False}
    for name in (alias, later):
        assert _code(await _call(holder, deploy.peer, "host.unfile", host=name)) == "grant.refused", name
    assert await _ok(holder, deploy.peer, "host.unfile", host=own) == {"unfiled": True}
    assert _code(await _call(holder, deploy.peer, "host.unfile", host=own)) == "grant.refused"
    # Review 686's M-B (P2): a deploy's filing whose load failed is its grant's at once, so it may take it back.
    loading.fails, lost = True, _alias()
    assert _code(await _call(holder, deploy.peer, "host.file", host=lost, key=other)) == "agent.unloaded"
    assert lost in (folder / "known_hosts").read_text() and lost in deploy.filed
    loading.fails = False
    assert await _ok(holder, deploy.peer, "host.unfile", host=lost) == {"unfiled": True}
    assert lost not in deploy.filed
    assert (folder / "known_hosts").read_text() == filed


@pytest.mark.anyio
async def test_a_listed_machine_s_host_key_is_filed_by_a_proof_s_grant_and_its_key_read_back(tmp_path: Path) -> None:
    """Card L20f: a proof's grant files an adopted machine's host key under its listed identity, once, the agent given
    the key for it beside a VM's, and reads it back by host.key; a line of the release log names it. Another machine's
    identity or a VM's it files or takes out never; its own it takes out."""
    folder, listed, alias = tmp_path / "keys", "agent-warehouse-machine-pi", _alias()
    loading = Loading(folder / "known_hosts")
    holder = Holder({ME: Role.JOB}, folder, group=lambda pid: _group("job-1"), agent=loading)  # type: ignore[arg-type]
    holder.store = store.Store.create(folder, {})
    holder.store.put(store.FLEET_KEY, Secret(service._ed25519()))
    ssh = tmp_path / "ssh"
    ssh.mkdir()
    host, other = _key(ssh, "host"), _key(ssh, "other")
    (folder / "known_hosts").write_text(_filed(alias, other))
    proof = await _redeemed(holder, "job-1", names.PROVE_MACHINE, listed)
    assert proof.peer is not None
    assert await _ok(holder, proof.peer, "host.file", host=listed, key=host) == {"filed": True}
    assert await _ok(holder, proof.peer, "host.file", host=listed, key=host) == {"filed": False}
    assert relay.filed(folder / "known_hosts") == (alias, listed) and loading.loads == [(alias, listed)] * 2
    assert await _ok(holder, proof.peer, service.HOST_KEY, host=listed) == {"key": " ".join(host.split()[:2])}
    named = [line["name"] for line in _log(holder) if line["verb"] in ("host.file", service.HOST_KEY)]
    assert named == [listed] * 3
    # Review 663's M2: a proof's grant files its own machine's key alone, never another's nor a VM's.
    other_listed = "agent-warehouse-machine-box"
    assert _code(await _call(holder, proof.peer, "host.file", host=other_listed, key=other)) == "arguments"
    assert _code(await _call(holder, proof.peer, "host.file", host=_alias(), key=other)) == "grant.refused"
    assert relay.filed(folder / "known_hosts") == (alias, listed)
    # test: review 663's M3, a proof's grant takes out its own machine's key alone, as a failed proof does
    assert _code(await _call(holder, proof.peer, "host.unfile", host=other_listed)) == "grant.refused"
    assert _code(await _call(holder, proof.peer, "host.unfile", host=alias)) == "grant.refused"
    assert await _ok(holder, proof.peer, "host.unfile", host=listed) == {"unfiled": True}
    assert relay.filed(folder / "known_hosts") == (alias,) and loading.loads[-1] == (alias,)


@pytest.mark.anyio
async def test_a_job_that_signs_reads_the_key_filed_under_the_identity_its_grant_names_alone(tmp_path: Path) -> None:
    """L46c (the coordinator's Q4): host.key gives a job whose kind signs through the relay the key filed under the
    identity its grant names, a line of the release log; another identity's is refused grant.refused, as is any
    identity to a kind that may not sign, and an identity with no key filed host.unfiled."""
    folder, keys = tmp_path / "ssh", tmp_path / "keys"
    folder.mkdir(mode=0o700)
    held, elsewhere = _key(folder, "held"), _key(folder, "elsewhere")
    alias, other, unfiled = _alias(), _alias(), _alias()
    holder = Holder({ME: Role.JOB}, keys, group=lambda pid: _group("job-1"), agent=Agent(keys / "known_hosts", folder))
    holder.store = store.Store.create(keys, {})
    (keys / "known_hosts").write_text(_filed(alias, held) + _filed(other, elsewhere))
    (keys / "known_hosts").chmod(0o600)
    own = await _redeemed(holder, "job-1", names.START_SIGNIN, alias)
    read = await _redeemed(holder, "job-2", names.READ_STATUS, alias)
    bare = await _redeemed(holder, "job-3", names.MINT_GITHUB, unfiled)
    asked = ((own, alias), (own, other), (read, alias), (bare, unfiled))
    said = [await _call(holder, cast("Peer", grant.peer), service.HOST_KEY, host=host) for grant, host in asked]
    assert said[0].get("result") == {"key": " ".join(held.split()[:2])}, said[0]
    assert [_code(each) for each in said[1:]] == ["grant.refused", "grant.refused", "host.unfiled"]
    lines = [line for line in _log(holder) if line["verb"] == service.HOST_KEY and not line.get("refused")]
    assert [(line["grant"], line["name"]) for line in lines] == [(own.digest, alias)]


@pytest.mark.anyio
async def test_the_service_reads_a_vm_s_filed_key_with_no_grant_for_the_road_alone(tmp_path: Path) -> None:
    """L21g (the coordinator's ruling on the road): host.key on the service's own socket, with no grant, gives the key
    filed under a VM's identity, a line of the release log with no grant's (control/service/road.py asks it only for a
    machine the asking editor holds); a listed machine's identity or one out of form is refused arguments, and one with
    none filed host.unfiled. A job's grant keeps its narrowing (the test above)."""
    folder, keys = tmp_path / "ssh", tmp_path / "keys"
    folder.mkdir(mode=0o700)
    held = _key(folder, "held")
    alias, unfiled = _alias(), _alias()
    holder = Holder({ME: Role.JOB}, keys, group=lambda pid: _group("job-1"), agent=Agent(keys / "known_hosts", folder))
    holder.store = store.Store.create(keys, {})
    listed = "agent-warehouse-machine-alpha"
    (keys / "known_hosts").write_text(_filed(alias, held) + _filed(listed, held))
    (keys / "known_hosts").chmod(0o600)
    asked = (alias, unfiled, listed, "alpha")
    said = [await _call(holder, SERVICE, service.HOST_KEY, host=host) for host in asked]
    assert said[0].get("result") == {"key": " ".join(held.split()[:2])}, said[0]
    assert [_code(each) for each in said[1:]] == ["host.unfiled", "arguments", "arguments"]
    lines = [line for line in _log(holder) if line["verb"] == service.HOST_KEY and not line.get("refused")]
    assert [(line["grant"], line["name"]) for line in lines] == [(None, alias)]


@pytest.mark.anyio
async def test_a_renewal_reads_the_hop_s_key_and_the_keys_of_the_machines_handed_to_it_alone(tmp_path: Path) -> None:
    """Review 640's H1 (P1): the renewal's grant as the key holder serves it (service.GRANTS) gets the hop's key and
    host.key for each machine the service handed it at its open (its hosts), and grant.refused for one filed but not
    handed; hosts on a kind handed no machines, out of form, twice or past HOSTS_MOST, are refused arguments, and
    HOSTS_MOST of them taken."""
    from claude_vm.control.job import github

    folder, keys = tmp_path / "ssh", tmp_path / "keys"
    folder.mkdir(mode=0o700)
    handed, other = _key(folder, "handed"), _key(folder, "other")
    alias, beside, unhanded = _alias(), _alias(), _alias()
    holder = Holder({ME: Role.JOB}, keys, group=lambda pid: _group("job-1"), agent=Agent(keys / "known_hosts", folder))
    holder.store = store.Store.create(keys, {})
    holder.store.put(store.HOP_KEY, Secret(service._ed25519()))
    (keys / "known_hosts").write_text(_filed(alias, handed) + _filed(unhanded, other))
    (keys / "known_hosts").chmod(0o600)
    renewal = await _redeemed(holder, "job-1", names.RENEW_GITHUB, github.CONTROLLER, hosts=f"{alias},{beside}")
    peer = cast("Peer", renewal.peer)
    said = [await _call(holder, peer, service.HOST_KEY, host=host) for host in (alias, unhanded, beside)]
    assert said[0].get("result") == {"key": " ".join(handed.split()[:2])}, said[0]
    assert [_code(each) for each in said[1:]] == ["grant.refused", "host.unfiled"]
    assert (await _ok(holder, peer, "secret.get", name=store.HOP_KEY))["version"] == 1
    assert renewal.hosts == {alias, beside}
    unit = _unit("job-2")
    twice = f"{alias},{alias}"
    asked = [(names.MINT_GITHUB, alias, alias)]
    many = [_alias() for _ in range(service.HOSTS_MOST + 1)]
    asked += [(names.RENEW_GITHUB, github.CONTROLLER, each) for each in ("lab", twice, ",".join(many))]
    refused = [
        await _call(holder, SERVICE, "grant.open", job_id="job-2", kind=kind, target=target, unit=unit, hosts=hosts)
        for kind, target, hosts in asked
    ]
    assert [_code(each) for each in refused] == ["arguments"] * 4
    # test: review 642's L1, the open's cap held, HOSTS_MOST identities taken
    most = {"kind": names.RENEW_GITHUB, "target": github.CONTROLLER, "hosts": ",".join(many[:-1])}
    held = await _ok(holder, SERVICE, "grant.open", job_id="job-3", unit=_unit("job-3"), **most)
    assert len(holder.grants[str(held["grant"])].hosts) == service.HOSTS_MOST


@pytest.mark.anyio
async def test_a_deploy_reads_the_keys_of_the_vms_it_names_alone_and_one_it_did_not_name_is_refused(
    tmp_path: Path,
) -> None:
    """Card L59 (the coordinator's ruling on its item 3): a deploy's grant as the key holder serves it
    (service.GRANTS) is opened with the identities of the VMs the run names (verbs.reached) and gets host.key for those
    alone, one filed under an identity it did not name grant.refused, so no deploy job learns which keys are filed."""
    from claude_vm.control.job import verbs

    folder, keys = tmp_path / "ssh", tmp_path / "keys"
    folder.mkdir(mode=0o700)
    named, other = _key(folder, "named"), _key(folder, "other")
    alias, unnamed, unfiled = _alias(), _alias(), _alias()
    holder = Holder({ME: Role.JOB}, keys, group=lambda pid: _group("job-1"), agent=Agent(keys / "known_hosts", folder))
    holder.store = store.Store.create(keys, {})
    (keys / "known_hosts").write_text(_filed(alias, named) + _filed(unnamed, other))
    (keys / "known_hosts").chmod(0o600)
    vms = [{"name": "alpha", "identity": alias, "vmid": 101}, {"name": "beta", "identity": unfiled, "vmid": 102}]
    hosts = verbs.reached({verbs.NAMED_VMS: [*vms, {"name": "x", "identity": "alpha", "vmid": 1}]})
    assert hosts == (alias, unfiled)
    deploy = await _redeemed(holder, "job-1", names.DEPLOY, "lab", hosts=",".join(hosts))
    peer = cast("Peer", deploy.peer)
    said = [await _call(holder, peer, service.HOST_KEY, host=host) for host in (alias, unnamed, unfiled)]
    assert said[0].get("result") == {"key": " ".join(named.split()[:2])}, said[0]
    assert [_code(each) for each in said[1:]] == ["grant.refused", "host.unfiled"]
    bare = await _redeemed(holder, "job-2", names.DEPLOY, "lab")
    assert _code(await _call(holder, cast("Peer", bare.peer), service.HOST_KEY, host=alias)) == "grant.refused"


@pytest.mark.anyio
async def test_a_deploy_s_grant_opened_with_a_listed_machine_s_identity_reads_its_key_and_no_other_kind_s_is(
    tmp_path: Path,
) -> None:
    """Card L44c (review 663's M5): a deploy's grant is opened with the identity of each listed machine the run names
    (verbs.reached of NAMED_MACHINES, service.Allowed.listed) and reads the key a proof filed under it (host.key); the
    renewal's, handed VMs alone, is refused one (arguments), and a deploy's another's key is grant.refused."""
    from claude_vm.control.job import verbs
    from claude_vm.ssh import runner

    folder, keys = tmp_path / "ssh", tmp_path / "keys"
    folder.mkdir(mode=0o700)
    pi, nas = runner.listed_identity("pi"), runner.listed_identity("nas")
    public = _key(folder, "pi")
    holder = Holder({ME: Role.JOB}, keys, group=lambda pid: _group("job-1"), agent=Agent(keys / "known_hosts", folder))
    holder.store = store.Store.create(keys, {})
    (keys / "known_hosts").write_text(_filed(pi, public) + _filed(nas, public))
    (keys / "known_hosts").chmod(0o600)
    hosts = verbs.reached({verbs.NAMED_VMS: [], verbs.NAMED_MACHINES: [pi, "pi", pi]})
    assert hosts == (pi,)
    deploy = await _redeemed(holder, "job-1", names.DEPLOY, "lab", hosts=",".join(hosts))
    peer = cast("Peer", deploy.peer)
    said = [await _call(holder, peer, service.HOST_KEY, host=host) for host in (pi, nas)]
    assert said[0].get("result") == {"key": " ".join(public.split()[:2])} and _code(said[1]) == "grant.refused", said
    # test: review 703's L5, a deploy's grant files no listed machine's key, even one it names, as it unfiles none
    for verb, given in (("host.file", {"key": _key(folder, "other")}), ("host.unfile", {})):
        assert _code(await _call(holder, peer, verb, host=pi, **given)) in ("arguments", "grant.refused"), verb
    assert (keys / "known_hosts").read_text() == _filed(pi, public) + _filed(nas, public)
    unit = _unit("job-2")
    opened = await _call(
        holder, SERVICE, "grant.open", job_id="job-2", kind=names.RENEW_GITHUB, target="lab", unit=unit, hosts=pi
    )
    assert _code(opened) == "arguments", opened


@pytest.mark.anyio
async def test_a_build_vm_s_first_login_is_made_again_once_its_key_is_filed_now_or_before(tmp_path: Path) -> None:
    """Review 623's L1: the build's route (routes.Filing) files the key a failed first login took and logs in again
    whether the key holder filed it now or before (a filing whose load failed), keeping the identity it filed; one that
    fails again takes back a key filed now, never one filed before (review 683's L1); a login that is no first use, or
    one that took no key, is never filed."""
    from claude_vm.engine import routes

    alias, public = _alias(), store.public(Secret(service._ed25519()))
    scratch = tmp_path / "first"
    scratch.write_text(_filed(alias, public))

    class Route:
        def __init__(self, failing: bool = False) -> None:
            self.taken, self.failing = 0, failing

        async def take(self, target: object, alone: bool = False) -> object:
            self.taken += 1
            return SimpleNamespace(ok=self.taken > 1 and not self.failing, said="")

    unfiled: list[str] = []

    async def unfile(identity: str) -> bool:
        unfiled.append(identity)
        return True

    for now in (True, False):
        files: list[tuple[str, str]] = []

        async def file(identity: str, key: str, now: bool = now, files: list[tuple[str, str]] = files) -> bool:
            files.append((identity, key))
            return now

        route = Route()
        filing = routes.Filing(route, file, unfile)
        first = SimpleNamespace(first_use=True, known_hosts=scratch, identity=alias)
        assert (await filing.take(first)).ok is True
        assert (route.taken, files, filing.filed) == (2, [(alias, " ".join(public.split()[:2]))], [alias])
        failing = routes.Filing(Route(failing=True), file, unfile)
        assert (await failing.take(first)).ok is False
        assert (failing.filed, unfiled) == ([alias] if not now else [], [alias] if now else [])
        unfiled.clear()
    for target in (
        SimpleNamespace(first_use=False, known_hosts=scratch, identity=alias),
        SimpleNamespace(first_use=True, known_hosts=tmp_path / "none", identity=alias),
    ):
        route = Route()
        unasked = routes.Filing(route, file, unfile)
        assert (await unasked.take(target)).ok is False and (route.taken, unasked.filed) == (1, [])


def _signed(port: int, alias: str, key: Path, known: Path, agent: Path, *, first: bool = False) -> tuple[int, str]:
    """ssh to the sshd at port as this account, signing with the key whose public half is key through the agent at
    agent alone, the host checked under alias in known (taken there at a first use): its exit and what it said."""
    argv = [SSH, "-F", "none", "-i", str(key), "-p", str(port)]
    for option in (
        "IdentitiesOnly=yes",
        f"HostKeyAlias={alias}",
        f"UserKnownHostsFile={known}",
        "GlobalKnownHostsFile=/dev/null",
        f"StrictHostKeyChecking={'accept-new' if first else 'yes'}",
        "UpdateHostKeys=no",
        "BatchMode=yes",
        "PasswordAuthentication=no",
        "KbdInteractiveAuthentication=no",
        "ConnectTimeout=10",
    ):
        argv += ["-o", option]
    environ = {"SSH_AUTH_SOCK": str(agent), "PATH": SYSTEM, "HOME": str(key.parent)}
    argv += [f"{pwd.getpwuid(ME).pw_name}@127.0.0.1", "true"]
    done = subprocess.run(argv, env=environ, capture_output=True, text=True, timeout=60, check=False)
    return done.returncode, done.stderr


@OPENSSH
@pytest.mark.anyio
async def test_a_build_vm_s_key_taken_at_first_use_is_filed_and_its_login_signed_through_the_relay(
    tmp_path: Path, short: Path, agent: Path
) -> None:
    """Review 494's #2, end to end but the engine's route: the build job's route (routes.Filing) tries its build VM's
    first login, which the relay cannot sign while its key is filed nowhere, files the key ssh took into the run's
    scratch file through the key holder's host.file, which gives the agent the fleet key for it, and logs in again with
    one signature, its line naming the build's grant and the VM's host key; the build ended, its VM is taken out again
    and the agent emptied (review 623's M3)."""
    from claude_vm.control.job import images
    from claude_vm.engine import routes

    folder = tmp_path / "ssh"
    folder.mkdir(mode=0o700)
    public, host = _key(folder, "fleet"), _key(folder, "host")
    fleet = (folder / "fleet").read_text()
    (folder / "fleet").unlink()
    keys = tmp_path / "keys"
    holder = Holder({ME: Role.JOB}, keys, group=lambda pid: _group("job-1"), agent=Agent(keys / "known_hosts", agent))
    holder.store = store.Store.create(keys, {})
    holder.store.put(store.FLEET_KEY, Secret(fleet))
    grant = await _redeemed(holder, "job-1", names.BUILD_IMAGES)
    assert grant.peer is not None and await holder.started() is True and _listed(agent) == []
    alias, scratch = _alias(), folder / "known_hosts-first"
    scratch.write_text("")
    taken: list[tuple[int, str]] = []

    class Route:
        async def take(self, target: object, alone: bool = False) -> object:
            done = await asyncio.to_thread(_signed, port, alias, folder / "fleet.pub", scratch, path, first=True)
            taken.append(done)
            return type("Master", (), {"ok": done[0] == 0, "said": done[1]})()

    async def file(identity: str, key: str) -> bool:
        assert grant.peer is not None
        said = await _ok(holder, grant.peer, "host.file", host=identity, key=key)
        return said["filed"] is True

    async def unfile(identity: str) -> bool:
        assert grant.peer is not None
        return (await _ok(holder, grant.peer, "host.unfile", host=identity))["unfiled"] is True

    target = type("Target", (), {"first_use": True, "known_hosts": scratch, "identity": alias})()
    filing = routes.Filing(Route(), file, unfile)
    with _sshd(folder, pwd.getpwuid(ME).pw_name, public) as port:
        async with _serving(Relay(holder, agent), short) as path:
            master = await filing.take(target)
    assert master.ok is True and [code for code, _ in taken] == [255, 0], taken
    assert (keys / "known_hosts").read_text() == _filed(alias, host) and filing.filed == [alias]
    assert _listed(agent) == [relay.fingerprint(base64.b64decode(public.split()[1]))]
    await images._unfiled(cast("Any", SimpleNamespace(unfile=unfile)), "lab", filing.filed)
    assert (keys / "known_hosts").read_text() == "" and _listed(agent) == []
    named = relay.fingerprint(base64.b64decode(host.split()[1]))
    lines = [line for line in _log(holder) if line["verb"] in ("host.file", "agent.sign", "host.unfile")]
    assert [(line["verb"], line["grant"], line.get("host") or line["name"]) for line in lines] == [
        ("host.file", grant.digest, alias),
        ("agent.sign", grant.digest, named),
        ("host.unfile", grant.digest, alias),
    ]


@OPENSSH
@pytest.mark.anyio
async def test_the_fleet_key_is_refused_at_the_hop_and_the_hop_s_key_at_a_vm(
    tmp_path: Path, short: Path, agent: Path
) -> None:
    """L46b, on review 516: the host's sshd and a VM's each take both the fleet key and the hop's; the fleet key, held
    to the host keys filed, signs at the VM alone, never at the host, whose host key is never filed (and whose account
    never takes it: §16.11, review 623's M2); the hop's key, in the read job's own agent held to the hop's host key as
    the job adds it (status_read.hop_words), signs at the host alone."""
    from claude_vm.control.job import status_read

    ssh, at, vm = tmp_path / "ssh", tmp_path / "host", tmp_path / "vm"
    for each in (ssh, at, vm):
        each.mkdir(mode=0o700)
    fleet_public, hop_public = _key(ssh, "fleet"), _key(ssh, "hop")
    host_key, vm_key = _key(at, "host"), _key(vm, "host")
    alias, keys = _alias(), tmp_path / "keys"
    holder = Holder({ME: Role.JOB}, keys, group=lambda pid: _group("job-1"), agent=Agent(keys / "known_hosts", agent))
    holder.store = store.Store.create(keys, {})
    (keys / "known_hosts").write_text(_filed(alias, vm_key))
    holder.store.put(store.FLEET_KEY, Secret((ssh / "fleet").read_text()))
    await _redeemed(holder, "job-1", names.BUILD_IMAGES)
    assert await holder.started() is True
    (ssh / "trusted").write_text(_filed("pve", host_key) + _filed(alias, vm_key))
    hops = ssh / "hops"
    hops.write_text(f"{status_read.HOP_LABEL.format(0)} {' '.join(host_key.split()[:2])}\n")
    own = short / "own"
    started = subprocess.Popen([AGENT, "-D", "-a", str(own)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    account = pwd.getpwuid(ME).pw_name
    try:
        for _ in range(500):
            if own.exists():
                break
            time.sleep(0.02)
        Agent(hops, own)._add(status_read.hop_words(1, str(hops)), Secret((ssh / "hop").read_text()))
        both = f"{fleet_public}\n{hop_public}"
        with _sshd(at, account, both) as hop_port, _sshd(vm, account, both) as vm_port:
            async with _serving(Relay(holder, agent), short) as relayed:

                def signed(port: int, name: str, key: str, through: Path) -> int:
                    return _signed(port, name, ssh / f"{key}.pub", ssh / "trusted", through)[0]

                at_vm, at_hop = (vm_port, alias), (hop_port, "pve")
                fleet = [await asyncio.to_thread(signed, *each, "fleet", relayed) for each in (at_vm, at_hop)]
                hop = [await asyncio.to_thread(signed, *each, "hop", own) for each in (at_hop, at_vm)]
    finally:
        started.terminate()
        started.wait(10)
    assert (fleet, hop) == ([0, 255], [0, 255])
