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
import json
import os
import pwd
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest

from claude_vm.control import names
from claude_vm.control.keys import relay, service, store
from claude_vm.control.keys.relay import Agent, Relay
from claude_vm.control.keys.service import Allowed, Holder, Peer
from claude_vm.control.names import Role
from claude_vm.control.service import api
from claude_vm.secret import Secret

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


def _message(kind: int, *strings: bytes, tail: bytes = b"") -> bytes:
    body = bytes([kind]) + b"".join(len(each).to_bytes(4, "big") + each for each in strings) + tail
    return len(body).to_bytes(4, "big") + body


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


async def _redeemed(holder: Holder, job_id: str = "job-1", kind: str = DEPLOY) -> service.Grant:
    """A grant of kind opened for job_id's unit and redeemed from it, in this process."""
    opened = await _ok(holder, SERVICE, "grant.open", job_id=job_id, kind=kind, target="lab", unit=_unit(job_id))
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
    the job's ssh logs in with one signature, its line naming the job's unit and grant and the key's fingerprint."""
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
                argv = [SSH, "-F", "none", "-i", str(folder / "fleet.pub"), "-p", str(port)]
                for option in (
                    "IdentitiesOnly=yes",
                    f"HostKeyAlias={second}",
                    f"UserKnownHostsFile={folder / 'trusted'}",
                    "GlobalKnownHostsFile=/dev/null",
                    "StrictHostKeyChecking=yes",
                    "BatchMode=yes",
                    "PasswordAuthentication=no",
                    "KbdInteractiveAuthentication=no",
                    "ConnectTimeout=10",
                ):
                    argv += ["-o", option]
                environ = {"SSH_AUTH_SOCK": str(path), "PATH": SYSTEM, "HOME": str(folder)}
                argv += [f"{account}@127.0.0.1", "true"]
                return subprocess.run(argv, env=environ, capture_output=True, timeout=60, check=False).returncode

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
    assert [(line["unit"], line["grant"], line["job_id"], line["key"], line["answer"]) for line in signed] == [
        (_unit("job-1"), grant.digest, "job-1", relay.fingerprint(blob), 14)
    ]
    assert fleet.strip() not in (holder.folder / service.LOG).read_text()


@OPENSSH
@pytest.mark.anyio
async def test_only_three_kinds_are_forwarded_and_the_agent_keeps_its_key_unlocked(
    tmp_path: Path, short: Path, agent: Path
) -> None:
    """c05 of X13: an add, a remove, a remove-all, a lock and every other type is answered with failure and a line, and
    after them the agent still lists its key; a sign request is forwarded and its line written whatever the agent
    answers (a key held to hosts signs on no unbound connection); a frame past the cap ends the connection."""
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
        await writer.drain()
        assert [(await _answer(reader))[0] for _ in range(2)] == [5, 5]
        writer.write((relay.MOST + 1).to_bytes(4, "big"))
        await writer.drain()
        assert await asyncio.wait_for(reader.read(), 10) == b""
        writer.close()
    assert len(held) == 1 and _listed(agent) == held
    lines = _log(holder)
    refused = [line for line in lines if line.get("refused") == "type"]
    assert sorted(line["type"] for line in refused) == others
    assert {(line["grant"], line["unit"]) for line in refused} == {(grant.digest, _unit("job-1"))}
    assert [(line["verb"], line["answer"]) for line in lines if line["verb"] in ("agent.sign", "agent.extension")] == [
        ("agent.sign", 5),
        ("agent.extension", 5),
    ]
    assert [line["key"] for line in lines if line["verb"] == "agent.sign"] == [relay.fingerprint(blob)]
    assert lines[-1]["refused"] == "frame"


@pytest.mark.anyio
async def test_the_relay_forwards_nothing_but_to_a_job_s_own_unit_holding_a_grant_that_may_sign(
    tmp_path: Path, short: Path
) -> None:
    """c06 of X13, with the grant: another account, a job outside any unit or in a unit that is no job's, and a job
    whose unit holds no redeemed grant, or one of a kind that may not sign (the status read job's, whose probe key is
    its own), is forwarded nothing. The agent's socket here is none, so a forward would end the connection; a caller
    refused at its accept is closed with its message unread, which the kernel says as a reset."""
    holder = _holder(tmp_path / "keys")
    await _redeemed(holder, "job-2")
    await _redeemed(holder, "job-3", names.READ_STATUS)
    callers = {
        "service": (Role.SERVICE, _group("job-1"), "account"),
        "none": (None, _group("job-1"), "account"),
        "outside": (Role.JOB, None, "unit"),
        "user manager": (Role.JOB, f"/user.slice/user-1.slice/user@1.service/{_unit('job-1')}", "unit"),
        "no grant": (Role.JOB, _group("job-1"), "grant"),
        "status read": (Role.JOB, _group("job-3"), "grant"),
    }
    said = {}
    async with _serving(Relay(holder, short / "none"), short) as path:
        for name, (role, group, _) in callers.items():
            holder.accounts = {ME: role} if role is not None else {}
            holder.group = lambda pid, group=group: group
            reader, writer = await asyncio.open_unix_connection(str(path))
            writer.write(_message(relay.IDENTITIES))
            await writer.drain()
            try:
                said[name] = await asyncio.wait_for(reader.read(len(relay.FAILURE)), 10)
            except ConnectionResetError:
                said[name] = b""
            writer.close()
    gone, failed = b"", relay.FAILURE
    assert said == {name: gone if why != "grant" else failed for name, (_, _, why) in callers.items()}
    assert [line["refused"] for line in _log(holder) if line["verb"] == relay.REFUSED] == [
        why for _, _, why in callers.values()
    ]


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
    hosts, the key held once; a lock empties the agent (ssh-add -D, which SIGUSR1 is not on 9.6)."""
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
    assert await _ok(holder, SERVICE, "secret.put", name=store.FLEET_KEY, value=fleet) == {"version": 1}
    await asyncio.to_thread(Agent(known, agent).load, Secret(fleet))
    key = relay.fingerprint(base64.b64decode(public.split()[1]))
    assert _listed(agent) == [key]
    assert await holder.started() is True and _listed(agent) == []
    assert await _ok(holder, SERVICE, "unlock", slot=store.PASSPHRASE, secret=PASSPHRASE) == {"sealed": False}
    assert _listed(agent) == [key]
    with known.open("a") as more:
        more.write(_filed(_alias(), host))
    assert await _ok(holder, SERVICE, "agent.load") == {} and _listed(agent) == [key]
    assert await _ok(holder, SERVICE, "lock") == {"sealed": True} and _listed(agent) == []
    assert _code(await _call(holder, SERVICE, "agent.load")) == "store.sealed"
    assert await holder.started() is True and _listed(agent) == []


@pytest.mark.anyio
async def test_a_lock_whose_agent_is_not_emptied_says_so_and_seals_the_store(tmp_path: Path, short: Path) -> None:
    """The store seals whatever the agent does; a lock that could not empty the agent says the key may still be held,
    and an unlock or an agent.load whose agent did not take the key gives it to fault and says so."""
    faults: list[tuple[str, str]] = []
    holder = _holder(tmp_path / "keys", agent=Agent(short / "known", short / "none"))
    holder.fault = lambda method, error: faults.append((method, type(error).__name__))
    assert _code(await _call(holder, SERVICE, "agent.load")) == "agent.unloaded"
    assert _code(await _call(holder, SERVICE, "lock")) == "agent.kept"
    assert holder.store is not None and holder.store.sealed
    assert faults == [("agent.load", "Unloaded"), ("lock", "Unloaded")]


def test_the_key_goes_on_ssh_add_s_standard_input_never_in_its_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """K-5 of X13: ssh-add -q - takes the key on its standard input with no terminal, in a session of its own, on
    both releases, so no file of the key is written and it is in no command's words; no key or no host filed is -D."""
    given: list[tuple[list[str], dict[str, object]]] = []

    def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        given.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", run)
    first, second = _alias(), _alias()
    known = tmp_path / "known_hosts"
    known.write_text(f"{first},{second} ssh-ed25519 AAAA\n")
    key = f"-----BEGIN {store.ARMOR}\nbDExY2FubmVk\n-----END {store.ARMOR}\n"
    loaded = Agent(known, tmp_path / "agent.sock")
    assert loaded.load(Secret(key)) == (first, second)
    assert loaded.load(None) == ()
    known.write_text("")
    assert loaded.load(Secret(key)) == ()
    argv, kwargs = given[0]
    assert argv == ["ssh-add", "-q", "-h", first, "-h", second, "-H", str(known), "-"]
    assert kwargs["input"] == key.encode() and kwargs["start_new_session"] is True and "stdin" not in kwargs
    environ = {"SSH_AUTH_SOCK": str(tmp_path / "agent.sock"), "SSH_ASKPASS_REQUIRE": "never", "PATH": relay.PATH}
    assert kwargs["env"] == environ
    assert [(each[0], each[1]["input"]) for each in given[1:]] == [(["ssh-add", "-q", "-D"], b"")] * 2


def test_the_hosts_filed_are_each_identity_named_in_the_known_hosts_file_once(tmp_path: Path) -> None:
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
    known.write_bytes(b"#" * (relay.KNOWN_HOSTS_MOST + 1))
    with pytest.raises(relay.Unloaded):
        relay.filed(known)
    with pytest.raises(relay.Unloaded):
        relay.filed(tmp_path)
