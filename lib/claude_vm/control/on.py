"""control --on <machine> (cards L20c and L20g, §16.11): the controller on another always-on machine, refused by name
where that machine is a member of the fleet or its Proxmox host; installed on a fleet's with no Proxmox host by the
bootstrap account made through the person's own SSH and sudo, then control's own half (bootstrap._half); and what a plan
of control's says plainly of a controller (N-23 section 13's points 10, 21 and 23)."""

from __future__ import annotations

import os
import socket
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final, NamedTuple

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
HOSTED: Final = (
    "error: control --on for a fleet with a Proxmox host is not built yet (card L20h): nothing was asked or changed"
)
UNRESOLVED: Final = "error: {machine} is not reached as your ssh resolves it ({why}): nothing was asked"
PLANNED: Final = (
    "The controller goes on {machine}, at {address}, reached by your own SSH as {user}, port {port}:",
    "  an account {account} made there through your sudo, whose password is asked next and never kept, its one key"
    " this computer's bootstrap key in {folder}, closed at the last step",
    "  its host key taken at this first connection and pinned for {address} in {known_hosts}",
    "  this program's release installed there as on a control VM, then the same steps: the store, the tailnet, this"
    " computer enrolled, your passkey, the saves and the last step",
)
SUDO_ASK: Final = "Your sudo password on {machine}, for the account {account} alone (never kept):"
UNENROLLED: Final = "error: {account} was not made on {machine}: {why}; control --on run again goes on"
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


class Reached(NamedTuple):
    """The machine as typed, and its address, account and port as the person's ssh resolves them (resolved)."""

    machine: str
    address: str
    user: str
    port: int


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


def control(run: Any, values: Mapping[str, object], environ: Mapping[str, str], root: os.PathLike[str]) -> int:
    """control --on's handler: refused where a control VM's option is given with it, where the fleet's files cannot be
    read, where refusal names the machine, or where the fleet has a Proxmox host (HOSTED, card L20h); else installed.
    The exit status."""
    import sys

    from ..fleet import hosts, machines, paths

    given = [f"--{each.replace('_', '-')}" for each in PROXMOX if values.get(each) not in (None, False, "")]
    if given:
        sentence = ALONE.format(flags=" and ".join(given))
    else:
        try:
            home = paths.home(root, environ)
            sentence = refusal(home, str(values["on"])) or (HOSTED if hosts.Layout(home).every() else "")
            if not sentence:
                return installed(run, home, str(values["on"]), values, environ)
        except (paths.Refused, hosts.Refused, machines.Refused) as error:
            sentence = f"error: {one_line(str(error), None).removeprefix('error: ')}: nothing was asked"
    print(sentence, file=sys.stderr)
    return EXITS["refused"]


async def resolved(job: Any, machine: str, environ: Mapping[str, str], program: str = "ssh") -> Reached:
    """machine as the person's ssh resolves it from their own ~/.ssh/config (ssh/resolved.py's -G): its IPv4 address,
    account and port; ValueError, saying why, otherwise."""
    import asyncio
    import ipaddress
    from pathlib import Path

    from ..ssh import resolved as resolving

    config = Path(environ.get("HOME") or "/nonexistent") / ".ssh" / "config"
    given = config if config.is_file() else Path(os.devnull)
    ok, out, err = await resolving.resolved(job, program, given, environ, machine)
    said = dict(line.split(" ", 1) for line in out.splitlines() if " " in line)
    if not ok or not {"hostname", "user", "port"} <= said.keys():
        raise ValueError(one_line(err, 200) or "ssh -G said no host name, account and port")
    try:
        found = await asyncio.to_thread(socket.getaddrinfo, said["hostname"], None, socket.AF_INET, socket.SOCK_STREAM)
    except OSError as error:
        raise ValueError(f"{said['hostname']}: {error.strerror or error}") from None
    return Reached(machine, str(ipaddress.IPv4Address(found[0][4][0])), said["user"], int(said["port"]))


def installed(run: Any, home: Home, machine: str, values: Mapping[str, object], environ: Mapping[str, str]) -> int:
    """The controller installed on machine, of a fleet with no Proxmox host (card L20g): the plan and the yes, the
    export, the bootstrap account made by the person's SSH and sudo (enrolled), then bootstrap._half at a Where with
    no host. The exit status."""
    import sys

    from .. import runs
    from ..fleet import paths
    from ..fleet import record as records
    from ..runs import ask, textlog
    from ..schema.printer import line
    from ..schema.words import Line
    from . import bootstrap

    if ask.terminal() is None:
        print(bootstrap.NO_TERMINAL, file=sys.stderr)
        return EXITS["refused"]
    try:
        bootstrap.released(bootstrap.PROGRAM_ROOT)
        fleet_record = records.read(home)
    except (bootstrap.Refused, records.Refused) as refusal:
        print(refusal, file=sys.stderr)
        return EXITS["refused"]
    if fleet_record is None:
        filled = {"file": records.path(home), "init": Line("init", {}, host_flag="")}
        print(bootstrap.printer.said(bootstrap.UNRECORDED, filled), file=sys.stderr)
        return EXITS["refused"]
    said: list[str] = []

    async def body(ctx: Any) -> int:
        return await _body(ctx, home, machine, fleet_record, values, environ, said)

    draft = runs.Draft(
        paths.jobs_dir(home),
        "control",
        line("control", values, refused=True, host_flag=""),
        "",
        [],
        {"kind": "terminal"},
        True,
        values=values,
        logs=textlog.logs(home, run),
    )
    try:
        status = runs.run(draft, body)
    except bootstrap.Refused as refusal:
        print(refusal, file=sys.stderr)
        return EXITS["refused"]
    for each in said:
        print(each, file=sys.stderr if status else sys.stdout)
    return status


async def _body(
    ctx: Any,
    home: Home,
    machine: str,
    fleet_record: Any,
    values: Mapping[str, object],
    environ: Mapping[str, str],
    said: list[str],
) -> int:
    """installed's run: the plan and the yes, the export, enrolled, then control's half at a Where with no host."""
    import asyncio

    from ..engine import fleet as fleets
    from ..engine import init_machines
    from ..engine import routes as roads
    from ..fleet import export as exports
    from ..fleet import machines as listed_machines
    from ..runs import ask
    from . import bootstrap, names
    from .client import state

    b = bootstrap
    folder = state.folder(home)
    try:
        reached = await resolved(ctx.job, machine, environ)
    except ValueError as error:
        said.append(UNRESOLVED.format(machine=machine, why=one_line(str(error), 200)))
        return EXITS["refused"]
    plan = b.Plan("", "", 0, "", "", "", _bare(machine).split(".")[0], f"{reached.address}/32", "", "", False)
    try:
        host = await asyncio.to_thread(fleets.open_machines, home, (), environ)
        adopted = [each.name for each in await asyncio.to_thread(listed_machines.load, home, vms=())]
    except init_machines.OPENING as error:
        said.append(f"error: {one_line(str(error), None).removeprefix('error: ')}: nothing was asked")
        return EXITS["refused"]
    with host:
        key = host.vault_key
        assert key is not None
        target = b.export_target(fleet_record.fleet, values.get("export"))
        try:
            await asyncio.to_thread(exports.checked, home, target)
        except exports.Refused as refusal:
            said.append(b.UNEXPORTED.format(why=one_line(str(refusal), None).removeprefix("error: ")))
            return EXITS["refused"]
        filled = {**reached._asdict(), "account": names.BOOTSTRAP, "folder": folder}
        filled["known_hosts"] = folder / state.KNOWN_HOSTS
        planned = [each.format(**filled) for each in PLANNED]
        question = [*planned, *said_plainly(adopted), b.EXPORTING.format(target=target), "Install it? (yes/no)"]
        if await ask.ask(ctx, "\n".join(question), "no", ("yes", "no")) != "yes":
            said.append(b.LEFT)
            return EXITS["refused"]
        sealing = await b._passphrase(ctx, b.EXPORT_ASK, b.EXPORT_AGAIN, (b.EXPORT_UNTYPED, b.EXPORT_UNMATCHED))
        if isinstance(sealing, str):
            said.append(sealing)
            return EXITS["refused"]
        try:
            await asyncio.to_thread(folder.mkdir, 0o700, True, True)
            if await asyncio.to_thread(b.prepared, folder, plan) is None:
                await asyncio.to_thread(b._record, folder, plan, 0)
            kept = await asyncio.to_thread(b._hosts_given, folder, {}, ())
            exported = await asyncio.to_thread(
                b.exported, home, key, target, sealing, folder, kept, b.EXPORT_REFUSED, environ
            )
            public = await asyncio.to_thread(b.bootstrap_key, folder)
            refused = await enrolled(ctx, host, plan, reached, public, folder)
        except b.Refused as refusal:
            said.append(str(refusal))
            return EXITS["refused"]
        except OSError as error:
            why = one_line(f"{error.filename or folder}: {error.strerror or error}", 300)
            said.append(b.UNREACHED.format(why=why))
            return EXITS["failed"]
        if refused:
            said.append(refused)
            return EXITS["failed"]
        typed = await b._passphrase(ctx)
        if isinstance(typed, str):
            said.append(typed)
            return EXITS["refused"]
        where = b.Where(home, (), environ, lambda: key)
        program = str(host.values["ssh_executable"].value or b.SSH)
        half = b.Half(ctx, where, plan, folder, program, values, said, fleet_record, None, None, None, [sealing], [])
        head = {"name": plan.name, "vmid": None, "address": plan.ip, "folder": folder}
        head["exported"] = " ".join([b.EXPORTED.format(target=target), *exported[2]])
        return await b._half(half).answered(roads.Way(()), typed, {}, head)


async def enrolled(ctx: Any, host: Any, plan: Any, reached: Reached, public: str, folder: Any) -> str:
    """The bootstrap account made on reached by the person's own SSH and sudo (account.bootstrap, card L20g), its host
    key taken at that first use and pinned for plan's address in folder (bootstrap.pinned): "" where it was, else
    UNENROLLED. bootstrap.Refused where the key is not pinned."""
    from ..engine import fleet as fleets
    from ..engine import routes as roads
    from ..guest import account, remote
    from ..runs import ask
    from ..secret import Secret
    from ..ssh import hostkeys, runner
    from . import bootstrap, names

    told = {"machine": reached.machine, "account": names.BOOTSTRAP}
    identity = runner.listed_identity(plan.name)
    try:
        route = await roads.settle(ctx, host, vms=False)
        listed = fleets.Target(
            kind=fleets.MACHINE, name=plan.name, identity=identity, host=fleets.LISTED, node="", vmid=0,
            user=reached.user, address=reached.address, port=reached.port,
        )  # fmt: skip
        [at] = await route.targets([listed])
        first = await route.first_use(at)
    except (roads.Refused, runner.Refused) as error:
        return UNENROLLED.format(**told, why=one_line(str(error), 300).removeprefix("error: "))
    typed = await ask.ask(ctx, SUDO_ASK.format(**told), Secret(""), hidden=True)
    held = typed if isinstance(typed, Secret) else Secret(typed)
    password = remote.Password(lambda: held)
    found = await account.bootstrap(ctx.job, first, (public,), env=dict(host.environ), password=password)
    if not isinstance(found, account.Made):
        assert isinstance(found, (account.Refused, account.SudoRefused, account.NotReached))
        return UNENROLLED.format(**told, why=one_line(account.sentence(found), 300).rstrip("."))
    assert at.known_hosts is not None and first.known_hosts is not None
    try:
        if first.first_use:
            key = hostkeys.taken(first.known_hosts, identity)
        else:
            key = hostkeys.kept(at.known_hosts, identity)[0]
    except (hostkeys.Refused, IndexError) as error:
        return UNENROLLED.format(**told, why=f"its host key was not taken ({one_line(str(error), 200)})")
    bootstrap.pinned(folder, plan.ip, f"{key.type} {key.body}")
    return ""
