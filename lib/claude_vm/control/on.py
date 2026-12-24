"""control --on <machine> (cards L20c, L20g and L20h, §16.11): the controller on another always-on machine, refused by
name where that machine is a member of the fleet or its Proxmox host; installed by the bootstrap account made through
the person's own SSH and sudo, the fleet's Proxmox hosts driven as control's own Proxmox part drives them but for the
VM's making, then control's own half (bootstrap._half); and what a plan of control's says plainly of a controller
(N-23 section 13's points 10, 21 and 23)."""

from __future__ import annotations

import contextlib
import os
import re
import socket
from collections.abc import Generator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final, NamedTuple

from ..schema import printer
from ..schema.printer import PLACEHOLDER, line
from ..schema.words import EXITS, Line
from ..text import one_line

if TYPE_CHECKING:
    from ..fleet.paths import Home

PROXMOX: Final = ("address", "gateway", "nameserver", "no_tpm", "replan", "rebuild")
ALONE: Final = "error: --on takes none of {flags}, which make a control VM on a Proxmox host: nothing was asked"
MEMBER: Final = (
    "error: {machine} is {how} the fleet's machine {name} in machines.yml: a controller goes on a machine that is no"
    " member of the fleet it drives, so nothing was asked"
)
HOST: Final = (
    "error: {machine} is {how} the fleet's Proxmox host {host}: a controller there is a control VM of its own (control"
    " --address), never the host itself, so nothing was asked"
)
INSTALL_ASK: Final = "Install it? (yes/no)"
HERE: Final = (
    "error: {machine} names this computer: a controller goes on another machine that is always on, so nothing was asked"
)
UNRESOLVED: Final = "error: {machine} is not reached as your ssh resolves it ({why}): nothing was asked"
PLANNED: Final = (
    "The controller {name} goes on {machine}, at {address}, reached by your own SSH as {user}, port {port}:",
    "  an account {account} made there through your sudo, whose password is asked next and never kept, its one key"
    " this computer's bootstrap key in {folder}, closed at the last step or by its expiry a day after it is made,"
    " whichever comes first",
    "  its host key taken at this first connection and pinned for {address} in {known_hosts}, or checked against the"
    " one pinned there already",
    "  this program's release installed there as on a control VM, then the same steps: the store, the tailnet, this"
    " computer enrolled, your passkey, the saves and the last step",
    "  what it changes there: the controller's accounts, folders, packages and units; Tailscale's and GitHub CLI's apt"
    " sources, each added only where the machine has none of its own for it, which is used; sshd's settings for its"
    " own two accounts alone (a Match User block each), whose keys answer from the tailnet and the network of the"
    " interface it is reached on alone; its Tailscale, which has no login, joined to your tailnet as the controller's"
    " node",
    "  what stays as it was: your interfaces, your firewall, your apt's upgrade settings, your other services, and"
    " sshd's password settings for every other account",
)
HOSTS: Final = (
    "  the fleet's Proxmox hosts, {hosts}, handed over to it: each one's administrator signed in to now and again at"
    " the last step, its read-only token for the status reads made, its two tokens given to the key holder, and its"
    " pool's mark naming the controller at the last step, before the fleet's record"
)
NAME: Final = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
NAMELESS: Final = (
    "error: {machine} is an address, which names no controller: give the controller its name with --name, as {line};"
    " nothing was asked"
)
UNNAMED: Final = (
    "error: {name} is no controller's name: one is 1 to 63 letters, digits and hyphens, a letter or a digit first and"
    " last; give another with --name; nothing was asked"
)
ON_DIFFERS: Final = (
    "error: {record} keeps control --on's plan for the controller {name} on {address}, port {port}, and this run gives"
    " another: nothing was asked. Run it as it was planned ({line}); or, for another machine than {address}, remove"
    " its account {account} first ({remove}), then {record}"
)
PROBE: Final = (
    "sh",
    "-c",
    "if command -v tailscale >/dev/null 2>&1; then state=$(tailscale status --json 2>/dev/null | sed -n"
    """ 's/^ *"BackendState": *"\\([A-Za-z]*\\)".*/\\1/p'); echo "tailscale ${state:-unread}"; else echo"""
    ' "tailscale none"; fi; command -v ip >/dev/null 2>&1 || echo "interface unread"; ip -o -4 address show to'
    ' "$1/32" 2>/dev/null | while read -r _ name _ held _; do echo "interface ${name%@*} ${held%/*}"; done',
    "probe",
)
UNLOGGED: Final = ("none", "NeedsLogin", "NoState")
UNPROBED: Final = (
    "error: {machine} was not reached by your own SSH as {user}, port {port} ({why}): nothing was asked or made there"
)
KEY_DIFFERS: Final = (
    "error: {machine}'s host key is not the one {file} pins for {address}: nothing was asked or made there. Where that"
    " machine was made again, remove that address's line alone ({unpin}), then run control --on again"
)
NOT_ED25519: Final = (
    "error: {machine} offered its {kind} host key, and control pins an ed25519 key alone: give its sshd one (sudo"
    " ssh-keygen -A makes each kind it lacks), then run control --on again; nothing was asked or made there"
)
LOGGED_IN: Final = (
    "error: {machine}'s Tailscale has a login ({state}): the controller joins your tailnet as a node of its own, and a"
    " run never logs out a node it did not join. Log it out there (sudo tailscale logout) where the machine may leave"
    " the tailnet as itself, or give the controller another machine; nothing was asked or made there"
)
TAILNET_UNREAD: Final = (
    "error: {machine} has Tailscale, and its state was not read (tailscale status --json said none): start tailscaled"
    " there (sudo systemctl start tailscaled), then run control --on again; nothing was asked or made there"
)
UNHELD: Final = (
    "error: no one interface of {machine} holds {address}, the address your SSH reaches it at (as through a NAT or a"
    " port forward), and the controller holds its two accounts to the network it is reached on: reach it at an address"
    " of its own (its HostName in ~/.ssh/config), then run control --on again; nothing was asked or made there"
)
REMOVE: Final = "sudo userdel -r {account} && sudo rm -f {rule}, run on {machine},"
OPEN: Final = (
    "  The account {account} stays on {machine} until its expiry, a day after it was made; {remove} removes it now."
)
SUDO_ASK: Final = "Your sudo password on {machine}, for the account {account} alone (never kept):"
UNENROLLED: Final = "error: {account} was not made on {machine}: {why}; control --on run again goes on"
UNSURE: Final = "error: {account} may have been made on {machine}: {why}; control --on run again goes on"
SECOND: Final = (
    "  Never start a second copy of the controller beside one that runs, from a backup or another control VM on"
    " Proxmox: no marker tells two copies apart, so each machine would have two drivers. A lost control VM is rebuilt"
    " from its export (control --rebuild) once it is stopped."
)
SECOND_ALONE: Final = (
    "  Never start a second copy of the controller beside one that runs, from a backup or on another machine: no"
    " marker tells two copies apart, so each machine would have two drivers. Nothing rebuilds a lost controller of a"
    " fleet of machines alone: once it is stopped for good, init --import <export> --take-over gives the fleet back to"
    " your computer from its last export, and control --retire then takes it off each machine."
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
WEAKER_ONE: Final = (
    "  The adopted machine {names} is held by its marker, which its own root can write: a root that writes this"
    " fleet's fields gets the machine changed with no yes, and a marker rolled back lets a computer that never learnt"
    " of the controller in."
)
UNREACHED: Final = (
    "  At the last step each is handed over: the controller scans its host key at the address it will use and proves"
    " a login with the fleet key, your key adds the controller's line, and this computer writes its marker; one not"
    " reached stays on the hand-over's list, and this run again goes on from it. Until each is handed over, a computer"
    " of the fleet's that never learnt of the controller still changes it, and nothing it holds can tell it so: its"
    " record is brought up by the fleet's folder copied from a computer that has it, or by an init there that reads"
    " the pool's mark, which copies it in."
)
UNREACHED_ALONE: Final = (
    "  At the last step each is handed over: the controller scans its host key at the address it will use and proves"
    " a login with the fleet key, your key adds the controller's line, and this computer writes its marker; one not"
    " reached stays on the hand-over's list, and this run again goes on from it. Until each is handed over, a computer"
    " of the fleet's that never learnt of the controller still changes it, and nothing it holds can tell it so: its"
    " record is brought up by the fleet's folder copied from a computer that has it."
)
REPROVED: Final = (
    "  The rebuilt controller holds no host key of these machines, which no export carries, so at the last step each"
    " is put on the hand-over's list, its key line and marker standing as they are: control reviewed, which ends the"
    " devices' review, then goes on to prove each again from this computer, the controller scanning its host key at"
    " the address it will use and proving a login with the fleet key; one not reached stays on the list, and control"
    " run again goes on from it. Until each is proved again, the controller does not reach it."
)
REPROVED_ONE: Final = (
    "  The rebuilt controller holds no host key of this machine, which no export carries, so at the last step it is"
    " put on the hand-over's list, its key line and marker standing as they are: control reviewed, which ends the"
    " devices' review, then goes on to prove it again from this computer, the controller scanning its host key at the"
    " address it will use and proving a login with the fleet key; if it is not reached, it stays on the list, and"
    " control run again goes on from it. Until it is proved again, the controller does not reach it."
)
LOOPBACK: Final = ("localhost", "localhost.localdomain")


class Reached(NamedTuple):
    """The machine as typed, and its address, account and port as the person's ssh resolves them (resolved)."""

    machine: str
    address: str
    user: str
    port: int


def said_plainly(adopted: Sequence[str] = (), rebuilding: bool = False, hosted: bool = True) -> list[str]:
    """What a plan of control's says plainly: the second copy (point 21, left to a rebuild's own words where
    rebuilding), the person (point 23) and, where the fleet has adopted machines, what is weaker on them (point 10),
    one machine as one, a rebuild's proved again (REPROVED, card L99a); with no Proxmox host (hosted false), no pool's
    mark, Proxmox or rebuild named (card L86)."""
    weaker = (WEAKER if len(adopted) > 1 else WEAKER_ONE).format(names=", ".join(adopted))
    reproved = REPROVED if len(adopted) > 1 else REPROVED_ONE
    way = reproved if rebuilding else UNREACHED if hosted else UNREACHED_ALONE
    told = (weaker, way) if adopted else ()
    return [*(() if rebuilding else (SECOND if hosted else SECOND_ALONE,)), PERSON, *told]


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
    read, or where refusal names the machine; else installed. The exit status."""
    import sys

    from ..fleet import hosts, machines, paths

    given = [f"--{each.replace('_', '-')}" for each in PROXMOX if values.get(each) not in (None, False, "")]
    if given:
        sentence = ALONE.format(flags=" and ".join(given))
    else:
        try:
            home = paths.home(root, environ)
            sentence = refusal(home, str(values["on"]))
            if not sentence:
                return installed(run, home, str(values["on"]), values, environ)
        except (paths.Refused, hosts.Refused, machines.Refused) as error:
            sentence = f"error: {one_line(str(error), None).removeprefix('error: ')}: nothing was asked"
    print(sentence, file=sys.stderr)
    return EXITS["refused"]


def named(machine: str, values: Mapping[str, object]) -> tuple[str, str]:
    """The controller's name: --name's, else machine's first label where machine is no address (card L20g); with ""
    where it is NAME's, else "" and why not (NAMELESS, UNNAMED)."""
    import ipaddress

    given = values.get("name")
    if not given:
        try:
            ipaddress.ip_address(machine.removesuffix("."))
        except ValueError:
            given = _bare(machine).split(".")[0]
        else:
            nameless = Line("control", {**values, "name": PLACEHOLDER}, host_flag="")
            return "", printer.said(NAMELESS, {"machine": machine, "line": nameless})
    if not (isinstance(given, str) and NAME.fullmatch(given)):
        return "", UNNAMED.format(name=given)
    return given, ""


def aliased(home: Home, reached: Reached) -> str:
    """Why the machine ssh reached may not take the controller where its name did not say (card L20g, review 687's M2):
    an address of this computer's (local), or one a machine machines.yml lists resolves to; "" where none. The fleet's
    files' Refused where they cannot be read."""
    import ipaddress

    from ..fleet import machines

    def addresses(name: str) -> set[str]:
        try:
            return {str(each[4][0]) for each in socket.getaddrinfo(name, None, socket.AF_INET, socket.SOCK_STREAM)}
        except (OSError, UnicodeError):
            return set()

    address = ipaddress.IPv4Address(reached.address)
    if address.is_loopback or address.is_unspecified or local(reached.address):
        return HERE.format(machine=reached.machine)
    for listed in machines.load(home, vms=()):
        if reached.address in addresses(listed.address):
            how = f"by your ssh at {reached.address}, an alias of"
            return MEMBER.format(machine=reached.machine, how=how, name=listed.name)
    return ""


def local(address: str) -> bool:
    """Whether address is one of this computer's own, by whether a socket binds to it here (review 692's L3)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind((address, 0))
        except OSError:
            return False
    return True


async def resolved(job: Any, machine: str, environ: Mapping[str, str], program: str = "") -> Reached:
    """machine as the person's ssh, program, resolves it from their own ~/.ssh/config (ssh/resolved.py's -G): its IPv4
    address, account and port; ValueError, saying why, otherwise."""
    import asyncio
    import ipaddress
    from pathlib import Path

    from ..ssh import resolved as resolving

    config = Path(environ.get("HOME") or "/nonexistent") / ".ssh" / "config"
    given = config if config.is_file() else Path(os.devnull)
    ok, out, err = await resolving.resolved(job, program, given, environ, machine)
    said = dict(row.split(" ", 1) for row in out.splitlines() if " " in row)
    if not ok or not {"hostname", "user", "port"} <= said.keys():
        raise ValueError(one_line(err, 200) or "its -G gave no host name, account and port")
    try:
        found = await asyncio.to_thread(socket.getaddrinfo, said["hostname"], None, socket.AF_INET, socket.SOCK_STREAM)
    except OSError as error:
        raise ValueError(f"{said['hostname']}: {error.strerror or error}") from None
    return Reached(machine, str(ipaddress.IPv4Address(found[0][4][0])), said["user"], int(said["port"]))


def installed(run: Any, home: Home, machine: str, values: Mapping[str, object], environ: Mapping[str, str]) -> int:
    """The controller installed on machine (cards L20g and L20h): refused first where there is no terminal, no screen
    for the passkey's link (but where a record hands over), no controller's name (named), or where the fleet's Proxmox
    hosts cannot be read or one's token has the audit token's name; then the plan and the yes, the export, the bootstrap
    account made by the person's SSH and sudo (enrolled), then bootstrap._half at a Where of the fleet's hosts, none
    for a fleet with none, its words said of the machine (spoken). The exit status."""
    import sys

    from .. import runs
    from ..fleet import hosts, opened, overrides, paths
    from ..fleet import record as records
    from ..runs import ask, textlog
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
    if not ask.shows() and fleet_record.handing_over is None:
        print(bootstrap.NO_SCREEN, file=sys.stderr)
        return EXITS["refused"]
    name, unnamed = named(machine, values)
    if unnamed:
        print(unnamed, file=sys.stderr)
        return EXITS["refused"]
    noun, again = spoken(machine, values)
    try:
        every = bootstrap.places(environ) if hosts.Layout(home, environ).every() else ()
    except (paths.Refused, hosts.Refused, overrides.Refused, opened.Refused, ValueError) as error:
        return bootstrap._refused(bootstrap.worded(str(error), noun, again, True, name))
    if taken := bootstrap.audit_taken(every):
        return bootstrap._refused(bootstrap.worded(taken, noun, again, True, name))
    told: list[str] = []

    async def body(ctx: Any) -> int:
        return await _body(ctx, home, (machine, name, every), fleet_record, values, environ, told)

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
    for each in told:
        print(bootstrap.worded(each, noun, again, bool(every), name), file=sys.stderr if status else sys.stdout)
    return status


def spoken(machine: str, values: Mapping[str, object]) -> tuple[str, Line]:
    """How control's half names machine and its run again under --on (bootstrap.worded): the noun, the line."""
    return f"the machine {machine}", Line("control", values, host_flag="")


def removal(machine: str) -> str:
    """The commands that remove the bootstrap account on machine, its sudo rule too, run there."""
    from . import names

    return REMOVE.format(machine=machine, account=names.BOOTSTRAP, rule=names.BOOTSTRAP_RULE)


def second(folder: Any, plan: Any, machine: str) -> str:
    """Why plan may not be made where folder's record keeps another (review 687's M3): control --on's plan for another
    machine (ON_DIFFERS, with --on's own line) or a control VM's (bootstrap.DIFFERS); "" where it keeps none or plan's.
    bootstrap.Refused where the record is no record of control's."""
    from . import bootstrap, names

    kept = bootstrap.recorded(folder)
    same = kept is not None and {field: kept.get(field) for field in plan.kept} == plan.kept
    if kept is None or (same and kept.get("port", bootstrap.PORT) == plan.port):
        return ""
    record = folder / bootstrap.RECORD
    if kept["host"]:
        filled = {"record": record, "vmid": kept["vmid"], "kept": bootstrap._described(kept)}
        return bootstrap.printer.said(bootstrap.DIFFERS, {**filled, "line": bootstrap._line(kept)})
    address = str(kept["address"]).partition("/")[0]
    again = Line("control", {"on": address, "name": kept["name"]}, host_flag="")
    filled = {"record": record, "name": kept["name"], "address": address, "port": kept.get("port", bootstrap.PORT)}
    return printer.said(ON_DIFFERS, {**filled, "line": again, "account": names.BOOTSTRAP, "remove": removal(address)})


async def _body(
    ctx: Any,
    home: Home,
    given: tuple[str, str, tuple[Any, ...]],
    fleet_record: Any,
    values: Mapping[str, object],
    environ: Mapping[str, str],
    said: list[str],
) -> int:
    """installed's run, of the machine given, the controller's name and the fleet's Proxmox hosts: the machine resolved
    and refused where it may not take the controller; a record handing over sent its last step again (rehanded); else
    the checks no enrolment passes (probed), each host signed in (_hosted), the plan and the yes, then _made, OPEN said
    where a cancel ends it once the enrolment began; each host's login kept to the end closed then."""
    import asyncio

    from ..engine import fleet as fleets
    from ..engine import init_machines
    from ..fleet import export as exports
    from ..fleet import machines as listed_machines
    from ..runs import ask
    from . import bootstrap, names
    from .client import state

    b = bootstrap
    machine, name, every = given
    folder = state.folder(home)
    try:
        opened = await asyncio.to_thread(b.vault_key, every[0], environ) if every else None
        host = await asyncio.to_thread(fleets.open_machines, home, (), environ, key=opened)
        adopted = [each.name for each in await asyncio.to_thread(listed_machines.load, home, vms=())]
    except init_machines.OPENING as error:
        said.append(f"error: {one_line(str(error), None).removeprefix('error: ')}: nothing was asked")
        return EXITS["refused"]
    with host, _closed({}) as logins:
        key = host.vault_key
        assert key is not None
        program = str(host.values["ssh_executable"].value or b.SSH)
        try:
            reached = await resolved(ctx.job, machine, environ, program)
        except ValueError as error:
            said.append(UNRESOLVED.format(machine=machine, why=one_line(str(error), 200)))
            return EXITS["refused"]
        plan = b.Plan("", "", 0, "", "", "", name, f"{reached.address}/32", "", "", False, reached.port)
        try:
            refused = await asyncio.to_thread(aliased, home, reached)
            refused = refused or await asyncio.to_thread(second, folder, plan, machine)
        except (listed_machines.Refused, b.Refused) as error:
            refused = f"error: {one_line(str(error), None).removeprefix('error: ')}: nothing was asked"
        if refused:
            said.append(refused)
            return EXITS["refused"]
        noun, again = spoken(machine, values)
        where = b.Where(home, every, environ, lambda: key, logins, False)
        half = b.Half(ctx, where, plan, folder, program, values, said, fleet_record, None, None, None, [], noun, again)
        if fleet_record.handing_over is not None:
            return await b._half(half).rehanded(fleet_record.handing_over.controller)
        target = b.export_target(fleet_record.fleet, values.get("export"))
        try:
            await asyncio.to_thread(exports.checked, home, target)
        except exports.Refused as refusal:
            said.append(b.UNEXPORTED.format(why=one_line(str(refusal), None).removeprefix("error: ")))
            return EXITS["refused"]
        reaching = await probed(ctx, host, plan, reached, folder)
        if isinstance(reaching, str):
            said.append(reaching)
            return EXITS["refused"]
        signed = await _hosted(ctx, half) if every else None
        if isinstance(signed, str):
            said.append(signed)
            return EXITS["refused"]
        filled = {**reached._asdict(), "name": name, "account": names.BOOTSTRAP, "folder": folder}
        filled["known_hosts"] = folder / state.KNOWN_HOSTS
        planned = [each.format(**filled) for each in PLANNED]
        if signed is not None:
            hosts = HOSTS.format(hosts=", ".join(each.host for each in every))
            planned += b.handing_lines(hosts, signed.vms, signed.behind)
            adopted = signed.adopted
        exporting = (b.EXPORTING if every else b.EXPORTING_ALONE).format(target=target)
        question = [*planned, *said_plainly(adopted, hosted=bool(every)), exporting, INSTALL_ASK]
        if await ask.ask(ctx, "\n".join(question), "no", ("yes", "no")) != "yes":
            said.append(b.LEFT)
            return EXITS["refused"]
        sealing = await b._passphrase(ctx, b.EXPORT_ASK, b.EXPORT_AGAIN, (b.EXPORT_UNTYPED, b.EXPORT_UNMATCHED))
        if isinstance(sealing, str):
            said.append(sealing)
            return EXITS["refused"]
        half.sealed_with.append(sealing)
        enrolling = [False]
        try:
            return await _made(ctx, half, (machine, target, key), (host, reached, reaching, signed), enrolling)
        except BaseException:
            _open(said, machine, enrolling[0] and not half.closed[0], EXITS["failed"])
            raise


async def _made(
    ctx: Any,
    half: Any,
    given: tuple[str, Any, Any],
    reach: tuple[Any, Reached, Probed, Signed | None],
    enrolling: list[bool],
) -> int:
    """_body's run past the yes, of the machine, the export's target and the vault's key given: the record, its hosts
    among it, the export and the bootstrap account made (enrolled), each host's audit token (_audited), then control's
    half; OPEN said after each refusal past the enrolment until the half's last step closed the account (half.closed,
    review 722's L6), and enrolling[0] true from the enrolment on, for _body's OPEN where a cancel ends it (review 692's
    L2)."""
    import asyncio

    from ..engine import routes as roads
    from . import bootstrap as b

    machine, target, key = given
    host, reached, reaching, signed = reach
    said, sealing, plan, folder = half.said, half.sealed_with[-1], half.plan, half.folder
    home, environ = half.where.home, half.where.environ
    made = False
    try:
        await asyncio.to_thread(folder.mkdir, 0o700, True, True)
        if await asyncio.to_thread(b.prepared, folder, plan) is None:
            await asyncio.to_thread(b._record, folder, plan, 0)
        kept = await asyncio.to_thread(b._hosts_given, folder, b._hosts_of(half.where.every), ())
        listed = await asyncio.to_thread(b._listed_digest, home)
        exported = await asyncio.to_thread(
            b.exported, home, key, target, sealing, folder, kept, b.EXPORT_REFUSED, environ
        )
        await asyncio.to_thread(b._export_kept, folder, exported[1], listed)
        public = await asyncio.to_thread(b.bootstrap_key, folder)
        enrolling[0] = True
        made, refused = await enrolled(ctx, host, plan, reached, public, folder, reaching)
    except b.Refused as refusal:
        said.append(str(refusal))
        return _open(said, machine, made, EXITS["refused"])
    except OSError as error:
        why = one_line(f"{error.filename or folder}: {error.strerror or error}", 300)
        said.append(b.UNREACHED.format(why=why))
        return _open(said, machine, made, EXITS["failed"])
    if refused:
        said.append(refused)
        return _open(said, machine, made, EXITS["failed"])
    typed = await b._passphrase(ctx, b.worded(b.PASSPHRASE, half.noun, half.again))
    if isinstance(typed, str):
        said.append(typed)
        return _open(said, machine, True, EXITS["refused"])
    secrets: dict[str, str] | int = {} if signed is None else await _audited(ctx, half, signed)
    if isinstance(secrets, int):
        return _open(said, machine, True, secrets)
    head = {"name": plan.name, "vmid": None, "address": plan.ip, "folder": folder}
    head["exported"] = " ".join([b.EXPORTED.format(target=target), *exported[2]])
    status = await b._half(half).answered(roads.Way(()), typed, secrets, head)
    return _open(said, machine, not half.closed[0], status)


class Signed(NamedTuple):
    """The fleet's Proxmox hosts signed in before the yes (_hosted): their administrators, as Where.every orders them,
    the fleet token of each, the fleet's VMs and listed machines the last step hands over, and the hosts an earlier
    plan named that are gone (bootstrap._left_behind)."""

    admins: list[Any]
    tokens: list[Any]
    vms: list[str]
    adopted: list[str]
    behind: str


async def _hosted(ctx: Any, half: Any) -> Signed | str:
    """The fleet's Proxmox hosts before the plan's question (card L20h), as control's Proxmox part drives them but for
    the VM's making: each opened and its pool's mark read (bootstrap.hosts_opened), each administrator signed in for
    the last step's calls alone (signed_elsewhere), the fleet tokens read and the VMs listed; or the refusal."""
    import asyncio

    from ..fleet import machines as listed_machines
    from ..fleet import overrides, sealed
    from ..pve.answers import ProxmoxError
    from ..vendors.transport import TransportError
    from . import bootstrap as b
    from . import machines

    where, folder = half.where, half.folder
    with contextlib.ExitStack() as stack:
        engines = await b.hosts_opened(stack, where.every, where.environ, half.fleet_record, folder)
        if isinstance(engines, str):
            return engines
        admins: list[Any] = []
        try:
            say = b.sayer(ctx, half.noun, half.again)
            refused = await b.signed_elsewhere(ctx, where.every, admins, [], where.logins, say)
            if refused:
                return refused
            kept = await asyncio.to_thread(b.recorded, folder)
            tokened = {each.host for each in where.every}
            tokens = await asyncio.to_thread(b.fleet_tokens, where.every, where.key(), tokened)
            done = (kept or {}).get("handed", [])
            vms, adopted = await asyncio.to_thread(b.handing_over, engines, where.home, done)
        except (b.Refused, overrides.Refused, sealed.Refused, machines.Refused, listed_machines.Refused) as error:
            return f"error: {one_line(str(error), None).removeprefix('error: ')}"
        except (ProxmoxError, TransportError) as error:
            return f"error: {one_line(str(error), 300)}: nothing was made"
    gone = b._hosts_changed(b._hosts_kept(kept), b._hosts_of(where.every)) if kept is not None else {}
    return Signed(admins, tokens, vms, adopted, b._left_behind(gone))


async def _audited(ctx: Any, half: Any, signed: Signed) -> dict[str, str] | int:
    """Each host's audit token made as its administrator after the store's passphrase, as control makes it
    (bootstrap.audit_tokens): the secrets the store step gives the key holder, or the exit status, its refusal said."""
    from ..pve import outside
    from ..pve.answers import ProxmoxError
    from ..vendors.transport import TransportError
    from . import bootstrap as b

    every = half.where.every
    try:
        audited = await b.audit_tokens(every, signed.admins, b.sayer(ctx, half.noun, half.again))
    except outside.Taken as taken:
        half.said.append(f"error: {taken}, so control deleted nothing: what was made stays")
        return EXITS["refused"]
    except (ProxmoxError, TransportError) as error:
        half.said.append(f"error: {one_line(str(error), 300)}: what was made stays, and control run again goes on")
        return EXITS["failed"]
    return b.host_secrets(every, signed.tokens, audited)


@contextlib.contextmanager
def _closed(logins: dict[str, Any]) -> Generator[dict[str, Any]]:
    """logins, each one's administrator closed at the end, as control's own body closes its logins."""
    try:
        yield logins
    finally:
        for login in logins.values():
            login.admin.close()


def _open(said: list[str], machine: str, made: bool, status: int) -> int:
    """status, OPEN said where the bootstrap account was made and the run did not finish (review 687's H2)."""
    from . import names

    if made and status != EXITS["done"]:
        said.append(OPEN.format(account=names.BOOTSTRAP, machine=machine, remove=removal(machine)))
    return status


class Probed(NamedTuple):
    """The machine reached past its first connection (probed): the Target that checks its host key, and that key."""

    target: Any
    key: Any


async def probed(ctx: Any, host: Any, plan: Any, reached: Reached, folder: Any) -> Probed | str:
    """The machine reached by the person's own SSH before the plan's question (review 687's H1, H2 and L5): strict
    against the key folder pins for plan's address, else taking its key at this first use; refused where it is not
    reached, its key differs or is no ed25519 key, its Tailscale has a login no earlier run's record accounts for, or
    no one interface holds the address (review 692's H1, M1). Probed, or the refusal."""
    import shlex

    from ..engine import fleet as fleets
    from ..engine import routes as roads
    from ..guest import account
    from ..ssh import hostkeys, runner
    from . import bootstrap
    from .client import state

    told = {"machine": reached.machine, "user": reached.user, "port": reached.port}
    try:
        again = bootstrap.recorded(folder) is not None
    except bootstrap.Refused:
        again = False
    try:
        identity = runner.listed_identity(plan.name)
        route = await roads.settle(ctx, host, vms=False)
        listed = fleets.Target(
            kind=fleets.MACHINE, name=plan.name, identity=identity, host=fleets.LISTED, node="", vmid=0,
            user=reached.user, address=reached.address, port=reached.port,
        )  # fmt: skip
        [at] = await route.targets([listed])
        first = await route.first_use(at, again=True)
        scratch = first.known_hosts
        assert scratch is not None
        kept = _pin(folder, plan.ip)
        if kept is not None:
            hostkeys.seeded(scratch, identity, kept)
            first = route.checked(first)
    except (roads.Refused, runner.Refused, hostkeys.Refused, OSError) as error:
        return UNPROBED.format(**told, why=one_line(str(error), 300).removeprefix("error: "))
    done = await runner.run(ctx.job, first, (*PROBE, reached.address), b"", account.LIMITS, dict(host.environ))
    if not isinstance(done, runner.Done):
        if kept is not None and runner.key_changed(done.said):
            unpin = bootstrap.UNPIN.format(ip=plan.ip, file=shlex.quote(os.fspath(folder / state.KNOWN_HOSTS)))
            return KEY_DIFFERS.format(**told, file=folder / state.KNOWN_HOSTS, address=plan.ip, unpin=unpin)
        return UNPROBED.format(**told, why=one_line(done.said, 300) or "it said nothing")
    try:
        key = kept or hostkeys.taken(scratch, identity)
    except hostkeys.Refused as error:
        return UNPROBED.format(**told, why=f"its host key was not taken ({one_line(str(error), 200)})")
    if key.type != "ssh-ed25519":
        return NOT_ED25519.format(**told, kind=key.type)
    rows = [each.split() for each in done.lines]
    tailnet = next((row[1] for row in rows if row[:1] == ["tailscale"] and len(row) == 2), "unread")
    held = {row[1] for row in rows if row[:1] == ["interface"] and row[2:] == [reached.address]}
    if tailnet == "unread":
        return TAILNET_UNREAD.format(**told)
    if tailnet not in UNLOGGED and not again:
        return LOGGED_IN.format(**told, state=tailnet)
    if len(held) != 1:
        return UNHELD.format(**told, address=reached.address)
    return Probed(route.checked(first), key)


def _pin(folder: Any, ip: str) -> Any:
    """The host key folder's known-hosts file pins for ip (bootstrap's), or None."""
    from ..ssh import hostkeys
    from . import bootstrap

    pin = [row.split(" ", 1)[1] for row in bootstrap._filed(folder) if row.split(" ", 1)[0] == ip]
    return hostkeys.parse(pin[0]) if pin else None


async def enrolled(
    ctx: Any, host: Any, plan: Any, reached: Reached, public: str, folder: Any, reaching: Probed
) -> tuple[bool, str]:
    """The bootstrap account made on reached by the person's own SSH and sudo (account.bootstrap, card L20g), on
    reaching's Target, which checks the host key probed took, then that key pinned for plan's address in folder
    (bootstrap.pinned): whether the account was or may have been made, with "" or why not (UNENROLLED, UNSURE where
    the machine stopped answering, or the pin's refusal or failure: review 692's L1)."""
    from ..guest import account, remote
    from ..runs import ask
    from ..secret import Secret
    from . import bootstrap, names

    told = {"machine": reached.machine, "account": names.BOOTSTRAP}
    typed = await ask.ask(ctx, SUDO_ASK.format(**told), Secret(""), hidden=True)
    held = typed if isinstance(typed, Secret) else Secret(typed)
    password = remote.Password(lambda: held)
    found = await account.bootstrap(ctx.job, reaching.target, (public,), env=dict(host.environ), password=password)
    if not isinstance(found, account.Made):
        assert isinstance(found, (account.Refused, account.SudoRefused, account.NotReached))
        unsure = isinstance(found, account.NotReached)
        why = one_line(account.sentence(found), 300).rstrip(".")
        return unsure, (UNSURE if unsure else UNENROLLED).format(**told, why=why)
    try:
        bootstrap.pinned(folder, plan.ip, f"{reaching.key.type} {reaching.key.body}")
    except bootstrap.Refused as refusal:
        return True, str(refusal)
    except OSError as error:
        return True, f"error: {error.filename or folder}: {error.strerror or error}: the host key was not pinned"
    return True, ""
