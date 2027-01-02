"""The fleet as the engine reads it: a host's pool members, each a target with its identity, record, state and address,
and every machine the product must not touch refused before anything changes (§16.4).

A host is opened by fleet/opened.py's `connect(home, reached)`, which status opens one by too (card G16): `Host`,
`connect` and `Refused` are that module's, given here as this one's. A run that takes `--set` opens its host by
`open_for_run`, which opens the vault once and holds each value given to its secrets first (deploy's and destroy's).

**What is the fleet's.** Ownership is pool membership and a valid record (engine/record.py), never a label: nothing here
reads a VM's tags for a decision. The one rule is pve/ownership.py's, which status judges by too: each target a read
makes carries the `Member` ownership.py's `Member.read` made of its configuration as the client read it (`member`, set
here alone and carried on by this module's own changes of a target, never by a caller's `dataclasses.replace`, which
leaves it none), and `refusal(target)` asks the rule of that member, and `owned(target)` raises it (`NotOwned`) or
returns the `Owned` that ownership.py alone makes, the identity and the digest of the configuration the decision was
made on. A target with no member - made by hand, or changed by `dataclasses.replace` after its read, a record given to
it among them - is a TypeError to both: what is judged is what was read, never a target's fields. A `Target` is what a
read gave, for reading: no write takes one. The client's writes of a VM and engine/record.py's writer take an Owned, so
a change is made on nothing but what passed `owned`, and the client holds the VM it reaches to that read again. It
refuses a member with no record of this engine's, whatever tags it carries; a record whose UUID is not the VM's own (a
copy, as a clone sent without a description carries its source's notes), and one of kind template, build or golden on
a VM that is no template; a record still in its first form, which names no UUID yet, but to the run that cloned it, by
its own job, which the record names, and its own clone's task (`job`, `clone`: never read from the record judged),
which writes the rest; a member whose configuration or record the token may not read, or that cannot be read; two
members with one UUID, both (a restore without `unique` keeps its source's); and a template, which is never a target. A
changing read gives each target it returns its Owned (`Target.owned`); a read that changes nothing gives none. A
golden image's build (card E18) judges a target by pve/ownership.py's other roads, through `built`, `building` and
`aged` here, each of what its read read, as `owned` judges.

**Names.** `requested(host, names, create=..., change=...)` holds each name before Proxmox is asked anything: the
pattern of a VM's name, and for a deploy that would create, the name Proxmox takes for a VM (pve/client.py's VM_NAME);
no name of a host of the fleet's, nor `localhost` (a VM's SSH alias would take this computer's connections to that
host); with the aliases on, no name ssh would take for another host (`checks.ssh_alias_refusal`, a dot allowed in a name
given); and for a deploy that would create, no name whose alias records another host of the fleet. A deploy that would
create is a changing run: create without change is refused. Then, with the token, it reads the pool once: for a
changing run, the pool's mark is held to D2's rule (fleet/mark.py's `may_change`, `at_control` in a controller's job,
by the own ID its service hands) before anything else is read, and a
VM the record's retire has still to finish is refused to it (`retire_refusal`, card L25). With
names, each is the one member of its name: a name two members carry is refused, a name no member carries is `Missing`
(or, creating, a name to create), and one that is no target the run may change is `NotOwned`. With none, a deploy that
would create asks for the default VM (`vm_default_name`) and every other run for every member, a member named after a
host, one whose name another member carries, and, for a changing run, one the run may not change each left out and
said. A deploy that would create looks each name to create up among the host's VMs outside the pool, wherever the token
may read `/vms` (`VM.Audit` there, which `init` grants by default), and refuses one it finds with its sentence (a
clone in flight there, under `lock: clone`, is said as one); an entry the listing gives with no name, as it lists a VM
made seconds ago whose node has not reported it yet, is read by its own configuration first, a clone in flight that
names no VM yet refused as one that may be of the name, and one that cannot be read said; where the token may not read
`/vms`, it says so, and the plan the run prints before it creates says it too (`Requested.outside`). And it asks every
other host of the fleet whether a VM of each name no alias places is its own, refusing one found there with the
sentence, and saying and passing a host that does not answer.

**State and address.** Whether a VM runs is read from the VM's own endpoint (`current`), never a listing's status, the
cluster's or a pool's, which lags what a run itself just changed by up to ten seconds; where that read is refused or
fails, the VM reads as not running, with the sentence that says so (`Target.state_unread`), which a reader says in place
of "stopped" (`Target.runs_unread`, with why a member's configuration was not read). A VM's address is taken from
its guest agent alone, on its own network card (the MAC of `proxmox_nic`), through pve/agent.py's `address`: one
IPv4 address `ipaddress` parses, never 0.0.0.0, multicast or reserved. A VM whose address
another running member the fleet owns reports too is left without one, and said: in a read, among every such member of
the pool, the targets asked or not, so that a VM asked alone is never given its sibling's address; and in `address`, the
road for one VM a run just started, `Shared`. A token Proxmox refuses the agent's call (`Denied`, by its status alone)
ends the read at once; anything else one VM's agent says leaves that VM without an address.

**Machines listed.** A name machines.yml lists (fleet/machines.py) is a machine of kind `machine` (card J3): `listed`
makes its target from the file alone, its identity `agent-warehouse-machine-<its name>` (ssh/runner.py's
`listed_identity`), its host the word `machines` (`LISTED`, which its lock and its own settings are named under), its
own account, address and port, and no member, so that ownership is never judged of it. `requested` asks no Proxmox for
a request whose every name is listed; refuses a listed machine that carries a VM's name, as its alias records it, or as
the pool lists it where the pool is read for the request's other names; and gives a changing read its target, which
the workflow holds to what the run decided at its start (engine/adoption.py's `kept`, card J7). A run with no names
reads no listed machine. `listed_refusal` is what deploy, destroy, code and login ask before anything else, and
`chosen_refusal` what deploy and destroy ask of the default VM's name before their lock: an option only a VM takes, by
name, a deletion of a listed machine, a form of deploy that does not configure, and any other verb's run of one.

`count_made_by_agent(host)` counts the members the fleet owns whose record says an agent's run made them (card I's cap).

`elsewhere(host)` lists each other host of the fleet's pool once, with that host's own token, and gives its VMs the
listing does not call stopped, and each host it could not read with why (GitHub's count, card G12d): a listing alone,
judging no ownership.

Every refusal is `Refused`, one sentence with no "error: " before it, which never says the token or a secret. Blocking,
as the client is: a workflow calls these in a thread. Standard library, fleet/, pve/, schema/, ssh/runner.py,
vendors/transport.py, engine/record.py and checks.py, hosts/ and text.py at import.
"""

from __future__ import annotations

import dataclasses
import math
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Final

from .. import checks
from ..fleet import hosts, machines, mark, overrides, paths, sealed, vaultkey
from ..fleet.opened import LOCALHOST, Host, Refused, client_for, connect, machines_alone, sentence
from ..hosts import model
from ..pve import agent, answers, ownership
from ..pve.answers import Malformed, Pool, ProxmoxError, Resource, Task, VmConfig
from ..pve.client import DEADLINES, VM_NAME, Denied, NoAgent, NotRunning, Proxmox
from ..pve.client import Refused as Answered
from ..pve.ownership import IDENTITY, KIND, Owned
from ..schema.patterns import PATTERNS, full, named_vm
from ..schema.printer import said
from ..schema.words import LISTED_DESTROY, NOT_YET_READ, Line
from ..ssh import runner
from ..text import one_line
from ..vendors.transport import TimedOut, TransportError, Unreachable
from . import fleet_keys, record
from .record import Record

if TYPE_CHECKING:
    from ..fleet.record import FleetRecord
    from ..secret import Secret

__all__ = [
    "IDENTITY",
    "KIND",
    "LOCALHOST",
    "MACHINE",
    "Elsewhere",
    "Host",
    "Lost",
    "Missing",
    "NotOwned",
    "Owned",
    "Refused",
    "Requested",
    "Shared",
    "Target",
    "address",
    "aged",
    "alone_key",
    "building",
    "built",
    "chosen_refusal",
    "connect",
    "count_made_by_agent",
    "elsewhere",
    "every_listed",
    "forks",
    "listed",
    "listed_refusal",
    "lost_clones",
    "marked",
    "members",
    "open_for_run",
    "open_machines",
    "owned",
    "refusal",
    "replaced",
    "requested",
    "retire_refusal",
]

# §16.4
MACHINE = "machine"
LISTED = overrides.ADOPTED
SIZED = ("cores", "memory", "disk")
# A pool's member that is a VM, as Proxmox lists it.
QEMU = "qemu"
# What the VM's own endpoint says of one that runs.
RUNNING = "running"
# The lock a VM's configuration holds while its clone runs, before it joins its pool.
CLONING = "clone"
# §16.11
RETIRE_LEFT = (
    "error: {names}: this computer's retire of the control VM {controller} has still to take its key out there, so"
    " nothing changes {them} but {retire} run again at this computer, which finishes it (and, where a take-over made"
    " the list, {rekey}, which puts this computer's key on {them} first)"
)
# Where the token reads every VM of the host, and what it needs there: init grants it beside the role on the pool.
EVERY_VM = "/vms"
AUDIT = "VM.Audit"
# The privilege a VM's address is read with, which the role on the pool gives (pve/privileges.py's agent row).
AGENT_PRIVILEGE = "VM.GuestAgent.Audit"
POOL_PRIVILEGE = "Pool.Audit"
# The most of a VM's word an error of one VM's quotes.
SAID_MOST = 200
# What a name to create is held to: the name Proxmox takes for a VM, said without the name given.
NOT_PROXMOX_S = (
    "a name to create is no name Proxmox gives a VM: letters, digits, dots and dashes, at most 63, starting and ending"
    " with a letter or a digit"
)


class NotOwned(Refused):
    """The target is not the fleet's to change: why, as refusal() says it."""


class Missing(Refused):
    """No member of the pool carries a name given: the names, as given."""

    def __init__(self, sentence: str, names: tuple[str, ...]) -> None:
        self.names = names
        super().__init__(sentence)


class Shared(Refused):
    """A VM reports an address another running member the fleet owns reports too, so it is not reached: the
    address."""

    def __init__(self, sentence: str, address: str) -> None:
        self.address = address
        super().__init__(sentence)


@dataclasses.dataclass(frozen=True)
class Target:
    """A machine a run reads: a Proxmox VM (kind vm), its name, its identity (agent-warehouse-<its SMBIOS UUID>, ""
    where its configuration gives none), the host's name, its node and VMID, the account a run logs in as (vm_user), its
    address ("" for none: stopped, not answering, or one another member reports too), its record (None for none), and
    whether it runs, from its own endpoint (state_unread: why not, where that could not be read); or a machine
    machines.yml lists (kind MACHINE, made by `listed` alone): its name, its identity (runner.listed_identity), host
    LISTED, no node, its own account, address and port, and no member, so that refusal() and owned() take none.
    Beside them, what refusal() reads: whether it is a template; why its configuration or record could not be read (""
    where they were); the VMIDs of the other members that carry its UUID; the MAC of its own network card, which its
    address is read on; the address another member reported too; the digest of the configuration it was read from; and
    its sizes as the pool's listing gives them (maxcpu, maxmem, maxdisk; None where it gives none); a listed machine's
    automation account, aw-auto where machines.yml opts it in, else "" (card L20d). It is for reading: a
    change is made on its Owned, which a changing read gives it (owned, None in any other read) and owned() makes
    (built() and aged() an image's), from the Member its read made (member, which no constructor takes and
    dataclasses.replace leaves None: see the module's docstring)."""

    kind: str
    name: str
    identity: str
    host: str
    node: str
    vmid: int
    user: str
    address: str = ""
    record: Record | None = None
    running: bool = False
    template: bool = False
    unread: str = ""
    twins: tuple[int, ...] = ()
    mac: str = ""
    shared: str = ""
    digest: str = ""
    maxcpu: int | None = None
    maxmem: int | None = None
    maxdisk: int | None = None
    state_unread: str = ""
    owned: Owned | None = None
    port: int = 22
    automation: str = ""
    member: ownership.Member | None = dataclasses.field(default=None, init=False, repr=False, compare=False)

    @property
    def said(self) -> str:
        """The target as a sentence names it: its name and VMID, or a listed machine's name."""
        if self.kind == MACHINE:
            return f"the machine {self.name}"
        return f"{self.name} (VMID {self.vmid})" if self.name else f"the VM with no name (VMID {self.vmid})"

    @property
    def lock(self) -> tuple[str, str]:
        """Its host and its name, which its lock is named by (runs/locks.py's machine_lock): a listed machine's host is
        LISTED, the word runs/locks.py's ADOPTED is."""
        return self.host, self.name

    @property
    def runs_unread(self) -> str:
        """Why whether it runs is not known: its state's sentence, or why its configuration was not read (no digest);
        "" where its read says whether it runs."""
        return self.state_unread or ("" if self.digest else self.unread)


@dataclasses.dataclass(frozen=True)
class Requested:
    """What requested found: the targets, in the pool's order, each with its Owned where the read was a changing one;
    the names a deploy would create, which no member carries; every line said and passed (a member left out and why, an
    address two report, a host that did not answer, the outside not looked at), in order; and whether a VM of each name
    to create was looked for outside the pool; the name of every member of the pool the read listed (names); and each
    member a read with no names left out, with the line that says why (left)."""

    targets: tuple[Target, ...]
    new: tuple[str, ...] = ()
    said: tuple[str, ...] = ()
    outside: bool = True
    names: tuple[str, ...] = ()
    lost: tuple[Lost, ...] = ()
    left: tuple[tuple[Target, str], ...] = ()


@dataclasses.dataclass(frozen=True)
class Lost:
    """A clone a job of this computer's that no longer runs recorded before it sent it (runs/job.py's `cloning`): the
    job's ID, the VM's name, its node and VMID, the clone's UPID ("" where its call never answered), when it was
    recorded, the job's state (ENDED) and the source's VMID; task, the clone's Task as that record keeps it, which owns
    the first form it left where the job is lost (owned(), §16.4)."""

    job: str
    name: str
    node: str
    vmid: int
    upid: str
    at: float
    state: str = "lost"
    source: int = 0

    @property
    def task(self) -> Task:
        return Task(self.node, self.upid, "clone", self.vmid)


ENDED = ("lost", "failed", "cancelled")  # §16.4
SKEW = 60.0  # §16.4


def _a_vmid(value: object) -> int | None:
    """value where it is a VMID Proxmox gives, else None."""
    if isinstance(value, int) and not isinstance(value, bool) and answers.LEAST_VMID <= value <= answers.MOST_VMID:
        return value
    return None


def _lost(job: str, name: str, entry: object, state: str = "lost") -> Lost | None:
    """The Lost a job record's `cloning` entry for name is, None for one of no clone's form, its time among them: not
    a finite number, or later than SKEW past now."""
    if not isinstance(entry, Mapping):
        return None
    node, upid, at = (entry.get(key) for key in ("node", "upid", "at"))
    vmid, source = _a_vmid(entry.get("vmid")), _a_vmid(entry.get("source"))
    if vmid is None or source is None:
        return None
    if not isinstance(node, str) or not checks.proxmox_name(node, "node"):
        return None
    if not isinstance(upid, str) or (upid and not answers.UPID.fullmatch(upid)):
        return None
    if isinstance(at, bool) or not isinstance(at, (int, float)) or not math.isfinite(at) or at > time.time() + SKEW:
        return None
    return Lost(job, name, node, vmid, upid, float(at), state, source)


def lost_clones(host: Host, names: Sequence[str]) -> tuple[Lost, ...]:
    """Each clone of a name of names that a job of this computer's against host recorded before it sent it, where that
    job no longer runs (ENDED: lost, its process gone with no end written, or ended failed or cancelled), newest job
    first: what a clone in flight, or one a lost run left in its first form, is told by, where nothing on Proxmox tells
    it from no VM (§16.4). Refused where this computer's jobs cannot be read."""
    from ..runs import job as jobs

    found: list[Lost] = []
    try:
        for each in jobs.listed(paths.jobs_dir(host.home)):
            state = jobs.state(each)
            if state not in ENDED:
                continue
            kept = each.read()
            entries = kept.get("cloning")
            if kept.get("host") != host.name or not isinstance(entries, Mapping):
                continue
            found += [lost for name in names if (lost := _lost(each.id, name, entries.get(name), state)) is not None]
    except OSError as error:
        raise Refused(f"this computer's jobs could not be read, so no lost run's clone is known ({error})") from None
    return tuple(found)


def _adopted(target: Target, lost: Sequence[Lost]) -> Owned:
    """owned(target), or where it is a lost job's clone left in its first form, owned by that job and its clone as its
    record keeps them (§16.4): NotOwned as owned() says it. A job that ended failed or cancelled adopts nothing."""
    for each in lost:
        if each.state == "lost" and (each.name, each.node, each.vmid) == (target.name, target.node, target.vmid):
            if not refusal(target, each.job, each.task):
                return owned(target, job=each.job, clone=each.task)
    return owned(target)


# ------------------------------------------------------------------------------------------ the one check ----


def _read(target: Target) -> ownership.Member:
    """The Member target's read made of it, which the one rule judges: TypeError for a target no read made, or one
    changed by dataclasses.replace after its read."""
    if not isinstance(target, Target) or target.member is None:
        raise TypeError(
            "a target is judged only as a read made it (members, requested): never one made by hand, nor one"
            " dataclasses.replace or copy.replace changed after its read"
        )
    return target.member


def _kept(target: Target, *, address: str, shared: str, owned: Owned | None) -> Target:
    """target as this module changes it after its read, each field it may change named - its address, the address
    another member reports too, its Owned - and nothing else of it, still carrying the Member its read made: a caller's
    dataclasses.replace leaves it none."""
    changed = dataclasses.replace(target, address=address, shared=shared, owned=owned)
    object.__setattr__(changed, "member", target.member)
    return changed


def refusal(target: Target, job: str = "", clone: Task | None = None, *, unrecorded: bool = False) -> str:
    """Why target is not the fleet's to change, "" where it is: pve/ownership.py's one check, of what its read read (a
    listed machine, never the fleet's: its sentence). job and clone: the run's own job and its own clone's task, which
    own the first form of the clone it made; unrecorded, destroy's override alone (destroy_allow_unrecorded)."""
    if isinstance(target, Target) and target.kind == MACHINE and target.member is None:
        return f"{_them_listed([target.name])}, which the fleet never owns"
    return ownership.refusal(_read(target), job, clone, unrecorded=unrecorded)


def owned(target: Target, *, job: str = "", clone: Task | None = None, unrecorded: bool = False) -> Owned:
    """The Owned a change on target is made through, made by pve/ownership.py's owned alone, of what its read read:
    NotOwned, saying why, where refusal() says the fleet may not change it; TypeError for a target no read made. job and
    clone: the run's own job and its own clone's task (the clone call's answer, or its job record's), which own the
    first form of the clone it made, so that it writes the rest: never read from the record judged; unrecorded,
    destroy's override alone (refusal()). The one gate every change passes."""
    if isinstance(target, Target) and target.kind == MACHINE and target.member is None:
        raise NotOwned(refusal(target))
    member = _read(target)
    try:
        return ownership.owned(member, job=job, clone=clone, unrecorded=unrecorded)
    except ownership.NotOwned as refused:
        raise NotOwned(refused.sentence) from None


def built(target: Target, *, job: str, clone: Task) -> Owned:
    """The Owned the run's own build VM is written, stopped or deleted through: pve/ownership.py's built, of what
    target's read read; NotOwned, saying why; TypeError for a target no read made."""
    try:
        return ownership.built(_read(target), job=job, clone=clone)
    except ownership.NotOwned as refused:
        raise NotOwned(refused.sentence) from None


def building(target: Target, *, job: str, clone: Task) -> ownership.Building:
    """The Building the run's own build VM is made a template on: pve/ownership.py's building, of what target's read
    read; NotOwned, saying why; TypeError for a target no read made."""
    try:
        return ownership.building(_read(target), job=job, clone=clone)
    except ownership.NotOwned as refused:
        raise NotOwned(refused.sentence) from None


def aged(target: Target) -> Owned:
    """The Owned an image of this engine's is deleted through by its age: pve/ownership.py's aged, of what target's
    read read; NotOwned, saying why; TypeError for a target no read made."""
    try:
        return ownership.aged(_read(target))
    except ownership.NotOwned as refused:
        raise NotOwned(refused.sentence) from None


def replaced(target: Target, template_id: int) -> Owned:
    """The Owned this engine's base template at template_id is deleted through before the seed route builds it
    again: pve/ownership.py's replaced, of what target's read read; NotOwned, saying why."""
    try:
        return ownership.replaced(_read(target), template_id)
    except ownership.NotOwned as refused:
        raise NotOwned(refused.sentence) from None


def own_values(host: Host, name: str) -> Mapping[str, overrides.Value]:
    """host's values for its VM name: each setting the fleet keeps for that VM alone (Host.own) in the place of the
    host's, but one the run gave (--set), which outranks it as it does every file's."""
    own = host.own.get(f"{host.name}/{name}", {})
    found = {
        each: overrides.Value(each, value, overrides.FLEET)
        for each, value in own.items()
        if each not in host.values or host.values[each].layer != overrides.RUN
    }
    return {**host.values, **found} if found else host.values


def forks(host: Host) -> int:
    """How many machines a run over several works on at once on host: the setting run_forks (runs/fleet_run.py)."""
    most = host.values["run_forks"].value
    assert isinstance(most, int)
    return most


def open_for_run(
    home: paths.Home,
    reached: hosts.Reached,
    words: Sequence[str],
    environ: Mapping[str, str],
    *,
    aside: vaultkey.Aside,
) -> Host:
    """The host a run is against, opened with the vault opened once, aside() (the run's live view's) around a key's
    command at the terminal: each of the run's --set values (words) held to every secret the vault holds, none of which
    the run's record may keep, before the settings are resolved with them (cards G3 and G5). Refused as connect() is,
    and overrides', sealed's and paths' own."""
    name = reached.host.name
    first = overrides.run_values(words, secrets=(), environ=environ)
    values = overrides.resolve(home, name, first, environ=environ)
    key_file, key_command = overrides.vault_key(values)
    key = vaultkey.open(home, key_file=key_file, key_command=key_command, environ=environ, aside=aside)
    vault = sealed.read(home, key) or {}
    run = overrides.run_values(words, secrets=tuple(vault.values()), environ=environ)
    values = overrides.resolve(home, name, run, environ=environ)
    return connect(home, reached, values, environ=environ, vault=vault, vault_key=key)


def open_machines(
    home: paths.Home,
    words: Sequence[str],
    environ: Mapping[str, str],
    *,
    aside: vaultkey.Aside | None = None,
    key: Secret | None = None,
    machine: str | None = None,
    client: bool = False,
) -> Host:
    """The fleet opened for a run whose every name is a listed machine (card J14): no Proxmox host (machines_alone), the
    settings resolved for LISTED (and machine's own, where given: card J12), the vault opened once (with key where the
    caller opened it), each --set value held to its secrets as open_for_run holds them; at a client (card L44b), the
    vault read only where its key is there, and never written (no vault_key). Refused as machines_alone is, and
    overrides', sealed's and paths' own."""
    first = overrides.run_values(words, secrets=(), environ=environ)
    values = overrides.resolve(home, LISTED, first, machine=machine, environ=environ)
    if key is None:
        try:
            key = alone_key(home, environ, values, aside=aside)
        except vaultkey.NoKey:
            if not client:
                raise
    vault = (sealed.read(home, key) or {}) if key is not None else {}
    run = overrides.run_values(words, secrets=tuple(vault.values()), environ=environ)
    values = overrides.resolve(home, LISTED, run, machine=machine, environ=environ)
    return machines_alone(home, values, environ=environ, vault=vault, vault_key=None if client else key)


def alone_key(
    home: paths.Home,
    environ: Mapping[str, str],
    values: Mapping[str, overrides.Value] | None = None,
    *,
    aside: vaultkey.Aside | None = None,
    terminal: bool = True,
) -> Secret:
    """The vault key of a fleet of machines alone, by the listed machines' settings (values, where resolved already):
    the one way such a fleet's key is opened (review 692's L4), with vaultkey.open's aside, terminal and refusals."""
    values = overrides.resolve(home, LISTED, environ=environ) if values is None else values
    key_file, key_command = overrides.vault_key(values)
    return vaultkey.open(
        home, key_file=key_file, key_command=key_command, environ=environ, aside=aside, terminal=terminal
    )


def key_ready(
    home: paths.Home, values: Mapping[str, overrides.Value], environ: Mapping[str, str]
) -> Callable[[], str | None]:
    """What a detached run checks before its job is made (runs.Draft's ready): the sentence the vault's key's place or
    mode is refused with (vaultkey.usable), its command never run, else None."""

    def ready() -> str | None:
        try:
            key_file, key_command = overrides.vault_key(values)
            vaultkey.usable(home, key_file=key_file, key_command=key_command, environ=environ)
        except (overrides.Refused, vaultkey.Refused, paths.Refused) as error:
            return f"error: {one_line(str(error), None).removeprefix('error: ')}"
        return None

    return ready


# ----------------------------------------------------------------------------------------- the members ----


def _pool(host: Host) -> Pool:
    """The host's pool, with its comment and its members: Refused where Proxmox does not take the token, refuses it
    the pool, the pool is not there, or the host does not answer."""
    try:
        return host.client.pool(host.pool)
    except Denied as error:
        if error.status != 401:
            raise Refused(
                said(
                    "{error}: reading the pool {pool} on {host}, where the fleet's VMs are, needs {privilege} on it,"
                    " which the role on the pool gives, or the pool is not there, so nothing was read: {init} makes"
                    " it and grants the role on it",
                    {
                        "error": str(error),
                        "pool": host.pool,
                        "host": host.name,
                        "privilege": POOL_PRIVILEGE,
                        "init": Line("init", {"host": host.name}),
                    },
                )
            ) from None
        raise Refused(
            f"{error}: the token was not taken for the pool {host.pool} on {host.name}, where the fleet's VMs are,"
            " so nothing was read. Check the token's secret, its expiry and its user's"
        ) from None
    except (ProxmoxError, TransportError) as error:
        raise Refused(f"the pool {host.pool} on {host.name} could not be read: {sentence(error)}") from None


def _running(host: Host, node: str, vmid: int, who: str) -> tuple[bool, str]:
    """Whether the VM runs, from its own endpoint, never a listing's status, which lags what a run just changed; where
    that read is refused or fails, False with the sentence that says so, naming it as who."""
    try:
        return host.client.current(node, vmid).status == RUNNING, ""
    except (Denied, Answered, Malformed) as error:
        return False, f"whether {who} runs could not be read ({one_line(sentence(error), SAID_MOST)})"


def _member(
    host: Host, entry: Resource, number: int, config: VmConfig | None, unread: str, twins: tuple[int, ...]
) -> Target:
    """The target a pool's member is, from its configuration where it was read (config), else from the listing alone,
    unread saying why; twins, the VMIDs of the other members that carry its UUID, which _members read beside it. It
    carries the Member the one rule judges: pve/ownership.py's Member.read of the configuration with those twins, the
    typed record's refusal passed to it as its own (the one call of Member.read in lib/, which ruff's banned names
    hold: TID251, its line marked), and for a member whose configuration was not read, one that says why, which the
    rule refuses."""
    if config is None:
        target = Target(
            kind=KIND,
            name=entry.name,
            identity="",
            host=host.name,
            node=entry.node,
            vmid=number,
            user=host.user,
            template=entry.template,
            unread=unread,
            twins=twins,
            maxcpu=entry.maxcpu,
            maxmem=entry.maxmem,
            maxdisk=entry.maxdisk,
        )
        unknown = ownership.Member(entry.name, entry.node, vmid=number, template=entry.template, unread=unread)
        object.__setattr__(target, "member", unknown)
        return target
    # Its SMBIOS UUID as Proxmox gives it (proxmox.smbios_uuid), the name its SSH host key is filed under.
    identity = f"{IDENTITY}{config.identity}" if config.identity else ""
    found: record.Record | None = None
    if not config.template:
        try:
            found = record.read(config)
        except record.Unreadable as error:
            unread = f"{sentence(error)}: it is never changed or deleted"
    running, state_unread = False, ""
    if not config.template:
        running, state_unread = _running(host, config.node, config.vmid, config.name or entry.name or "the VM")
    target = Target(
        kind=KIND,
        name=config.name or entry.name,
        identity=identity,
        host=host.name,
        node=config.node,
        vmid=config.vmid,
        user=host.user,
        record=found,
        running=running,
        template=config.template,
        unread=unread,
        twins=twins,
        mac=config.mac,
        digest=config.digest,
        maxcpu=entry.maxcpu,
        maxmem=entry.maxmem,
        maxdisk=entry.maxdisk,
        state_unread=state_unread,
    )
    object.__setattr__(target, "member", ownership.Member.read(config, unread=unread, twins=twins))  # noqa: TID251
    return target


def _members(host: Host, pool: Pool) -> tuple[Target, ...]:
    """Every VM of the pool, as a target: its configuration read from its own endpoint, a member the token may not read
    (NoAccess on it, which the pool's listing still names) or that cannot be read said as such and never changed; and
    the VMIDs that carry one UUID marked on each of them."""
    read: list[tuple[Resource, int, VmConfig | None, str]] = []
    for entry in pool.members:
        if entry.type != QEMU or (number := entry.vmid) is None:
            continue
        config, unread = None, ""
        try:
            config = host.client.config(entry.node, entry.vmid, host.nic)
        except Denied:
            unread = (
                f"the token may not read the configuration of {entry.name or 'the VM'} (VMID {entry.vmid}), a member"
                " of the pool: it is never changed or deleted"
            )
        except (Answered, Malformed) as error:
            unread = (
                f"the configuration of {entry.name or 'the VM'} (VMID {entry.vmid}) could not be read"
                f" ({one_line(sentence(error), SAID_MOST)}): it is never changed or deleted"
            )
        read.append((entry, number, config, unread))
    found = ownership.twins(config for _, _, config, _ in read if config is not None)
    return tuple(
        _member(host, entry, number, config, unread, found.get(config.vmid, ()) if config is not None else ())
        for entry, number, config, unread in read
    )


def members(host: Host) -> tuple[Target, ...]:
    """Every VM of the host's pool, as a target for reading, with no address read and no Owned: Refused where the pool
    cannot be read. A change is made on owned(target)."""
    try:
        return _members(host, _pool(host))
    except (ProxmoxError, TransportError) as error:
        raise Refused(f"{host.name} could not be read: {sentence(error)}") from None


def count_made_by_agent(host: Host) -> int:
    """How many VMs of the host's pool that the fleet owns an agent's run made, as their records say."""
    return sum(1 for target in members(host) if not refusal(target) and target.record and target.record.made_by_agent)


# ------------------------------------------------------------------------------------------ the addresses ----


def _asked(host: Host, target: Target) -> str:
    """What target's guest agent reports as its address on its own network card, asked once whatever is known of
    whether it runs: "" where it reports none, does not run, has no agent or does not answer. Refused at once where
    Proxmox refuses the token the agent's call, told by its status alone (Denied)."""
    if not target.mac:
        return ""
    try:
        interfaces = host.client.agent_interfaces(target.node, target.vmid, host.client.agent_call_most)
    except Denied as error:
        raise Refused(
            f"{error}: reading {target.said}'s address needs {AGENT_PRIVILEGE} on it, which the role on the pool"
            " gives, so no VM's address can be read and nothing was reached"
        ) from None
    except (NotRunning, NoAgent, Answered, Malformed, TimedOut, Unreachable):
        return ""
    except (ProxmoxError, TransportError) as error:
        raise Refused(f"{target.said}'s address could not be asked: {sentence(error)}") from None
    return agent.address(interfaces, target.mac) or ""


def _reported(host: Host, everyone: Sequence[Target]) -> dict[str, str]:
    """Each running member of everyone that the fleet owns, by its identity (one member's alone: two that carry one UUID
    are owned by none), with the address its guest agent reports ("" for none): the members a VM's address is held
    against."""
    return {target.identity: _asked(host, target) for target in everyone if target.running and not refusal(target)}


def _one_address(shared: Sequence[Target], addresses: Sequence[str]) -> str:
    """The line that says the members shared report one address each, and that none of them is reached."""
    names = ", ".join(target.said for target in shared)
    return (
        f"{names} report one address ({', '.join(sorted(set(addresses)))}), so none of them is reached: nothing here"
        " can tell which is telling the truth. Look at each one's address in Proxmox's console."
    )


def address(host: Host, target: Target) -> str | None:
    """target's address, from its guest agent on its own network card, asked once whatever is known of whether it
    runs (a VM the run just started is asked too), and held against the address every other running member of the pool
    that the fleet owns reports: None where it reports none, does not run, has no agent or does not answer; Shared
    where another member reports it too, since nothing tells which is telling the truth, and whatever answers there
    would be taken for this VM. Refused at once where Proxmox refuses the token the agent's call, told by its status
    alone (Denied)."""
    found = _asked(host, target)
    if not found:
        return None
    siblings = [member for member in members(host) if member.identity != target.identity]
    reported = _reported(host, siblings)
    same = [member for member in siblings if reported.get(member.identity) == found]
    if same:
        raise Shared(_one_address([target, *same], [found]), found)
    return found


def _addressed(
    host: Host, targets: Sequence[Target], everyone: Sequence[Target]
) -> tuple[tuple[Target, ...], list[str]]:
    """targets, each owned one that runs given its address; one whose address another running member the fleet owns
    reports too, a target of this read or not, left with none, and said."""
    reported = _reported(host, everyone)
    counts = Counter(found for found in reported.values() if found)
    shared = {identity for identity, found in reported.items() if found and counts[found] > 1}
    found = [
        _kept(target, address="", shared=reported[target.identity], owned=target.owned)
        if target.identity in shared
        else _kept(target, address=reported[target.identity], shared=target.shared, owned=target.owned)
        if target.identity in reported
        else target
        for target in targets
    ]
    asked = {reported[target.identity] for target in targets if target.identity in shared}
    if not asked:
        return tuple(found), []
    sharing = [member for member in everyone if member.identity in shared and reported[member.identity] in asked]
    return tuple(found), [_one_address(sharing, [reported[member.identity] for member in sharing])]


# ---------------------------------------------------------------------------------------------- the names ----


def _them(names: Sequence[str]) -> str:
    return "it" if len(names) == 1 else "them"


def _hold(host: Host, names: Sequence[str], create: bool) -> None:
    """Each name given held before Proxmox is asked anything: see the module's docstring."""
    if not all(isinstance(name, str) and full("vm_name", name) and "," not in name for name in names):
        raise Refused(f"a name given is no VM's name: {PATTERNS['vm_name'].words}")
    if create and not all(VM_NAME.fullmatch(name) for name in names):
        raise Refused(NOT_PROXMOX_S)
    taken = [name for name in names if name in host.hosts_named]
    if taken:
        which = "is the name" if len(taken) == 1 else "are names"
        raise Refused(
            f"{', '.join(taken)} {which} of a host of the fleet's ({', '.join(host.hosts_named)}), which no VM may"
            " take: its SSH alias would take this computer's connections to that host to the VM. Give the VM another"
            " name."
        )
    if not host.aliases:
        return
    refused = [(name, why) for name in names if (why := checks.ssh_alias_refusal(name, host.reached_by, list(names)))]
    if refused:
        first, why = refused[0]
        raise Refused(
            f"{', '.join(name for name, _ in refused)} cannot be a VM's name while this project keeps an SSH alias for"
            f" each VM, by its name: for {first}, {why}. Choose another name, or set claude_ssh_config: false."
        )
    if create:
        try:
            origins = host.layout.origins(list(names))
        except hosts.Refused as error:
            raise Refused(sentence(error)) from None
        theirs = {name: origin for name, origin in origins.items() if origin != host.name}
        if theirs:
            where = host.layout.alias_file()
            listed = "; ".join(f"{name} is a VM of {origin}" for name, origin in theirs.items())
            raise Refused(
                f"{listed}, as the SSH alias of the name records in {where}, and a VM name belongs to one host. Give"
                " this host's VM another name."
            )


def _named_after_a_host(host: Host, targets: Sequence[Target]) -> tuple[list[Target], list[str]]:
    """targets less those named after a host, and the line that says which were left out."""
    misnamed = [target for target in targets if target.name in host.hosts_named]
    if not misnamed:
        return list(targets), []
    names = [target.name for target in misnamed]
    return [target for target in targets if target not in misnamed], [
        f"Left out: {', '.join(names)}, member{'s' if len(names) > 1 else ''} of the pool {host.pool} but named like a"
        f" host of the fleet, which a VM must never become. Rename {_them(names)} in Proxmox, or ask whoever made"
        f" {_them(names)}."
    ]


def _every(
    host: Host, everyone: Sequence[Target], change: bool, unrecorded: bool = False
) -> tuple[list[Target], list[str], list[tuple[Target, str]]]:
    """Every VM of the pool but the templates and the build VMs, with no names given: one named after a host, one whose
    name another member carries, and, for a changing run, one the run may not change, each left out and said, and given
    with the line that says it."""
    machines = [target for target in everyone if not target.template and not ownership.image_vm(_read(target))]
    candidates, lines = _named_after_a_host(host, machines)
    left = [(target, lines[0]) for target in machines if target not in candidates]
    counts = Counter(target.name for target in candidates if target.name)
    twice = sorted({target.name for target in candidates if counts[target.name] > 1}, key=str.lower)
    if twice:
        lines.append(
            f"Left out: {', '.join(twice)}, each the name of more than one VM of the pool {host.pool}, and a VM is"
            " found by its name. Rename one of each in Proxmox."
        )
        left += [(target, lines[-1]) for target in candidates if target.name in twice]
        candidates = [target for target in candidates if target.name not in twice]
    if change:
        for target in [target for target in candidates if refusal(target, unrecorded=unrecorded)]:
            candidates.remove(target)
            lines.append(f"Left out: {refusal(target, unrecorded=unrecorded)}.")
            left.append((target, lines[-1]))
    return candidates, lines, left


CASED: Final = (
    "{name} is no VM of the pool {pool} on {host}, but the VM {other} differs from it only in case, and host names, SSH"
    " aliases and tailnet names ignore case, so nothing was made: name it {other} to change that VM, or choose a name"
    " no VM carries in any case"
)
TWICE: Final = (
    "{name} and {other} name one VM, as they differ only in case or in _ and -, and host names, SSH aliases and"
    " tailnet names ignore case, so nothing was run: name each VM once"
)


def _by_name(
    host: Host, everyone: Sequence[Target], names: Sequence[str], create: bool
) -> tuple[list[Target], list[str]]:
    """The one VM of the pool each name names, in the order given; and the names no member carries, which a deploy that
    would create makes (Missing for any other run). Refused for a name two members carry, a build VM's, or one no
    member carries that a member's differs from only in case (CASED, card L37), and for two names given that name one
    VM (TWICE, finding 17)."""
    targets: list[Target] = []
    new: list[str] = []
    given: dict[str, str] = {}
    for name in dict.fromkeys(names):
        if given.setdefault(named_vm(name), name) != name:
            raise Refused(said(TWICE, {"name": given[named_vm(name)], "other": name}))
    for name in dict.fromkeys(names):
        carry = [target for target in everyone if target.name == name]
        if len(carry) > 1:
            vmids = ", ".join(str(target.vmid) for target in carry)
            raise Refused(
                f"More than one VM of the pool {host.pool} on {host.name} is named {name} (VMID {vmids}), and a VM is"
                " found by its name: rename one of them in Proxmox."
            )
        if carry and ownership.image_vm(_read(carry[0])):
            raise NotOwned(refusal(carry[0]))
        alike = sorted({each.name for each in everyone if each.name and named_vm(each.name) == named_vm(name)})
        if carry:
            targets.append(carry[0])
        elif alike:
            raise Refused(said(CASED, {"name": name, "other": alike[0], "pool": host.pool, "host": host.name}))
        else:
            new.append(name)
    if new and not create:
        listed = ", ".join(new)
        raise Missing(
            said(
                "{names} {be} no VM of the pool {pool} on {host}: {status} lists the fleet's VMs",
                {
                    "names": listed,
                    "be": "is" if len(new) == 1 else "are",
                    "pool": host.pool,
                    "host": host.name,
                    "status": Line("status", {}, host_flag=host.host_flag),
                },
            ),
            tuple(new),
        )
    return targets, new


# ----------------------------------------------------------------------------------- a deploy that creates ----


def _outside(
    host: Host, everyone: Sequence[Target], new: Sequence[str], waited: Sequence[int] = ()
) -> tuple[bool, list[str]]:
    """Whether each name to create was looked for among the host's VMs outside the pool, and the lines that say it was
    not, or that an entry listed with no name could not be read; Refused for a VM of such a name found there, an
    existing VM the fleet does not own, and for a clone in flight there that names no VM yet, but at a VMID of
    waited, a clone of a name to create by a job that no longer runs, which the run waits for (§16.4)."""
    held: Mapping[str, bool]
    try:
        held = host.client.permissions(EVERY_VM).privileges
    except (Denied, Answered, Malformed):
        held = {}
    if not held.get(AUDIT):
        return False, [
            f"The token may not read every VM of {host.name} ({AUDIT} on {EVERY_VM}, proxmox_audit_scope: pool), so"
            f" no VM named {', '.join(new)} outside the pool {host.pool} was looked for: one there would carry the"
            " name a second time."
        ]
    ours = {target.vmid for target in everyone}
    try:
        listed = host.client.resources("vm")
    except Denied as error:
        raise Refused(f"{error}: the host's VMs could not be listed, so nothing was made") from None
    lines: list[str] = []
    for entry in listed:
        if entry.type != QEMU or entry.vmid is None or entry.vmid in ours or (entry.name and entry.name not in new):
            continue
        # One of a name to create, or one listed with no name, as the listing gives a guest its node has not reported
        # to the cluster yet: a VM made seconds ago, a clone in flight above all, may be one of a name to create.
        config: VmConfig | None = None
        try:
            config = host.client.config(entry.node, entry.vmid)
        except (Denied, Answered, Malformed) as error:
            if not entry.name:
                lines.append(
                    f"VMID {entry.vmid} on {entry.node} is listed with no name, and its configuration could not be read"
                    f" ({one_line(sentence(error), SAID_MOST)}), so whether it is a VM named {', '.join(new)} is not"
                    " known."
                )
                continue
        name = entry.name or (config.name if config is not None else "")
        lock = config.lock if config is not None else ""
        if lock == CLONING and entry.vmid in waited:
            continue
        if not name:
            if lock == CLONING:
                raise Refused(
                    f"VMID {entry.vmid} is being cloned, its configuration under lock: clone and naming no VM yet, and"
                    f" is no member of the pool {host.pool}: it may be one named {', '.join(new)}, made by a run under"
                    " way, or left by one that stopped. Run this again once its clone has ended."
                )
            continue
        if name not in new:
            continue
        if lock == CLONING:
            raise Refused(
                f'A VM named "{name}" (VMID {entry.vmid}) is being cloned, its configuration under lock: clone,'
                f" and is no member of the pool {host.pool} yet: a run making it is under way, or one stopped and left"
                " it. Run this again once its clone has ended."
            )
        template = config.template if config is not None else entry.template
        if template:
            raise Refused(
                f'"{name}" is the name of a template (VMID {entry.vmid}) outside the pool {host.pool}. Refusing'
                " to configure it. Pick a different name."
            )
        raise Refused(
            f'A VM named "{name}" already exists (VMID {entry.vmid}) and is no member of the pool {host.pool}, so'
            " this fleet did not create it. Refusing to change it, or to make a second VM of its name. Pick a different"
            " name."
        )
    return True, lines


def _other(host: Host, name: str) -> tuple[Proxmox, str]:
    """Another host of the fleet, opened as connect opens the run's: its client and its pool's name. Refused where its
    files cannot be used, or the vault holds no token for it."""
    try:
        each = host.layout.other(name)
        if each.problem:
            raise Refused(f"{name} cannot be used: {each.problem}")
        fields = host.layout.fields(name)
        anchor = host.layout.anchor(name, fields)
        values = overrides.resolve(host.layout.home, name, environ=host.environ)
    except (hosts.Refused, overrides.Refused, paths.Refused) as error:
        raise Refused(sentence(error)) from None
    pool = values["proxmox_pool"].value
    if not pool:
        raise Refused(f"{name} names no pool (proxmox_pool)")
    assert isinstance(pool, str)
    return client_for(name, fields, anchor, values, host.tokens, host.environ), pool


def _others(host: Host) -> list[str]:
    return [name for name in host.layout.folders() if name != host.name and not model.name_refusal(name)]


@dataclasses.dataclass(frozen=True)
class Elsewhere:
    """The fleet's VMs on its other hosts that their listing does not call stopped, each (host, the VM as Target.said
    says it), and each other host whose listing could not be read, (host, why)."""

    running: tuple[tuple[str, str], ...] = ()
    unread: tuple[tuple[str, str], ...] = ()


def elsewhere(host: Host) -> Elsewhere:
    """Each other host of the fleet's pool listed once, with that host's own token: its VMs but those the listing says
    are stopped, as it says every template (a status it lags on or leaves out counts as running), and each host that
    cannot be opened or read, with why. It judges no ownership."""
    running: list[tuple[str, str]] = []
    unread: list[tuple[str, str]] = []
    for other in _others(host):
        try:
            client, pool = _other(host, other)
        except Refused as refused:
            unread.append((other, refused.sentence))
            continue
        try:
            found = client.pool(pool)
        except (ProxmoxError, TransportError) as error:
            unread.append((other, sentence(error)))
            continue
        finally:
            client.close()
        for entry in found.members:
            if entry.type == QEMU and entry.status != "stopped":
                running.append((other, f"{entry.name or 'the VM with no name'} (VMID {entry.vmid})"))
    return Elsewhere(tuple(running), tuple(unread))


def _elsewhere(host: Host, names: Sequence[str]) -> list[str]:
    """Each other host of the fleet asked whether a VM of a name no alias places on a host is a member of its pool:
    Refused for one found there, with its sentence; each host that does not answer said and passed, but in a
    controller's job (paths.Handed), which holds no other host's token: there each, with each host whose files the
    service could not hand, refuses the deploy, naming them (UNASKED, card L58)."""
    handed = host.layout.home.handed
    others = _others(host)
    if not others and (handed is None or not handed.unread):
        return []
    placed: dict[str, str]
    try:
        placed = host.layout.origins(list(names))
    except hosts.Refused:
        placed = {}
    unplaced = [name for name in names if name not in placed]
    lines: list[str] = []
    unanswered: list[str] = []
    for other in others if unplaced else []:
        try:
            client, pool = _other(host, other)
        except Refused:
            unanswered.append(other)
            continue
        try:
            found = client.pool(pool)
        except (ProxmoxError, TransportError):
            unanswered.append(other)
            continue
        finally:
            client.close()
        theirs = {entry.name for entry in found.members if entry.type == QEMU}
        for name in unplaced:
            if name in theirs:
                raise Refused(
                    said(
                        "{name} is a VM of {other} already, and a VM name belongs to one host: {line} runs it there, or"
                        " give this one another name",
                        {"name": name, "other": other, "line": Line("deploy", {"names": [name]}, host_flag=other)},
                    )
                )
    if handed is not None and unplaced and (unanswered or handed.unread):
        every = [*unanswered, *(name for name in handed.unread if name not in unanswered)]
        raise Refused(UNASKED.format(hosts=", ".join(every), names=", ".join(unplaced)))
    for other in unanswered:
        lines.append(
            f"{other} could not be read, so whether it has a VM of these names is not known: its alias, once written,"
            " records it"
        )
    return lines


def unasked(home: paths.Home, host: str, names: Sequence[str]) -> str | None:
    """In a controller's job (paths.Handed), before its host is opened, what _elsewhere refuses a create of names with
    there (UNASKED): a name no alias places, while the fleet has another host, which a job holds no token of, or one
    whose files the service could not hand. None at a computer, or where the job's layout cannot be read."""
    handed = home.handed
    if handed is None or not names:
        return None
    try:
        layout = hosts.Layout(home)
        folders = layout.folders()
        placed = layout.origins(list(names))
    except (hosts.Refused, OSError):
        return None
    others = [name for name in folders if name != host and not model.name_refusal(name)]
    unplaced = [name for name in names if name not in placed]
    every = [*others, *(name for name in handed.unread if name not in others)]
    if not unplaced or not every:
        return None
    return UNASKED.format(hosts=", ".join(every), names=", ".join(unplaced))


UNASKED = (
    "{hosts} cannot be asked from a controller's job, which reaches no other host of the fleet's (§16.11), so whether a"
    " VM named {names} is there already is not known, and a VM name belongs to one host: deploy {names} from a"
    " computer of the fleet's"
)
UNREAD = (
    "{names} {be} not among the VMs the controller's newest status read of {host} found, and its key holder hands this"
    f" job the host keys of those alone: {NOT_YET_READ}{{why}}"
)
UNFILED = (
    "{names} {be} reached by no host key the controller's key holder hands this job, and a job takes no key of a VM it"
    " did not make: where it holds none of {them}, as of a VM a stopped run made before it filed its key, destroy"
    " {them} from a terminal or an agent with --set destroy_release=false --set destroy_save_sessions=false (the"
    " page's Delete sends no settings), which deletes {them} neither released nor saved, since a release and a save"
    " reach a VM by its key, and deploy {them} again{why}"
)


def _unfiled(host: Host, targets: Sequence[Target]) -> None:
    """In a controller's job (paths.Handed), the key holder's keys of targets' VMs filed in the job's known-hosts file
    (fleet_keys.taken, Host.held), then each VM of targets whose key it still lacks refuses the run, naming them: those
    the service's newest read of host did not find (Handed.vms) as UNREAD, else UNFILED (cards L58, L59 and L88).
    targets holds no VM the run made, whose key its step 8 takes (requested's made)."""
    handed = host.layout.home.handed
    if handed is None:
        return
    identities = [target.identity for target in targets if target.kind == KIND and target.identity]
    why = fleet_keys.taken(host, identities) if identities else ""
    lacking = set(fleet_keys.lacking(identities))
    unfiled = [target.name for target in targets if target.kind == KIND and target.identity in lacking]
    if unfiled:
        found = dict(handed.vms).get(host.name, ())
        unread = [name for name in unfiled if name not in found]
        named = unread or unfiled
        one, said = len(named) == 1, f". {why.rstrip('.')}" if why else ""
        fields = {"names": ", ".join(named), "be": "is" if one else "are", "why": said, "them": "it" if one else "them"}
        raise Refused(UNREAD.format(host=host.name, **fields) if unread else UNFILED.format(**fields))


def _listed_target(machine: machines.Machine) -> Target:
    return Target(
        kind=MACHINE,
        name=machine.name,
        identity=runner.listed_identity(machine.name),
        host=LISTED,
        node="",
        vmid=0,
        user=machine.user,
        address=machine.address,
        port=machine.port or 22,
        automation=machines.AUTOMATION if machine.automation else "",
    )


def listed(home: paths.Home, names: Sequence[str] = (), *, vms: Sequence[str] = ()) -> tuple[Target, ...]:
    """The machines machines.yml lists, as targets, in the file's order: of names alone where names are given (by name,
    in any case), none where the file is not there; vms the fleet's VMs' names that no listed machine may carry.
    Refused, with machines.yml's own sentence, where the file cannot be held to its shape. Nothing asks Proxmox."""
    try:
        found = machines.load(home, vms=tuple(vms))
    except machines.Refused as error:
        raise Refused(sentence(error)) from None
    asked = {name.lower() for name in names}
    return tuple(_listed_target(each) for each in found if not names or each.name.lower() in asked)


def chosen_refusal(verb: str, values: Mapping[str, object], home: paths.Home, chosen: Sequence[str]) -> str | None:
    """listed_refusal of the names a run chose where they are not the names typed (the default VM's, vm_default_name),
    asked before the run's lock, its job and its host's store (review 328). Refused as listed() is."""
    asked = values.get("names") or ()
    typed = tuple(str(name) for name in asked) if isinstance(asked, (list, tuple)) else ()
    if not chosen or tuple(chosen) == typed:
        return None
    every = listed(home, chosen)
    if verb == "deploy" and every:
        return said(
            "error: vm_default_name is {name}, a machine machines.yml lists, and a deploy reaches a listed machine only"
            " by its name typed: run {line}",
            {"name": every[0].name, "line": Line("deploy", {"names": [every[0].name]}, host_flag="")},
        )
    return listed_refusal(verb, {**values, "names": list(chosen)}, every)


def listed_names(home: paths.Home, names: Sequence[str], *, vms: Sequence[str] = ()) -> tuple[str, ...]:
    """Of names (every one where none is given), those machines.yml lists, as it spells them, in its order. Refused as
    listed() is, vms held as it holds them."""
    return tuple(target.name for target in listed(home, names, vms=vms))


def every_listed(home: paths.Home, names: Sequence[str]) -> bool:
    """Whether names are given and machines.yml lists each, in any case: a run that opens no Proxmox host (card J14,
    open_machines). Refused as listed() is."""
    spelled = {name.lower() for name in listed_names(home, names)}
    return bool(names) and all(name.lower() in spelled for name in names)


def _them_listed(names: Sequence[str]) -> str:
    return f"{', '.join(names)} {'is a machine' if len(names) == 1 else 'are machines'} machines.yml lists"


def listed_destroy(names: Sequence[str]) -> str:
    """The sentence a destroy naming names, machines machines.yml lists, is refused by, at a computer, a controller's
    job and the controller's ask alike (card L88, review 728's M1)."""
    return LISTED_DESTROY.format(them=_them_listed(names))


NOT_CONFIGURED = {
    "provision": "error: --only provision makes and starts the fleet's VMs, and {them}, which has nothing to create:"
    " {line} configures it",
}


def listed_refusal(
    verb: str, values: Mapping[str, object], every: Sequence[Target], *, proxmox: bool = True
) -> str | None:
    """The sentence that refuses, by name, what a verb asks of a listed machine that only a VM takes, before anything
    else of the run, its lock and its host (card J3): deploy's sizes, --start, --repos (with the line machines.yml
    takes), --host beside one (a login's and code's too), and a deploy of one that configures nothing (--only
    provision); destroy of one; release of a VM; a deploy naming nothing, but its aliases, in a fleet with no
    Proxmox host. deploy, login and code take one otherwise (cards J7, J10, J12). every: what listed() gave."""
    asked = values.get("names") or ((values["name"],) if values.get("name") else ())
    assert isinstance(asked, (list, tuple))
    given = [str(name) for name in asked]
    named = {target.name.lower(): target.name for target in every}
    mine = list(dict.fromkeys(named[name.lower()] for name in given if name.lower() in named))
    if verb == "release":
        vms = [name for name in given if name.lower() not in named]
        if not vms:
            return None
        return said(
            "error: {names} {be} no machine machines.yml lists, and release lets go of a listed machine alone: a VM is"
            " deleted by {destroy}",
            {
                "names": ", ".join(vms),
                "be": "is" if len(vms) == 1 else "are",
                "destroy": Line("destroy", {"names": vms}, host_flag=""),
            },
        )
    if verb == "deploy" and not given and not proxmox and every and values.get("only") != "ssh-config":
        return said(
            "error: this fleet has no Proxmox host, so a deploy that names no machine has no VM to make: name the"
            " machines to deploy, as {line} does ({listed} {be} listed)",
            {
                "line": Line("deploy", {"names": [every[0].name]}, host_flag=""),
                "listed": ", ".join(target.name for target in every),
                "be": "is" if len(every) == 1 else "are",
            },
        )
    if verb == "deploy" and values.get("adopt") is True and given and not mine:
        return said(
            "error: --adopt adopts a machine machines.yml lists, and {names} {be} not listed there: leave --adopt out,"
            " as {line} does",
            {
                "names": ", ".join(given),
                "be": "is" if len(given) == 1 else "are",
                "line": Line("deploy", {"names": given}, host_flag=""),
            },
        )
    if not mine:
        return None
    them = _them_listed(mine)
    if verb == "init":
        vms = [name for name in given if name.lower() not in named]
        host = {"host": str(values["host"])} if values.get("host") else {}
        then = said(", then run {line}", {"line": Line("init", {"rekey": ",".join(vms), **host}, host_flag="")})
        return said(
            "error: {them}, which Proxmox does not start: put this computer's key in {its} ~/.ssh/authorized_keys by"
            " your own means{then}. Nothing was done.",
            {
                "them": them,
                "its": "its account's" if len(mine) == 1 else "their accounts'",
                "then": then if vms else "",
            },
        )
    if verb == "destroy":
        return f"error: {listed_destroy(mine)}. Nothing was done."
    only = {"only": values["only"]} if verb == "login" and values.get("only") else {}
    plain = Line(verb, {"name": mine[0]} if verb == "code" else {"names": mine, **only}, host_flag="")
    for option in (*SIZED, "start"):
        if values.get(option) not in (None, False, ""):
            what = "sizes a new VM" if option in SIZED else "starts a VM Proxmox holds"
            return said(
                "error: --{option} {what}, and {them}, which the product never makes, sizes, starts or stops: run"
                " {line} without it",
                {"option": option, "what": what, "them": them, "line": plain},
            )
    if values.get("repos") not in (None, ""):
        repos = ", ".join(name for name in str(values["repos"]).split(",") if name)
        lines = "".join(f"\n  {name}:\n    repos: [{repos}]" for name in mine)
        return (
            f"error: --repos gives a new VM its repositories, and {them}: a listed machine's are its repos line in"
            f" machines.yml, so write{lines}"
        )
    if values.get("push") not in (None, ""):
        return said(
            "error: --push is kept in a VM's record in Proxmox, and {them}, which has none: run {line} without it",
            {"them": them, "line": plain},
        )
    if values.get("host") not in (None, ""):
        return said(
            "error: --host names the Proxmox host whose VMs a run is against, and {them}, reached at its own address"
            " and never through a host: run {line}",
            {"them": them, "line": plain},
        )
    form = str(values.get("only") or "")
    if verb == "deploy" and form in NOT_CONFIGURED:
        return said(NOT_CONFIGURED[form], {"them": them, "line": plain})
    return None


# ------------------------------------------------------------------------------------------- the request ----


def retire_refusal(held: FleetRecord, names: Sequence[str]) -> str | None:
    """RETIRE_LEFT where a VM of names is on held's retire's list (card L25), naming each, control --retire and init
    --rekey, which a take-over's list lets by (engine/rekey.py's taken_over, card L25d); None where none is."""
    retire = held.retiring
    if retire is None:
        return None
    on = {each.casefold() for each in retire.machines}
    left = [name for name in names if name and name.casefold() in on]
    if not left:
        return None
    values = {"names": ", ".join(left), "controller": retire.controller, "them": _them(left)}
    rekey = Line("init", {"rekey": ",".join(left)})
    lines = {"retire": Line("control", {"retire": True}, host_flag=""), "rekey": rekey}
    return said(RETIRE_LEFT, {**values, **lines})


def marked(host: Host, controller: str | None = None) -> None:
    """None where host's pool's mark lets a run change host's fleet, as requested judges it first; else Refused, in
    the mark's sentence or why the pool could not be read: an image job's at a controller (card L79); given controller,
    the control VM a client's record names, a client's repair's, judged as at that control VM (card L82)."""
    try:
        comment = _pool(host).comment
    except (ProxmoxError, TransportError) as error:
        raise Refused(f"{host.name} could not be read: {sentence(error)}") from None
    _marked(host, comment, controller)


def unnamed(host: Host) -> bool:
    """Whether host's pool's mark is this fleet's naming no control VM where the record, as the service handed it,
    names this one: the wait a hand-over's last step ends by naming it (card L43's fourth round, §16.11). False where
    marked lets the run; else Refused as marked."""
    try:
        comment = _pool(host).comment
    except (ProxmoxError, TransportError) as error:
        raise Refused(f"{host.name} could not be read: {sentence(error)}") from None
    handed = host.home.handed
    try:
        found = mark.parse(comment)
    except mark.Refused:
        found = None
    if found is not None and handed is not None and (found.fleet, found.controller) == (host.fleet.fleet, mark.NONE):
        if host.fleet.controller == handed.controller:
            return True
    _marked(host, comment)
    return False


def _marked(host: Host, comment: str, controller: str | None = None) -> None:
    handed = host.home.handed
    own = controller if controller is not None else None if handed is None else handed.controller
    rule = mark.refusal(comment, host.fleet, own)
    if rule is not None:
        raise Refused(sentence(rule))


def requested(
    host: Host,
    names: Sequence[str] = (),
    *,
    create: bool = False,
    change: bool = True,
    unrecorded: bool = False,
    whole: bool = False,
    addresses: bool = True,
    made: Sequence[str] = (),
    past_retire: bool = False,
) -> Requested:
    """The targets a run against host asks for by names, each with its address where it runs: see the module's
    docstring. create: a deploy that may create (names default to the default VM's; a name no member carries is one to
    create), which is a changing run (ValueError without change). change: a run that changes something, which reads
    the pool's mark by D2's rule before anything else and gives each target its Owned through owned(); a read that
    changes nothing gives targets for reading alone. A deletion's read (card G5) asks three things more: unrecorded,
    destroy's override (destroy_allow_unrecorded), which owns a member with no record and refuses all else owned()
    refuses, a changing read's alone that creates nothing (ValueError otherwise); whole, refused while any member of
    the pool could not be read, since one unread may carry a target's UUID and nothing would tell the two apart (one
    that the pool, listed once more, no longer names is gone, not unread: a sibling's deletion that ended); and
    addresses=False, no guest agent asked, for a run that reaches no VM. A name machines.yml lists is that machine
    (`listed`), asked of no Proxmox where every name is one; a changing read's caller holds it to the run's decision
    (adoption.kept, card J7). made: the identities of the VMs this run made, whose host keys it takes itself, which a
    controller's job never refuses as unfiled (_unfiled). past_retire: a changing run a VM on the retire's list never
    refuses (retire_refusal): init --rekey's on a take-over's list, which adds a key and takes none (card L25d).
    Refused, Missing or NotOwned, in one sentence, before anything is changed."""
    if create and not change:
        raise ValueError("a deploy that would create changes something: create is asked with change")
    if unrecorded and (create or not change):
        raise ValueError(
            "the override of a member with no record is a deletion's, a changing read that creates nothing"
        )
    chosen = tuple(names) or ((host.default_name,) if create else ())
    _hold(host, chosen, create)
    mine = _asked_listed(host, chosen)
    if mine and len(mine) == len({name.lower() for name in chosen}):
        return Requested(_in_order(mine, chosen))
    theirs = {target.name.lower() for target in mine}
    vms = tuple(name for name in chosen if name.lower() not in theirs)
    lost = lost_clones(host, chosen) if create else ()
    lines: list[str] = []
    try:
        pool = _pool(host)
        if change:
            _marked(host, pool.comment)
        everyone = _members(host, pool)
        if mine:
            listed(host.home, vms=tuple(each.name for each in everyone if each.name))
        new: list[str] = []
        left: list[tuple[Target, str]] = []
        if chosen:
            targets, new = _by_name(host, everyone, vms, create)
        else:
            targets, lines, left = _every(host, everyone, change, unrecorded)
        if change and not past_retire and (retire := retire_refusal(host.fleet, [target.name for target in targets])):
            raise Refused(retire)
        if change:
            targets = [
                _kept(
                    target,
                    address=target.address,
                    shared=target.shared,
                    owned=owned(target, unrecorded=True) if unrecorded else _adopted(target, lost),
                )
                for target in targets
            ]
        unread = [target for target in everyone if target.unread]
        if whole and unread:
            # A member whose deletion ended between the pool's listing and its configuration's read (a sibling's of the
            # same run, review 73's item 1) is gone, not unread: the pool is listed once more, and only a member it
            # still names refuses the read.
            still = {entry.vmid for entry in _pool(host).members if entry.type == QEMU}
            unread = [target for target in unread if target.vmid in still]
        if whole and unread:
            raise Refused(
                f"{unread[0].unread}; and while a member of the pool {host.pool} on {host.name} cannot be read, it may"
                " carry the UUID of a VM asked for, so nothing is deleted: let the token read it, or take it out of the"
                " pool in Proxmox"
            )
        outside = True
        now = time.time()
        waiting = tuple(each for each in lost if each.name in new)
        if new:
            recent = [each.vmid for each in waiting if now - each.at <= DEADLINES["clone"]]
            outside, more = _outside(host, everyone, new, recent)
            lines += more
        if create:
            lines += _elsewhere(host, chosen)
        addressed, more = _addressed(host, targets, everyone) if addresses else (tuple(targets), [])
        lines += more
    except (ProxmoxError, TransportError) as error:
        raise Refused(f"{host.name} could not be read: {sentence(error)}") from None
    if addresses or create:
        _unfiled(host, [target for target in targets if not target.identity or target.identity not in made])
    if addresses and (why := fleet_keys.taken(host, [target.identity for target in targets if target.identity])):
        lines.append(why)
    found = tuple(each.name for each in everyone if each.name)
    if mine:
        addressed = _in_order((*addressed, *mine), chosen)
    return Requested(addressed, tuple(new), tuple(lines), outside, found, waiting, tuple(left))


def _asked_listed(host: Host, chosen: Sequence[str]) -> tuple[Target, ...]:
    """Of the names chosen, the machines machines.yml lists, read with no call to Proxmox: a listed machine that carries
    a name a VM's alias records is refused (listed)."""
    if not chosen:
        return ()
    try:
        placed = tuple(host.layout.origins(list(chosen), any_case=True))
    except hosts.Refused as error:
        raise Refused(sentence(error)) from None
    return listed(host.home, chosen, vms=placed)


def _in_order(targets: Sequence[Target], chosen: Sequence[str]) -> tuple[Target, ...]:
    """targets in the order their names were chosen in, compared in lower case as a lock compares them."""
    order: dict[str, int] = {}
    for index, name in enumerate(chosen):
        order.setdefault(name.lower(), index)
    return tuple(sorted(targets, key=lambda target: order.get(target.name.lower(), len(chosen))))
