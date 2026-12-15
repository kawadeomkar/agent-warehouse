"""init's checks of a fleet of machines alone (card J14; docs/architecture/engine/4-engine.md §16.4): for each machine
machines.yml lists, whether its host key is filed here, whether it answers, how sudo answers and what its marker says,
each a line of init_checks.py's Check, every machine at once. Every call is a read."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from ..fleet import machines, overrides, paths, sealed, vaultkey
from ..guest import marker, remote
from ..schema.printer import said
from ..schema.words import Line
from ..ssh import hostkeys, runner
from ..text import one_line
from . import adoption, fleet, routes
from .init_checks import NOTE, OK, PROBLEM, UNCHECKED, Check, Checked

if TYPE_CHECKING:
    from ..secret import Secret

__all__ = ["BECOME", "check", "password_of", "sudo_line"]

# test: tests/unit/test_aw_hostless.py::test_the_four_sudo_lines_against_stand_in_machines
BECOME = remote.SUDO
TRUE = ("true",)
LIMITS = runner.Limits(seconds=20)
OPENING = (machines.Refused, fleet.Refused, overrides.Refused, sealed.Refused, paths.Refused, vaultkey.Refused)


def password_of(host: fleet.Host, name: str) -> Secret | None:
    """The password sudo takes on the machine called name, None where none is held: the vault's vm_password, the
    fleet's one for every machine (D7)."""
    return host.password


def sudo_line(name: str, result: object, password: remote.Password | None) -> Check:
    """What sudo said on name: result, run_as_root's of true, password the one held, None where none is held."""
    if isinstance(result, runner.Done) and result.status == 0:
        if password is not None and password.taken:
            return Check(OK, f"{name}: sudo asks a password, and takes the one the vault holds")
        return Check(OK, f"{name}: sudo asks nothing")
    if password is not None and password.refused:
        refused = f"{name}: sudo asks a password, and refused with the one the vault holds"
        return Check(PROBLEM, f"{refused} ({_why(result)})")
    wants = isinstance(result, remote.NotRun) and remote.WANTS_A_PASSWORD.search(result.said) is not None
    if wants and password is None:
        vault = Line("vault", {"name": "vm_password"}, host_flag="")
        return Check(
            PROBLEM,
            f"{name}: sudo asks a password, and the vault holds none, so its right to run as root is not checked",
            said("put the machines' sudo password in it with {vault}", {"vault": vault}),
        )
    return Check(PROBLEM, f"{name}: sudo did not run true as root ({_why(result)})")


def _why(result: object) -> str:
    text = getattr(result, "said", "") or getattr(result, "why", "") or type(result).__name__
    return one_line(str(text), 200)


def _marker_line(fleet_id: str, name: str, read: marker.Absent | marker.Fields | marker.Unreadable) -> Check:
    held = adoption.status_line(fleet_id, read, machine=name)
    if held is None:
        return Check(OK, f"{name}: its marker says this fleet, {fleet_id}")
    sentence = adoption.decide(fleet_id, read, adoption.Asked.PLAIN, machine=name).sentence
    way = sentence.partition(adoption.NOT_CHANGED)[2].strip()
    fix = "" if way in held else way[:1].lower() + way[1:].rstrip(".")
    state = NOTE if adoption.state_of(fleet_id, read) is adoption.State.ABSENT else PROBLEM
    return Check(state, held.rstrip("."), fix)


async def _machine(run: Any, host: fleet.Host, target: fleet.Target, at: runner.Target, vaulted: bool) -> list[Check]:
    name, env = target.name, dict(host.environ)
    try:
        filed = bool(hostkeys.kept(runner.KNOWN_HOSTS, target.identity))
    except hostkeys.Refused as refused:
        return [Check(UNCHECKED, f"{name}: {one_line(str(refused), None)}, so it is not reached")]
    if not filed:
        deploy = Line("deploy", {"names": [name]}, host_flag="")
        if vaulted:
            text = f"{name}: no host key of it is filed here, and the fleet's vault holds one, so it is not reached"
            return [Check(NOTE, text, said("{deploy} files that key here and asks nothing", {"deploy": deploy}))]
        text = f"{name}: no host key of it is filed here, so it is not reached"
        way = "{deploy} at a terminal shows its key's fingerprint and files the key on your y"
        return [Check(PROBLEM, text, said(way, {"deploy": deploy}))]
    read = await marker.read(run.job, at, env=env)
    if isinstance(read, marker.NotReached):
        return [Check(PROBLEM, f"{name}: not reached ({one_line(read.why, 200)})")]
    found = [Check(OK, f"{name}: answers, its host key the one filed here")]
    held = password_of(host, name)
    password = None if held is None else remote.Password(lambda: held)
    result = await remote.run_as_root(run.job, at, TRUE, None, LIMITS, env, password=password, become_exe=BECOME)
    found.append(sudo_line(name, result, password))
    found.append(_marker_line(host.fleet.fleet, name, read))
    return found


def _unchecked(error: BaseException) -> Checked:
    return Checked((Check(UNCHECKED, f"nothing is checked on the machines: {one_line(str(error), None)}"),))


def _vaulted(host: fleet.Host) -> frozenset[str]:
    """The identities the fleet's vault holds a host key under: none with no vault's key, or where it cannot be read."""
    if host.vault_key is None:
        return frozenset()
    try:
        return frozenset(sealed.host_keys(host.home, host.vault_key))
    except (sealed.Refused, OSError):
        return frozenset()


async def check(home: paths.Home, run: Any, *, environ: Mapping[str, str], key: Secret | None) -> Checked:
    """The checks of each machine machines.yml lists, run (with its job) the children's: the fleet opened with no
    Proxmox host (fleet.open_machines, with key where init's run opened the vault). One `--` line where it cannot be
    opened, one note where no machine is listed."""
    import asyncio

    try:
        listed = [each.name for each in machines.load(home, vms=())]
        host = await asyncio.to_thread(fleet.open_machines, home, (), environ, key=key)
    except OPENING as error:
        return _unchecked(error)
    with host:
        if not listed:
            text = f"no machine is listed in {paths.FLEET}/machines.yml yet, so none is checked"
            again = said("list each, then run {init}", {"init": Line("init", {"check": True})})
            return Checked((Check(NOTE, text, again),))
        try:
            found = await asyncio.to_thread(fleet.requested, host, listed, change=False, addresses=False)
            route = await routes.settle(run, host, vms=False)
            reached = await route.targets(found.targets)
        except (fleet.Refused, routes.Refused) as error:
            return _unchecked(error)
        vaulted = await asyncio.to_thread(_vaulted, host)
        each = [
            _machine(run, host, target, at, target.identity in vaulted)
            for target, at in zip(found.targets, reached, strict=True)
        ]
        return Checked(tuple(check for checks in await asyncio.gather(*each) for check in checks))
