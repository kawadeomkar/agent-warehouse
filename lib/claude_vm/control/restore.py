"""A control VM's export (fleet/export.py's mode CONTROLLER) opened and checked once, by the rebuild (card L24b) and
L25's take-over of a dead controller; a fleet's export is read by export.read_digested (§16.11). `opened` unpacks and
checks its store against the trail's head it carries and parses the key holder's document; `cleared` is the store a
controller takes back, and `fleet_of` the record of the fleet's folder it carries (card L78). Every refusal is a
`Refused`, one sentence that says no secret."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.secret import Secret
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.fleet.record import FleetRecord

MADE: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
REVIEW: Final = "devices.review"
IMPORTED: Final = "import.digest"
IMPORT: Final = "controller.import"
CLEARED: Final = ("sessions", "enrolments", "push_subscriptions")
HELD: Final = "retire.held"  # §16.11
REBUILT: Final = "the controller rebuilt from an export taken while held"
RELEASED: Final = "the controller rebuilt from an export taken once a hand-back released its store"
UNCONSUMED: Final = (
    "DELETE FROM approvals WHERE state IN ('pending', 'approved')"
    " AND id NOT IN (SELECT approval FROM jobs WHERE approval IS NOT NULL)"
)
NOTHING: Final = "nothing is read"
FLEETS: Final = "error: the file is a fleet's export, which init's --import reads, not a control VM's: " + NOTHING
UNHEADED: Final = f"error: the export's trail head is none this program wrote: {NOTHING}"
NOT_A_STORE: Final = f"error: the export's store is no controller's store: {NOTHING}"
NEWER: Final = "error: the export's store is of schema {found}, where this program reads {most} at most: " + NOTHING
UNCHECKED: Final = "error: the export's store fails its check ({why}): " + NOTHING
DIFFERS: Final = (
    "error: the export's trail head is row {said} ({said_hash}), and its store's last row is {found} ({found_hash}):"
    " the store was changed after the export was sealed, so " + NOTHING
)
UNPARSED: Final = "error: the export's key holder's document is none this program wrote ({why}): " + NOTHING
UNSAVED: Final = (
    "error: the export's saves are sealed to no such key of this computer's, and the retire's hand-back is wrapped only"
    " for a key they are sealed to: run control --rebuild at a computer whose key to the saves opened the export, so "
    + NOTHING
)
UNREVIEWED: Final = (
    "error: the export's store holds no computer {device} not revoked, and the review a rebuild owes is ended only at"
    " that computer: run control --rebuild at a computer of the controller's, so " + NOTHING
)
UNFLEETED: Final = (
    "error: the export carries no fleet's record (fleet.json) naming the controller {controller} with no hand-over"
    " under way, which a controller rebuilt from it holds: an export taken before the controller was handed the fleet,"
    " or another controller's, so " + NOTHING
)
NEWER_FLEET: Final = "error: the export's fleet's folder is newer than this program: {why}; so " + NOTHING
COMPUTER: Final = (
    "SELECT 1 FROM devices WHERE name = ? AND kind = 'computer' AND revoked_at IS NULL AND public_key IS NOT NULL"
)


class Refused(ValueError):
    """Why the export is not taken, one sentence."""


@dataclass(frozen=True)
class Restored:
    """A control VM's export, opened and checked: its store unpacked and packed as carried, the key holder's document,
    the trail's last row and hash, where its chain last breaks with how many breaks, when it was made (UTC, as its
    manifest says it), the digest of the archive, which only a key that opens it knows, the fleet's folder it carries
    by member name (card L78), and each VM's public host key it carries by identity (export.vm_host_keys, card L90)."""

    store: bytes | bytearray
    packed: bytes
    document: bytes
    seq: int
    hashed: str
    broken: int | None
    breaks: int
    made: str | None
    digest: str
    folder: Mapping[str, bytes] = field(default_factory=dict)
    hosts: Mapping[str, str] = field(default_factory=dict)


def opened(source: bytes, keys: Sequence[Secret]) -> Restored:
    """source, a control VM's export, read by the base's reader with the first of keys that opens it, its store checked
    against the trail's head it carries (checked) and its key holder's document parsed; Refused where any is not, one
    sealed with a passphrase as handback.SEALED_BY_PASSPHRASE says (card L25d)."""
    from claude_vm.control.client import handback
    from claude_vm.control.keys import store as keys_store
    from claude_vm.fleet import export

    def asked() -> None:
        raise Refused(f"error: {handback.sealed_by_passphrase()}: {NOTHING}")

    try:
        members, digest = export.read_digested(source, keys, asked)
        manifest = export.manifest_of(members)
        if manifest.get("mode") != export.CONTROLLER:
            raise Refused(FLEETS)
        store = export.store_of(members)
        hosts = export.vm_host_keys(members)
    except export.Refused as refused:
        raise Refused(str(refused)) from None
    head = _head(members[export.AUDIT_HEAD])
    found = checked(store, head)
    try:
        keys_store.exported_document(members[export.KEYS_STORE])
    except keys_store.Unreadable as unreadable:
        raise Refused(UNPARSED.format(why=one_line(str(unreadable), 200))) from None
    made, breaks = manifest.get("made"), found["breaks"]
    return Restored(
        store=store,
        packed=members[export.SERVICE_STORE],
        document=members[export.KEYS_STORE],
        seq=head[0],
        hashed=head[1],
        broken=found["broken"] if isinstance(found["broken"], int) else None,
        breaks=breaks if isinstance(breaks, int) else 0,
        made=made if isinstance(made, str) and MADE.fullmatch(made) else None,
        digest=digest,
        folder={name: data for name, data in members.items() if export.folder_member(name)},
        hosts=hosts,
    )


def fleet_of(folder: Mapping[str, bytes], controller: str) -> FleetRecord:
    """The fleet's record folder carries (fleet.json, card L78), where it names controller with no hand-over under way;
    Refused otherwise, nothing read: NEWER_FLEET where it or a store it numbers is newer than this program reads."""
    from claude_vm.fleet import record

    try:
        held = record.handed(folder[record.FILE].decode("utf-8"))
        newer = record.refuse_newer(held, record.KNOWN)
    except record.Newer as refused:
        held, newer = None, str(refused)
    except (KeyError, UnicodeDecodeError, record.Refused):
        held, newer = None, None
    if newer is not None:
        raise Refused(NEWER_FLEET.format(why=newer.removeprefix("error: ")))
    if held is None or held.controller != controller or held.handing_over is not None:
        raise Refused(UNFLEETED.format(controller=controller))
    return held


def _head(data: bytes) -> tuple[int, str]:
    try:
        said = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        said = None
    seq, hashed = (said.get("seq"), said.get("hash")) if isinstance(said, dict) else (None, None)
    if type(seq) is not int or seq < 0 or not (isinstance(hashed, str) and len(hashed) == 64):
        raise Refused(UNHEADED)
    try:
        bytes.fromhex(hashed)
    except ValueError:
        raise Refused(UNHEADED) from None
    return seq, hashed


def checked(store: bytes | bytearray, head: tuple[int, str]) -> dict[str, object]:
    """The store's own head (job/backup.py's head) where store is a controller's of a schema this program reads, whole
    by SQLite's quick_check, and its trail's last row and hash are head's; Refused otherwise."""
    from claude_vm.control.job import backup
    from claude_vm.control.service import store as service_store

    connection = sqlite3.connect(":memory:", autocommit=True)
    try:
        try:
            connection.deserialize(store)
            application = connection.execute("PRAGMA application_id").fetchone()[0]
            version = connection.execute("PRAGMA user_version").fetchone()[0]
        except sqlite3.DatabaseError:
            raise Refused(NOT_A_STORE) from None
    finally:
        connection.close()
    if application != service_store.APPLICATION_ID:
        raise Refused(NOT_A_STORE)
    if version > len(service_store.MIGRATIONS):
        raise Refused(NEWER.format(found=version, most=len(service_store.MIGRATIONS)))
    try:
        found = backup.head(store)
    except backup.Failed as failed:
        raise Refused(UNCHECKED.format(why=one_line(str(failed), 200))) from None
    if (found["seq"], found["hash"]) != head:
        filled = {"said": head[0], "said_hash": head[1][:16], "found": found["seq"]}
        raise Refused(DIFFERS.format(**filled, found_hash=str(found["hash"])[:16]))
    return found


def cleared(
    store: bytes | bytearray,
    digest: str,
    at: int,
    device: str,
    account: str = names.ROOT,
    *,
    released: str | None = None,
) -> bytes:
    """store as a controller takes it back from the export of digest: its page sessions, enrolments, push subscriptions
    and approvals no job consumed removed, a retire's hold lifted (review 673's M4), then held for the re-key by device
    where a release is recorded, named released, the identity the rebuild re-keyed away, where unnamed (§16.11's rule
    5); a review of every device owed to device, which rebuilt it, and the export's digest kept, a row of the trail
    each at at; Refused where device is none of its computers."""
    from claude_vm.control.service import audit, jobs, retiring

    connection = sqlite3.connect(":memory:", autocommit=False)
    try:
        connection.deserialize(store)
        if connection.execute(COMPUTER, (device,)).fetchone() is None:
            raise Refused(UNREVIEWED.format(device=device))
        for table in CLEARED:
            connection.execute(f"DELETE FROM {table}")
        connection.execute(UNCONSUMED)
        holder = connection.execute("SELECT value FROM settings WHERE name = ?", (HELD,)).fetchone()
        if holder is not None:
            connection.execute("DELETE FROM settings WHERE name = ?", (HELD,))
            lifted = audit.Entry(None, account, retiring.LIFT, audit.ADMITTED, subject=str(holder[0]), detail=REBUILT)
            audit.append(lifted, at, connection)
        release = jobs.release(connection)
        if release is not None and release[1] is None and released is not None:
            jobs.released(connection, release[0], at, released)
        if release is not None or jobs.rekeying(connection) is not None:
            retiring.held_for_rekey(connection, device, at)
            kept = audit.Entry(None, account, retiring.GIVEN_UP, audit.ADMITTED, subject=device, detail=RELEASED)
            audit.append(kept, at, connection)
        upsert = (
            "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)"
            " ON CONFLICT (name) DO UPDATE SET value = excluded.value, changed_at = excluded.changed_at"
        )
        connection.executemany(upsert, [(REVIEW, device, at), (IMPORTED, digest, at)])
        entry = audit.Entry(None, account, IMPORT, audit.ADMITTED, subject=f"export:{digest[:16]}")
        audit.append(entry, at, connection)
        connection.commit()
        return connection.serialize()
    finally:
        connection.close()


def reviewing(connection: sqlite3.Connection) -> str | None:
    """The computer the store connection reads owes the review of every device an import asks (REVIEW) to; None where
    none is owed."""
    found = connection.execute("SELECT value FROM settings WHERE name = ?", (REVIEW,)).fetchone()
    return None if found is None else str(found[0])


def reviewer(store: bytes | bytearray, device: str) -> None:
    """Refused where store holds no computer device, not revoked and keyed, to end the review a rebuild owes."""
    connection = sqlite3.connect(":memory:", autocommit=True)
    try:
        connection.deserialize(store)
        found = connection.execute(COMPUTER, (device,)).fetchone()
    finally:
        connection.close()
    if found is None:
        raise Refused(UNREVIEWED.format(device=device))


def kept_for(store: bytes | bytearray, device: str, recipient: str) -> None:
    """Refused where store holds no such computer (reviewer) or its saves are sealed to no recipient, the device and
    key the rebuild's restore keeps for the retire's hand-back (card L73)."""
    from claude_vm.control.service.saves import RECIPIENTS

    reviewer(store, device)
    if recipient not in (setting(store, RECIPIENTS) or "").split():
        raise Refused(UNSAVED)


def setting(store: bytes | bytearray, name: str) -> str | None:
    """The value store's settings keep for name, None where it keeps none or store is no store."""
    connection = sqlite3.connect(":memory:", autocommit=True)
    try:
        connection.deserialize(store)
        found = connection.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
    except sqlite3.DatabaseError:
        return None
    finally:
        connection.close()
    return None if found is None else str(found[0])
