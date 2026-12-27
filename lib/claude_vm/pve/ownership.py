"""What is the fleet's: the one rule a member of a host's pool is judged by, and the types a change is made on
(docs/architecture/engine/5-pve.md §16.5).

Ownership is pool membership and a valid record of this engine's in the VM's notes, never a label. `refusal(member)` is
the one check: why a member read from a host's pool is not the fleet's to change, "" where it is, decided from what was
read of it alone (a `Member`), whichever reader read it - engine/fleet.py's, which every changing workflow reads
through, and status's own (card G16), which may not import the engine (card G15's boundary) and judges by this same
function, so that the two never part. It refuses a guest that is no Proxmox VM; a template, which is never a target; a
member whose configuration or record could not be read, one the token holds NoAccess on among them, as its reader says
why; one whose notes hold no record of this engine's, whatever tags it carries (but for a deletion under destroy's
override, `unrecorded`, which lifts that one refusal and no other: card G5); a record of kind template, golden or
build on a VM that is no template, and one that names another VM's UUID, each a copy (a clone sent without a description
carries its source's notes); a VM's record that names no stage; a record that names no UUID, but the first form of the
clone a run made, which that run alone may own, by its own job, which the record names, and its own clone's task, whose
VMID is the member's (`job`, `clone`), before it writes the rest; a VM with no SMBIOS UUID, which is its identity; and
two members with one UUID, both (a restore without unique keeps its source's).

A `Member` the rule may pass is one a reader made from what it read: `Member.read(config, twins=)`, from a VM's
configuration as the client read it (answers.VmConfig) and the record its notes hold, as pve/record.py's parse reads it,
whichever reader asks, and the other members of the pool that carry its UUID, which its reader read beside it and must
say (no default: one configuration knows nothing of the pool). It marks the member read (a field no constructor takes,
which dataclasses.replace and copy.replace leave unset), and `owned` and `building` refuse a Member without that mark,
TypeError: one made by hand, or changed after its read, holds whatever its maker wrote, and the record is the whole of
the rule, so writing a field would be writing the verdict. A Member made by hand still reads as refusal() judges it, for
a sentence. The mark says a configuration was read, not that the pool was, so in lib/ only the reader of the pool calls
Member.read, engine/fleet.py's (and status's, card G16): a workflow owns a VM again through that reader, never through
Member.read of one configuration (ruff's banned names, pyproject.toml, on any line but those two readers' marked ones).

`owned(member)` returns an `Owned`, which nothing else makes but the three roads below beside it (cards E18, E16 and
E17), each marking its own (`Owned.road`): the VM a change may be made on, by its node and VMID, with its name, its
SMBIOS UUID and the digest of the configuration the decision was made from. Made by hand it is a TypeError, and so is a
copy made by `dataclasses.replace`; `NotOwned`, saying why, where `refusal` refuses the member.
The client's writes of a VM (pve/client.py) and engine/record.py's writer take an Owned and refuse anything else, a
read's target above all, and hold the VM at its VMID to the Owned's: each write that reads the VM's configuration first
holds its identity to the Owned's, a deletion its digest too, and a configuration's write sends the Owned's digest, so
that Proxmox refuses it where the configuration is no longer the one the decision was made on, another VM's at that
VMID above all (docs/architecture/failure-modes.md, "VMID allocation is racy").

`building(member, job=, clone=)` returns a `Building`, which nothing else makes either: the VM a golden image is built
in (card E18), or the base template through the API (card E16), the one thing a conversion to a template is made on
(pve/client.py's `to_template`), from a fresh read of a VM whose record is of kind build, or golden or template once the
run has written the golden's or the template's record on it, and names its own UUID, whose job is the asking run's own
and whose VMID its own clone's task made, or its own create's (E16); never a template, never a VM of the
fleet (a record of kind vm), never another run's build VM, never a clone of a golden (whose record names the golden's
UUID). E18's order: the golden's record written on the build VM, read back as a clone would read it, the
Building made from that read, and converted, so that the conversion holds the digest of the configuration that holds
the golden's record.
`build_refusal` says why not, as `refusal` does for `owned`. The two never make one another: an Owned is never
converted, and a Building is never written as a VM of the fleet is.

Two roads beside `owned` make an Owned of what is no VM of the fleet's, each for an image's build alone (cards E18 and
E16) and never by loosening `owned`: `built(member, job=, clone=)`, the asking run's own build VM, at the VMID its own
clone made, or its own create (a `create` Task, E16's), with no record yet but the one line its clone or create was sent
with, naming the run's job (`build_notes`), so its first write is the build's record, or a build's, a golden's or a
template's record naming its own UUID and the run's job, for the build's writes, its stop and
its deletion where the build fails; and `aged(member)`, an image of this engine's whose age alone may delete it: a
golden, a template whose record is a golden's, or a build VM a run left, whose record is a build's or a golden's, each
naming its own UUID and carrying it alone. Its age is its caller's to judge, by proxmox.py's `golden_collectable` and
`build_leftovers`, from the same read, and the deletion holds the digest of that read; an aged Owned of a VM that is no
template, a build VM a run left, which may run, is stopped too on the way to its deletion, the stop holding that digest
as the deletion does, and a golden's never (`Owned.template`). `built_refusal` and `aged_refusal` say why not. A
template's record is read as any member's is, which only these two and `replaced_refusal` read: `refusal` and
`build_refusal` refuse a template first. A third road beside `owned`, `replaced(member, template_id)`, for the seed
route's rebuild alone (card E17): this engine's base template at its ID, a template whose record is a template's naming
its own UUID and carrying it alone, deleted as an aged one is and never stopped; `replaced_refusal` says why not.

Plain code: the standard library, and of the package pve/record.py's rules and pve/answers.py's records of what was read
alone; nothing of engine/, and not the client, which imports it (tests/unit/test_aw_ownership.py).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable

from . import record as block
from .answers import Task, VmConfig

__all__ = [
    "BUILD_NOTES",
    "DELETED_ONLY",
    "IDENTITY",
    "KIND",
    "ROADS",
    "Building",
    "Member",
    "NotOwned",
    "Owned",
    "aged",
    "aged_refusal",
    "build_notes",
    "build_refusal",
    "building",
    "built",
    "built_refusal",
    "image_vm",
    "owned",
    "refusal",
    "replaced",
    "replaced_refusal",
]

# The kind of guest the fleet's members are: a Proxmox VM (card J3 adds the machine that is none).
KIND = "vm"
# The record's kind of a VM a golden image is built in, and of a golden image (pve/record.py's KINDS): the build VM
# carries the first, then the run writes the second on it, reads it back as a clone would, and converts (card E18).
BUILD = "build"
GOLDEN = "golden"
# §16.4
TEMPLATE = "template"
# A VM's identity, its SSH host key's name: this prefix and its SMBIOS UUID (proxmox.ssh_host_key_alias).
IDENTITY = "agent-warehouse-"
# What an Owned made by anything but owned() is told.
MADE_BY_OWNED = (
    "an Owned is made by ownership.owned, built, aged or replaced alone, from a member its check passed: never by"
    " hand, nor by dataclasses.replace of one"
)
ROADS = ("owned", "built", "aged", "replaced")
# §16.5
DELETED_ONLY = ("aged", "replaced")
BUILD_NOTES = "A golden image's build VM of the job {job}, which no fleet command reaches."
# What a Building made by anything but building() is told.
MADE_BY_BUILDING = (
    "a Building is made by ownership.building alone, from a build VM of the asking run's own: never by hand, nor by"
    " dataclasses.replace of one"
)
# What owned() and building() tell a Member no reader made, which nothing else refuses.
NOT_READ = (
    "a member is judged for a change only as a reader made it from what it read (Member.read): never one made by"
    " hand, nor one dataclasses.replace or copy.replace changed after its read"
)
# owned()'s and building()'s own keys to their types' constructors, which nothing else holds.
_MINT = object()
_BUILDING = object()


class NotOwned(Exception):
    """The member is not the fleet's to change, or not the asking run's build VM to make a template: why, as refusal()
    or build_refusal() says it, one sentence."""

    def __init__(self, sentence: str) -> None:
        self.sentence = sentence
        super().__init__(sentence)


@dataclasses.dataclass(frozen=True)
class Member:
    """A member of a host's pool as a reader read it, which is all the one check reads: its name, node and VMID; its
    SMBIOS UUID as its configuration gives it ("" for none) and that configuration's digest ("" where it was not read);
    its kind (vm, a Proxmox VM) and whether it is a template; why its configuration or record could not be read (""
    where they were); what its record names - its kind ("" where its notes hold no record of this engine's), its UUID,
    stage and the job its job line names; the VMIDs of the other members that carry its UUID; and its notes where they
    hold no record (built() alone reads them). Whether a reader made it (Member.read) is its mark, which no constructor
    takes and a copy's change leaves unset: owned() and building() ask it."""

    name: str
    node: str
    vmid: int
    uuid: str = ""
    digest: str = ""
    kind: str = KIND
    template: bool = False
    unread: str = ""
    recorded: str = ""
    record_uuid: str = ""
    stage: str = ""
    job: str = ""
    twins: tuple[int, ...] = ()
    notes: str = ""
    _read: bool = dataclasses.field(default=False, init=False, repr=False, compare=False)

    @classmethod
    def read(cls, config: VmConfig, *, unread: str = "", twins: tuple[int, ...]) -> Member:
        """The member a reader read: its name, node, VMID, SMBIOS UUID, digest and template flag from its configuration
        as the client read it, and its record from its notes there, as pve/record.py's parse reads them (a template's
        too, which only aged() reads: it is never a target), a record parse cannot read making it unread. unread, why
        the reader could not use what it read where it knows (its own typed read refused the record, say), which only
        ever refuses it; twins, the VMIDs of the other members of the pool that carry its UUID, which the reader read
        beside it: a keyword with no default, since one configuration says nothing of the pool beside it, so that its
        reader says what it read there, () where no other member carries the UUID. The one maker of a Member owned() and
        building() judge, whichever reader asks: engine/fleet.py's reader of the pool alone in lib/, and status's (card
        G16)."""
        if not isinstance(config, VmConfig):
            raise TypeError("a member is read from its configuration as the client read it, an answers.VmConfig")
        if not isinstance(unread, str):
            raise TypeError("why a member could not be used is a sentence")
        if not isinstance(twins, tuple) or not all(isinstance(vmid, int) for vmid in twins):
            raise TypeError("a member's twins are the VMIDs that carry its UUID")
        found: dict[str, str | tuple[str, ...]] | None = None
        if not unread:
            whose = f"VM {config.vmid}'s"
            try:
                found = block.parse(config.description)
            except block.Unreadable as refused:
                unread = f"{block.Unreadable(refused.why, whose)}: it is never changed or deleted"
        fields = found or {}
        member = cls(
            config.name,
            config.node,
            config.vmid,
            uuid=config.identity,
            digest=config.digest,
            kind=KIND,
            template=config.template,
            unread=unread,
            recorded=str(fields.get("kind") or ""),
            record_uuid=str(fields.get("uuid") or ""),
            stage=str(fields.get("stage") or ""),
            job=block.job_of(fields.get("job")),
            twins=twins,
            notes=str(config.description or "") if found is None and not unread else "",
        )
        object.__setattr__(member, "_read", True)
        return member

    @property
    def said(self) -> str:
        """The member as a sentence names it: its name and VMID."""
        return f"{self.name} (VMID {self.vmid})" if self.name else f"the VM with no name (VMID {self.vmid})"


@dataclasses.dataclass(frozen=True, init=False)
class Owned:
    """A VM a change may be made on, which owned() makes, or built() or aged() for a golden image's: its name, node,
    VMID, SMBIOS UUID, the digest of the configuration its check passed it on, whether it is a template, and road, the
    one that made it. Every write of a VM's takes one; the record's and the label's an owned() one alone, an aged() one
    a deletion alone, and a stop on the way to it where it is no template (a build VM a run left)."""

    name: str
    node: str
    vmid: int
    uuid: str
    digest: str
    template: bool
    _road: str

    def __init__(self, *made: object, **given: object) -> None:
        if given or len(made) != 3 or made[1] is not _MINT or not isinstance(made[0], Member) or made[2] not in ROADS:
            raise TypeError(MADE_BY_OWNED)
        member = made[0]
        object.__setattr__(self, "_road", made[2])
        for field, value in (
            ("name", member.name),
            ("node", member.node),
            ("vmid", member.vmid),
            ("uuid", member.uuid),
            ("digest", member.digest),
            ("template", member.template),
        ):
            object.__setattr__(self, field, value)

    @property
    def identity(self) -> str:
        """The VM's identity, the name its SSH host key is filed under: agent-warehouse-<its SMBIOS UUID>."""
        return f"{IDENTITY}{self.uuid}"

    @property
    def said(self) -> str:
        """The VM as a sentence names it: its name and VMID."""
        return f"{self.name} (VMID {self.vmid})" if self.name else f"the VM with no name (VMID {self.vmid})"

    @property
    def road(self) -> str:
        """The function that made it, one of ROADS: owned for a VM of the fleet, built and aged for an image's."""
        return self._road


@dataclasses.dataclass(frozen=True, init=False)
class Building:
    """A build VM of the asking run's own, which building() alone makes: the VM a golden image is built in, the one
    thing a conversion to a template is made on. Its name, its node and VMID, its SMBIOS UUID and the digest of the
    configuration it was judged on (the module's docstring)."""

    name: str
    node: str
    vmid: int
    uuid: str
    digest: str

    def __init__(self, *made: object, **given: object) -> None:
        if given or len(made) != 2 or made[1] is not _BUILDING or not isinstance(made[0], Member):
            raise TypeError(MADE_BY_BUILDING)
        member = made[0]
        for field, value in (
            ("name", member.name),
            ("node", member.node),
            ("vmid", member.vmid),
            ("uuid", member.uuid),
            ("digest", member.digest),
        ):
            object.__setattr__(self, field, value)

    @property
    def said(self) -> str:
        """The VM as a sentence names it: its name and VMID."""
        return f"{self.name} (VMID {self.vmid})" if self.name else f"the VM with no name (VMID {self.vmid})"


def _cloned(member: Member, clone: Task | None) -> bool:
    """Whether clone is the task of a clone, or a create, that made member: its Task, as the asking run's own call gave
    it (pve/client.py's clone, pve/storage.py's create_from_import) or its own job record keeps it, for member's node
    and VMID. Never read from the member or its record, which anyone may write."""
    if not isinstance(clone, Task) or clone.kind not in ("clone", "create"):
        return False
    return clone.vmid == member.vmid and clone.node == member.node


def _twins(member: Member) -> str:
    """The sentence that refuses a member that carries one UUID with others, "" for one that carries its own alone."""
    if not member.twins:
        return ""
    others = ", ".join(str(vmid) for vmid in member.twins)
    return (
        f"{member.said} carries one UUID with VMID {others}, as a restore without unique leaves them, so nothing tells"
        " them apart: none of them is changed"
    )


def twins(configs: Iterable[VmConfig]) -> dict[int, tuple[int, ...]]:
    """Each VMID of configs, the members of the pool read beside it, templates too, with the VMIDs of the others that
    carry its UUID, which Member.read takes as its twins: () for one that carries its own alone or none. The one rule of
    which members are twins, which every reader of the pool calls (engine/fleet.py's targets, aw status's reader), so
    that status and every changing verb never part."""
    read = list(configs)
    return {
        config.vmid: tuple(
            other.vmid
            for other in read
            if config.identity and other.identity == config.identity and other.vmid != config.vmid
        )
        for config in read
    }


def refusal(member: Member, job: str = "", clone: Task | None = None, *, unrecorded: bool = False) -> str:
    """Why member is not the fleet's to change, "" where it is: the one check, decided from what was read of it alone,
    never from a label (see the module's docstring). job and clone are the asking run's own: its job's ID, and the task
    its own clone call answered (or its own job record keeps), given only by the run that cloned the member, whose
    first form names that job and is at that clone's VMID; never read from the member or its record. unrecorded is
    destroy's override alone (destroy_allow_unrecorded, card G5): it lifts the one refusal of a member whose notes hold
    no record of this engine's, and nothing else - a template, a member unread, one with no SMBIOS UUID, which its
    deletion is held to, and twins are refused all the same, and a record of any form is judged as ever."""
    said = member.said
    if member.kind != KIND:
        return f"{said} is no Proxmox VM, which is all this host's runs change"
    if member.template:
        return f"{said} is a template, which is never a target"
    if member.unread:
        return member.unread
    if not member.recorded:
        if unrecorded is not True:
            return (
                f"{said} is a member of the pool with no record of this engine's in its notes, so this fleet did not"
                " make it, whatever tags it carries: it is never changed or deleted"
            )
        if not member.uuid:
            return (
                f"{said} has no record of this engine's and no SMBIOS UUID in its configuration, which its deletion is"
                " held to: it is never deleted"
            )
        return _twins(member)
    if member.recorded != KIND:
        return (
            f"{said} holds a {member.recorded}'s record and is no template, so it is a copy of another's notes (a clone"
            " sent without a description carries its source's record): it is never changed or deleted"
        )
    if not member.stage:
        return f"{said}'s record names no stage, which a VM's record does: it is never changed or deleted"
    if not member.record_uuid:
        first = block.first_form({"kind": member.recorded, "stage": member.stage})
        if not first:
            return (
                f"{said}'s record names no UUID, which only a VM's first form, at the stage cloning, may: it is never"
                " changed or deleted"
            )
        if not (job and member.job == job and _cloned(member, clone)):
            return (
                f"{said}'s record is still the first form its clone carries, which names no UUID: only the run that"
                " cloned it, by its own job and its own clone's task, writes the rest, and nothing else tells it from a"
                f" copy. Once that run has ended, nothing will: delete VMID {member.vmid} in Proxmox, then run this"
                " again"
            )
        if not member.uuid:
            return (
                f"{said} has no SMBIOS UUID in its configuration, which is a VM's identity here: set an smbios1 UUID"
                " for it in Proxmox"
            )
    elif not member.uuid or block.copied({"uuid": member.record_uuid}, member.uuid):
        return (
            f"{said}'s record names another VM's UUID ({member.record_uuid}), so it is a copy of that VM's notes, as a"
            " clone carries its source's: it is never changed or deleted"
        )
    return _twins(member)


def owned(member: Member, *, job: str = "", clone: Task | None = None, unrecorded: bool = False) -> Owned:
    """The Owned a change on member is made through, where the fleet may change it: NotOwned, saying why, where
    refusal() says it may not; TypeError for a member no reader made (Member.read), which it passes. job and clone: the
    asking run's own job and its own clone's task, which own the first form of the clone it made (refusal());
    unrecorded, destroy's override alone (refusal()), whose Owned is a deletion's: engine/destroy.py asks for it, and
    engine/fleet.py carries it here, the one road in lib/ (tests/unit/test_aw_destroy.py's scan). The one gate every
    change passes, and the one maker of an Owned of the fleet's (built() and aged() make an image's)."""
    if not isinstance(member, Member):
        raise TypeError("owned() judges a Member, what a reader read of a member of the pool")
    why = refusal(member, job, clone, unrecorded=unrecorded)
    if why:
        raise NotOwned(why)
    if not member._read:
        raise TypeError(NOT_READ)
    return Owned(member, _MINT, "owned")


def build_refusal(member: Member, job: str = "", clone: Task | None = None) -> str:
    """Why member is not a build VM of the asking run's own, which it may make a template, "" where it is: a VM that is
    no template, whose record is of kind build, or golden or template once the run has written that record on it (card
    E18's order: the record written, read back as a clone would read it, the Building made from that read, then the
    conversion, which holds that read's digest), and names its own UUID and the asking run's job, at the VMID the
    asking run's own clone or create made (job and clone, as refusal() takes them), carrying its UUID alone. A clone of
    a golden carries the golden's record, which names the golden's UUID, not its own: a copy, refused."""
    said = member.said
    if member.kind != KIND:
        return f"{said} is no Proxmox VM, which is all this host's runs change"
    if member.template:
        return f"{said} is a template already, which is never made one again"
    if member.unread:
        return member.unread
    if not member.recorded:
        return (
            f"{said} has no record of this engine's in its notes, so it is no build VM of this engine's: it is never"
            " made a template"
        )
    if member.recorded == KIND:
        return f"{said} holds a VM's record, a VM of the fleet, which is never made a template"
    if member.recorded not in (BUILD, GOLDEN, TEMPLATE):
        return (
            f"{said} holds a {member.recorded}'s record and is no template, so it is a copy of another's notes: it is"
            " never made a template"
        )
    if not member.uuid:
        return (
            f"{said} has no SMBIOS UUID in its configuration, which is a VM's identity here: set an smbios1 UUID for it"
            " in Proxmox"
        )
    if not member.record_uuid or block.copied({"uuid": member.record_uuid}, member.uuid):
        return (
            f"{said}'s {member.recorded} record does not name its own UUID, so it is a copy of another's notes (a clone"
            " of a golden carries the golden's): it is never made a template"
        )
    if not (job and member.job == job):
        return (
            f"{said} is the build VM of another run's job, or of none: only the run whose job its record names makes"
            " it a template"
        )
    if not _cloned(member, clone):
        return f"{said} is not the VM the asking run's own clone made: it is never made a template"
    return _twins(member)


def building(member: Member, *, job: str, clone: Task) -> Building:
    """The Building a conversion of member to a template is made on, where it is a build VM of the asking run's own:
    NotOwned, saying why, where build_refusal() says it is not; TypeError for a member no reader made (Member.read).
    job and clone: the asking run's own job and its own clone's task (refusal()). The one maker of a Building."""
    if not isinstance(member, Member):
        raise TypeError("building() judges a Member, what a reader read of a member of the pool")
    why = build_refusal(member, job, clone)
    if why:
        raise NotOwned(why)
    if not member._read:
        raise TypeError(NOT_READ)
    return Building(member, _BUILDING)


def build_notes(job: str) -> str:
    """The one line of notes a build VM's clone is sent with for the run of job, which built() holds a VM with no
    record to: ValueError for a job that is not one line of plain words."""
    if not isinstance(job, str) or not job.strip() or job != job.strip() or any(not each.isprintable() for each in job):
        raise ValueError("a build VM's notes name the run's job, one line of plain text")
    return BUILD_NOTES.format(job=job)


def built_refusal(member: Member, job: str = "", clone: Task | None = None) -> str:
    """Why member is not the asking run's own build VM to write, stop or delete, "" where it is: no template, at the
    VMID its own clone or create made (job and clone, as refusal() takes them), with no record yet, or a build's, a
    golden's or a template's naming its own UUID and that run's job, carrying its UUID alone (the module's
    docstring)."""
    said = member.said
    if member.kind != KIND:
        return f"{said} is no Proxmox VM, which is all this host's runs change"
    if member.template:
        return f"{said} is a template, which no build writes"
    if member.unread:
        return member.unread
    if not _cloned(member, clone):
        return f"{said} is not the VM the asking run's own clone made: no build writes it"
    if not member.uuid:
        return f"{said} has no SMBIOS UUID in its configuration, which is a VM's identity here"
    if not member.recorded and not (job and member.notes.strip() == build_notes(job)):
        return (
            f"{said} holds no record, nor the one line the asking run's clone gave its build VM: it is no build VM of"
            " this run's, and no build writes or deletes it"
        )
    if member.recorded:
        if member.recorded not in (BUILD, GOLDEN, TEMPLATE):
            return f"{said} holds a {member.recorded}'s record, which is no build's: no build writes it"
        if not member.record_uuid or block.copied({"uuid": member.record_uuid}, member.uuid):
            return f"{said}'s {member.recorded} record does not name its own UUID, so it is a copy of another's notes"
        if not (job and member.job == job):
            return f"{said} is the build VM of another run's job, or of none: no build of this run's writes it"
    return _twins(member)


def built(member: Member, *, job: str, clone: Task) -> Owned:
    """The Owned the asking run's own build VM is written, stopped or deleted through: NotOwned, saying why, where
    built_refusal() says it is not; TypeError for a member no reader made (Member.read)."""
    if not isinstance(member, Member):
        raise TypeError("built() judges a Member, what a reader read of a member of the pool")
    why = built_refusal(member, job, clone)
    if why:
        raise NotOwned(why)
    if not member._read:
        raise TypeError(NOT_READ)
    return Owned(member, _MINT, "built")


def aged_refusal(member: Member) -> str:
    """Why member is not an image of this engine's that its age alone may delete, "" where it is: a template whose
    record is a golden's, or a VM that is no template whose record is a build's or a golden's, each naming its own UUID
    and carrying it alone (the module's docstring). Its age is not judged here."""
    said = member.said
    if member.kind != KIND:
        return f"{said} is no Proxmox VM, which is all this host's runs change"
    if member.unread:
        return member.unread
    if member.recorded not in ((GOLDEN,) if member.template else (BUILD, GOLDEN)):
        return (
            f"{said} has no record of a golden's or a build's of this engine's in its notes, so this fleet did not"
            " make it as one: it is never deleted by its age"
        )
    if not member.uuid or not member.record_uuid or block.copied({"uuid": member.record_uuid}, member.uuid):
        return f"{said}'s {member.recorded} record does not name its own UUID, so it is a copy: it is never deleted"
    return _twins(member)


def image_vm(member: Member) -> bool:
    """Whether member is a golden image's build VM of this engine's, whichever run's: no template, its record a build's
    naming its own UUID. Every reader of the pool leaves it out by this one rule."""
    return not member.template and member.recorded == BUILD and not aged_refusal(member)


def aged(member: Member) -> Owned:
    """The Owned an image of this engine's is deleted through once its age says so: NotOwned, saying why, where
    aged_refusal() says it is not one; TypeError for a member no reader made (Member.read)."""
    if not isinstance(member, Member):
        raise TypeError("aged() judges a Member, what a reader read of a member of the pool")
    why = aged_refusal(member)
    if why:
        raise NotOwned(why)
    if not member._read:
        raise TypeError(NOT_READ)
    return Owned(member, _MINT, "aged")


def replaced_refusal(member: Member, template_id: int) -> str:
    """Why member is not this engine's base template at template_id, which the seed route's rebuild deletes first,
    "" where it is (the module's docstring)."""
    said = member.said
    if member.kind != KIND:
        return f"{said} is no Proxmox VM, which is all this host's runs change"
    if member.vmid != template_id:
        return f"{said} is not at the base template's ID, {template_id}: no rebuild of it deletes it"
    if member.unread:
        return member.unread
    if not member.template or member.recorded != TEMPLATE:
        return (
            f"{said} is no template with a record of this engine's base template in its notes, so this fleet did not"
            " make it as one: no rebuild deletes it"
        )
    if not member.uuid or not member.record_uuid or block.copied({"uuid": member.record_uuid}, member.uuid):
        return f"{said}'s {member.recorded} record does not name its own UUID, so it is a copy: it is never deleted"
    return _twins(member)


def replaced(member: Member, template_id: int) -> Owned:
    """The Owned this engine's base template at template_id is deleted through before the seed route builds it
    again: NotOwned, saying why, where replaced_refusal() says it is not one; TypeError for a member no reader made
    (Member.read)."""
    if not isinstance(member, Member):
        raise TypeError("replaced() judges a Member, what a reader read of a member of the pool")
    why = replaced_refusal(member, template_id)
    if why:
        raise NotOwned(why)
    if not member._read:
        raise TypeError(NOT_READ)
    return Owned(member, _MINT, "replaced")
