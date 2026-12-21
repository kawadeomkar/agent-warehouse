"""control --on <machine> (card L20c, §16.11): the controller on another always-on machine, refused by name where that
machine is a member of the fleet or its Proxmox host; and what a plan of control's says plainly of a controller (N-23
section 13's points 10, 21 and 23). The installer on such a machine is not built: a machine no refusal names is refused
as UNBUILT, nothing asked or changed."""

from __future__ import annotations

import os
import socket
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Final

from ..schema.words import EXITS
from ..text import one_line

if TYPE_CHECKING:
    from ..fleet.paths import Home

PROXMOX: Final = ("address", "gateway", "nameserver", "name", "no_tpm", "replan", "rebuild")
ALONE: Final = "error: --on takes none of {flags}, which make a control VM on a Proxmox host: nothing was asked"
MEMBER: Final = (
    "error: {machine} is {how} the fleet's machine {name} in machines.yml: a controller goes on a machine that is no"
    " member of the fleet it drives, so nothing was asked"
)
HOST: Final = (
    "error: {machine} is {how} the fleet's Proxmox host {host}: a controller there is a control VM of its own (control"
    " --address), never the host itself, so nothing was asked"
)
HERE: Final = (
    "error: {machine} names this computer: a controller goes on another machine that is always on, so nothing was asked"
)
UNBUILT: Final = (
    "error: control --on installs no controller yet: the installer on a machine of your own is not built (card L20g);"
    " nothing was asked or changed"
)
SECOND: Final = (
    "  Never start a second copy of the controller beside one that runs, from a backup or another control VM on"
    " Proxmox: no marker tells two copies apart, so each machine would have two drivers. A lost control VM is rebuilt"
    " from its export (control --rebuild) once it is stopped."
)
PERSON: Final = (
    '  "Only a person" means a person at a terminal: what is asked at a terminal (a typed name, a yes, and an approval'
    " under approvals_cli: typed:) an agent with a shell and a pseudo-terminal can type too; a passkey it cannot give,"
    " and the MCP tool never types."
)
WEAKER: Final = (
    "  The adopted machines {names} are held by their markers, which their own root can write: a root that writes"
    " this fleet's fields gets the machine changed with no yes, and a marker rolled back lets a computer that never"
    " learnt of the controller in."
)
UNREACHED: Final = (
    "  At the last step each is handed over: the controller scans its host key at the address it will use and proves"
    " a login with the fleet key, your key adds the controller's line, and this computer writes its marker; one not"
    " reached stays on the hand-over's list, and this run again goes on from it. Until each is handed over, a computer"
    " of the fleet's that never learnt of the controller still changes it, and nothing it holds can tell it so: its"
    " record is brought up by the fleet's folder copied from a computer that has it, or by an init there that reads"
    " the pool's mark, which copies it in."
)
LOOPBACK: Final = ("localhost", "localhost.localdomain")


def said_plainly(adopted: Sequence[str] = (), rebuilding: bool = False) -> list[str]:
    """What a plan of control's says plainly: the second copy (point 21, left to a rebuild's own words where
    rebuilding), the person (point 23) and, where the fleet has adopted machines, what is weaker on them (point 10)."""
    names = ", ".join(adopted)
    return [*(() if rebuilding else (SECOND,)), PERSON, *((WEAKER.format(names=names), UNREACHED) if adopted else ())]


def _bare(name: str) -> str:
    return name.casefold().removesuffix(".")


def here(given: str) -> bool:
    """Whether given, bare, names this computer: LOOPBACK, a loopback or unspecified IPv4 address in any form the
    resolver takes (127.1 too), or this computer's own host name, whole or its first label."""
    try:
        packed = socket.inet_aton(given)
    except OSError:
        packed = b""
    own = _bare(socket.gethostname())
    return given in LOOPBACK or packed[:1] == b"\x7f" or packed == bytes(4) or given in (own, own.partition(".")[0])


def refusal(home: Home, machine: str) -> str:
    """Why machine may not take the controller, by name: this computer (here), a machine machines.yml lists (its name
    or address) or a Proxmox host of the fleet's (its folder's name or address); "" where none names it. The fleet's
    files' Refused where they cannot be read."""
    from ..fleet import hosts, machines

    given = _bare(machine)
    if here(given):
        return HERE.format(machine=machine)
    layout = hosts.Layout(home)
    for each in layout.every():
        for how, value in (("the name of", each.name), ("the address of", each.address)):
            if value and _bare(value) == given:
                return HOST.format(machine=machine, how=how, host=each.name)
    for listed in machines.load(home, vms=()):
        for how, value in (("the name of", listed.name), ("the address of", listed.address)):
            if _bare(value) == given:
                return MEMBER.format(machine=machine, how=how, name=listed.name)
    return ""


def control(values: Mapping[str, object], environ: Mapping[str, str], root: os.PathLike[str]) -> int:
    """control --on's handler: refused where a control VM's option is given with it, where the fleet's files cannot be
    read, or where refusal names the machine; else UNBUILT. The exit status, refused."""
    import sys

    from ..fleet import hosts, machines, paths

    given = [f"--{each.replace('_', '-')}" for each in PROXMOX if values.get(each) not in (None, False, "")]
    if given:
        sentence = ALONE.format(flags=" and ".join(given))
    else:
        try:
            home = paths.home(root, environ)
            sentence = refusal(home, str(values["on"])) or UNBUILT
        except (paths.Refused, hosts.Refused, machines.Refused) as error:
            sentence = f"error: {one_line(str(error), None).removeprefix('error: ')}: nothing was asked"
    print(sentence, file=sys.stderr)
    return EXITS["refused"]
