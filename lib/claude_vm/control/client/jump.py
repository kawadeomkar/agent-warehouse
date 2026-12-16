"""The editor's road to a machine at a client: the machine's alias at its tailnet name where it has one, and otherwise
at its address through the controller's jump account by `ProxyJump`, the jump a block of its own offering the editor
device's key alone and checking the controller's host key under its ID, every block written as engine/aliases.py
writes one (§16.11)."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final, NamedTuple

from claude_vm.control import names
from claude_vm.control.client import state
from claude_vm.engine import aliases

if TYPE_CHECKING:
    from claude_vm.runs.job import Job

PREFIX: Final = f"{names.JUMP}-"
UNKEYED: Final = (
    "Not writing an alias through the controller {controller}: {key} is not a file of this account's alone, and the"
    " editor device's key is what both the jump and the machine are offered"
)


class Machine(NamedTuple):
    """A machine as the controller tells of it: its name, its address, the account, its identity, and its tailnet name
    ("" for none)."""

    name: str
    address: str
    user: str
    identity: str
    tailnet: str = ""


def hop(controller: state.Controller) -> aliases.Hop:
    """The controller's jump as the aliases go through it: the jump's account at the controller's address."""
    named = f"{PREFIX}{controller.controller}"
    held = controller.known_hosts
    return aliases.Hop(named, controller.address, names.JUMP, controller.controller, held, controller.editor_key)


def alias(machine: Machine, through: aliases.Hop, workspace: str = "") -> aliases.Alias:
    """machine's alias: at its tailnet name, else at its address through the jump."""
    if machine.tailnet:
        return aliases.Alias(machine.name, machine.tailnet, machine.user, machine.identity, workspace=workspace)
    found = (machine.name, machine.address, machine.user, machine.identity, through.name, workspace)
    return aliases.Alias(*found)


async def write(
    job: Job, files: aliases.Files, controller: state.Controller, machines: Sequence[Machine], rules: aliases.Rules
) -> aliases.Written:
    """Each machine's alias written by aliases.write, the editor device's key its key, with the jump's block where one
    goes through it: aliases.Refused, nothing written, for its refusals and where that key is not the account's."""
    if not state.held(controller.editor_key):
        raise aliases.Refused(UNKEYED.format(controller=controller.controller, key=controller.editor_key))
    through = hop(controller)
    given = [alias(each, through) for each in machines]
    keyed = dataclasses.replace(rules, identity_file=str(controller.editor_key), domain="")
    hops = [through] if any(each.jump for each in given) else []
    return await aliases.write(job, files, given, keyed, hops)
