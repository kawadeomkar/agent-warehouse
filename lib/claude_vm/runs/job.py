"""A job: one run's folder, its one record `job.json`, and a kernel lock of its own that says whether the run lives
(docs/architecture/engine/8-runs.md §16.8).

Every run is a job, at a terminal or detached. `create` makes `jobs/<id>/` in the state folder, the ID sixteen hex
digits as the MCP server's jobs have, opens its `lock` and takes `flock(LOCK_EX)` on it before anything else is written,
then writes `job.json`. The descriptor stays open, non-inheritable (PEP 446), for the life of the process that made the
job: no child holds the lock, and the kernel lets it go when that process ends, however it ends. So a job's state is
derived, never stored: `running` while that lock is held, `cancelling` while it is held and a stop is recorded, the
outcome the record holds (`succeeded`, `failed`, `cancelled` or `declined`), and `lost` where the record has none and
the lock is free. Only a lock file that is gone is free: any other error reading the lock (a descriptor limit, a
folder's mode, a disk's error) is raised as itself, never taken for a run that has ended. Nothing here keeps a pid to
decide it, reads a process's start or reads the process table: the pid and the start in the record are information for a
person and for a machine's `job` line.

`emit` hands one event of the run to the listeners the run registered (the text log, the live view), in order and in
the run's own process, each whatever one before it raised; no event is written to a file of its own. What an agent
and `logs` need of a run while it runs is kept in the record: what it waits for, NEXT STEPS, each machine's outcome,
and at the end the run's. Every string the record and an event hold is made plain (`text.plain_text`), and a
`Secret` is refused before anything is written. The job holds the run's redaction list: every secret the run opens
is added to it (`redact`), and `emit` strikes each of them (`secret.struck_all`) from every string of an event, its
text, its data and their keys, before and after it is made plain, so before the record or any listener sees it;
layer 1's child reads the same list (guest/layer1.py).

A machine is named in the record and the events by its identity (`agent-warehouse-<its SMBIOS UUID>`), which a VM the
run is making does not have until its clone gives it one. Until then the run names it by a stand-in key (`stand_in()`,
of a form no identity and no VM's name takes), its first event carrying the name a person chose (`name=`), and the
record keeps it in `making`, the stand-in with that name: so a run killed before the clone says what it was making,
while `machines` keeps identities alone. One `join` event, its machine the identity and its text the stand-in, joins the
two: the identity joins `machines`, the stand-in leaves `making` and its name is kept under the identity in `names`, and
what the record keeps under the stand-in (its outcome, its NEXT STEPS lines, the run's wait, a section's among them)
moves to the identity, each in its place. From then on the stand-in names nothing: an event
that names it is refused, and so is a join of a stand-in joined already, of a key that is no stand-in or none this run
is making, and to an identity the run has named before; each before anything is written or heard.

Standard library only; the jobs folder is made as every folder of the fleet's is (fleet/files.py, imported by `create`
and a change alone, so that a reader of a job, the agents' server among them, loads nothing of fleet/), and `store`
replaces the record whole under its short lock (runs/locks.py's `short`, imported by a change alone), so two writers
(the run, and a `cancel` recording a stop) lose neither change. Only `create` writes a record from nothing, and only it
writes the job's ID, its pid and its start. A change reads the record strictly: where it is gone (the job dropped) or is
no record, the change is refused with `Gone`, and any other error of the read is raised as itself, never said as a job
that is gone. `drop` unlinks the record under the same lock, so a writer either lands its change before the drop or is
refused after it, and says what it could not remove. A reader is never refused: from the record's unlink on, `state`
says there is no such job (None), as `find` and `listed` pass over it.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import os
import re
import shutil
import stat
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from claude_vm import store
from claude_vm.schema import patterns
from claude_vm.secret import Secret, struck_all
from claude_vm.text import plain_text

# A job's ID, as 2.x's MCP jobs' were: sixteen lowercase hex digits, the pattern `job_id`.
ID_HEX = 16
# The two files of a job's folder: the record, and the lock that says whether the run lives.
RECORD = "job.json"
LOCK = "lock"
# The kinds of event a run emits: its declared stages and their steps, a report, what it waits for, a NEXT STEPS line,
# the join of a machine's stand-in key to its identity, and an end (a machine's, or with no machine the run's). A child
# the run started is its registry's (runs/children.py).
KINDS = ("stage", "step", "report", "waiting", "next", "join", "end")
# A machine the run is making, named before it has an identity: `making:` and sixteen hex digits, a form no identity
# (agent-warehouse-<SMBIOS UUID>, checks.HOST_KEY_ALIAS_RE) and no VM's name (no colon) takes. Held whole (fullmatch).
STAND_IN = re.compile(r"making:[0-9a-f]{16}")
# The outcomes a run or a machine ends with, written; and every state a reader tells, derived. `declined`: the person's
# answer ended it (runs/attached.py's Context.decline), never a failure.
OUTCOMES = ("succeeded", "failed", "cancelled", "declined")
# §16.8
LOST = (
    "Job {id} is lost: its run ended without saying how, and nothing is left to stop; its machines may have been"
    " changed after it was lost."
)
LOST_LISTED = (
    "A job that reads lost ended without saying how, and its machines may have been changed after it was lost: its log"
    " says how far it went."
)
STATES = ("running", "cancelling", *OUTCOMES, "lost")
# What started a run: a terminal, `--detach`, or an MCP server, named by that server's own ID.
STARTERS = ("terminal", "detach", "mcp")
# The record's fields, in the order it is written. Those after `log` are written while the run runs and at its end.
FIELDS = (
    "id",  # the job's ID, the folder's name
    "verb",  # the verb run
    "command",  # the command as typed, with no secret
    "inputs",  # the run's resolved inputs, a typed --set value among them
    "starter",  # what started it: {"kind": terminal | detach | mcp, "server": the MCP server's own ID}
    "host",  # the host the run is on, or None
    "machines",  # the machines it names, by identity
    "making",  # the machines it is making that have no identity yet: {stand-in key: the name a person chose}
    "names",  # each machine's name, by its identity: given at create, or joined from `making`: {identity: name}
    "locks",  # the names of the locks it holds
    "attached",  # whether it runs at a terminal
    "pid",  # the run's process: information, never read to decide a state
    "started",  # when it started, seconds since the epoch: information, and the order `listed` gives
    "stop",  # a stop asked for, {"by": who, "at": when}, or None
    "directory",  # the run's short-lived directory
    "log",  # the run's plain-text log
    "unlogged",  # §16.8
    "waiting",  # what it waits for, {"machine", "text", "since", ...}, or None
    "cloning",  # §16.8
    "sent",  # §16.8
    "next",  # NEXT STEPS: [{"machine", "matter", "line"}], a line removed once nothing is left
    "machine_outcomes",  # each machine's end: {machine: {"outcome", "stage", "why"}}
    "outcome",  # the run's outcome, at its end
    "exit",  # its exit status
    "ended",  # when it ended
    "why",  # why it ended as it did
)

# What only `create` writes: the job's ID, and the run's process and start, which a person reads and `cancel` signals.
CREATED = ("id", "pid", "started")
OWN_WRITER = ("cloning", "sent")  # §16.8

_HELD: dict[str, int] = {}  # §16.8
_FILES: dict[str, tuple[int, int]] = {}  # §16.8


class Unheard(OSError):
    """A heeder's error (Job.heed) once this run's record holds the clone's change: the record that failed is the
    heeder's."""


class Gone(LookupError):
    """A change asked of a job whose record is gone (the job dropped) or is no record (it does not parse as one):
    nothing was written. Any other error reading the record is raised as itself."""


@dataclass(frozen=True)
class Event:
    """One event of a run, made plain: when, its kind, the machine it is about (None for the whole run), its text, and
    what its kind carries."""

    time: float
    kind: str
    machine: str | None
    text: str
    data: Mapping[str, object]


Listener = Callable[[Event], None]
Record = dict[str, object]


def a_stop(by: str) -> dict[str, object]:
    """A stop for the record's `stop`: who asked it, and when by the computer's clock."""
    return {"by": by, "at": time.time()}


def _plain(value: object) -> object:
    """value as the record and an event hold it: every string made plain, a path a string, JSON's types alone. A
    Secret is refused wherever it is, so that it reaches neither the record nor a listener."""
    if isinstance(value, Secret):
        raise TypeError("a Secret is never written into a job's record or its events")
    if isinstance(value, str):
        return plain_text(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, os.PathLike):
        return plain_text(os.fspath(value))
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("a job's record is keyed by strings")
        return {plain_text(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    raise TypeError(f"a job's record holds JSON's values, not a {type(value).__name__}")


def as_mapping(value: object) -> dict[object, object]:
    """value, a field of a record read, where it is a mapping; else {}."""
    return value if isinstance(value, dict) else {}


def as_list(value: object) -> list[object]:
    """value, a field of a record read, where it is a list; else []."""
    return value if isinstance(value, list) else []


def _key(folder: Path) -> str:
    return os.path.realpath(folder)


def _is_id(name: object) -> bool:
    return isinstance(name, str) and patterns.full("job_id", name)


def _sent(record: Record, name: str) -> list[str]:
    """The names a run's record says a clone was sent for (`sent`), name among them once."""
    kept = record.get("sent")
    names = [each for each in kept if isinstance(each, str)] if isinstance(kept, list) else []
    return names if name in names else [*names, name]


def _word(value: object) -> bool:
    """Whether value is one plain word: a str of no white space, made plain as it is."""
    return isinstance(value, str) and value.split() == [value] and plain_text(value) == value


def stand_in() -> str:
    """A new stand-in key, for a machine a run is about to make: the key its events name until a `join` event joins it
    to the identity its clone gives it. Its first event carries the name a person chose (`name=`)."""
    import secrets

    return f"making:{secrets.token_hex(8)}"


def is_stand_in(key: object) -> bool:
    """Whether key is of a stand-in's form (STAND_IN), held whole."""
    return isinstance(key, str) and STAND_IN.fullmatch(key) is not None


class Job:
    """A job's folder: one this process made (`create`), or one it read (`find`, `listed`)."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self._listeners: list[Listener] = []
        # The stage each machine last reached, from its stage events: written with its outcome.
        self._stages: dict[str, str] = {}
        # Of the run this process made (only it emits): the machines it is making, by stand-in, with their names, as
        # the record's `making` keeps them; each stand-in joined, with its identity; and every machine the run has
        # named, the machines given and the identities joined among them.
        self._making: dict[str, str] = {}
        self._joined: dict[str, str] = {}
        self._named: set[str] = set()
        # Every machine an end of this run's has named, by the key it named it by.
        self._ended: set[str] = set()
        self._apart: set[str] = set()
        # The run's redaction list: every secret the run opened, struck from every event it emits.
        self._redacted: list[Secret] = []
        self._heeders: list[Callable[[], None]] = []

    def __repr__(self) -> str:
        return f"Job({str(self.folder)!r})"

    @property
    def id(self) -> str:
        return self.folder.name

    @property
    def record(self) -> Path:
        return self.folder / RECORD

    @property
    def lock(self) -> Path:
        return self.folder / LOCK

    def _held_here(self) -> int | None:
        """The descriptor holding this job's lock, where this process made the job; else None."""
        return _HELD.get(_key(self.folder))

    def _load(self) -> Record:
        """The record as it is on disk, read strictly: FileNotFoundError or NotADirectoryError where there is none
        (not yet written, or the job dropped), ValueError where what is there is no record (it does not parse, is not a
        mapping, is nested past what Python's parser takes, or is a directory), and any other error of the read as
        itself. It is replaced whole, so it is never half of one."""
        try:
            with open(self.record, encoding="utf-8") as stream:
                record = json.load(stream)
        except IsADirectoryError:
            raise ValueError(f"job {self.id}'s record is no record: {RECORD} is a directory") from None
        except RecursionError:
            raise ValueError(f"job {self.id}'s record is no record: it is nested past what is read") from None
        if not isinstance(record, dict):
            raise ValueError(f"job {self.id}'s record is not a mapping")
        return record

    def read(self) -> Record:
        """The record as it is on disk; {} where there is none (not yet written, or the job dropped) or it cannot be
        read: a reader is never refused."""
        try:
            return self._load()
        except (OSError, ValueError):
            return {}

    def _short(self) -> contextlib.AbstractContextManager[None]:
        """The record's short lock, in the locks/ beside the jobs folder."""
        from claude_vm.runs import locks

        return locks.short(self.folder.parent.parent, self.record)

    def _change(self, change: Callable[[Record], Record], *, first: bool = False) -> Record:
        """The record read, changed and replaced whole, under its short lock: of two writers, neither loses
        the other's change. Only `create` writes a record from nothing (`first`). Any other change reads it strictly:
        where it is gone, or is no record, `Gone` is raised and nothing is written, so a writer that comes after a
        drop's unlink, which takes the same lock, lands no `job.json` in a folder being removed; any other error of the
        read (a descriptor limit, a disk's error, NFS's ESTALE) is raised as itself, never said as a job that is
        gone."""
        from claude_vm.fleet import paths

        try:
            with self._short():
                if first:
                    record: Record = {}
                else:
                    try:
                        record = self._load()
                    except (FileNotFoundError, NotADirectoryError):
                        raise Gone(f"job {self.id} has no record to change: it was dropped") from None
                    except ValueError:
                        raise Gone(f"job {self.id}'s record cannot be read: nothing was written") from None
                record = change(record)
                store.replace(self.record, json.dumps(record, indent=2) + "\n", mode_if_new=paths.FILE_MODE)
        except (FileNotFoundError, NotADirectoryError):
            if first:
                raise
            raise Gone(f"job {self.id} has no folder: it was dropped") from None
        return record

    def update(self, **fields: object) -> Record:
        """fields written into the record, and the record as written. Every string is made plain, and a Secret is
        refused before anything is written; the fields `create` alone writes, or one method alone (OWN_WRITER), are
        refused; a job whose record is gone or is no record raises `Gone`, any other error reading it as itself."""
        fixed = sorted(name for name in fields if name in CREATED)
        if fixed:
            raise ValueError(f"a job's {', '.join(fixed)} is written by create alone, never changed")
        own = sorted(name for name in fields if name in OWN_WRITER)
        if own:
            raise ValueError(f"a job's {', '.join(own)} is written by Job.cloning or Job.uncloned alone, not update")
        unknown = sorted(name for name in fields if name not in FIELDS)
        if unknown:
            raise ValueError(f"a job's record has no field {', '.join(unknown)} that may be written")
        given = _plain(fields)
        assert isinstance(given, dict)
        return self._change(lambda record: {**record, **given})

    def cloning(self, name: str, *, vmid: int, node: str, source: int, upid: str = "") -> Record:
        """The clone of the VM name, of source onto vmid on node, written into this run's record before it is sent, and
        its UPID once its call answers ("" before), under `cloning`, the time of its first write kept (`at`), an entry
        of another VMID it replaces kept by its name in `sent`; the record as written. Only the run that made the job
        writes it; a value of no clone's form is refused, nothing written."""
        if self._held_here() is None:
            raise RuntimeError(f"job {self.id} is not this process's: only the run that made a job records its clones")
        if not all(_word(each) for each in (name, node)):
            raise ValueError("a clone is recorded by the VM's name, on its node, each one plain word")
        if not all(isinstance(each, int) and not isinstance(each, bool) and each >= 100 for each in (vmid, source)):
            raise ValueError("a clone's VMID and its source's are each a whole number of 100 or more")
        if upid != "" and not _word(upid):
            raise ValueError("a clone's UPID is one plain word, or empty before its call answers")

        def change(record: Record) -> Record:
            kept = record.get("cloning")
            entries = dict(kept) if isinstance(kept, dict) else {}
            before = entries.get(name)
            same = isinstance(before, dict) and before.get("vmid") == vmid and before.get("node") == node
            at = before.get("at") if same and isinstance(before, dict) else time.time()
            entries[name] = {"vmid": vmid, "node": node, "source": source, "upid": upid, "at": at}
            replaced = isinstance(before, dict) and before.get("vmid") != vmid
            return {**record, "cloning": entries, **({"sent": _sent(record, name)} if replaced else {})}

        return self._heard(self._change(change))

    def uncloned(self, name: str, vmid: int, *, sent: bool = False) -> Record:
        """The clone of the VM name taken out of this run's record (`cloning`) where it names vmid, as one Proxmox
        refused, so that nothing was sent, or, sent, as one whose end the run saw, its name then kept in `sent`; the
        record as written. Only the run that made the job writes it."""
        if self._held_here() is None:
            raise RuntimeError(f"job {self.id} is not this process's: only the run that made a job records its clones")

        def change(record: Record) -> Record:
            kept = record.get("cloning")
            entries = dict(kept) if isinstance(kept, dict) else {}
            before = entries.get(name)
            if isinstance(before, dict) and before.get("vmid") == vmid:
                del entries[name]
            return {**record, "cloning": entries, **({"sent": _sent(record, name)} if sent else {})}

        return self._heard(self._change(change))

    def heed(self, heeder: Callable[[], None]) -> None:
        """heeder called after each write of this run's clones (cloning, uncloned), once the record holds it; an error
        it raises is the write's, raised as Unheard (§16.8)."""
        self._heeders.append(heeder)

    def _heard(self, record: Record) -> Record:
        for heeder in self._heeders:
            try:
                heeder()
            except Exception as error:
                raise Unheard(str(error)) from error
        return record

    def unended(self) -> list[str]:
        """The machines this run's events gave a stage that no end of its has named since it began, by the key their
        events name them by now (a stand-in joined, by its identity), and whose end the record does not hold, in the
        order of their first stage: what the run's end at once leaves without an end of its own (runs/attached.py)."""
        outcomes = self.read().get("machine_outcomes")
        kept = outcomes if isinstance(outcomes, dict) else {}
        return [machine for machine in self._stages if machine not in self._ended and machine not in kept]

    def listen(self, listener: Listener) -> None:
        """listener is handed every event this job's run emits from now on, after those registered before it."""
        if self._held_here() is None:
            raise RuntimeError(f"job {self.id} is not this process's: only the run that made a job hears its events")
        self._listeners.append(listener)

    def apart(self, machine: str) -> None:
        """machine is none of the run's (a golden template's build VM): from now on each event that names it is the
        run's own, of no machine."""
        self._apart.add(machine)

    def redact(self, *secrets: Secret) -> None:
        """Each of secrets added to the run's redaction list, once: struck from every event this job's run emits from
        now on. Refused, nothing added, where one is not a Secret."""
        if not all(isinstance(secret, Secret) for secret in secrets):
            raise TypeError("the run's redaction list holds Secrets alone: every secret the run opened, as opened")
        for secret in secrets:
            if not any(secret is held for held in self._redacted):
                self._redacted.append(secret)

    @property
    def redacted(self) -> tuple[Secret, ...]:
        """The run's redaction list, as it is now: every secret the run opened, in the order it was added."""
        return tuple(self._redacted)

    def _struck(self, value: object) -> object:
        """value with every secret of the redaction list struck from each of its strings, keys too."""
        if not self._redacted:
            return value
        if isinstance(value, str):
            return struck_all(value, self._redacted)
        if isinstance(value, Mapping):
            return {self._struck(key): self._struck(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._struck(item) for item in value]
        return value

    def emit(self, kind: str, machine: str | None, text: str, **data: object) -> Event:
        """One event of this run: checked, made plain, handed to each listener in order, then kept in the record
        where its kind is one an agent or `logs` reads (`waiting`, `next`, an `end`, a `join`, and the first event of a
        machine not yet made) whatever a listener raised, every secret of the run's redaction list struck from its text
        and its data, and the first error of a listener raised once the record keeps it (from the write's own, where
        that fails). Refused
        before anything is written or heard: a kind not in KINDS, a Secret anywhere in
        it, an end with no outcome, a machine not yet made first named with no name, an event that names a stand-in
        joined already, and a join the module refuses."""
        if self._held_here() is None:
            raise RuntimeError(f"job {self.id} is not this process's: only the run that made a job emits its events")
        if kind not in KINDS:
            raise ValueError(f"{kind!r} is no kind of event: one of {', '.join(KINDS)}")
        for value, what in ((machine, "the machine"), (text, "the text")):
            if isinstance(value, Secret):
                raise TypeError(f"a Secret is never {what} of an event")
        if machine is not None and not isinstance(machine, str):
            raise TypeError(f"an event's machine is a str or None, not a {type(machine).__name__}")
        if not isinstance(text, str):
            raise TypeError(f"an event's text is a str, not a {type(text).__name__}")
        if machine in self._apart:
            machine = None
        carried = self._struck(_plain(self._struck(data)))
        assert isinstance(carried, dict)
        about = plain_text(machine) if machine is not None else None
        said = self._struck(plain_text(self._struck(text)))
        assert isinstance(said, str)
        event = Event(time.time(), kind, about, said, carried)
        change = self._recorded(event)
        # Every listener hears it, whatever one before it raised: the first error is raised once the last has heard.
        failed: BaseException | None = None
        try:
            for listener in self._listeners:
                try:
                    listener(event)
                except BaseException as error:
                    if failed is None:
                        failed = error
        finally:
            if change is not None:
                try:
                    self._change(change)  # §16.8
                except BaseException as error:
                    if failed is None:
                        raise
                    raise failed from error
            self._noted(event)
        if failed is not None:
            raise failed
        return event

    def _noted(self, event: Event) -> None:
        """What this run remembers of event, once the record keeps what it keeps of it."""
        machine = event.machine
        if event.kind == "join":
            assert machine is not None
            del self._making[event.text]
            self._joined[event.text] = machine
            if event.text in self._stages:
                self._stages[machine] = self._stages.pop(event.text)
        elif is_stand_in(machine) and machine not in self._making:
            assert machine is not None
            self._making[machine] = str(event.data["name"])
        if machine is not None:
            self._named.add(machine)
        if event.kind == "stage" and machine is not None:
            self._stages[machine] = event.text
            if "outcome" not in event.data:
                self._ended.discard(machine)
        if event.kind == "end" and machine is not None:
            self._ended.add(machine)

    def _recorded(self, event: Event) -> Callable[[Record], Record] | None:
        """How event changes the record, checked before anything is written; None where the record keeps nothing of
        it. A machine not yet made is named first by an event that says its name, which the record's `making` takes;
        a stand-in joined already names nothing."""
        machine = event.machine
        if machine is not None and machine in self._joined:
            raise ValueError(
                f"{machine!r} was joined to {self._joined[machine]!r}: every event after a machine's join names its"
                " identity"
            )
        if event.kind == "join":
            return self._join(event)
        change = self._kept(event)
        if machine is None or not is_stand_in(machine) or machine in self._making:
            return change
        name = event.data.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(
                f"{machine!r} names a machine not yet made for the first time: its first event says its name (name=)"
            )

        stand, named = machine, name

        def making(record: Record) -> Record:
            made = {**record, "making": {**as_mapping(record.get("making")), stand: named}}
            return change(made) if change is not None else made

        return making

    def _join(self, event: Event) -> Callable[[Record], Record]:
        """How a join changes the record, checked before anything is written: the identity (its machine) joins
        `machines`, the stand-in (its text) leaves `making`, its name is kept under the identity in `names`, and what
        the record keeps under the stand-in, its outcome, its NEXT STEPS lines and the run's wait (a section's too), is
        kept under the identity, each in its place. Refused: a join with no identity or a stand-in for one, of a key
        that is no stand-in, of a stand-in joined already or not one this run is making, and to an identity the run
        has named before."""
        identity, stand = event.machine, event.text
        if identity is None or is_stand_in(identity):
            raise ValueError("a join names the machine's identity, the key every later event of it names")
        if not is_stand_in(stand):
            raise ValueError(f"a join's text is the stand-in key it joins to the identity, and {stand!r} is none")
        if stand in self._joined:
            raise ValueError(f"{stand!r} was joined to {self._joined[stand]!r} already: a stand-in is joined once")
        if stand not in self._making:
            raise ValueError(f"{stand!r} is no machine this run is making: its first event names it with its name")
        if identity in self._named:
            raise ValueError(f"{identity!r} is a machine the run has named already, never the identity of {stand!r}")
        name = self._making[stand]

        def moved(key: object) -> object:
            return identity if key == stand else key

        def joined(record: Record) -> Record:
            making = {key: name for key, name in as_mapping(record.get("making")).items() if key != stand}
            outcomes = as_mapping(record.get("machine_outcomes"))
            steps = [
                {**step, "machine": identity} if isinstance(step, dict) and step.get("machine") == stand else step
                for step in as_list(record.get("next"))
            ]
            waiting = record.get("waiting")
            if isinstance(waiting, dict) and waiting.get("machine") == stand:
                waiting = {**waiting, "machine": identity}
            return {
                **record,
                "machines": [*as_list(record.get("machines")), identity],
                "making": making,
                "names": {**as_mapping(record.get("names")), identity: name},
                "machine_outcomes": {moved(key): ended for key, ended in outcomes.items()},
                "next": steps,
                "waiting": waiting,
            }

        return joined

    def _kept(self, event: Event) -> Callable[[Record], Record] | None:
        """How an event of a kind the record keeps changes it (`waiting`, `next`, an `end`, and a stage begun by a
        machine that had ended, which takes that end back), checked before anything is written; None for a kind the
        record keeps nothing of."""
        machine, text, data = event.machine, event.text, dict(event.data)
        if event.kind == "stage" and machine in self._ended and "outcome" not in data:
            begun = machine

            def again(record: Record) -> Record:
                outcomes = as_mapping(record.get("machine_outcomes"))
                return {**record, "machine_outcomes": {key: kept for key, kept in outcomes.items() if key != begun}}

            return again
        if event.kind == "waiting":
            if text:
                waiting = {**data, "machine": machine, "text": text, "since": event.time}
                return lambda record: {**record, "waiting": waiting}
            # An empty one clears the wait; one that names a section clears only that section's wait of its machine,
            # which a wait of another machine's, or another of its own since, has not replaced (runs/locks.py's
            # section).
            if "section" not in data:
                return lambda record: {**record, "waiting": None}
            mine = (data["section"], machine)

            def cleared(record: Record) -> Record:
                found = record.get("waiting")
                if isinstance(found, dict) and (found.get("section"), found.get("machine")) == mine:
                    return {**record, "waiting": None}
                return record

            return cleared
        if event.kind == "next":
            matter = data.get("matter")
            if not isinstance(matter, str) or not matter:
                raise ValueError("a NEXT STEPS line names its matter: emit('next', machine, line, matter=...)")

            def next_steps(record: Record) -> Record:
                steps: list[object] = []
                found = False
                for step in as_list(record.get("next")):
                    if isinstance(step, dict) and (step.get("machine"), step.get("matter")) == (machine, matter):
                        found = True
                        if text:
                            steps.append({"machine": machine, "matter": matter, "line": text})
                    else:
                        steps.append(step)
                if text and not found:
                    steps.append({"machine": machine, "matter": matter, "line": text})
                return {**record, "next": steps}

            return next_steps
        if event.kind == "end":
            outcome = data.get("outcome")
            if outcome not in OUTCOMES:
                raise ValueError(f"an end says its outcome: one of {', '.join(OUTCOMES)}")
            if machine is not None:
                stage = data.get("stage", self._stages.get(machine))
                ended = {"outcome": outcome, "stage": stage, "why": text}

                def machine_end(record: Record) -> Record:
                    return {
                        **record,
                        "machine_outcomes": {**as_mapping(record.get("machine_outcomes")), machine: ended},
                    }

                return machine_end
            status = data.get("exit")
            if not isinstance(status, int) or isinstance(status, bool):
                raise ValueError("the run's end says its exit status: emit('end', None, why, outcome=..., exit=...)")
            return lambda record: {
                **record,
                "outcome": outcome,
                "exit": status,
                "ended": event.time,
                "why": text,
                "waiting": None,
            }
        return None


def create(
    jobs_dir: str | os.PathLike[str],
    verb: str,
    command: str,
    host: str | None,
    machines: Sequence[str],
    starter: Mapping[str, str],
    attached: bool,
    *,
    inputs: Mapping[str, object] | None = None,
    names: Mapping[str, str] | None = None,
) -> Job:
    """A new job of this process's own: `jobs/<id>/` at mode 0700, its lock taken before anything else is written and
    held until this process ends, then `job.json` at 0600. The jobs folder is made as every folder of the fleet's is
    (fleet/files.py's folder): at 0700 where it is missing, and refused where a link stands in its place. names is the
    name a person chose for each of machines, by its identity, which the record's `names` keeps beside the joins', so
    that `logs` and an agent say a machine by its name; a name for no machine given is refused. Every value is checked
    before anything is made."""
    import secrets

    from claude_vm.fleet import files, paths

    if not isinstance(verb, str) or not verb:
        raise ValueError("a job names its verb")
    if not isinstance(command, str):
        raise TypeError("a job's command is the line as typed, a str")
    if host is not None and not isinstance(host, str):
        raise TypeError("a job's host is a str or None")
    if isinstance(machines, str) or not all(isinstance(machine, str) for machine in machines):
        raise TypeError("a job's machines are a list of str")
    if any(is_stand_in(machine) for machine in machines):
        raise ValueError(
            "a job's machines are identities: a machine not yet made is named by its stand-in in the run's events, and"
            " kept in `making` until its join"
        )
    given = dict(names or {})
    if not all(isinstance(key, str) and isinstance(name, str) and name for key, name in given.items()):
        raise TypeError("a job's names are {identity: the name a person chose}, each a str")
    if set(given) - set(machines):
        raise ValueError("a job's names are its machines' own: each is given by the identity of a machine it names")
    if not isinstance(attached, bool):
        raise TypeError("whether a job is attached is a bool")
    if not isinstance(starter, Mapping) or starter.get("kind") not in STARTERS:
        raise ValueError(f"a job's starter is {{'kind': one of {', '.join(STARTERS)}}}")
    server = starter.get("server")
    if (starter["kind"] == "mcp") != (server is not None) or set(starter) - {"kind", "server"}:
        raise ValueError("an MCP server's job names that server's own ID, and no other starter names one")
    if server is not None and (
        not isinstance(server, str) or server.split() != [server] or plain_text(server) != server
    ):
        raise ValueError("an MCP server's ID is one plain word")
    fields: Record = {
        "id": "",
        "verb": verb,
        "command": command,
        "inputs": dict(inputs or {}),
        "starter": dict(starter),
        "host": host,
        "machines": list(machines),
        "making": {},
        "names": given,
        "locks": [],
        "attached": attached,
        "pid": os.getpid(),
        "started": time.time(),
        "stop": None,
        "directory": None,
        "log": None,
        "waiting": None,
        "cloning": {},
        "sent": [],
        "next": [],
        "machine_outcomes": {},
    }
    record = _plain(fields)
    assert isinstance(record, dict)
    jobs = files.folder(jobs_dir)
    for _ in range(8):
        folder = jobs / secrets.token_hex(ID_HEX // 2)
        try:
            os.mkdir(folder, paths.DIR_MODE)
            break
        except FileExistsError:
            continue
    else:
        raise FileExistsError(f"no free job ID in {jobs}")
    os.chmod(folder, paths.DIR_MODE)
    # The lock first: from here the job reads `running`, and a reader passes over the folder before job.json is there.
    # Opened for writing, as an exclusive lock needs on NFS; non-inheritable, as Python opens every descriptor.
    held = os.open(folder / LOCK, os.O_RDWR | os.O_CREAT | os.O_EXCL, paths.FILE_MODE)
    try:
        os.fchmod(held, paths.FILE_MODE)
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        found = os.fstat(held)
        _FILES[_key(folder)] = (found.st_dev, found.st_ino)
    except BaseException:
        os.close(held)
        shutil.rmtree(folder, ignore_errors=True)
        raise
    _HELD[_key(folder)] = held
    job = Job(folder)
    job._named.update(record["machines"])
    try:
        job._change(lambda _: {**record, "id": job.id}, first=True)
    except BaseException as error:
        left = drop(job)
        if left is not None:
            # A record written and then left: the error says where, as a refusal says it.
            error.add_note(left)
        raise
    return job


def locks_held() -> dict[int, str]:
    """The descriptors by which this process holds a job's lock, each with the lock's name: what a child of the run is
    never handed (runs/children.py)."""
    return {held: f"job {os.path.basename(key)}'s lock" for key, held in _HELD.items()}


def held_files() -> dict[tuple[int, int], str]:
    """locks_held's locks by each file's identity, as it was made, read by copies alone (locks.held_files)."""
    held, files = dict(_HELD), dict(_FILES)
    return {files[key]: f"job {os.path.basename(key)}'s lock" for key in held if key in files}


def lock_held(job: Job) -> bool:
    """Whether the job's lock is held, which is whether its run's process lives: by this process where it made the job,
    from what it holds and never by a probe of its own lock, else as a shared lock tried without waiting finds it, let
    go at once where it was taken. A lock file that is gone (FileNotFoundError, NotADirectoryError: the job dropped) is
    free; any other error opening or trying it is raised as itself, never read as a free lock: a descriptor limit, a
    folder's mode or a disk's error says nothing of the run. What a stop waits on: `state` reads a written outcome
    whatever the lock, so it cannot tell a run that has written its end from one that has ended."""
    if job._held_here() is not None:
        return True
    try:
        probe = os.open(job.lock, os.O_RDONLY)
    except (FileNotFoundError, NotADirectoryError):
        return False
    try:
        try:
            fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(probe, fcntl.LOCK_UN)
        return False
    finally:
        os.close(probe)


def state(job: Job) -> str | None:
    """One of STATES, derived from the record and the job's own lock alone; None, no such job, where the record is
    gone (not yet written, or the job dropped), as `find` and `listed` pass over it, whatever the lock says: from a
    drop's unlink on, a handle taken before it reads neither `running` nor `lost`. The lock is asked first: a run
    writes its outcome before it ends, so a lock found free means any outcome is already in the record read after it.
    An error reading the lock is raised as itself (`lock_held`), never said as `lost`. A record that is there and
    cannot be read is read as {}, as `read` reads it."""
    held = lock_held(job)
    try:
        record: Record = job._load()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError):
        record = {}
    outcome = record.get("outcome")
    if isinstance(outcome, str) and outcome in OUTCOMES:
        return outcome
    if held:
        return "cancelling" if record.get("stop") else "running"
    return "lost"


def find(jobs_dir: str | os.PathLike[str], job_id: str) -> Job | None:
    """The job of that ID, which is sixteen hex digits and nothing else; None where there is none, or its record is
    not written yet (no such file, a folder that is no directory, a loop of links, no file). Any other error of the
    look (a folder whose mode forbids it, a disk's error, which Python 3.14's Path.is_file() would take for no file) is
    raised as itself, never said as no such job; so is a job's folder that is a link, which is never followed."""
    if not _is_id(job_id):
        return None
    job = Job(Path(jobs_dir) / job_id)
    try:
        if stat.S_ISLNK(os.lstat(job.folder).st_mode):
            said = plain_text(str(job.folder))
            raise OSError(f"{said} is a link, which is never followed: no job is read through it")
        found = os.stat(job.record)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        if error.errno == errno.ELOOP:
            return None
        raise
    return job if stat.S_ISREG(found.st_mode) else None


def listed(jobs_dir: str | os.PathLike[str]) -> list[Job]:
    """Every job, newest first. A folder with no record, not yet written or being dropped, or that is a link, is
    passed over, and a job that vanishes while it is read is never an error."""
    try:
        names = [entry.name for entry in os.scandir(jobs_dir) if not entry.is_symlink()]
    except OSError:
        return []
    found = []
    for name in names:
        if not _is_id(name):
            continue
        job = Job(Path(jobs_dir) / name)
        started = job.read().get("started")
        if started is None:
            continue
        if not isinstance(started, (int, float)) or isinstance(started, bool):
            started = 0
        found.append((started, name, job))
    found.sort(key=lambda each: (each[0], each[1]), reverse=True)
    return [job for _, _, job in found]


def drop(job: Job) -> str | None:
    """A job this process made removed, as a run refused at its locks leaves none, and never failing on what it cannot
    remove, since the run's refusal is still to be said. `job.json` first, unlinked under the lock `_change` takes, so
    that a writer holding the record lands its change before it and one after it is refused, and readers pass over the
    folder from then on; then its lock closed; then the folder, what cannot be removed left as it is (a folder with no
    record is no job). Removing the folder while the lock file is still open would make NFS rename that file
    `.nfsXXXX`, and the folder would stay (experiment 40, item 3).

    None where no record of the job is left; else one line that says the record is left and why, for the refusal to
    say: a record left whole is a job that reads `lost` for good, a run that never ran. Only a record already gone is
    no error of the unlink's."""
    key = _key(job.folder)
    held = _HELD.get(key)
    if held is None:
        raise RuntimeError(
            f"job {job.id} is held by no lock of this process's: dropped already, or made by another, and only the run"
            " that made a job drops it, once"
        )
    kept: OSError | None = None
    try:
        with job._short():
            job.record.unlink()
    except FileNotFoundError:
        pass
    except OSError as error:
        kept = error
    del _HELD[key]
    _FILES.pop(key, None)
    os.close(held)
    shutil.rmtree(job.folder, ignore_errors=True)
    if kept is None:
        return None
    try:
        os.lstat(job.record)
    except (FileNotFoundError, NotADirectoryError):
        return None  # what the unlink could not remove, the folder's removal did
    except OSError:
        pass  # whether it is left cannot be told: the unlink's error stands
    return plain_text(f"job {job.id} could not be removed: {job.record} is left ({kept.strerror or kept})")
