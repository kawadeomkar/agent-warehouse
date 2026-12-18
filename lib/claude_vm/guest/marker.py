"""A machine's adoption marker: its lines (`render`, `parse`, `unfinished`), its state for a fleet (`state`), the
token of a read (`token`), read, written and removed by the helper's verbs through guest/remote.py's helper alone, the
add-on's compare-and-write and -remove (`swap`, `drop`) among them, its base read by base-read (§16.10). A read is
Absent, Fields, Unreadable or NotReached; a change Done, Differs, Refused, SudoRefused or NotReached: an ID held to its
pattern, a token, a fixed word, sudo's words, remote.py's sentence, or ssh's or the machine's words in one line."""

from __future__ import annotations

import base64
import binascii
import dataclasses
import datetime
import errno
import hashlib
import re
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from claude_vm.guest import bundle, remote
from claude_vm.schema import patterns
from claude_vm.ssh import runner

if TYPE_CHECKING:
    from asyncio.subprocess import Process

    from claude_vm.runs.job import Job

PATH = "/var/lib/agent-warehouse/adopted"
MOST = 4096
NONE = "none"
LIMITS = runner.Limits(seconds=20)
READ, WRITE, REMOVE = "marker-read", "marker-write", "marker-remove"
LOOK, SWAP, DROP = "marker-look", "marker-swap", "marker-drop"
REASONS = frozenset(
    {
        "link",
        "fifo",
        "directory",
        "char-device",
        "block-device",
        "socket",
        "not-a-regular-file",
        "not-root-only",
        "permission",
        "too-big",
        "changed",
        "io-error",
    }
)
CONTENT = "content"
CONFIGURED = "configured="
IN_THE_WAY = frozenset(
    {
        "directory",
        "link",
        "not-a-directory",
        "unsafe-path",
        "linked-folder",
        "fifo",
        "char-device",
        "block-device",
        "socket",
        "not-a-regular-file",
    }
)
# §16.10
ABSENT_TOKEN, DIGEST, UNREADABLE_TOKEN, ANY = "absent", "sha256:", "unreadable:", "any"
ROOT_SEES = frozenset({"permission", "not-root-only"})
WALKED = frozenset({"not-a-directory", "unsafe-path", "linked-folder"})
DIFFERS = 3
HEX = frozenset("0123456789abcdef")
FAILURES = frozenset(errno.errorcode.values())
BAD_REQUEST = "bad-request"
WRITE_FAILED = "write-failed"
TIMEOUT = "timeout"
LATE = 9
BAD_ANSWER = "it answered as the marker's verb never does"
PRINTABLE = frozenset(b"\n" + bytes(range(0x20, 0x7F)))
BASE = "base-read"
FAMILIES = frozenset({"debian", "ubuntu"})
MACHINES = frozenset({"x86_64", "aarch64"})
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
# §16.4
ABSENT, THIS, OTHER, CONTROLLER, UNREADABLE = "absent", "this-fleet", "other-fleet", "controller", "unreadable"
STATES = (ABSENT, THIS, OTHER, CONTROLLER, UNREADABLE)


@dataclasses.dataclass(frozen=True)
class Absent:
    """No marker: none at the name, or no folder for it."""


@dataclasses.dataclass(frozen=True)
class Fields:
    """A well-formed marker's two fields, each held to its pattern: the fleet's ID, and none or a controller's ID; and,
    which equality leaves out, the SHA-256 of the bytes they were read from (parse's), the day its first line says it
    was adopted on, and the day its fourth says its first whole configure succeeded on, None for none."""

    fleet: str
    controller: str
    digest: str | None = dataclasses.field(default=None, compare=False)
    adopted: datetime.date | None = dataclasses.field(default=None, compare=False)
    configured: datetime.date | None = dataclasses.field(default=None, compare=False)


@dataclasses.dataclass(frozen=True)
class Unreadable:
    """Something stands at the name that is no well-formed marker: why, one of REASONS or CONTENT; and for CONTENT, the
    SHA-256 of the bytes read (parse's), which equality leaves out."""

    reason: str
    digest: str | None = dataclasses.field(default=None, compare=False)


@dataclasses.dataclass(frozen=True)
class NotReached:
    """The machine gave no answer to take: why, TIMEOUT for the verb's own, or F2's sentence."""

    why: str


@dataclasses.dataclass(frozen=True)
class Done:
    """The verb wrote or removed the marker (changed), or found it so already."""

    changed: bool


@dataclasses.dataclass(frozen=True)
class Refused:
    """The verb ran and changed nothing: its status (4, 5 or 6) and why, from its fixed words or an errno's name."""

    status: int
    reason: str


@dataclasses.dataclass(frozen=True)
class Differs:
    """The compare-and-write or -remove changed nothing, since what stands at the name now is not what was expected:
    the token of what stands there now."""

    now: str


@dataclasses.dataclass(frozen=True)
class Seen:
    """What stands at the marker's name as root sees it (marker-look): its token."""

    now: str


@dataclasses.dataclass(frozen=True)
class SudoRefused:
    """sudo did not run the verb as root: what it said, one plain line."""

    said: str


@dataclasses.dataclass(frozen=True)
class Base:
    """What base-read found: its os-release's ID and ID_LIKE words, uname's machine, and its userland's bits."""

    family: tuple[str, ...]
    machine: str
    bits: int


Read = Absent | Fields | Unreadable | NotReached
Changed = Done | Refused | SudoRefused | NotReached
Swapped = Done | Differs | Refused | SudoRefused | NotReached


def _date(text: str) -> datetime.date | None:
    if not patterns.full("date", text):
        return None
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        return None


def _day(date: object) -> str | None:
    day = date.isoformat() if isinstance(date, datetime.date) else None
    return day if day is not None and patterns.full("date", day) else None


def render(
    name: str, date: datetime.date, fleet: str, configured: datetime.date | None = None, *, controller: str = NONE
) -> bytes:
    """The marker's bytes for a machine adopted as name on date into fleet, naming controller (none, the base's, or the
    add-on's controller's ID), and configured=<day> where configured names the day its first whole configure
    succeeded. ValueError where a value is not its pattern's, or the whole is past MOST."""
    day = _day(date)
    if not isinstance(name, str) or not patterns.full("vm_name", name) or day is None:
        raise ValueError("a marker carries a machine's name and the day it was adopted on")
    if not isinstance(fleet, str) or not patterns.full("fleet_id", fleet):
        raise ValueError("a marker carries a fleet's ID")
    if not isinstance(controller, str) or not (controller == NONE or patterns.full("fleet_id", controller)):
        raise ValueError("a marker carries none or a controller's ID")
    finished = _day(configured)
    if configured is not None and finished is None:
        raise ValueError("a marker carries the day its machine's first whole configure succeeded on")
    last = f"{CONFIGURED}{finished}\n" if finished else ""
    data = f"adopted as {name} on {day}\nfleet={fleet}\ncontroller={controller}\n{last}".encode("ascii")
    if len(data) > MOST:
        raise ValueError(f"a marker is at most {MOST} bytes")
    return data


def parse(data: bytes) -> Fields | Unreadable:
    """data as a marker: its Fields where it is exactly the three lines render writes, or those and its configured line
    (any controller's ID too), otherwise Unreadable(CONTENT); either with data's SHA-256. TypeError where data is not
    bytes."""
    if not isinstance(data, bytes):
        raise TypeError("a marker is bytes")
    digest = hashlib.sha256(data).hexdigest()
    unreadable = Unreadable(CONTENT, digest)
    if len(data) > MOST or not data.endswith(b"\n") or not set(data) <= PRINTABLE:
        return unreadable
    lines = data.decode("ascii")[:-1].split("\n")
    if len(lines) not in (3, 4):
        return unreadable
    first, fleet, controller, *last = lines
    finished = [_date(each.removeprefix(CONFIGURED)) if each.startswith(CONFIGURED) else None for each in last]
    if None in finished:
        return unreadable
    words = first.split(" ")
    if len(words) != 5 or words[:2] != ["adopted", "as"] or words[3] != "on":
        return unreadable
    if not (patterns.full("vm_name", words[2]) and patterns.full("date", words[4])):
        return unreadable
    fleet_id, controller_id = fleet.removeprefix("fleet="), controller.removeprefix("controller=")
    if fleet_id == fleet or not patterns.full("fleet_id", fleet_id):
        return unreadable
    if controller_id == controller or not (controller_id == NONE or patterns.full("fleet_id", controller_id)):
        return unreadable
    return Fields(fleet_id, controller_id, digest, _date(words[4]), finished[0] if finished else None)


def unfinished(fleet: str, read: Read) -> bool:
    """Whether read is fleet's marker, controller=none, that names no first whole configure (§16.4)."""
    return isinstance(read, Fields) and read.fleet == fleet and read.controller == NONE and read.configured is None


def state(fleet: str, read: Absent | Fields | Unreadable) -> str:
    """Which of STATES read is in for the fleet fleet: a well-formed marker's by its controller, then its fleet."""
    if isinstance(read, Absent):
        return ABSENT
    if isinstance(read, Unreadable):
        return UNREADABLE
    if read.controller != NONE:
        return CONTROLLER
    return THIS if read.fleet == fleet else OTHER


def token(read: Absent | Fields | Unreadable) -> str:
    """What a read saw, as the compare-and-write names it: absent; sha256:<digest> of the bytes read, a marker's fields
    or Unreadable(content); unreadable:<reason> where no byte was read. ValueError for a read of bytes without their
    digest, or a digest on a read of none."""
    if isinstance(read, Absent):
        return ABSENT_TOKEN
    reason = read.reason if isinstance(read, Unreadable) else None
    read_bytes, digest = reason in (None, CONTENT), read.digest
    if read_bytes != (isinstance(digest, str) and len(digest) == 64 and set(digest) <= HEX):
        raise ValueError("a read of a marker's bytes carries their SHA-256, and only such a read")
    return f"{DIGEST}{digest}" if read_bytes else f"{UNREADABLE_TOKEN}{reason}"


def is_token(text: object) -> bool:
    """Whether text is a token the machine may answer: absent, sha256:<64 hex digits>, or unreadable:<one of
    REASONS, or of WALKED, a folder on root's walk>."""
    if not isinstance(text, str):
        return False
    if text.startswith(DIGEST):
        digest = text.removeprefix(DIGEST)
        return len(digest) == 64 and set(digest) <= HEX
    unreadable = text.startswith(UNREADABLE_TOKEN) and text.removeprefix(UNREADABLE_TOKEN) in REASONS | WALKED
    return text == ABSENT_TOKEN or unreadable


def described(now: str) -> str:
    """A token in plain words, for the line a run says before a typed name's write: what root sees at the name."""
    if now == ABSENT_TOKEN:
        return "no marker"
    if now.startswith(DIGEST):
        return f"a file whose SHA-256 is {now.removeprefix(DIGEST)}"
    return f"something that is no marker to read ({now.removeprefix(UNREADABLE_TOKEN)})"


def _one(outcome: remote.Outcome) -> tuple[int, dict[str, object]] | NotReached:
    """The verb's status and its one line, a JSON object; NotReached for every other outcome."""
    if isinstance(outcome, remote.NotAnswered):
        return NotReached(outcome.why)
    if isinstance(outcome, remote.NotRun):
        return NotReached(outcome.said or BAD_ANSWER)
    if outcome.status == LATE and not outcome.lines:
        return NotReached(TIMEOUT)
    line = outcome.lines[0] if len(outcome.lines) == 1 else None
    if not isinstance(line, dict):
        return NotReached(BAD_ANSWER)
    return outcome.status, {str(key): value for key, value in line.items()}


def read_outcome(outcome: remote.Outcome) -> Read:
    """What marker-read's outcome says of the marker: its four outcomes, held to its fixed words and parse."""
    one = _one(outcome)
    if isinstance(one, NotReached):
        return one
    status, line = one
    if status != 0:
        return NotReached(BAD_ANSWER)
    return read_line(line)


def read_line(line: object) -> Read:
    """What marker-read's one line (or status's probe's answer, guest/helper/marker_read.py's at) says of the marker,
    held to its fixed words and parse; NotReached(BAD_ANSWER) for a line of no such shape."""
    if not isinstance(line, dict):
        return NotReached(BAD_ANSWER)
    if line == {"state": "absent"}:
        return Absent()
    reason = line.get("reason") if set(line) == {"state", "reason"} else None
    if line.get("state") == "unreadable" and isinstance(reason, str) and reason in REASONS:
        return Unreadable(reason)
    encoded = line.get("data") if set(line) == {"state", "data"} and line.get("state") == "present" else None
    if not isinstance(encoded, str):
        return NotReached(BAD_ANSWER)
    try:
        data = base64.b64decode(encoded.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error):
        return NotReached(BAD_ANSWER)
    if len(data) > MOST:
        return NotReached(BAD_ANSWER)
    return parse(data)


def changed_outcome(outcome: remote.Outcome) -> Changed:
    """What marker-write's or marker-remove's outcome says: sudo's refusal in its own words, or its status held to
    its fixed words."""
    if isinstance(outcome, remote.NotRun) and outcome.sudo:
        return SudoRefused(outcome.said)
    one = _one(outcome)
    if isinstance(one, NotReached):
        return one
    status, line = one
    changed = line.get("changed") if set(line) == {"changed"} else None
    if status == 0 and isinstance(changed, bool):
        return Done(changed)
    reason = line.get("error") if set(line) == {"error"} else None
    if not isinstance(reason, str):
        return NotReached(BAD_ANSWER)
    if status == 4 and reason in IN_THE_WAY:
        return Refused(status, reason)
    if status == 5:
        return Refused(status, reason if reason in FAILURES else WRITE_FAILED)
    if status == 6 and reason == BAD_REQUEST:
        return Refused(status, reason)
    return NotReached(BAD_ANSWER)


def swapped_outcome(outcome: remote.Outcome) -> Swapped:
    """What marker-swap's or marker-drop's outcome says: changed_outcome's, or Differs with the token of what stands at
    the name now, where its status is DIFFERS."""
    one = _one(outcome) if not isinstance(outcome, remote.NotRun) else None
    if isinstance(one, tuple) and one[0] == DIFFERS:
        line = one[1]
        now = line.get("now") if set(line) == {"error", "now"} and line.get("error") == "differs" else None
        return Differs(now) if isinstance(now, str) and is_token(now) else NotReached(BAD_ANSWER)
    return changed_outcome(outcome)


def seen_outcome(outcome: remote.Outcome) -> Seen | Refused | SudoRefused | NotReached:
    """What marker-look's outcome says: the token root sees, or its refusal held to its fixed words."""
    if isinstance(outcome, remote.NotRun) and outcome.sudo:
        return SudoRefused(outcome.said)
    one = _one(outcome)
    if isinstance(one, NotReached):
        return one
    status, line = one
    now = line.get("now") if set(line) == {"now"} else None
    if status == 0 and isinstance(now, str) and is_token(now):
        return Seen(now)
    found = changed_outcome(outcome) if status != 0 else NotReached(BAD_ANSWER)
    return found if not isinstance(found, Done) else NotReached(BAD_ANSWER)


def base_outcome(outcome: remote.Outcome) -> Base | NotReached:
    """What base-read's outcome says of the machine: a word off its pattern left out, or the machine's as ""."""
    one = _one(outcome)
    if isinstance(one, NotReached):
        return one
    status, line = one
    family, machine, bits = line.get("family"), line.get("machine"), line.get("bits")
    if status != 0 or set(line) != {"family", "machine", "bits"} or not isinstance(family, list):
        return NotReached(BAD_ANSWER)
    if not isinstance(machine, str) or type(bits) is not int:
        return NotReached(BAD_ANSWER)
    words = tuple(word for word in family if isinstance(word, str) and _WORD.fullmatch(word))
    return Base(words, machine if _WORD.fullmatch(machine) else "", bits)


def base_refusal(name: str, found: Base) -> str:
    """Why configure can never run on the machine called name, which is found, as layer 1's raw base check says it of
    a VM; "" where it can."""
    why = []
    if not FAMILIES & set(found.family):
        named = f" ({' '.join(found.family)})" if found.family else ""
        why.append(f"its os-release names no Ubuntu or Debian system{named}")
    if found.machine not in MACHINES:
        why.append(
            f"it is {found.machine or 'a machine uname does not name'}, and Claude Code runs on x86_64 and"
            " aarch64 alone"
        )
    if found.bits != 64:
        why.append(f"its userland is {found.bits}-bit, and Claude Code runs on a 64-bit one alone")
    return f"{name} cannot be configured: {'; '.join(why)}" if why else ""


def _asked(stand_in: tuple[str, int, int] | None) -> dict[str, object]:
    if stand_in is None:
        return {}
    root, uid, gid = stand_in
    return {"root": root, "owner": [uid, gid]}


async def read(
    job: Job,
    target: runner.Target,
    *,
    env: Mapping[str, str],
    python: str = bundle.PYTHON,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    stand_in: tuple[str, int, int] | None = None,
) -> Read:
    """The marker on target, read by marker-read as its account, no sudo, within limits. stand_in, a test's alone: the
    folder that stands for / and the owner's uid and gid."""
    outcome = await remote.helper(
        job, target, READ, asked=_asked(stand_in), as_root=False, limits=limits, env=env, python=python, started=started
    )
    return read_outcome(outcome)


async def base(
    job: Job,
    target: runner.Target,
    *,
    env: Mapping[str, str],
    python: str = bundle.PYTHON,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    stand_in: tuple[str, int, int] | None = None,
) -> Base | NotReached:
    """What target is, read by base-read as its account, no sudo, within limits. stand_in as read's."""
    outcome = await remote.helper(
        job, target, BASE, asked=_asked(stand_in), as_root=False, limits=limits, env=env, python=python, started=started
    )
    return base_outcome(outcome)


async def _changed(
    verb: str,
    job: Job,
    target: runner.Target,
    stdin: bytes,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str,
    become_exe: str,
    limits: runner.Limits,
    started: Callable[[Process], None] | None,
    stand_in: tuple[str, int, int] | None,
) -> Changed:
    outcome = await remote.helper(
        job,
        target,
        verb,
        asked=_asked(stand_in),
        stdin=stdin,
        as_root=True,
        password=password,
        limits=limits,
        env=env,
        python=python,
        become_exe=become_exe,
        started=started,
    )
    return changed_outcome(outcome)


async def write(
    job: Job,
    target: runner.Target,
    data: bytes,
    *,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    stand_in: tuple[str, int, int] | None = None,
) -> Changed:
    """data, a marker render made, written on target by marker-write as root, password the run's for sudo. Refused
    (runner's) before anything starts where data is not a well-formed marker that names no controller."""
    parsed = parse(data) if isinstance(data, bytes) else None
    if not isinstance(parsed, Fields) or parsed.controller != NONE:
        raise runner.Refused("a marker written is one render made: its lines, controller=none")
    return await _changed(WRITE, job, target, data, env, password, python, become_exe, limits, started, stand_in)


async def remove(
    job: Job,
    target: runner.Target,
    *,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    stand_in: tuple[str, int, int] | None = None,
) -> Changed:
    """The marker on target removed by marker-remove as root where it is a regular file, password the run's."""
    return await _changed(REMOVE, job, target, b"", env, password, python, become_exe, limits, started, stand_in)


def _expected(expect: object, shown: object) -> str:
    """expect, the token a compare-and-write or -remove sends: token(shown), the read whose outcome the person or the
    run was shown, or ANY after an Unreadable root may see otherwise. Refused (runner's) for any other."""
    if not isinstance(shown, (Absent, Fields, Unreadable)):
        raise runner.Refused("a compare-and-write names the read it was decided on: absent, a marker or unreadable")
    if expect == ANY:
        if isinstance(shown, Unreadable) and shown.reason in ROOT_SEES:
            return ANY
        raise runner.Refused(
            "any is sent only for a typed name after a read the account could not make for its permissions"
        )
    if not isinstance(expect, str) or expect != token(shown):
        raise runner.Refused("a compare-and-write sends the token of the read it was decided on")
    return expect


async def look(
    job: Job,
    target: runner.Target,
    *,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    stand_in: tuple[str, int, int] | None = None,
) -> Seen | Refused | SudoRefused | NotReached:
    """What stands at the marker's name on target as root sees it, by marker-look as root, password the run's."""
    outcome = await remote.helper(
        job,
        target,
        LOOK,
        asked=_asked(stand_in),
        as_root=True,
        password=password,
        limits=limits,
        env=env,
        python=python,
        become_exe=become_exe,
        started=started,
    )
    return seen_outcome(outcome)


async def _compared(
    verb: str,
    job: Job,
    target: runner.Target,
    stdin: bytes,
    expect: str,
    shown: Absent | Fields | Unreadable,
    said: Callable[[str], None] | None,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str,
    become_exe: str,
    limits: runner.Limits,
    started: Callable[[Process], None] | None,
    stand_in: tuple[str, int, int] | None,
) -> Swapped:
    expect = _expected(expect, shown)
    if expect == ANY:
        if said is None:
            raise runner.Refused("any is sent only where the run says first what root sees at the marker's name")
        looked = await remote.helper(
            job,
            target,
            LOOK,
            asked=_asked(stand_in),
            as_root=True,
            password=password,
            limits=limits,
            env=env,
            python=python,
            become_exe=become_exe,
            started=started,
        )
        seen = seen_outcome(looked)
        if not isinstance(seen, Seen):
            return seen
        said(seen.now)
        expect = seen.now
    outcome = await remote.helper(
        job,
        target,
        verb,
        asked={**_asked(stand_in), "expect": expect},
        stdin=stdin,
        as_root=True,
        password=password,
        limits=limits,
        env=env,
        python=python,
        become_exe=become_exe,
        started=started,
    )
    return swapped_outcome(outcome)


async def swap(
    job: Job,
    target: runner.Target,
    data: bytes,
    expect: str,
    *,
    shown: Absent | Fields | Unreadable,
    env: Mapping[str, str],
    password: remote.Password | None,
    said: Callable[[str], None] | None = None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    stand_in: tuple[str, int, int] | None = None,
) -> Swapped:
    """data, a marker render made, written on target by marker-swap as root only where what stands there is what shown
    saw (expect, its token; ANY after a root-only read, said(root's token) first): Differs otherwise. Refused (runner's)
    before anything starts where data is no marker, or expect is not shown's."""
    if not isinstance(data, bytes) or not isinstance(parse(data), Fields):
        raise runner.Refused("a marker swapped in is one render made")
    return await _compared(
        SWAP, job, target, data, expect, shown, said, env, password, python, become_exe, limits, started, stand_in
    )


async def drop(
    job: Job,
    target: runner.Target,
    expect: str,
    *,
    shown: Absent | Fields | Unreadable,
    env: Mapping[str, str],
    password: remote.Password | None,
    said: Callable[[str], None] | None = None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    stand_in: tuple[str, int, int] | None = None,
) -> Swapped:
    """The marker on target removed by marker-drop as root only where what stands there is what shown saw, as swap
    compares: a regular file alone, Differs otherwise."""
    return await _compared(
        DROP, job, target, b"", expect, shown, said, env, password, python, become_exe, limits, started, stand_in
    )
