"""The key holder's second listener, in front of OpenSSH's agent: a job's connection, from its own unit while it holds a
grant whose kind may sign, has request identities, sign request and extension forwarded and anything else answered
with failure, each signature a line of the release log naming the unit; and the agent given the fleet key on ssh-add's
standard input, one -h for each host filed, or emptied (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import base64
import hashlib
import socket
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from claude_vm import checks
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
REFUSED: Final = "agent"
FAILURE: Final = b"\x00\x00\x00\x01\x05"
LENGTH: Final = 4
MOST: Final = 256 * 1024
EXTENSION_MOST: Final = 64
ADD: Final = ("ssh-add",)
PATH: Final = "/usr/bin:/bin"
WAIT: Final = 30
KNOWN_HOSTS_MOST: Final = 1 << 20


class Unloaded(OSError):
    """ssh-add did not do what it was asked, or the known-hosts file could not be read: the sentence names no value."""


def filed(path: Path) -> tuple[str, ...]:
    """The hosts filed in the known-hosts file at path, each by its identity (checks.HOST_KEY_ALIAS_RE), in order and
    once; none where there is no file. A marker's line is no host's."""
    try:
        with path.open("rb") as handle:
            data = handle.read(KNOWN_HOSTS_MOST + 1)
    except FileNotFoundError:
        return ()
    except OSError as error:
        raise Unloaded(f"the known-hosts file cannot be read: {error.strerror}") from None
    if len(data) > KNOWN_HOSTS_MOST:
        raise Unloaded(f"the known-hosts file is over {KNOWN_HOSTS_MOST} bytes")
    found: dict[str, None] = {}
    for line in data.decode(errors="replace").splitlines():
        fields = line.split(maxsplit=1)
        if fields and not fields[0].startswith(("#", "@")):
            found |= {host: None for host in fields[0].split(",") if checks.HOST_KEY_ALIAS_RE.fullmatch(host)}
    return tuple(found)


def words(hosts: Sequence[str], known_hosts: Path) -> list[str]:
    """ssh-add's words for a key on its standard input, held to hosts, whose keys known_hosts files."""
    return ["-q", *(word for host in hosts for word in ("-h", host)), "-H", str(known_hosts), "-"]


@dataclass(frozen=True)
class Agent:
    """OpenSSH's agent at socket, given the fleet key for the hosts filed in known_hosts, or emptied."""

    known_hosts: Path
    socket: Path = Path(names.SSH_AGENT_SOCKET)

    def load(self, key: Secret | None) -> tuple[str, ...]:
        """key given to the agent for the hosts filed, a second load replacing the hosts the first gave; the agent
        emptied where key is None or no host is filed. The hosts; Unloaded where ssh-add fails."""
        hosts = () if key is None else filed(self.known_hosts)
        if key is None or not hosts:
            self._add(["-q", "-D"])
        else:
            self._add(words(hosts, self.known_hosts), key)
        return hosts

    def _add(self, given: Sequence[str], key: Secret | None = None) -> None:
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
        if done.returncode != 0:
            last = (done.stderr.decode(errors="replace").strip().splitlines() or [""])[-1]
            raise Unloaded(f"ssh-add ended with exit {done.returncode}: {last}")


def fingerprint(blob: bytes) -> str:
    """A public key's fingerprint as OpenSSH prints it, from its blob."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def _string(body: bytes) -> bytes | None:
    size = int.from_bytes(body[1 : 1 + LENGTH], "big")
    return body[1 + LENGTH : 1 + LENGTH + size] if len(body) >= 1 + LENGTH + size else None


def _key(body: bytes) -> str | None:
    blob = _string(body)
    return None if blob is None else fingerprint(blob)


def _extension(body: bytes) -> str | None:
    name = _string(body)
    return None if name is None else name[:EXTENSION_MOST].decode("ascii", "replace")


class Relay:
    """holder's second listener in front of OpenSSH's agent at agent: one connection to the agent for each caller's."""

    def __init__(self, holder: Holder, agent: str | Path = names.SSH_AGENT_SOCKET) -> None:
        self.holder = holder
        self.agent = str(agent)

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

    async def _connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        import asyncio

        agent: tuple[asyncio.StreamReader, asyncio.StreamWriter] | None = None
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
                    self.holder.log(self.granted(unit), REFUSED, refused="frame", unit=unit)
                    return
                body = await reader.readexactly(size)
                grant = self.granted(unit)
                if grant is None or body[0] not in FORWARDED:
                    why = "grant" if grant is None else "type"
                    self.holder.log(grant, REFUSED, refused=why, unit=unit, type=body[0])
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
                    self.holder.log(grant, verb, unit=unit, answer=answer[0], key=_key(body))
                elif body[0] == EXTENSION:
                    self.holder.log(grant, verb, unit=unit, answer=answer[0], extension=_extension(body))
                writer.write(answer_head + answer)
                await writer.drain()
        except (asyncio.IncompleteReadError, OSError):
            return
        except Exception as error:
            if self.holder.fault is not None:
                self.holder.fault(REFUSED, error)
        finally:
            writer.close()
            if agent is not None:
                agent[1].close()
