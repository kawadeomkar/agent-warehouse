"""The editor's road to a machine at a client: the machine's alias at its tailnet name where it has one, and otherwise
at its address through the controller's jump account by `ProxyJump`, the jump a block of its own offering the editor
device's key first and checking the controller's host key under its ID, every block written as engine/aliases.py
writes one, and the machine's host key, as the controller holds it, filed under its identity (§16.11)."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final, NamedTuple

from claude_vm import checks
from claude_vm.control import names
from claude_vm.control.client import state
from claude_vm.engine import aliases
from claude_vm.ssh import hostkeys

if TYPE_CHECKING:
    from claude_vm.runs.job import Job

PREFIX: Final = f"{names.JUMP}-"
UNKEYED: Final = (
    "Not writing an alias through the controller {controller}: {key} is not a file of this account's alone, and the"
    " editor device's key is what both the jump and the machine are offered"
)
SIX: Final = (
    "Not writing an alias through the controller {controller}: its address {address} is an IPv6 address, and the jump's"
    " block takes the controller's name or IPv4 address alone"
)
UNADDRESSED: Final = (
    "the controller has no address and no tailnet name for it (stopped, booting, or without the agent), so an alias it"
    " had is kept as it was"
)
UNKNOWN_KEY: Final = "the controller holds no host key for it yet, and one is never taken here at a first connection"
BAD_KEY: Final = "Not writing an alias for {name}: the host key the controller gave for it is not one: {why}"
NOT_WRITTEN: Final = "Not writing an alias for {name}: {why}"


class Machine(NamedTuple):
    """A machine as the controller tells of it: its name, its address ("" for none), the account, its identity, its
    host key as the controller's store holds it ("" for none), and its tailnet name ("" for none)."""

    name: str
    address: str
    user: str
    identity: str
    host_key: str
    tailnet: str = ""


def named(controller: str) -> str:
    """The name of the jump's own block for the controller of that ID."""
    return f"{PREFIX}{controller}"


def hop(controller: state.Controller) -> aliases.Hop:
    """The controller's jump as the aliases go through it: the jump's account at the controller's address."""
    held, own = controller.known_hosts, named(controller.controller)
    return aliases.Hop(own, controller.address, names.JUMP, controller.controller, held, controller.editor_key)


def alias(machine: Machine, through: aliases.Hop, workspace: str = "") -> aliases.Alias:
    """machine's alias: at its tailnet name, else at its address through the jump."""
    if machine.tailnet:
        return aliases.Alias(machine.name, machine.tailnet, machine.user, machine.identity, workspace=workspace)
    found = (machine.name, machine.address, machine.user, machine.identity, through.name, workspace)
    return aliases.Alias(*found)


def _out(name: str, why: str) -> checks.AliasRefusal:
    return checks.AliasRefusal(name=name, why=why, unnamed=False)


def _keys(files: aliases.Files, machines: Sequence[Machine]) -> dict[str, hostkeys.Key]:
    """Each machine's key by its name: Refused where one is no key, or where the product's file holds another of its
    type under the machine's identity."""
    keys: dict[str, hostkeys.Key] = {}
    for each in machines:
        try:
            key = hostkeys.parse(each.host_key)
        except hostkeys.Refused as refused:
            raise aliases.Refused(BAD_KEY.format(name=each.name, why=refused)) from None
        try:
            filed = hostkeys.kept(files.known_hosts, each.identity)
        except hostkeys.Refused as refused:
            raise aliases.Refused(NOT_WRITTEN.format(name=each.name, why=refused)) from None
        same = tuple(other for other in filed if hostkeys._family(other.type) == hostkeys._family(key.type))
        if same and key not in same:
            changed = hostkeys.Changed(files.known_hosts, each.identity, same, key)
            raise aliases.Refused(NOT_WRITTEN.format(name=each.name, why=changed))
        keys[each.name] = key
    return keys


async def write(
    job: Job, files: aliases.Files, controller: state.Controller, machines: Sequence[Machine], rules: aliases.Rules
) -> aliases.Written:
    """Each machine's alias written by aliases.write with the editor device's key and the jump's block where one goes
    through it, then its host key filed under its identity; one with no address or key left out and said:
    aliases.Refused, nothing written, for a refusal, where that key is not the account's, or a key differs."""
    if not state.held(controller.editor_key):
        raise aliases.Refused(UNKEYED.format(controller=controller.controller, key=controller.editor_key))
    if ":" in controller.address:
        raise aliases.Refused(SIX.format(controller=controller.controller, address=controller.address))
    left_out = [_out(each.name, UNADDRESSED) for each in machines if not (each.address or each.tailnet)]
    reached = [each for each in machines if each.address or each.tailnet]
    left_out += [_out(each.name, UNKNOWN_KEY) for each in reached if not each.host_key]
    reached = [each for each in reached if each.host_key]
    keys = _keys(files, reached)
    through = hop(controller)
    given = [alias(each, through) for each in reached]
    if not given:
        return aliases.Written(left_out=tuple(left_out))
    keyed = dataclasses.replace(rules, identity_file=str(controller.editor_key), domain="")
    hops = [through] if any(each.jump for each in given) else []
    done = await aliases.write(job, files, given, keyed, hops)
    for each in (each for each in reached if each.name in done.written):
        try:
            hostkeys.file(files.known_hosts, each.identity, keys[each.name], files.state)
        except hostkeys.Changed as changed:
            raise aliases.Refused(NOT_WRITTEN.format(name=each.name, why=changed)) from None
    return dataclasses.replace(done, left_out=(*done.left_out, *left_out))
