"""A VM's record as text: the one block of a VM's notes in Proxmox that this engine writes, parsed and rendered plainly
(docs/architecture/engine/5-pve.md §16.5).

The block is `key: value` lines between a line that names the format they are written in and a line that ends it:

    agent-warehouse record (format 1)
    kind: vm
    uuid: 5b0c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c3
    stage: unfinished
    repositories: my-app,my-lib
    end of agent-warehouse record

Only a block under that first line with a format number this module reads is a record. Anything else in the notes is a
person's text, kept as it is and never parsed here: a person's own lines, and the lines of other tools. A block
that is this engine's and that it cannot read - a format number it does not read, a line that is no `key: value` of the
format's, a key twice, a second block, an end with no start - is Unreadable: refused, and never rewritten, so that what
a newer program or a person wrote is never lost to an older one.

`parse(notes)` gives the block's fields, or None where the notes hold none: each value as a str, but the four lists, a
tuple each. `copied(fields, identity)` says whether they name a UUID that is not the VM's own: a clone made without a
description of its own carries its source's notes, record and all (experiment 6), so such a record is a copy, which
engine/record.py's read refuses (Copy) and status reads by the same function. A VM's first form alone names no UUID,
and cannot be told from a copy of one. `repositories` keeps proxmox.py's rule for a VM's own list
(lib/claude_vm/proxmox.py's line of repositories): names split on commas, each kept only where it is a repository's
name, so that a mangled line is still the VM's list and clones nothing it does not name; an empty value is a list too,
of none, where a line left out is no list.
`render(notes, fields)` gives the notes with that block alone written from fields, every other line byte for byte as it
was, and the block added last, after a blank line, where there was none; a field given None is left out. Both read the
notes as Proxmox gives them back, which takes the white space off their end (`kept`), so a block rendered again from
the same fields is the same text and a second run sends no write. What `render` writes `parse` reads back as it was
given, and `render` refuses what it could not: a value on more than one line or with a character that is not plain text
(a control, a format or a line separator), white space at either end of one, a list's item with a comma, a repository's
that is no name, a kind or a stage that is no word of the format's, a flag that is not `yes`.

Every field's value is held to its form here, by both: the UUID to the form Proxmox gives a VM's (lower case,
8-4-4-4-12), the name and the size to the command line's patterns (schema/patterns.py), the job to its line (`JOB`, read
by `claim`), a template's build to a whole number from 1, the digests to SHA-256's hex, its image's URL to an http or
https URL, its packages to Debian's names, a golden's or a build's key to SHA-256's hex and when it was built (a build
VM's when its build began, a golden's when it was made) to a time in UTC (`STAMP`), the settings a run switched off to
the switch-off list's names (schema/switches.py, `SWITCHED`), and the VPNs to the mark of one (vpn/model.py's, which a
test holds VPN equal to), each list naming each of its items once. So
`parse` refuses, Unreadable, every value engine/record.py's typed Record refuses, and status, which reads a record by
`parse` alone, judges what the engine judges (card G28). The rules across fields - a VM's record names its stage, and
every record but a VM's first form names its UUID (`first_form`, `NO_UUID`) - are each reader's judge's:
pve/ownership.py's one check and pve/template.py's judge hold them, and the typed Record holds them for the engine.

A VM's notes hold at most MOST characters, Proxmox's bound on a configuration's description, counted in characters and
not bytes, shared with whatever a person typed there (experiment 6, on Proxmox VE 9.2.21): `render` refuses notes past
it, TooLong, so nothing is sent that Proxmox would refuse, and nothing a clone could carry that no later write could.

What a value means - a size as a number, a stage beside its kind - is engine/record.py's typed record, which reads and
writes through these two functions. Standard library only, and of the package text.py, schema/patterns.py and
schema/switches.py alone (each the standard library's alone), so that status reads a record with no other part of the
engine loaded. A block is written in the lowest format that holds its fields (`SINCE`), and a block of format 1 that
names a later field is Unreadable.
"""

from __future__ import annotations

import dataclasses
import re
import socket
import unicodedata
from collections.abc import Mapping, Sequence

from ..schema.patterns import AUTOMATION as AUTOMATION_ACCOUNT
from ..schema.patterns import PATTERNS, full
from ..schema.switches import OFF
from ..text import one_line

# The newest format this engine writes, and every format it reads. A change to what a block holds is a new number,
# which a program that does not read it refuses and never rewrites: format 2 adds switched_off (SINCE).
FORMAT = 2
FORMATS = frozenset({1, FORMAT})
_NUMBERS = frozenset(str(each) for each in FORMATS)
# The line that starts the block, with the format its lines are written in, and the line that ends it. A line is one
# of them only whole, white space at either end aside, so a person's sentence that names them is a person's text.
BEGIN = "agent-warehouse record (format {format})"
_BEGIN = re.compile(r"agent-warehouse record \(format ([^()]*)\)")
END = "end of agent-warehouse record"
# The fields of format 1, in the order render writes them: what the record is of; the SMBIOS UUID of the VM it was
# written for (none in the first form a clone carries); the name the run asked for; the stage; whether the first start
# went well; that its host key was filed (keyed); its automation account; its own repositories; that its GitHub App
# token may push (push); its size as created, each part where the run gave one; the build steps' version a template
# was built by; its image's digest, the URL that image was fetched from and the packages put into it, which a template's
# configuration cannot show (pve/template.py judges them); the VPNs a login of which was seen on it; the digests it
# last converged to and of what was read then (present); an agent's run's mark; the settings a run switched off for
# it (schema/switches.py's, each by name), which its later runs keep; and the run on it, as info.
FIELDS = (
    "kind",
    "uuid",
    "name",
    "stage",
    "provisioned",
    "keyed",
    "automation",
    "repositories",
    "push",
    "cores",
    "memory",
    "disk",
    "build",
    "image",
    "image_url",
    "packages",
    "key",
    "built",
    "joined",
    "converged",
    "present",
    "made_by_agent",
    "switched_off",
    "job",
)
SINCE = {"switched_off": 2}
# The fields whose value is a list, comma-joined on its line.
LISTS = frozenset({"repositories", "packages", "joined", "switched_off"})
# The fields that are a mark: written as YES where set, and left out where not.
FLAGS = frozenset({"provisioned", "keyed", "push", "made_by_agent"})
YES = "yes"
# What a record is of: a VM of the fleet, a VM a golden image is built in, a golden image, the base template.
KINDS = ("vm", "build", "golden", "template")
# A VM's stage: cloned with the record's first form and its UUID not yet read; made and not yet configured; configured.
STAGES = ("cloning", "unfinished", "finished")
# The words a field takes, where the format names them.
WORDS = {"kind": KINDS, "stage": STAGES}
# A repository's name on a VM's own list: as lib/claude_vm/proxmox.py's _REPO_NAME_RE holds one, and
# each name of the command line's repos pattern (schema/patterns.py), which a test holds both equal to.
REPOSITORY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,99}")
# §16.10
AUTOMATION = re.compile(rf"{AUTOMATION_ACCOUNT}\Z")
# A VM's identity as Proxmox gives it in smbios1 (proxmox.smbios_uuid): lower case, 8-4-4-4-12.
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# A SHA-256 digest in lower-case hex: an image's, what a VM last converged to and what was read of it then.
DIGEST = re.compile(r"[0-9a-f]{64}")
# A template's build, the version of the build steps it was built by (pve/template.py's BUILD), as its line writes it:
# a whole number from 1, with no leading 0.
BUILD_FORM = re.compile(r"[1-9][0-9]{0,8}")
# The URL a template's image was fetched from: http or https, with no white space, as a setting gives one.
URL = re.compile(r"https?://\S{1,2040}")
# A package put into a template's image: a Debian package's name (Debian Policy, 5.6.1), lower case.
PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.-]{1,99}")
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
# §16.4
COMPUTER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}")
UNNAMED = "unnamed"
JOB = re.compile(
    rf"(?P<job>{PATTERNS['job_id'].text})"
    rf"(?: from (?P<computer>{COMPUTER.pattern}) \(computer (?P<id>[0-9a-f]{{16}})\),"
    rf" pid (?P<pid>[1-9][0-9]{{0,9}}), since (?P<since>{STAMP.pattern}))?"
)
# A VPN a login of which was seen on a VM: the mark of one, vpn/model.py's MARK, which a test holds this equal to
# (that module is not this one's to import: status reads a record with the standard library alone).
VPN = re.compile(r"tailscale")
SWITCHED = re.compile("|".join(map(re.escape, OFF)))
# The most characters a VM's notes hold, the record with whatever a person typed there: Proxmox VE's bound on a
# configuration write's description (qemu-server's schema, maxLength 8192, counted in characters), which a clone's does
# not have.
MOST = 8192
# The Unicode categories no value may hold: controls, format characters, surrogates and the two separators, each of
# which ends a line or makes it read in an order of its own.
NOT_PLAIN = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})


class Unreadable(ValueError):
    """The notes hold a block of this engine's that it cannot read, said with why: refused, and never rewritten."""

    def __init__(self, why: str, whose: str = "a VM's") -> None:
        self.why = why
        super().__init__(
            f"the record in {whose} notes cannot be read: {why}; it is left as it is, never rewritten, until a person "
            "puts it right in Proxmox's page or removes it"
        )


class Copy(Unreadable):
    """The notes hold a record written for another VM: it names a UUID that is not this VM's own, as a clone carries
    its source's notes. Refused as one Unreadable is, and never rewritten: this engine never takes it for the VM's
    own."""

    def __init__(self, whose: str = "a VM's") -> None:
        self.why = "it names another VM's UUID"
        ValueError.__init__(
            self,
            f"the record in {whose} notes was written for another VM, whose UUID it names, as a clone carries its "
            "source's notes: it is not this VM's record, and is left as it is, never rewritten",
        )


JOB_FORM = (
    "the record's job is a job's ID, with the run's computer, pid and start after it: 3f9a0c1e7b2d4a58 from laptop"
    " (computer 0a1b2c3d4e5f6071), pid 4242, since 2026-11-29T10:00:00Z"
)
# Why a record that names no UUID is refused, whichever reader reads it: only a VM's first form names none (first_form).
NO_UUID = "a record names the UUID of the VM it is written for, but a VM's first form, at the stage cloning"


def first_form(fields: Mapping[str, str | tuple[str, ...] | None]) -> bool:
    """Whether fields are a VM's first form, of kind vm at the stage cloning: the one record that may name no UUID,
    which a clone carries before its UUID can be read. A record of any other kind or stage that names none is refused
    (NO_UUID), by engine/record.py's Record and pve/template.py's judge alike."""
    return fields.get("kind") == "vm" and fields.get("stage") == "cloning"


def copied(fields: Mapping[str, object], identity: str) -> bool:
    """Whether the record parse gave names a UUID that is not identity, the SMBIOS UUID of the VM whose notes hold it
    ("" for a VM that has none): a copy, which a clone made without a description of its own carries from its source.
    UUIDs are compared without regard to case. A VM's first form at the stage cloning alone names no UUID, and cannot
    be told from a copy of one by this: a record of any other kind or stage that names none is refused (first_form)."""
    uuid = fields.get("uuid")
    return isinstance(uuid, str) and bool(uuid) and uuid.lower() != (identity or "").lower()


@dataclasses.dataclass(frozen=True)
class Claim:
    """A record's job line (JOB): the job's ID and, for a run on the VM, its computer's name and own ID, its pid and
    when it started; `line` is the line, `said` the run as a sentence names it."""

    job: str
    computer: str = ""
    computer_id: str = ""
    pid: int = 0
    since: str = ""

    def line(self) -> str:
        if not self.computer:
            return self.job
        return f"{self.job} from {self.computer} (computer {self.computer_id}), pid {self.pid}, since {self.since}"

    def said(self) -> str:
        """The run another computer's line names, as a sentence does: said so where its name is this computer's too."""
        if not self.computer:
            return f"a run of job {self.job}"
        named = f"another computer named {self.computer}" if self.computer == here() else self.computer
        return f"a run from {'another computer' if self.computer == UNNAMED else named} since {self.since}"


def here() -> str:
    """This computer's name as a run's line gives it."""
    name = socket.gethostname()
    return name if COMPUTER.fullmatch(name) else UNNAMED


def claim(value: str | tuple[str, ...] | None) -> Claim | None:
    """The job line a record's job field holds, None where it holds none: ValueError where it is not of JOB's form."""
    if not value:
        return None
    found = JOB.fullmatch(value) if isinstance(value, str) else None
    if found is None:
        raise ValueError(JOB_FORM)
    if found["computer"] is None:
        return Claim(found["job"])
    return Claim(found["job"], found["computer"], found["id"], int(found["pid"]), found["since"])


def job_of(value: str | tuple[str, ...] | None) -> str:
    """The job's ID a record's job field names, "" where it names none: ValueError as claim raises it."""
    found = claim(value)
    return "" if found is None else found.job


class TooLong(ValueError):
    """Notes that would be longer than MOST characters with the record: nothing is sent."""

    def __init__(self, length: int, whose: str = "a VM's") -> None:
        self.length = length
        super().__init__(
            f"{whose} notes would hold {length} characters with the record, past the {MOST} Proxmox takes: nothing was "
            "sent; make the notes outside the record shorter in Proxmox's page"
        )


def kept(notes: str | None) -> str:
    """notes as Proxmox gives them back: the white space at their end taken off, as qemu-server reads a description."""
    return (notes or "").rstrip()


def _pieces(notes: str | None) -> list[str]:
    """notes' lines, each with its own ending, so that joined they are the notes again, byte for byte."""
    return (notes or "").splitlines(keepends=True)


def _span(pieces: Sequence[str]) -> tuple[int, int, str] | None:
    """Where the block is among the lines: its first and last line, and its format number as written; None where there
    is none. Unreadable where there are two, or one is started and not ended, or ended and not started."""
    begins = [(at, found.group(1)) for at, line in enumerate(pieces) if (found := _BEGIN.fullmatch(line.strip()))]
    ends = [at for at, line in enumerate(pieces) if line.strip() == END]
    if not begins and not ends:
        return None
    if len(begins) > 1:
        raise Unreadable("they hold two records")
    if not begins:
        raise Unreadable(f'they hold "{END}" with no record before it')
    if len(ends) != 1 or ends[0] < begins[0][0]:
        raise Unreadable(f'its record does not end with one "{END}"')
    return begins[0][0], ends[0], begins[0][1]


def _plain(field: str, value: object) -> str:
    """value, where one line of a block can hold it as it is: one line, no character of NOT_PLAIN, no white space at
    either end; else ValueError, naming the field and never the value."""
    if not isinstance(value, str):
        raise TypeError(f"the record's {field} is text")
    if any(unicodedata.category(ch) in NOT_PLAIN for ch in value):
        raise ValueError(f"the record's {field} must be one line of plain text")
    if value != value.strip():
        raise ValueError(f"the record's {field} has white space at its start or its end")
    return value


def _form(field: str, text: str) -> str:
    """Why text, one line of plain text, is not what field's value may be, "" where it is: see the module's docstring.
    An empty value is no size's cores and no build, and any other field's empty value is left to the rules across
    fields."""
    if field == "uuid" and text and not UUID.fullmatch(text):
        return "the record's uuid is a VM's SMBIOS UUID, in lower case"
    if field == "name" and text and not (full("vm_name", text) and "," not in text):
        return "the record's name is one VM's name"
    if field == "automation" and text and not AUTOMATION.match(text):
        return "the record's automation is an account's name, lower case, never root nor one the image has for itself"
    if field == "cores" and not (text and full("cores", text)):
        return "the record's cores are a whole number from 1 to 999"
    if field == "memory" and text and not full("memory", text):
        return "the record's memory is a whole number of MiB, or one with M or G after it"
    if field == "disk" and text and not full("disk", text):
        return "the record's disk is a whole number with G or T after it"
    if field == "build" and not BUILD_FORM.fullmatch(text):
        return "the record's build is a whole number from 1"
    if field in ("image", "converged", "present", "key") and text and not DIGEST.fullmatch(text):
        return f"the record's {field} is a SHA-256 digest in lower-case hex"
    if field == "built" and text and not STAMP.fullmatch(text):
        return "the record's built is a time in UTC, as 2026-11-09T12:00:00Z"
    if field == "image_url" and text and not URL.fullmatch(text):
        return "the record's image_url is an http or https URL"
    if field == "job" and text and not JOB.fullmatch(text):
        return JOB_FORM
    return ""


# Each list's items' form, where the format holds one beyond a word with no comma, and what the list may be: each item
# of the form, and none twice.
ITEMS = {
    "packages": (PACKAGE, "the record's packages name each Debian package once"),
    "joined": (VPN, "the record's joined names each VPN once"),
    "switched_off": (SWITCHED, "the record's switched_off names each setting of the switch-off list once"),
}


def _held(field: str, value: str | Sequence[str]) -> str:
    """field's value as its line writes it, held to what the format takes of it, its form among it (_form, ITEMS);
    ValueError otherwise."""
    if field in LISTS:
        if isinstance(value, str) or not isinstance(value, Sequence):
            raise TypeError(f"the record's {field} is a list")
        for item in value:
            if not _plain(field, item) or "," in item:
                raise ValueError(f"each of the record's {field} is a word with no comma")
            if field == "repositories" and not REPOSITORY.fullmatch(item):
                raise ValueError("each of the record's repositories is a repository's name")
        if field in ITEMS:
            form, said = ITEMS[field]
            if any(not form.fullmatch(item) for item in value) or len(set(value)) != len(value):
                raise ValueError(said)
        return ",".join(value)
    text = _plain(field, value)
    if field in FLAGS and text != YES:
        raise ValueError(f"the record's {field} is {YES}, or left out")
    if field in WORDS and text not in WORDS[field]:
        raise ValueError(f"the record's {field} is one of {', '.join(WORDS[field])}")
    why = _form(field, text)
    if why:
        raise ValueError(why)
    return text


def _read(field: str, value: str) -> str | tuple[str, ...]:
    """A line's value as parse gives it: a list split on its commas - a repository's kept only where it is a name, as
    proxmox.py's line of repositories is read - and any other held as render would write it."""
    if field == "repositories":
        return tuple(name for name in (part.strip() for part in value.split(",")) if REPOSITORY.fullmatch(name))
    read: str | tuple[str, ...] = value
    if field in LISTS:
        read = tuple(part.strip() for part in value.split(",") if part.strip())
    try:
        _held(field, read)
    except ValueError as refused:
        raise Unreadable(str(refused)) from None
    return read


def parse(notes: str | None) -> dict[str, str | tuple[str, ...]] | None:
    """The fields of the record in a VM's notes, by name, in the order its lines give them; None where the notes hold
    no block of this engine's. Unreadable where they hold one it cannot read. A blank line inside the block is passed
    over; a record names its kind."""
    pieces = _pieces(notes)
    span = _span(pieces)
    if span is None:
        return None
    first, last, number = span
    if number not in _NUMBERS:
        raise Unreadable(f"it is written in format {one_line(number, 20)}, which this program does not read")
    fields: dict[str, str | tuple[str, ...]] = {}
    for at in range(first + 1, last):
        line = pieces[at]
        if not line.strip():
            continue
        key, colon, value = line.partition(":")
        key = key.strip()
        if not colon or key not in FIELDS or SINCE.get(key, 1) > int(number):
            raise Unreadable(f"line {at + 1} of the notes is no field of format {number}")
        if key in fields:
            raise Unreadable(f"it names {key} twice")
        fields[key] = _read(key, value.strip())
    if "kind" not in fields:
        raise Unreadable("it does not say what it is a record of")
    return fields


def lines(fields: Mapping[str, str | Sequence[str] | None]) -> list[str]:
    """The block's lines that fields make, in FIELDS' order, a field given None left out: ValueError for a field no
    format has, a value no line can hold, or no kind."""
    unknown = sorted(set(fields) - set(FIELDS))
    if unknown:
        raise ValueError(f"format {FORMAT} has no field {', '.join(unknown)}")
    if fields.get("kind") is None:
        raise ValueError("a record names its kind")
    written = []
    for field in FIELDS:
        value = fields.get(field)
        if value is not None:
            text = _held(field, value)
            written.append(f"{field}: {text}" if text else f"{field}:")
    return written


def render(notes: str | None, fields: Mapping[str, str | Sequence[str] | None]) -> str:
    """notes with the record written from fields, as Proxmox will give them back: the block replaced where it is, or
    added last after a blank line, and every other line as it was. Unreadable where the notes hold a block this engine
    cannot read, which is never rewritten; ValueError for fields no block can hold (lines); TooLong where the notes
    would pass MOST characters."""
    number = max((SINCE.get(field, 1) for field, value in fields.items() if value is not None), default=1)
    block = "\n".join([BEGIN.format(format=number), *lines(fields), END])
    parse(notes)
    pieces = _pieces(notes)
    span = _span(pieces)
    if span is None:
        before = kept(notes)
        text = f"{before}\n\n{block}" if before else block
    else:
        first, last, _ = span
        ending = pieces[last][len(pieces[last].splitlines()[0]) :]
        text = "".join(pieces[:first]) + block + ending + "".join(pieces[last + 1 :])
    text = kept(text)
    if len(text) > MOST:
        raise TooLong(len(text))
    return text
