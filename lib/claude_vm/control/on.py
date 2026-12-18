"""control --on <machine> (card L20c, §16.11): the controller on another always-on machine, refused by name where that
machine is a member of the fleet or its Proxmox host; and what a plan of control's says plainly of a controller (N-23
section 13's points 10, 21 and 23). The installer on such a machine is not built: a machine no refusal names is refused
as UNBUILT, nothing asked or changed."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Final

from ..schema.words import EXITS
from ..text import one_line

if TYPE_CHECKING:
    from ..fleet.paths import Home

PROXMOX: Final = ("address", "gateway", "nameserver", "name", "no_tpm")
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
    "error: control --on installs no controller yet: the installer on a machine of your own, and the controller's"
    " scan and proof of each adopted machine, are not built (cards L20g and L20f); nothing was asked or changed"
)
SECOND: Final = (
    "  Never start a second copy of the controller, from a backup or another control VM on Proxmox: no marker tells"
    " two copies apart, so each machine would have two drivers. A dead controller's way out is its take-over alone."
)
PERSON: Final = (
    '  "Only a person" means a person at a terminal: what the controller asks a person for, an agent with a shell and'
    " a pseudo-terminal can type too. The MCP tool never can."
)
WEAKER: Final = (
    "  The adopted machines {names} are held by their markers, which their own root can write: a root that writes"
    " this fleet's fields gets the machine changed with no yes, and a marker rolled back lets a computer that never"
    " learnt of the controller in."
)
UNREACHED: Final = (
    "  Until each is handed over, a computer that never learnt of the controller still changes it: run control again"
    " on every computer of the fleet's."
)


def said_plainly(adopted: Sequence[str] = ()) -> list[str]:
    """What a plan of control's says plainly: the second copy and the person (points 21 and 23) and, where the fleet
    has adopted machines, what is weaker on them (point 10)."""
    names = ", ".join(adopted)
    return [SECOND, PERSON, *((WEAKER.format(names=names), UNREACHED) if adopted else ())]


def _bare(name: str) -> str:
    return name.casefold().removesuffix(".")


def refusal(home: Home, machine: str) -> str:
    """Why machine may not take the controller, by name: this computer, a machine machines.yml lists (its name or
    address) or a Proxmox host of the fleet's (its folder's name or address); "" where none names it. The fleet's
    files' Refused where they cannot be read."""
    from ..fleet import hosts, machines

    given = _bare(machine)
    if given in ("localhost", "127.0.0.1", "::1"):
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
