"""The key holder's second listener, in front of OpenSSH's agent: a job's connection, from its own unit while the store
is unsealed and the unit holds a grant whose kind may sign, has request identities, sign request and two extensions
forwarded and anything else answered with failure, each signature a release log line naming the unit and the host; a
VM's host key filed once under its identity, never replaced, and taken out with it; the agent given the fleet key on
ssh-add's standard input, one -h for each host so filed, or emptied (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import base64
import hashlib
import os
import socket
import stat
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, cast

from claude_vm.control import names
from claude_vm.control.keys import service
from claude_vm.control.names import Role
from claude_vm.secret import Secret

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.keys.service import Grant, Holder

IDENTITIES: Final = 11
SIGN: Final = 13
EXTENSION: Final = 27
FORWARDED: Final[Mapping[int, str | None]] = MappingProxyType(
    {IDENTITIES: None, SIGN: "agent.sign", EXTENSION: "agent.extension"}
)
EXTENSIONS: Final = frozenset({b"session-bind@openssh.com", b"query"})
USERAUTH_REQUEST: Final = 50
HOSTBOUND: Final = b"publickey-hostbound-v00@openssh.com"
REFUSED: Final = "agent"
FAILURE: Final = b"\x00\x00\x00\x01\x05"
LENGTH: Final = 4
MOST: Final = 256 * 1024
ADD: Final = ("ssh-add",)
PATH: Final = "/usr/bin:/bin"
WAIT: Final = 30
NONE_HELD: Final = 1
KNOWN_HOSTS: Final = Path(names.KEYS_STATE) / "known_hosts"
KNOWN_HOSTS_MOST: Final = 1 << 20
MAGIC: Final = b"openssh-key-v1\x00"


class Differs(Exception):
    """Another key is filed for the host: the sentence names the host alone."""


class Elsewhere(Exception):
    """The key is filed for another host: the sentence names the host given alone."""


class Unloaded(OSError):
    """ssh-add did not do what it was asked, or the known-hosts file could not be read: the sentence names no value."""


def _read(path: Path) -> bytes:
    """The known-hosts file at path, a regular file of the key holder's or root's read without blocking or following a
    link: b"" where there is none."""
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return b""
    except OSError as error:
        raise Unloaded(f"the known-hosts file cannot be read: {error.strerror}") from None
    try:
        held = os.fstat(handle)
        owned = stat.S_ISREG(held.st_mode) and held.st_uid in (os.geteuid(), 0)
        data = os.read(handle, KNOWN_HOSTS_MOST + 1) if owned else b""
    except OSError as error:
        raise Unloaded(f"the known-hosts file cannot be read: {error.strerror}") from None
    finally:
        os.close(handle)
    if not owned:
        raise Unloaded("the known-hosts file is no regular file of the key holder's or root's")
    if len(data) > KNOWN_HOSTS_MOST:
        raise Unloaded(f"the known-hosts file is over {KNOWN_HOSTS_MOST} bytes")
    return data


def filed(path: Path) -> tuple[str, ...]:
    """The hosts filed in the known-hosts file at path (_read), each by its identity (a VM's or a listed machine's,
    runner.is_identity), in order and once; none where there is no file. A marker's line is no host's."""
    return _filed(_read(path))


def known(path: Path) -> tuple[str, ...]:
    """Each host filed in the known-hosts file at path (filed) with the one key filed under it, "<identity> <type>
    <base64>", in order: the lines a status read checks a machine's host key against (card L66)."""
    from claude_vm.ssh import hostkeys

    data = _read(path)
    found = ((host, hostkeys.keys_in(data, host)) for host in _filed(data))
    return tuple(f"{host} {keys[0].text}" for host, keys in found if len(keys) == 1)


def _filed(data: bytes) -> tuple[str, ...]:
    found: dict[str, None] = {}
    for line in data.decode(errors="replace").splitlines():
        fields = line.split(maxsplit=1)
        if fields and not fields[0].startswith(("#", "@")):
            found |= {host: None for host in fields[0].split(",") if _identity(host)}
    return tuple(found)


def file(path: Path, host: str, key: str) -> bool:
    """key, one public host key's line, filed under host, a VM's identity or a listed machine's (card L20f), at the end
    of the known-hosts file at path (_read), made 0600 where there is none: True where its line was added, False where
    that key is filed already. Differs where another key is filed for host, Elsewhere where key is for another, nothing
    written; ValueError for a host or key of no such form (which keeps a host's name out, not the fleet key: §16.11),
    Unloaded where the file would pass KNOWN_HOSTS_MOST."""
    from claude_vm.ssh import hostkeys

    if not _identity(host):
        raise ValueError("a host is filed by a machine's identity alone")
    given = hostkeys.parse(key)
    data = _read(path)
    kept = hostkeys.keys_in(data, host)
    if kept:
        if kept != (given,):
            raise Differs(host)
        return False
    if any(given in hostkeys.keys_in(data, other) for other in _filed(data)):
        raise Elsewhere(host)
    added = (b"\n" if data and not data.endswith(b"\n") else b"") + f"{host} {given.text}\n".encode()
    if len(data) + len(added) > KNOWN_HOSTS_MOST:
        raise Unloaded(f"the known-hosts file would be over {KNOWN_HOSTS_MOST} bytes")
    handle = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        while added:
            added = added[os.write(handle, added) :]
        os.fsync(handle)
    finally:
        os.close(handle)
    return True


def filed_keys(path: Path) -> dict[str, str]:
    """Each VM's identity (runner.is_vm) the known-hosts file at path (_read) files one key under, with that key,
    "<type> <base64>", in the identities' order: the public host keys a controller's export carries (fleet/export.py's
    VM_HOST_KEYS), an adopted machine's listed identity left out (card L99)."""
    from claude_vm.ssh import hostkeys, runner

    data = _read(path)
    found = {host: hostkeys.keys_in(data, host) for host in sorted(_filed(data)) if runner.is_vm(host)}
    return {host: keys[0].text for host, keys in found.items() if len(keys) == 1}


def kept(path: Path, host: str) -> str | None:
    """The key filed under host, a VM's identity or a listed machine's, in the known-hosts file at path (_read),
    "<type> <base64>": None where none is. ValueError for a host of no such form."""
    from claude_vm.ssh import hostkeys

    if not _identity(host):
        raise ValueError("a host is filed by a machine's identity alone")
    found = hostkeys.keys_in(_read(path), host)
    return found[0].text if len(found) == 1 else None


def _identity(host: str) -> bool:
    """Whether host is a VM's identity or a listed machine's (runner.is_identity), never a host's name or address."""
    from claude_vm.ssh import runner

    return runner.is_identity(host)


def unfile(path: Path, host: str) -> bool:
    """host, a VM's identity or a listed machine's (card L44), taken out of the known-hosts file at path (_read), the
    file written whole in its place at 0600: whether it was filed. ValueError for a host of neither form."""
    import tempfile

    if not _identity(host):
        raise ValueError("a host is taken out by a VM's identity or a listed machine's alone")
    named, found = host.encode(), False
    kept: list[bytes] = []
    for line in _read(path).splitlines(keepends=True):
        fields = line.split(maxsplit=1)
        names: list[bytes] = [] if len(fields) < 2 or fields[0].startswith((b"#", b"@")) else fields[0].split(b",")
        found |= named in names
        if named not in names:
            kept.append(line)
        elif len(names) > 1:
            kept.append(b",".join(name for name in names if name != named) + b" " + fields[1])
    if not found:
        return False
    handle, scratch = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(b"".join(kept))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(scratch, path)
    except BaseException:
        Path(scratch).unlink(missing_ok=True)
        raise
    return True


def words(hosts: Sequence[str], known_hosts: Path) -> list[str]:
    """ssh-add's words for a key on its standard input, held to hosts, whose keys known_hosts files."""
    return ["-q", *(word for host in hosts for word in ("-h", host)), "-H", str(known_hosts), "-"]


@dataclass(frozen=True)
class Agent:
    """OpenSSH's agent at socket, given the fleet key for the hosts filed in known_hosts, or emptied."""

    known_hosts: Path = KNOWN_HOSTS
    socket: Path = Path(names.SSH_AGENT_SOCKET)

    def load(self, key: Secret | None) -> tuple[str, ...]:
        """key given to the agent for the hosts filed, a second load replacing the hosts the first gave and the agent
        emptied first where it holds another key; the agent emptied where key is None or no host is filed. The hosts;
        Unloaded where ssh-add fails."""
        hosts = () if key is None else filed(self.known_hosts)
        if key is None or not hosts:
            self._add(["-q", "-D"])
            return hosts
        if set(self._held()) - {_public(key)}:
            self._add(["-q", "-D"])
        self._add(words(hosts, self.known_hosts), key)
        return hosts

    def _held(self) -> set[str]:
        listed = self._add(["-L"]).decode(errors="replace").splitlines()
        return {fields[1] for line in listed if len(fields := line.split()) > 1}

    def _add(self, given: Sequence[str], key: Secret | None = None) -> bytes:
        import subprocess

        environ = {"SSH_AUTH_SOCK": str(self.socket), "SSH_ASKPASS_REQUIRE": "never", "PATH": PATH}
        try:
            done = subprocess.run(
                [*ADD, *given],
                input=b"" if key is None else key.reveal().encode(),
                env=environ,
                capture_output=True,
                timeout=WAIT,
                start_new_session=True,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise Unloaded(f"ssh-add did not run: {type(error).__name__}") from None
        if given == ["-L"] and done.returncode == NONE_HELD:
            return b""
        if done.returncode != 0:
            last = (done.stderr.decode(errors="replace").strip().splitlines() or [""])[-1]
            raise Unloaded(f"ssh-add ended with exit {done.returncode}: {last}")
        return done.stdout


def fingerprint(blob: bytes) -> str:
    """A public key's fingerprint as OpenSSH prints it, from its blob."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def _strings(data: bytes, at: int, count: int) -> tuple[list[bytes], int]:
    found: list[bytes] = []
    for _ in range(count):
        end = at + LENGTH + int.from_bytes(data[at : at + LENGTH], "big")
        if at + LENGTH > len(data) or end > len(data):
            raise ValueError("a string past the message's end")
        found.append(data[at + LENGTH : end])
        at = end
    return found, at


def _public(key: Secret) -> str | None:
    armored = [line for line in key.reveal().splitlines() if not line.startswith("-----")]
    try:
        data = base64.b64decode("".join(armored), validate=True)
        if not data.startswith(MAGIC):
            return None
        _, at = _strings(data, len(MAGIC), 3)
        (public,), _ = _strings(data, at + LENGTH, 1)
    except ValueError:
        return None
    return base64.b64encode(public).decode()


def _key(body: bytes) -> str | None:
    try:
        (blob,), _ = _strings(body, 1, 1)
    except ValueError:
        return None
    return fingerprint(blob)


def _host(body: bytes) -> str | None:
    try:
        (_, data), _ = _strings(body, 1, 2)
        _, at = _strings(data, 0, 1)
        if data[at : at + 1] != bytes([USERAUTH_REQUEST]):
            return None
        (_, _, method), at = _strings(data, at + 1, 3)
        (_, _, host), _ = _strings(data, at + 1, 3)
    except ValueError:
        return None
    return fingerprint(host) if method == HOSTBOUND else None


def _extension(body: bytes) -> bytes | None:
    try:
        (name,), _ = _strings(body, 1, 1)
    except ValueError:
        return None
    return name


class Relay:
    """holder's second listener in front of OpenSSH's agent at agent: one connection to the agent for each caller's,
    and one release-log line for each refused connection, its refused messages counted in it. Each connection's
    handler is held in handling until it ends."""

    def __init__(self, holder: Holder, agent: str | Path = names.SSH_AGENT_SOCKET) -> None:
        self.holder = holder
        self.agent = str(agent)
        self.handling: set[asyncio.Task[None]] = set()

    async def serve(self, sock: socket.socket) -> asyncio.Server:
        """Serves on sock, a listening Unix socket whose path is never removed."""
        import asyncio

        return await asyncio.start_unix_server(
            self._connected, sock=sock, backlog=socket.SOMAXCONN, cleanup_socket=False
        )

    def granted(self, unit: str) -> Grant | None:
        """The grant unit redeemed, where its kind may sign with the fleet key."""
        for grant in self.holder.grants.values():
            if grant.unit == unit and grant.peer is not None and grant.allowed.agent:
                return grant
        return None

    def refusal(self, unit: str, body: bytes) -> tuple[str | None, Grant | None]:
        """Why the message body from unit is answered with failure, None where it is forwarded; and unit's grant. A
        sealed store refuses before any grant is looked up."""
        held = self.holder.store
        if held is None or held.sealed:
            return "sealed", None
        grant = self.granted(unit)
        if grant is None:
            return "grant", None
        if body[0] not in FORWARDED:
            return "type", grant
        if body[0] == EXTENSION and _extension(body) not in EXTENSIONS:
            return "extension", grant
        return None, grant

    async def _connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        import asyncio

        handler = cast("asyncio.Task[None]", asyncio.current_task())
        self.handling.add(handler)  # §16.11
        agent: tuple[asyncio.StreamReader, asyncio.StreamWriter] | None = None
        unit: str | None = None
        named: Grant | None = None
        refused: dict[str, int] = {}
        types: set[int] = set()
        try:
            peer = self.holder.peer(writer.get_extra_info("socket"))
            unit = None if peer.group is None else peer.group.rsplit("/", 1)[-1]
            if unit is None or not (service.instance(unit) and service.in_jobs_slice(peer.group, unit)):
                why = "account" if peer.role is not Role.JOB else "unit"
                self.holder.log(None, REFUSED, refused=why, uid=peer.uid)
                return
            while True:
                head = await reader.readexactly(LENGTH)
                size = int.from_bytes(head, "big")
                if not 0 < size <= MOST:
                    refused["frame"] = 1
                    return
                body = await reader.readexactly(size)
                why, grant = self.refusal(unit, body)
                named = grant or named
                if why is not None:
                    refused[why] = refused.get(why, 0) + 1
                    if why == "type":
                        types.add(body[0])
                    writer.write(FAILURE)
                    await writer.drain()
                    continue
                if agent is None:
                    agent = await asyncio.open_unix_connection(self.agent)
                agent[1].write(head + body)
                await agent[1].drain()
                answer_head = await agent[0].readexactly(LENGTH)
                answer_size = int.from_bytes(answer_head, "big")
                if not 0 < answer_size <= MOST:
                    return
                answer = await agent[0].readexactly(answer_size)
                verb = FORWARDED[body[0]]
                if body[0] == SIGN:
                    self.holder.log(grant, verb, unit=unit, answer=answer[0], key=_key(body), host=_host(body))
                elif body[0] == EXTENSION:
                    name = (_extension(body) or b"").decode()
                    self.holder.log(grant, verb, unit=unit, answer=answer[0], extension=name)
                writer.write(answer_head + answer)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            return
        except Exception as error:
            self._fault(error)
        finally:
            try:
                if refused:
                    counted = ",".join(refused)
                    self.holder.log(named, REFUSED, refused=counted, unit=unit, messages=refused, types=sorted(types))
            except Exception as error:
                self._fault(error)
            writer.close()
            if agent is not None:
                agent[1].close()
            self.handling.discard(handler)

    def _fault(self, error: Exception) -> None:
        if self.holder.fault is not None:
            self.holder.fault(REFUSED, error)
