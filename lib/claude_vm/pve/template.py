"""The base template judged against what its settings would build, from what was read of it: plain code with no
client, by which `deploy` and `status` judge alike (docs/architecture/engine/5-pve.md §16.5).

Every VM of the fleet is a full clone of the base template, so the template is what each VM starts as.
engine/template.py's `compare` reads the template through the API with the engine's one token and judges what it read
here; `status`, which may not import the engine (card G15), reads it through the same client class, made by
fleet/opened.py's client_for, and judges it by these same functions (card G16), so both say the same outcome in the same
lines, the record's UUID held here whichever reader read it, and each field's form by the reader (below). Nothing here
reads or sends anything: it imports nothing of engine/ and not the client (tests/unit/test_aw_engine_template.py).

`wanted(settings)` is what a build makes, field by field, in the fields lib/claude_vm/proxmox.py compares a
template on (`TEMPLATE_FIELDS`): first the settings every clone inherits from it, its CPU type, OS type, bridge and
storage, and the SCSI controller, guest agent, serial port and display every build gives it; then what went into its
disk, which its configuration cannot show and its record keeps: the build steps' version (`BUILD`), the image's URL
and the packages put into the image (none without the guest agent, which is what puts them there). It is the one
definition of a template: the build (card E12) makes one from it, and the judgement holds one to it. The settings are a
run's against one host, every row's value as fleet/overrides.py's `resolve` gives it (`{name: found.value for name,
found in resolve(home, host).items()}`); an option of the build's (`OPTIONS`) is its row's, and is otherwise the
row's default, which a test holds equal.

`judge(base, entry, config, found, want, readable=)` says what the guest at the base template's ID is: `base` the
template the settings name (`Base.of`), `entry` its entry in the cluster's listing (None where none is listed at the
ID, `at`), `config` its configuration, `found` its record and `want` what a build makes. `found` is what reading the
record gave, by either reader: its fields, as pve/record.py's `parse` gives them or engine/record.py's `Record.fields`
renders them, None where the notes hold no record of this engine's, or the Unreadable the read raised, a `Copy` among
them. Whichever reader made it, `judge` holds the record to the guest's own UUID itself, by pve/record.py's rules: one
that names none (only a VM's first form may, `first_form`) or another guest's (a copy, `copied`) is refused with the
sentence engine/record.py's `read` gives it. Each field's form is the reader's: engine/record.py's `read` holds every
one; `parse` holds a block's shape alone, so a value of the wrong form that it passes is judged as it stands.

`listed(base, entry, readable=)` is what the listing alone says, and None where the guest's configuration is to be
read, so that a reader reads a configuration only where it is judged: a qemu guest at the ID, in the fleet's pool, on
`proxmox_node`. `custom(listing, config, ...)` judges a template of the person's own. Each says one of `OUTCOMES`, in a
`Compared`:

- `missing`: no guest has the template's ID, which is said only where the token may read that ID (`readable`), so
  that a guest there would have been listed: with `proxmox_audit_scope: node`, its default, the token holds `VM.Audit`
  on `/vms` (card E1). What the token holds is asked of Proxmox itself (GET /access/permissions at `/vms/<ID>`, which
  needs no privilege), not read off the setting, so a token that holds less than its setting says reads `unseen`,
  never `missing`.
- `unseen`: nothing is listed at the template's ID, and the token may not read that ID: with `proxmox_audit_scope:
  pool` a guest outside the pool is invisible, so missing cannot be told from another's guest, and the build asks the
  host over root SSH before it makes anything (card E12).
- `same`: this engine's template, as its settings would build it.
- `different`: this engine's template, with a line for each difference, `<field> <has> → <wanted>`, from proxmox.py's
  `proxmox_template_drift`. Under `proxmox_template_rebuild: false` a difference is only said,
  with the `deploy --only template` line, and the template is kept and cloned from as it is, as deploy clones
  from it (`usable`).
- `cut`: a VM that a build of this engine's made at the template's ID and was cut short before it ended, left there:
  no template, a member of the pool on `proxmox_node`, named the template's name, its notes the build's record (kind
  `build`) naming its own UUID and the run that made it (`Compared.job`), which a build over root SSH removes first,
  where that run is one of this computer's that has ended, and then builds the template.
- `refused`: the guest at the template's ID is not this project's build, or is where no clone could use it, said in
  one sentence with the way on, and left as it is, never rebuilt: a container; a guest that is no member of the
  fleet's pool; a template on another node than `proxmox_node`; a VM that is no template and no cut build's; a template
  of another name; and a template whose notes hold no record of this engine's build, one it cannot read, a copy of
  another VM's, or a record of another kind. Whether it is a template, and its name, are read from its own
  configuration, never the listing's, which lags what a run just did by up to ten seconds, as the build's own last look
  at it would meet.
- `custom`: `proxmox_template_custom` names a template of the person's own, which is only read and cloned, never
  compared or rebuilt, and held by proxmox.py's `custom_template_problems` to what a clone needs: `why` holds each
  thing it lacks, with what fixes it, and then nothing is made from it. Where the token may not read the guests
  outside its pool and none of that name is listed, it is `unseen` too, said with the `init` line: init grants the
  token `VM.Audit` and `VM.Clone` on that template's own path (card E1), never on the pool, whose role would reach it.

A template is this engine's only where its notes hold engine/record.py's record of kind `template`, written for that
template (its own UUID, which a template's record names from its first write: only a VM's first form names none), and
it is a member of the pool: anything else at the ID is refused and left, so that no VM of the new engine stands on a
template it may not rebuild, and a person's own template at the ID is never destroyed. A person's own template is
cloned only where `proxmox_template_custom` names it. The image's digest the record keeps is said nowhere and never
compared.

The judgement does not read the cloud-init drive (card E12's L4): `cloud_init(config)` says whether a configuration has
one, which `deploy` reads before it clones (card G3) and before it calls its template the same (card E13), and
`Compared.without_drive` says the template that lacks it. `Compared.unbuilt` is the one sentence a run with no terminal
says where the template is to be built and the run has no standing way to build it (card E13), which NEXT STEPS and
`status` say as it is.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping

from .. import proxmox
from ..schema.printer import said
from ..schema.words import Line
from ..text import one_line
from .answers import Resource, VmConfig
from .record import NO_UUID, Copy, Unreadable, copied, first_form, job_of

__all__ = [
    "BUILD",
    "OPTIONS",
    "OUTCOMES",
    "Base",
    "Compared",
    "at",
    "cloud_init",
    "custom",
    "custom_id",
    "judge",
    "listed",
    "named",
    "option",
    "wanted",
]

# The build steps' own version. Raise it whenever a change to them changes what a template is - a qm option, a step of
# the image tool, a package the build adds - and every template built before is rebuilt by the next deploy.
BUILD = 1

# The settings every build gives a template, which no setting changes.
SCSIHW = "virtio-scsi-pci"
SERIAL0 = "socket"
VGA = "serial0"
AGENT = "1"

# The options a build reads, each with its row's default, which tests/unit/test_aw_engine_template.py holds equal
# (fleet/registry.py). The template's bridge and storage are the rows proxmox_bridge and proxmox_storage unless their
# own rows name others.
OPTIONS: Mapping[str, object] = {
    "proxmox_template_cpu_type": "host",
    "proxmox_template_ostype": "l26",
    "proxmox_template_image_url": (
        "https://cloud-images.ubuntu.com/minimal/releases/noble/release/ubuntu-24.04-minimal-cloudimg-amd64.img"
    ),
    "proxmox_template_install_guest_agent": True,
    "proxmox_template_customize_packages": ("qemu-guest-agent",),
    # The boot disk a VM is resized as, and a template of the person's own is held to having.
    "proxmox_vm_disk": "scsi0",
    # What a build reads besides (card E12): the image's checksum, Ubuntu's signed list beside the default image; the
    # template's cores and memory, which every clone is given unless it is sized; and whether the build installs the
    # image tool on the host.
    "proxmox_template_image_checksum": (
        "sha256:https://cloud-images.ubuntu.com/minimal/releases/noble/release/SHA256SUMS"
    ),
    "proxmox_template_cores": 2,
    "proxmox_template_memory_mb": 2048,
    "proxmox_template_manage_libguestfs": True,
}
# The options that fall back to a row of the table where they are empty, by the row.
FROM_ROWS = {"proxmox_template_bridge": "proxmox_bridge", "proxmox_template_storage": "proxmox_storage"}

# What the judgement says of the template.
MISSING, UNSEEN, SAME, DIFFERENT, REFUSED, CUSTOM, CUT = OUTCOMES = (
    "missing",
    "unseen",
    "same",
    "different",
    "refused",
    "custom",
    "cut",
)

# The privilege a token must hold at a guest's ACL path to see it listed and read it.
AUDIT = "VM.Audit"
# The ACL path every guest's own is under, and what reaches all of them.
GUESTS = "/vms"
# The most characters of a name Proxmox gave that a sentence says, and of a line of a difference.
NAME_MOST = 100
LINE_MOST = 300
# A drive of a VM's configuration, by its key: what a cloud-init drive is among (proxmox.py's custom template check).
DRIVE = re.compile(r"(ide|scsi|sata|virtio)\d+")
# The outcomes a build is for: nothing at the ID, an ID the token may not read, this engine's that differs, a cut build.
BUILT_FOR = (MISSING, UNSEEN, DIFFERENT, CUT)


def _plain(text: str, most: int = NAME_MOST) -> str:
    """What Proxmox gave, made one line of plain text before a sentence says it: a guest's name, its node, a
    difference's line."""
    return one_line(text, most)


def option(settings: Mapping[str, object], name: str) -> object:
    """A build's option: the settings' value where they give one, else its row's (FROM_ROWS), else its default."""
    if name in FROM_ROWS and settings.get(name) in (None, ""):
        return settings[FROM_ROWS[name]]
    if name in settings:
        return settings[name]
    return OPTIONS[name]


def wanted(settings: Mapping[str, object]) -> dict[str, str]:
    """What a build makes, by proxmox.py's TEMPLATE_FIELDS, each as a string as proxmox_template_drift compares it: the
    settings every clone inherits, then the build's version, the image's URL and the packages put into the image,
    comma-joined, none without the guest agent."""
    if not isinstance(settings, Mapping):
        raise TypeError("the settings are a mapping of each setting's name to its value")
    packages = option(settings, "proxmox_template_customize_packages")
    if not isinstance(packages, (list, tuple)) or not all(isinstance(package, str) for package in packages):
        raise TypeError("proxmox_template_customize_packages is a list of packages' names")
    agent = option(settings, "proxmox_template_install_guest_agent") is True
    made = {
        "cpu": str(option(settings, "proxmox_template_cpu_type")),
        "ostype": str(option(settings, "proxmox_template_ostype")),
        "bridge": str(option(settings, "proxmox_template_bridge")),
        "storage": str(option(settings, "proxmox_template_storage")),
        "scsihw": SCSIHW,
        "agent": AGENT,
        "serial0": SERIAL0,
        "vga": VGA,
        "build": str(BUILD),
        "image": str(option(settings, "proxmox_template_image_url")),
        "packages": ",".join(packages) if agent else "",
    }
    return {field: made[field] for field in proxmox.TEMPLATE_FIELDS}


@dataclasses.dataclass(frozen=True)
class Compared:
    """What the judgement found: its outcome (one of OUTCOMES); the template's name and its ID (a custom template's
    where one was found, else None); the node VMs are cloned on and the fleet's pool; for different, a line for each
    difference and whether rebuilding is on; for refused, and custom where it lacks something, why, each a sentence;
    the line deploy --only template is said with where a difference is kept, or for a template of the person's own
    that the token may not read, the init line that grants it; whether the template is one of the person's own,
    which proxmox_template_custom names; the identity of the guest judged, the SMBIOS UUID its configuration gave
    ("" where none was read), which a build holds the guest to before it acts on it (card E12); and for cut, the job
    of the run whose build left it."""

    outcome: str
    name: str
    template_id: int | None
    node: str
    pool: str
    differences: tuple[str, ...] = ()
    why: tuple[str, ...] = ()
    rebuild: bool = True
    line: Line | None = None
    custom: bool = False
    identity: str = ""
    job: str = ""

    def __post_init__(self) -> None:
        if self.outcome not in OUTCOMES:
            raise ValueError(f"a comparison's outcome is one of {', '.join(OUTCOMES)}")
        if (self.outcome == CUT) != bool(self.job):
            raise ValueError("a cut build's VM, and nothing else, is said with the job of the run that left it")
        if self.outcome == UNSEEN and self.custom and (self.line is None or self.line.verb != "init"):
            raise ValueError("a template of the person's own that the token may not read is said with the init line")

    @property
    def usable(self) -> bool:
        """Whether a VM may be cloned from it as it is: this engine's template as its settings would build it, or one
        whose differences are kept under proxmox_template_rebuild: false, as deploy clones from it, or a
        template of the person's own that lacks nothing a clone needs."""
        return (
            self.outcome == SAME
            or (self.outcome == DIFFERENT and not self.rebuild)
            or (self.outcome == CUSTOM and not self.why)
        )

    @property
    def refused(self) -> bool:
        """Whether it is refused, and nothing is to be built over it or cloned from it: refused, or a template of the
        person's own that lacks something."""
        return self.outcome == REFUSED or (self.outcome == CUSTOM and bool(self.why))

    def said(self) -> str:
        """One sentence a person reads, which status and NEXT STEPS say as it is."""
        at = f'The base template "{self.name}" ({self.template_id})'
        if self.outcome == MISSING:
            return f'The base template "{self.name}" is not on the host: no guest has its ID, {self.template_id}.'
        if self.outcome == SAME:
            return f"{at} is as its settings would build it."
        if self.outcome == DIFFERENT:
            differs = f"{at} differs from its settings: {'; '.join(self.differences)}."
            if self.rebuild:
                return differs
            # The line said apart, so that nothing Proxmox or the record gave is read as a sentence's field.
            line = said("{line}", {"line": self.line})
            kept = "It is kept as it is, since proxmox_template_rebuild is false: with it true,"
            return f"{differs} {kept} {line} rebuilds it."
        if self.outcome == UNSEEN and self.custom:
            # The line said apart, as above; init grants the template's own path, since the pool's role would reach it.
            line = said("{line}", {"line": self.line})
            return (
                f'The template "{self.name}" (proxmox_template_custom) is not among the guests the engine\'s token may '
                f"read, which are its pool {self.pool}'s alone (proxmox_audit_scope: pool): {line} grants the token "
                "VM.Audit and VM.Clone on that template alone, which stays out of the pool."
            )
        if self.outcome == UNSEEN:
            return (
                f'No guest with the ID of the base template "{self.name}", {self.template_id}, is among those the '
                f"engine's token may read, and it may read none outside the pool {self.pool} (proxmox_audit_scope: "
                "pool): whether that ID is free cannot be told through the API, so a build asks the host over root SSH "
                "first."
            )
        if self.outcome == CUSTOM and not self.why:
            return f'The template "{self.name}" ({self.template_id}), yours, is only read and cloned.'
        if self.outcome == CUT:
            return (
                f'ID {self.template_id} holds the VM a build of the base template "{self.name}" left when it was cut '
                f"short (job {_plain(self.job)}): a build over root SSH removes it first, where that run has ended."
            )
        if self.outcome == CUSTOM:
            return (
                f'The template "{self.name}" (proxmox_template_custom) cannot be cloned: {"; ".join(self.why)}. '
                "Nothing is made from it (docs/guides/base-image.md)."
            )
        return " ".join(self.why)

    def unbuilt(self, host: str, why: str) -> str:
        """What a run with no terminal says where this base template is to be built (missing, unseen, or differing
        under proxmox_template_rebuild: true) and root SSH to host gives the run no standing way to build it (why, in
        plain words): what it has and what is wanted, as said; that this run cannot build it, and why; and the deploy
        --only template line to run at a terminal. NEXT STEPS and status say it as it is (card E13)."""
        if self.custom or self.outcome not in BUILT_FOR or (self.outcome == DIFFERENT and not self.rebuild):
            raise ValueError("only a base template that is missing, unseen or to be rebuilt is built")
        line = said("{line}", {"line": self.line})
        return (
            f"{self.said()} This run cannot build it on {_plain(host)}: root SSH to the host does not answer with "
            f"nobody asked ({_plain(why, LINE_MOST)}), and there is no terminal here to ask at. Run {line} at a "
            "terminal."
        )

    def without_drive(self, storage: str) -> str:
        """What is said of this engine's base template, judged as its settings would build it or its difference kept,
        whose configuration has no cloud-init drive (cloud_init): it is not called the same, and nothing is cloned from
        it, since a VM's user and keys reach it by that drive; the way on (card E13)."""
        line = said("{line}", {"line": self.line})
        return (
            f'The base template "{self.name}" ({self.template_id}) has no cloud-init drive, which a VM\'s user and '
            "keys reach it by, so it is not as its settings would build it and no VM is cloned from it: give it one "
            f"(qm set {self.template_id} --ide2 {_plain(storage)}:cloudinit), or remove it in Proxmox (qm destroy "
            f"{self.template_id}) and run {line}, which builds it again."
        )


@dataclasses.dataclass(frozen=True)
class Base:
    """The base template the settings name, and where it is judged: its name and ID, the node VMs are cloned on, the
    fleet's pool, whether a difference rebuilds it (proxmox_template_rebuild), and the deploy --only template line, for
    the host a line names."""

    name: str
    template_id: int
    node: str
    pool: str
    rebuild: bool
    line: Line

    @classmethod
    def of(cls, settings: Mapping[str, object], *, pool: str, host_flag: str) -> Base:
        """The base template settings name: the run's against one host, every row's value (the module's docstring);
        pool is the fleet's pool there, and host_flag the host a line names, as the printer of a command takes it (""
        where the fleet has one host)."""
        template_id = settings["proxmox_template_vmid"]
        if isinstance(template_id, bool) or not isinstance(template_id, int):
            raise TypeError("proxmox_template_vmid is a whole number")
        return cls(
            name=str(settings["proxmox_template_name"]),
            template_id=template_id,
            node=str(settings["proxmox_node"]),
            pool=pool,
            rebuild=settings["proxmox_template_rebuild"] is True,
            line=Line("deploy", {"only": "template"}, host_flag=host_flag),
        )

    def compared(
        self,
        outcome: str,
        *,
        differences: tuple[str, ...] = (),
        why: tuple[str, ...] = (),
        identity: str = "",
        job: str = "",
    ) -> Compared:
        """What the judgement found of this template: outcome, with the differences, why, the identity judged, and the
        job of the run whose cut build it is."""
        return Compared(
            outcome,
            self.name,
            self.template_id,
            self.node,
            self.pool,
            differences=differences,
            why=why,
            rebuild=self.rebuild,
            line=self.line,
            identity=identity,
            job=job,
        )

    def refused(self, why: str, identity: str = "") -> Compared:
        return self.compared(REFUSED, why=(why,), identity=identity)


def at(listing: tuple[Resource, ...], template_id: int) -> Resource | None:
    """The guest the cluster lists at template_id, any kind, or None."""
    return next((entry for entry in listing if entry.vmid == template_id), None)


def _what(entry: Resource) -> str:
    """A guest as the listing names it, for a sentence."""
    kind = "a template" if entry.template else "a VM"
    return f'{kind} named "{_plain(entry.name)}"' if entry.name else "a guest"


def listed(base: Base, entry: Resource | None, *, readable: bool) -> Compared | None:
    """What the cluster's listing alone says of the guest at base's ID, entry (None where none is listed there):
    missing where none is and the token may read that ID (readable), unseen where it may not; refused for a container,
    a guest that is no member of the pool, or one on another node; None where the guest's configuration is to be read
    and judged (judge)."""
    if entry is None:
        return base.compared(MISSING if readable else UNSEEN)
    other = "choose another proxmox_template_vmid for the base template"
    if entry.type != "qemu":
        return base.refused(
            f'ID {base.template_id} holds a container, not the base template "{base.name}": it is left as it is; '
            f"{other}."
        )
    if entry.pool != base.pool:
        return base.refused(
            f"ID {base.template_id} holds {_what(entry)}, which is no member of the pool {base.pool}, so it is not "
            f"this fleet's: it is left as it is; {other}."
        )
    if entry.node != base.node:
        return base.refused(
            f'The base template "{base.name}" ({base.template_id}) is on node {_plain(entry.node)}, but proxmox_node '
            f"is {base.node}, and a VM can only be cloned on the node that holds its template: set proxmox_node to "
            f"{_plain(entry.node)}, or give the "
            f"template on {base.node} an ID and a name of its own (proxmox_template_vmid, proxmox_template_name)."
        )
    return None


# A record's fields, as pve/record.py's parse gives them (a value a str, a list a tuple) or engine/record.py's
# Record.fields renders them (a field not set None).
Fields = Mapping[str, str | tuple[str, ...] | None]


def _recorded(found: Fields) -> str:
    """The record's template fields in the one line proxmox_template_drift reads them from: the build's
    version, the image's URL, the packages and the image's digest, which it keeps and never compares."""
    return proxmox.proxmox_template_record(
        {
            "build": found.get("build") or "",
            "image": found.get("image_url") or "",
            "packages": ",".join(found.get("packages") or ()),
            "sha256": found.get("image") or "",
        }
    )


def _differences(config: VmConfig, found: Fields, want: Mapping[str, str]) -> tuple[str, ...]:
    """How the template differs from want, by proxmox.py's proxmox_template_drift: its qm settings read from its
    configuration, so a change made in Proxmox's page is seen, and what went into its disk from its record."""
    drift = proxmox.proxmox_template_drift({**config.values, "description": _recorded(found)}, dict(want))
    return tuple(_plain(line, LINE_MOST) for line in drift)


def judge(
    base: Base,
    entry: Resource | None,
    config: VmConfig | None,
    found: Fields | Unreadable | None,
    want: Mapping[str, str],
    *,
    readable: bool = False,
) -> Compared:
    """What the guest at base's ID is, from its listing entry, its configuration and its record, against want (what
    a build makes, wanted): listed's verdict where the listing alone decides, else the configuration's and the
    record's. config is needed only where listed gives None, and found is what reading its record gave, by either
    reader (the module's docstring), held here to the guest's own UUID; readable, whether the token may read the ID,
    only where nothing is listed."""
    decided = listed(base, entry, readable=readable)
    if decided is not None:
        return decided
    if config is None:
        raise ValueError("a guest the listing names at the base template's ID is judged by its configuration")
    job = _cut(base, config, found)
    if job:
        return base.compared(CUT, identity=config.identity, job=job)
    if not config.template or config.name != base.name:
        what = f'a template named "{_plain(config.name)}"' if config.template else "a VM"
        return base.refused(
            f'ID {base.template_id} holds {what}, not the finished template "{base.name}": remove it (qm destroy '
            f"{base.template_id}) or choose another proxmox_template_vmid.",
            config.identity,
        )
    named = f'The template "{base.name}" ({base.template_id})'
    # Whichever reader made the record, it is this guest's only where it names the guest's own UUID: one that names
    # none, but a VM's first form, or another's, a copy, is refused as engine/record.py's read refuses it.
    whose = f"VM {config.vmid}'s"
    if isinstance(found, Mapping) and not found.get("uuid") and not first_form(found):
        found = Unreadable(NO_UUID, whose)
    elif isinstance(found, Mapping) and copied(found, config.identity):
        found = Copy(whose)
    if isinstance(found, Unreadable):
        return base.refused(f"{named} is never rebuilt or cloned: {found}.", config.identity)
    if found is None:
        return base.refused(
            f"{named} keeps no record of this engine's build, so it is never rebuilt, which would destroy it, nor "
            "cloned: if it is yours, name it in proxmox_template_custom to clone it as it is; otherwise choose another "
            "proxmox_template_vmid and proxmox_template_name.",
            config.identity,
        )
    kind = found.get("kind")
    if kind != "template":
        return base.refused(
            f"{named} holds the record of a {_plain(str(kind))} of this engine's, not of its base template: it is left "
            "as it is; choose another proxmox_template_vmid for the base template.",
            config.identity,
        )
    differences = _differences(config, found, want)
    return base.compared(DIFFERENT if differences else SAME, differences=differences, identity=config.identity)


def _cut(base: Base, config: VmConfig, found: Fields | Unreadable | None) -> str:
    """The job of the run whose build made config's VM at base's ID and was cut short, "" where it is no such VM: no
    template, named base's name, its record the build's, kind build, naming its own UUID and a job (§16.5)."""
    if config.template or config.name != base.name or not isinstance(found, Mapping) or found.get("kind") != "build":
        return ""
    if not config.identity or not found.get("uuid") or copied(found, config.identity):
        return ""
    try:
        return job_of(found.get("job"))
    except ValueError:
        return ""


def cloud_init(config: VmConfig) -> bool:
    """Whether a guest's configuration has a cloud-init drive, which a clone's user and keys reach it by."""
    return any("cloudinit" in str(value) for key, value in config.values.items() if DRIVE.fullmatch(key))


def named(listing: tuple[Resource, ...], name: str) -> tuple[Resource, ...]:
    """The VMs and templates the cluster lists by name."""
    return tuple(entry for entry in listing if entry.type == "qemu" and entry.name == name)


def custom_id(listing: tuple[Resource, ...], name: str, node: str) -> int | None:
    """The ID of the template of the person's own whose configuration it is held by: the one VM or template the listing
    names name, where it is a template on node; None otherwise, where the listing alone says what it lacks."""
    found = named(listing, name)
    if len(found) == 1 and found[0].template and found[0].node == node:
        return found[0].vmid
    return None


def custom(
    listing: tuple[Resource, ...],
    config: VmConfig | None,
    *,
    name: str,
    node: str,
    pool: str,
    disk: str,
    nic: str,
    readable: bool,
    host_flag: str,
) -> Compared:
    """A template of the person's own, named name, which proxmox_template_custom names: held by proxmox.py's
    custom_template_problems to what a clone needs, from the listing and the configuration of the template custom_id
    names (config, needed only where it names one); disk and nic are the boot disk and network card a VM is resized and
    addressed by. Unseen where none of that name is listed and the token may not read every guest (readable), said
    with the init line that grants it, for the host a line names (host_flag, as the printer of a command takes it)."""
    if not named(listing, name) and not readable:
        return Compared(UNSEEN, name, None, node, pool, line=Line("init", {}, host_flag=host_flag), custom=True)
    template_id = custom_id(listing, name, node)
    if template_id is not None and config is None:
        raise ValueError("a template of the person's own is held by its configuration")
    problems = proxmox.custom_template_problems(
        [entry.entry for entry in listing],
        {} if template_id is None or config is None else {str(template_id): config.values},
        name,
        node,
        disk,
        nic,
        # No tag is the fleet's: what is the fleet's is its pool's members with a record, and its one label decides
        # nothing (vm_label).
        (),
    )
    return Compared(CUSTOM, name, template_id, node, pool, why=tuple(problems), custom=True)
