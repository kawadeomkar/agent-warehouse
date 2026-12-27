"""control's hand-over of the fleet's VMs on every host (cards L19, L19b, §16.11): every VM of each host's pool the
fleet owns listed (engine/fleet.py's members and refusal), each running and of a name the record can list, then, one at
a time, the fleet's key put on the account a run logs in as beside the person's, the VM's sshkeys set to that line,
the read job's account made (L93); and control --retire's acts on a VM (card L25): the person's login proved
(proved), the retired controller's keys taken out of every file sshd reads, that account removed whole (unkeyed)."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Collection, Sequence
from typing import TYPE_CHECKING, Final

from ..engine import fleet, routes
from ..guest import bundle, keylines, remote
from ..guest import keys as ssh_keys
from ..pve import outside
from ..pve.answers import ProxmoxError
from ..schema import printer
from ..ssh import runner
from ..text import one_line
from ..vendors.transport import TransportError
from .retire import RETIRE, Proof

if TYPE_CHECKING:
    from ..engine import release
    from ..fleet.opened import Host
    from ..pve.access import Administrator
    from ..runs.attached import Context
    from ..schema.words import Line

PYTHON: Final = bundle.PYTHON
SUDO: Final = remote.SUDO
QUICK: Final = runner.Limits(seconds=30.0, silent=None)
UNLISTED: Final = "error: {why}; control hands every VM of the fleet over, so it lists them all first: {tail}"
UNNAMED: Final = (
    "error: the fleet's VM {name} cannot be on the hand-over's list, since {why}: rename it in Proxmox and run control"
    " again: {tail}"
)
TWICE: Final = "error: two of the fleet's VMs are named {name}, which the hand-over's list holds once: {tail}"
STILL: Final = (
    "error: not running: {names}; control logs in to each of the fleet's VMs to hand it over, so start each and run"
    " control again: {tail}"
)
STAYS: Final = "what was made stays, and control run again goes on"
UNROUTED: Final = "error: {why}: no VM was handed over, what was made stays, and control run again goes on"
GONE: Final = (
    "{name} is no VM of the fleet's pools now (the pool {pool} on the host {host} read last), so it is taken off the"
    " hand-over's list."
)
UNADDRESSED: Final = (
    "error: {name} has no address, as it is stopped or its guest agent does not answer: start it and run control"
    " again; it keeps your key, and the hand-over's list keeps it"
)
UNKEYED: Final = (
    "error: {name} did not take the fleet's key ({why}): it keeps your key, the hand-over's list keeps it, and control"
    " run again goes on from it"
)
STOPPED: Final = "error: the run stopped: the hand-over's list keeps the VMs left, and control run again goes on"
# §16.11
UNREAD: Final = (
    "error: {name} took the fleet's key, but the controller's read job's account {account} was not made there ({why}):"
    " the hand-over's list keeps it, and control run again goes on from it"
)
READ_MADE: Final = "The controller's read job's account {account} is made on {name}, its rule the held probe's alone."
READ_UNTAKEN: Final = (
    "The controller's status does not read {person} on {name} ({why}), so no read account is made there."
)
READER_GONE: Final = "The read job's account {account}, its rule and its key line are removed, read back so."
GH_GONE: Final = (
    "The gh login the retired controller delivered is taken out of {person}'s gh, and its marker ~/{marker} with it,"
    " with no sign-out and nothing revoked: {line} signs {name} in to GitHub again."
)
GH_STALE: Final = "gh holds no login on {name} now, and the marker ~/{marker} a delivery left is removed."
GH_KEPT: Final = (
    "{name}: the gh login the retired controller delivered was not taken out ({why}); it stays on the retire's list,"
    " and control --retire run again goes on from it."
)
RETIRE_GONE: Final = (
    "{name} is no VM of the fleet's pools now (the pool {pool} on the host {host} read last), so it is taken off the"
    " retire's list."
)
UNPROVED: Final = "this computer did not log in to it with your key ({why})"
RELISTED: Final = (
    "error: {why}; the retire lists the fleet's VMs again once the controller is held, so neither the record nor the"
    " pool's mark was changed, and control --retire run again goes on"
)
RELISTED_TAKING: Final = "error: {why}: what was done stays, and {retire} run again goes on"
UNOWNED: Final = "no line of a key this computer's ssh offers stands in a file sshd reads for {account}"
UNSHOWN: Final = (
    "its sshd did not say which files it reads, or names an AuthorizedKeysCommand, so no file shows your key's line"
)
UNREMOVED: Final = (
    "{name}: the retired controller's key was not taken out ({why}); it stays on the retire's list, and control"
    " --retire run again goes on from it."
)
REMOVED: Final = "{name}: the retired controller's key is out of every file sshd reads for {account}, read back so."
FOREIGN_READER: Final = (
    "{name}: the retired controller's key is out of every file sshd reads for {account}, but {name} holds an account"
    " {reader} that agent-warehouse did not make, which the retire does not remove: remove or rename that account"
    " there, or take the controller's line out of its keys and /etc/sudoers.d/90-{reader} out by hand, as it may be"
    " that one; it stays on the retire's list, and control --retire run again goes on from it once that is done."
)
MIXED: Final = (
    "{name}: a line naming the retired controller was left at {lines}, as its key has a line of another form there too,"
    " which may be a person's: take it out by hand where it is not."
)
RETIRE_STOPPED: Final = (
    "error: the run stopped: the retire's list keeps the VMs left, and control --retire run again goes on"
)
KEYED: Final = (
    "{name}: {account} holds the fleet's key beside yours ({file}), and Proxmox's cloud-init keys for it are the"
    " fleet's key."
)
ELSEWHERE: Final = "{keyed} But {sources}."
UNSAID: Final = (
    "{name}'s sshd did not say which files it reads, so the fleet's line is in {file}, which sshd reads unless its"
    " sshd_config names other files"
)
FILE_SAID: Final = {
    "absent": "{file}'s folder is not there",
    "declined": "{file} holds a copy of its line commented out, which is taken as your no: take that line out first",
    "refused": "{file} was not changed ({why})",
    "failed": "{file} was not written ({why})",
}


class Refused(Exception):
    """The hand-over of the VMs, or the retire's listing of them, stops, in one sentence: what was written stays."""


def owned(host: Host, tail: str = STAYS, handed: Collection[str] = ()) -> tuple[fleet.Target, ...]:
    """The VMs of host's pool the fleet owns, in the pool's order (fleet.members, fleet.refusal): Refused, ending in
    tail, where the pool, or a member of it, which may be one of them, could not be read, or where one of them has a
    name the record's list cannot hold (machines.name_refusal), shares its name, or, not handed over yet (its identity
    not in handed), is not running."""
    from ..fleet import machines as names

    try:
        found = fleet.members(host)
    except fleet.Refused as refused:
        why = one_line(str(refused), 300).removeprefix("error: ")
        raise Refused(UNLISTED.format(why=why, tail=tail)) from None
    unread = [each.unread for each in found if each.unread]
    if unread:
        raise Refused(UNLISTED.format(why=one_line(unread[0], 300), tail=tail))
    ours = tuple(each for each in found if not fleet.refusal(each))
    seen: set[str] = set()
    for each in ours:
        why = names.name_refusal(each.name)
        if why:
            raise Refused(UNNAMED.format(name=each.name or f"VMID {each.vmid}", why=why, tail=tail))
        if each.name.casefold() in seen:
            raise Refused(TWICE.format(name=each.name, tail=tail))
        seen.add(each.name.casefold())
    still = [each.name for each in ours if not each.running and each.identity not in handed]
    if still:
        raise Refused(STILL.format(names=", ".join(still), tail=tail))
    return ours


def every(
    hosts: Sequence[Host], tail: str = STAYS, handed: Collection[str] = ()
) -> tuple[tuple[fleet.Target, ...], ...]:
    """owned(host, tail, handed) for each of the fleet's hosts, in their order: Refused, saying TWICE, where two VMs of
    them, on one host or two, share a name, which the record's list holds once."""
    found = tuple(owned(host, tail, handed) for host in hosts)
    seen: set[str] = set()
    for each in (target for one in found for target in one):
        if each.name.casefold() in seen:
            raise Refused(TWICE.format(name=each.name, tail=tail))
        seen.add(each.name.casefold())
    return found


def split(found: Sequence[Sequence[fleet.Target]], names: Sequence[str]) -> tuple[tuple[str, ...], ...]:
    """names, a list of VMs to hand over, split by the host each is on as found (every's) gives them: a name on no host
    goes with the first, whose read says it is gone."""
    on = [{each.name.casefold() for each in one} for one in found]
    anywhere = set().union(*on)
    return tuple(
        tuple(name for name in names if name.casefold() in mine or (at == 0 and name.casefold() not in anywhere))
        for at, mine in enumerate(on)
    )


def missing(found: Sequence[fleet.Target], handed: Collection[str], left: Sequence[str]) -> tuple[str, ...]:
    """The names of found, VMs the fleet owns, neither on the list left nor handed over (their identity in handed)."""
    on = {name.casefold() for name in left}
    return tuple(each.name for each in found if each.identity not in handed and each.name.casefold() not in on)


def _file_said(found: keylines.File) -> str:
    if found.state == "refused":
        return keylines.unadded(found)
    return FILE_SAID[found.state].format(file=found.file, why=found.why)


def fleet_account(automation: str, user: str) -> str:
    """The account a VM's fleet key is put on, and a controller's reach logs in as (control/job/reach.py): the
    automation account its record names, else vm_user's (user)."""
    return automation or user


async def _one(
    ctx: Context,
    host: Host,
    route: routes.Route,
    admin: Administrator,
    name: str,
    key: ssh_keys.Key,
    ids: tuple[str, str],
    reader: str = "",
) -> tuple[str, str]:
    """name handed over: the fleet's key put on its account (the record's automation account, else vm_user's) over its
    master, then its cloud-init keys set to it as the administrator, then, given reader, the probe key's public line,
    the read job's account made there (_reader_made); what it says, and the VM's identity ("" where no VM of the pool
    is name now, GONE)."""
    import asyncio

    try:
        found = await asyncio.to_thread(fleet.requested, host, (name,), change=True)
    except fleet.Missing:
        return GONE.format(name=name, pool=host.pool, host=host.name), ""
    except fleet.Refused as refused:
        raise Refused(UNKEYED.format(name=name, why=one_line(str(refused), 300).removeprefix("error: "))) from None
    [target] = found.targets
    if not target.address:
        raise Refused(UNADDRESSED.format(name=name))
    account = fleet_account(target.record.automation if target.record is not None else "", target.user)
    try:
        [reached] = await route.targets([dataclasses.replace(target, user=account)])
        master = await route.ensure(reached)
    except routes.Refused as refused:
        raise Refused(UNKEYED.format(name=name, why=refused.sentence.removeprefix("error: ").rstrip("."))) from None
    if master is not None and not master.ok:
        raise Refused(UNKEYED.format(name=name, why=one_line(master.said, 300)))
    password = remote.Password(lambda: host.password)
    added = await keylines.add(
        ctx.job,
        reached,
        key,
        fleet=ids[0],
        controller=ids[1],
        env=dict(host.environ),
        password=password,
        python=PYTHON,
        become_exe=SUDO,
    )
    if isinstance(added, keylines.NotReached):
        raise Refused(UNKEYED.format(name=name, why=one_line(added.why, 300)))
    if isinstance(added, keylines.File):
        raise Refused(UNKEYED.format(name=name, why=_file_said(added)))
    assert target.owned is not None
    try:
        await asyncio.to_thread(outside.machine_keys, admin, target.owned, keylines.product_line(key, *ids))
    except (ProxmoxError, TransportError) as error:
        why = f"its cloud-init keys in Proxmox were not written: {one_line(str(error), 300)}"
        raise Refused(UNKEYED.format(name=name, why=why)) from None
    keyed = KEYED.format(name=name, account=reached.account, file=added.file)
    unsaid = (UNSAID.format(name=name, file=added.file),) if added.source == keylines.DEFAULTED else ()
    sources = (*unsaid, *((keylines.COMMAND.format(name=name),) if added.command else ()))
    said = ELSEWHERE.format(keyed=keyed, sources="; ".join(sources)) if sources else keyed
    read = await _reader_made(ctx, host, reached, target.user, name, reader) if reader else ""
    return " ".join(each for each in (said, read) if each), target.identity


async def _reader_made(ctx: Context, host: Host, reached: runner.Target, person: str, name: str, reader: str) -> str:
    """The read job's account made on name as a controller's configure makes it (account.reader, card L93): its rule
    the held probe's of person and the workspace configure reads (vm_projects_dir, else projects in person's home),
    its key reader's line; what it says, said where the gate's words refuse them; Refused, UNREAD, where not made."""
    from .. import sessions
    from ..engine.configure import home_of
    from ..guest import account
    from ..guest import reader as read

    key = ssh_keys.parsed(reader)
    if key is None:
        return ""
    env = dict(host.environ)
    found = await runner.run(ctx.job, reached, ["getent", "passwd", person], None, QUICK, env)
    try:
        if not isinstance(found, runner.Done) or found.status != 0:
            raise ValueError(getattr(found, "said", "") or "getent did not answer")
        home = home_of(found.lines, person)
    except ValueError as error:
        why = f"the home of {person} could not be read: {one_line(str(error), 300)}"
        raise Refused(UNREAD.format(name=name, why=why, account=read.ACCOUNT)) from None
    given = host.values.get("vm_projects_dir")
    folder = sessions.projects_dir(given.value if given is not None else None, home)
    why = read.unreadable(person, folder)
    if why:
        return READ_UNTAKEN.format(person=person, name=name, why=why)
    password = remote.Password(lambda: host.password)
    made = await account.reader(
        ctx.job, reached, key, person, folder, env=env, password=password, python=PYTHON, become_exe=SUDO
    )
    if not isinstance(made, account.Made):
        assert isinstance(made, (account.Refused, account.SudoRefused, account.NotReached))
        why = one_line(account.sentence(made, read.ACCOUNT), 300)
        raise Refused(UNREAD.format(name=name, why=why, account=read.ACCOUNT))
    return READ_MADE.format(name=name, account=read.ACCOUNT)


async def handed(
    ctx: Context,
    host: Host,
    admin: Administrator,
    names: Sequence[str],
    key: ssh_keys.Key,
    *,
    fleet_id: str,
    controller: str,
    done: Callable[[str, str], None],
    reader: str = "",
) -> tuple[str, ...]:
    """Each VM of names handed over in turn, its line in the product's form naming fleet_id and controller, the read
    job's account made with reader, the probe key's public line, where given, done(name, its identity) called once it
    is: what each says. Refused, in one sentence, at the first VM refused or where the run stops before a VM or after
    the last, the rest left."""
    import asyncio

    if not names:
        return ()
    try:
        route = await routes.settle(ctx, host)
    except routes.Refused as refused:
        raise Refused(UNROUTED.format(why=refused.sentence.removeprefix("error: ").rstrip("."))) from None
    told: list[str] = []
    for name in names:
        if ctx.stopping.is_set():
            raise Refused(STOPPED)
        said, identity = await _one(ctx, host, route, admin, name, key, (fleet_id, controller), reader=reader)
        told.append(said)
        await asyncio.to_thread(done, name, identity)
    if ctx.stopping.is_set():
        raise Refused(STOPPED)
    return tuple(told)


def _kept_line(listed: keylines.Listed, account: str) -> str:
    """Why no line of a key this computer's ssh offers stands in a file sshd reads for account, as keylines.only asks
    before it takes a line out; "" where one does."""
    if listed.source != keylines.SSHD or keylines.commanded(listed):
        return UNSHOWN
    if not any(line.own for line in listed.lines):
        unread = f" (and it could not read {'; '.join(listed.unread)})" if listed.unread else ""
        return UNOWNED.format(account=account) + unread
    return ""


async def _logged_in(
    ctx: Context, host: Host, route: routes.Route, name: str
) -> tuple[runner.Target, keylines.Listed] | str | None:
    """name as a VM of the fleet's, read for reading alone, logged in to as the account its fleet key is on by a
    connection of its own (Target.alone, never a master's), its key lines listed, a line of this computer's key
    standing (_kept_line): the Target and the listing, why not, or None where no VM of the pool is name now."""
    import asyncio

    try:
        found = await asyncio.to_thread(fleet.requested, host, (name,), change=False)
    except fleet.Missing:
        return None
    except fleet.Refused as refused:
        return one_line(str(refused), 300).removeprefix("error: ")
    [target] = found.targets
    refused = fleet.refusal(target)
    if refused:
        return one_line(refused, 300).removeprefix("error: ")
    if not target.address:
        return "it has no address, as it is stopped or its guest agent does not answer"
    account = fleet_account(target.record.automation if target.record is not None else "", target.user)
    try:
        [reached] = await route.targets([dataclasses.replace(target, user=account)])
        alone = dataclasses.replace(reached, alone=True)
        listed = await keylines.list(
            ctx.job,
            alone,
            env=dict(host.environ),
            password=remote.Password(lambda: host.password),
            python=PYTHON,
            become_exe=SUDO,
        )
    except routes.Refused as refused:
        return refused.sentence.removeprefix("error: ").rstrip(".")
    except (runner.Refused, keylines.Refused) as refused:
        return one_line(str(refused), 300).removeprefix("error: ").rstrip(".")
    if isinstance(listed, keylines.NotReached):
        return one_line(listed.why, 300)
    return _kept_line(listed, account) or (alone, listed)


async def proved(ctx: Context, host: Host, names: Sequence[str]) -> tuple[Proof, ...]:
    """Each VM of names, in turn, logged in to by this computer with the person's key as the account its fleet key is
    on, by a connection of its own, a line of that key standing (control --retire's step 6): each name's Proof, its
    why UNPROVED's where not proved, and gone where no VM of the pool is that name now."""
    if not names:
        return ()
    try:
        route = await routes.settle(ctx, host)
    except routes.Refused as refused:
        why = refused.sentence.removeprefix("error: ").rstrip(".")
        return tuple(Proof(name, UNPROVED.format(why=why)) for name in names)
    told: list[Proof] = []
    for name in names:
        found = await _logged_in(ctx, host, route, name)
        if found is None:
            told.append(Proof(name, gone=True))
        else:
            told.append(Proof(name, UNPROVED.format(why=found) if isinstance(found, str) else ""))
    return tuple(told)


def listed(host: Host, again: Line | None = None) -> tuple[str, ...]:
    """The name of every VM of host's pool the fleet owns now, in the pool's order (fleet.members, fleet.refusal), as
    control --retire lists them again once the hold has drained: Refused, RELISTED (RELISTED_TAKING naming again,
    the take-over's line, card L25d), where the pool or a member of it could not be read."""
    said = RELISTED if again is None or again == RETIRE else RELISTED_TAKING
    try:
        found = fleet.members(host)
    except fleet.Refused as refused:
        why = one_line(str(refused), 300).removeprefix("error: ")
        raise Refused(printer.said(said, {"why": why, "retire": again or RETIRE})) from None
    unread = [each.unread for each in found if each.unread]
    if unread:
        raise Refused(printer.said(said, {"why": one_line(unread[0], 300), "retire": again or RETIRE}))
    return tuple(each.name for each in found if not fleet.refusal(each))


def by_record(
    listed: keylines.Listed, fleet: str, controller: str, keys: Collection[str] = ()
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The fingerprints whose every line listed has no options and a comment naming fleet and controller in the
    product's form (keylines.PRODUCT), found by the record's IDs, never by a public half this computer holds or one its
    ssh offers (card L25c); and the file:line of each such line left, its key not of keys (taken whole) and with a line
    of another form (review 717's L8). A reader's line has options, its writer's to take out. None where either is "".
    """
    if not fleet or not controller:
        return (), ()
    ids = (fleet, controller)
    named = [each.form and not each.own and (each.fleet, each.controller) == ids for each in listed.lines]
    kinds: dict[str, set[bool]] = {}
    for each, held in zip(listed.lines, named, strict=True):
        kinds.setdefault(each.fingerprint, set()).add(held)
    taken = tuple(sorted(found for found, held in kinds.items() if held == {True}))
    mixed = {found for found, held in kinds.items() if held == {True, False} and found not in keys}
    left = [each for each, held in zip(listed.lines, named, strict=True) if held and each.fingerprint in mixed]
    return taken, tuple(f"{each.file}:{each.line}" for each in left)


async def unkeyed(
    ctx: Context,
    host: Host,
    names: Sequence[str],
    keys: Sequence[ssh_keys.Key],
    done: Callable[[str], None],
    *,
    fleet: str = "",
    controller: str = "",
) -> tuple[str, ...]:
    """Each VM of names, in turn, keys and each key whose every line names fleet and controller in the product's form
    (by_record) taken out of every file sshd reads for the fleet key's account, once its login is proved as proved
    proves it, then the read job's account removed (_reader_dropped); done(name) once both read back so or no VM of the
    pool is name now (step 8): what each says. Refused, RETIRE_STOPPED, where the run stops before a VM; one not proved
    or reached, a file left or the read account kept (FOREIGN_READER: one not made here) keeps its place, said."""
    import asyncio

    if not names:
        return ()
    try:
        route = await routes.settle(ctx, host)
    except routes.Refused as refused:
        why = refused.sentence.removeprefix("error: ").rstrip(".")
        return tuple(UNREMOVED.format(name=name, why=why) for name in names)
    told: list[str] = []
    for name in names:
        if ctx.stopping.is_set():
            raise Refused(RETIRE_STOPPED)
        found = await _logged_in(ctx, host, route, name)
        if found is None:
            told.append(RETIRE_GONE.format(name=name, pool=host.pool, host=host.name))
            await asyncio.to_thread(done, name)
            continue
        if isinstance(found, str):
            told.append(UNREMOVED.format(name=name, why=found))
            continue
        recorded, mixed = by_record(found[1], fleet, controller, {each.fingerprint for each in keys})
        try:
            removed = await keylines.remove(
                ctx.job,
                found[0],
                keys,
                name=name,
                given=keylines.Given(recorded) if recorded else None,
                listed=found[1],
                env=dict(host.environ),
                password=remote.Password(lambda: host.password),
                python=PYTHON,
                become_exe=SUDO,
            )
        except keylines.Refused as refused:
            told.append(UNREMOVED.format(name=name, why=one_line(str(refused), 300)))
            continue
        if isinstance(removed, keylines.NotReached):
            told.append(UNREMOVED.format(name=name, why=one_line(removed.why, 300)))
            continue
        left = [each.said(name) for each in removed.files if each.state in ("refused", "failed")]
        if left:
            told.append(UNREMOVED.format(name=name, why="; ".join(left)))
            continue
        kept_by, gone = await _reader_dropped(ctx, host, found[0], name)
        if kept_by:
            told.append(kept_by)
            continue
        gh_kept, gh_gone = await _gh_dropped(ctx, host, found[0], name)
        if gh_kept:
            told.append(gh_kept)
            continue
        kept = (MIXED.format(name=name, lines=", ".join(mixed)),) if mixed else ()
        said = (REMOVED.format(name=name, account=found[0].account), *removed.said(name), *kept, *gone, *gh_gone)
        told.append(" ".join(said))
        await asyncio.to_thread(done, name)
    return tuple(told)


async def _gh_dropped(ctx: Context, host: Host, reached: runner.Target, name: str) -> tuple[str, tuple[str, ...]]:
    """Step 8's gh act on VM name (card L43's finding 35): gh_dropped for vm_user, through the account reached logs in
    as and its sudo where that is another. As _reader_dropped: (the line that keeps name on the list, or "", and what
    is said)."""
    from ..engine import release

    person = host.user or reached.account
    password = remote.Password(lambda: host.password)
    on = release.Machine(
        ctx.job,
        reached,
        dict(host.environ),
        name,
        "",
        password,
        SUDO,
        person="" if person == reached.account else person,
    )
    return await gh_dropped(on, person)


async def gh_dropped(on: release.Machine, person: str) -> tuple[str, tuple[str, ...]]:
    """The gh login a retired controller delivered taken off on, a VM or an adopted machine (finding 35, round 9):
    where the marker gh-login records the token gh holds for person, github.com's entry taken out of gh's hosts.yml and
    the marker removed, never gh auth logout nor a revoke; a marker whose token gh no longer holds removed alone; read
    back. (GH_KEPT where it is not taken out, which keeps the machine on the list, or "", and what is said)."""
    from ..engine import release
    from ..guest.layer2 import github as gh_step
    from ..schema.words import Line

    name = on.name

    async def said(script: str, *words: str) -> tuple[str, ...] | str:
        found = await on.run(["sh", "-c", script, "sh", *words])
        if isinstance(found, runner.Done) and found.status == 0:
            return tuple(found.lines)
        return found.said if isinstance(found, remote.NotRun) else gh_step._failure(found)

    def kept(why: str) -> tuple[str, tuple[str, ...]]:
        return GH_KEPT.format(name=name, why=one_line(why, 300)), ()

    def digest(lines: tuple[str, ...]) -> str:
        return dict(each.split(" ", 1) for each in lines if " " in each).get("digest", "")

    marked = await said(release.READ, gh_step.MARKER)
    if isinstance(marked, str):
        return kept(f"its marker ~/{gh_step.MARKER} could not be read: {marked}")
    if not "".join(marked).strip():
        return "", ()
    stored = await said(gh_step.STORED)
    if isinstance(stored, str) or not (digest(stored) == "none" or gh_step.DIGEST.fullmatch(digest(stored))):
        return kept(f"the token gh holds could not be read: {stored if isinstance(stored, str) else 'no digest'}")
    if digest(stored) not in ("none", "".join(marked).strip()):
        return "", ()
    stale = digest(stored) == "none"
    for step in (
        ((release.FORGET, gh_step.MARKER),) if stale else ((gh_step.UNSTORE,), (release.FORGET, gh_step.MARKER))
    ):
        done = await said(*step)
        if isinstance(done, str):
            return kept(done)
    after = await said(gh_step.STORED)
    if isinstance(after, str) or digest(after) != "none":
        return kept("gh holds a token for github.com still, read back")
    if stale:
        return "", (GH_STALE.format(name=name, marker=gh_step.MARKER),)
    again = Line("login", {"names": [name], "only": "github"}, host_flag="")
    return "", (printer.said(GH_GONE, {"person": person, "marker": gh_step.MARKER, "line": again, "name": name}),)


async def _reader_dropped(ctx: Context, host: Host, reached: runner.Target, name: str) -> tuple[str, tuple[str, ...]]:
    """Step 8's last act on VM name (card L93): the read job's account removed whole through reached's sudo, its rule
    and key line first, then read back (account.reader_drop): the line that keeps name on the list ("" where it was
    removed or absent; FOREIGN_READER where it is not the product's), and what is said where one was removed."""
    from ..guest import account
    from ..guest import reader as read

    password = remote.Password(lambda: host.password)
    try:
        dropped = await account.reader_drop(
            ctx.job, reached, env=dict(host.environ), password=password, python=PYTHON, become_exe=SUDO
        )
    except runner.Refused as refused:
        return UNREMOVED.format(name=name, why=one_line(str(refused), 300)), ()
    if isinstance(dropped, account.Dropped):
        return "", (READER_GONE.format(account=read.ACCOUNT),) if dropped.dropped else ()
    assert isinstance(dropped, (account.Refused, account.SudoRefused, account.NotReached))
    if isinstance(dropped, account.Refused) and dropped.reason == "not-the-product-s":
        return FOREIGN_READER.format(name=name, account=reached.account, reader=read.ACCOUNT), ()
    why = one_line(account.sentence(dropped, read.ACCOUNT), 300)
    return UNREMOVED.format(name=name, why=f"its read job's account {read.ACCOUNT} was not removed: {why}"), ()
