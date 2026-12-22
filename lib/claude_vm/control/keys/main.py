"""The key holder's entry: one process that takes its socket and the relay's from systemd by name, opens the store by
the machine slot or the identity systemd kept, gives the agent the fleet key or empties it, and serves both until
SIGTERM (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import os
import socket
import sys
from collections.abc import Mapping, Sequence
from typing import Final

from claude_vm.control import names
from claude_vm.control.keys import slots
from claude_vm.text import one_line

KEYS: Final = names.KEYS_SOCKET_UNIT
AGENT: Final = names.AGENT_SOCKET_UNIT


class Refused(Exception):
    """The key holder cannot start as it was started; its message says why, in its own words."""


def take(environ: Mapping[str, str], pid: int, first: int = slots.FDS_START) -> dict[str, socket.socket]:
    """The two sockets systemd handed this process by their socket units' names (LISTEN_PID, LISTEN_FDS,
    LISTEN_FDNAMES), the descriptor store's identity beside them left to slots.stored; Refused, each descriptor left as
    it was, for any other set."""
    named = environ.get("LISTEN_FDNAMES", "").split(":")
    if environ.get("LISTEN_PID") != str(pid) or environ.get("LISTEN_FDS") != str(len(named)):
        raise Refused("systemd handed the key holder no sockets.")
    if sorted(name for name in named if name != slots.FDNAME) != sorted((KEYS, AGENT)):
        raise Refused(f"systemd hands the key holder {KEYS} and {AGENT}, and nothing else.")
    taken: dict[str, socket.socket] = {}
    for offset, name in enumerate(named):
        if name == slots.FDNAME:
            continue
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


def _fault(method: str, error: BaseException) -> None:
    print(f"{names.KEYS}: {method}: {type(error).__name__}", file=sys.stderr)


async def run(sockets: Mapping[str, socket.socket], environ: Mapping[str, str]) -> None:
    """The key holder over its state directory, the store opened with no person where it can be, the agent given the
    fleet key or emptied, both sockets served until SIGTERM or SIGINT; READY=1 once both listen."""
    import asyncio
    import signal

    from claude_vm.control.job.main import notify
    from claude_vm.control.keys import relay, store
    from claude_vm.control.keys.service import METHODS, Holder
    from claude_vm.control.service import admission

    try:
        roles = admission.accounts(roles=tuple(METHODS))
    except (KeyError, ValueError) as error:
        raise Refused(f"The key holder's accounts are not as the controller's role makes them: {error}") from None
    try:
        credentials = environ.get("CREDENTIALS_DIRECTORY")
        holder = Holder(roles, fault=_fault, keep=slots.keeper(environ), agent=relay.Agent(), credentials=credentials)
        slots.opened(holder, credentials, slots.stored(environ))
    except (store.Unreadable, OSError) as error:
        raise Refused(f"The key holder's store cannot be used: {type(error).__name__}") from None
    await holder.started()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for number in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(number, stop.set)
    servers = [await holder.serve(sockets[KEYS]), await relay.Relay(holder).serve(sockets[AGENT])]
    try:
        notify("READY=1", environ)
        await stop.wait()
        notify("STOPPING=1", environ)
    finally:
        for server in servers:
            server.close()
            server.close_clients()
        for server in servers:
            await server.wait_closed()


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] = os.environ) -> int:
    """The unit's main process, taking no word; 1, said on standard error, where it cannot start."""
    import asyncio

    try:
        if list(sys.argv[1:] if argv is None else argv):
            raise Refused("The key holder takes no word.")
        asyncio.run(run(take(environ, os.getpid()), environ))
    except Refused as refused:
        print(f"{names.KEYS}: {one_line(str(refused), None)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
