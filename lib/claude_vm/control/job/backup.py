"""The kinds names.EXPORT_BACKUP (card L24) and names.RETIRE_HANDED (card L68): the service's checked backup, the key
holder's store as ciphertext on the grant (store.export) with the VMs' host keys, the audit trail's head and the fleet's
folder the service handed (card L78), one archive of the base's export (fleet/export.py) sealed in memory to the saves'
recipients, or for the hand-back the identity's wrap too, sealed to the kept computer alone, written as a save the
computer collects (§16.11)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Final

from claude_vm.control.job import verbs
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context

EXPORTED: Final = "backup.written"
BROKEN: Final = "backup.broken"
SEALED: Final = "save-1.age"
RECORD: Final = "save-1.json"
UNSEALED: Final = "The service gave the export no key to seal it to."
UNCHECKED: Final = "The store's backup the job was handed fails its check ({why}): no export is written."
LARGE: Final = (
    "The service's store is past the {most} MiB an export carries, so no export is written while it is; health has said"
    " its size against that bound since it passed half of it."
)
WRITTEN: Final = "The export {save} is written, {size} bytes sealed to the {count} keys the saves are sealed to."
HANDED: Final = (
    "The hand-back {save} is written, {size} bytes sealed to the key of the computer the key holder keeps alone, the"
    " store's identity wrapped for it."
)
UNFOLDED: Final = "The service handed no fleet's folder ({why}): no export is written."
BREAKS: Final = (
    "The audit trail breaks at {count} rows, the last at row {seq}, so rows were changed or removed outside the"
    " service: the export holds them as they are, and the attention list says the last once."
)


class Failed(Exception):
    """Why no export was written, one sentence."""


def head(data: bytes | bytearray) -> dict[str, object]:
    """The audit trail's head in the store data, a SQLite file's bytes, opened in memory alone: its last row's seq and
    hash, and the last row where its chain breaks (audit.breaks), None where it holds none, with how many; Failed where
    the file fails SQLite's quick_check or holds no trail."""
    from claude_vm.control.service import audit

    connection = sqlite3.connect(":memory:", autocommit=True)
    try:
        try:
            connection.deserialize(data)
            checked = connection.execute("PRAGMA quick_check").fetchall()
            if checked != [("ok",)]:
                raise Failed(UNCHECKED.format(why=one_line(str(checked[0][0]), 200)))
            last = connection.execute("SELECT seq, hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
            found = audit.breaks(connection)
        except sqlite3.DatabaseError as error:
            raise Failed(UNCHECKED.format(why=type(error).__name__)) from None
    finally:
        connection.close()
    seq, hashed = (0, audit.GENESIS) if last is None else (int(last[0]), bytes(last[1]))
    return {"seq": seq, "hash": hashed.hex(), "broken": found[-1] if found else None, "breaks": len(found)}


def archive(
    store: bytes,
    document: str,
    trail: dict[str, object],
    made: float,
    hosts: Mapping[str, str] | None = None,
    wrap: str | None = None,
    folder: Mapping[str, bytes] | None = None,
) -> bytes:
    """The export's plaintext: the base's archive of its manifest (mode CONTROLLER, no fleet's ID), store as
    export.packed packs it, document, trail's head and, where given, hosts, each VM's public host key by identity,
    wrap, the hand-back's identity sealed to its computer, and folder, the fleet's folder by member name."""
    from claude_vm.fleet import export

    members = {
        export.MANIFEST: export.manifest(None, made, export.CONTROLLER),
        export.SERVICE_STORE: store,
        export.KEYS_STORE: document.encode(),
        export.AUDIT_HEAD: (json.dumps(trail, sort_keys=True) + "\n").encode(),
    }
    if hosts is not None:
        members[export.VM_HOST_KEYS] = export.vm_host_keys_member(hosts)
    if wrap is not None:
        members[export.KEYS_IDENTITY] = wrap.encode()
    members |= dict(sorted((folder or {}).items()))
    return export.archive(members, made)


def folder(ctx: Context) -> dict[str, bytes]:
    """The fleet's folder the service handed the job (layer.FOLDER), by its members' names; Failed where it said why it
    handed none (layer.UNFOLDED) or handed what is no folder's."""
    from claude_vm.control import layer
    from claude_vm.fleet import export

    why, given = ctx.input(layer.UNFOLDED), ctx.input(layer.FOLDER)
    if isinstance(why, str):
        raise Failed(UNFOLDED.format(why=one_line(why, 300)))
    if not isinstance(given, dict) or not all(
        isinstance(name, str) and export.folder_member(name) and isinstance(text, str) for name, text in given.items()
    ):
        raise Failed(UNFOLDED.format(why="what it handed is no folder's"))
    return {name: text.encode() for name, text in given.items()}


def sealed(plain: bytes, recipients: tuple[str, ...]) -> bytes:
    """plain sealed in memory to each of recipients, as a save is (guest/export.py's sealed_to)."""
    from claude_vm.guest import export

    return export.sealed_to(plain, recipients)


async def work(ctx: Context) -> str:
    """The export written as the job's one save, sealed to the recipients the service gave, or the job failed with why;
    a trail that breaks is said as an event (BROKEN) by the row it breaks at, which the attention list keeps one item
    of, the export written all the same."""
    recipients = verbs.recipients_of(ctx.arguments.get(verbs.SEALED))
    if not recipients:
        raise Failed(UNSEALED)
    return await _written(ctx, recipients)


async def handed_back(ctx: Context) -> str:
    """The retire's hand-back written as work writes an export, with the key holder's wrap of the store's identity
    (KEYS_IDENTITY), sealed to the one computer the key holder wrapped it for, never a recipient the service gave; the
    fleet's folder carried where it is handed, never a cause to fail (review 714's L3)."""
    return await _written(ctx, None)


async def _written(ctx: Context, recipients: tuple[str, ...] | None) -> str:
    import asyncio

    from claude_vm.control.job import main as job_main
    from claude_vm.fleet import export

    try:
        kept = folder(ctx)
    except Failed:
        if recipients is not None:
            raise
        kept = dict[str, bytes]()
    try:
        data = ctx.handed(export.MOST_STORE)
    except job_main.Longer:
        raise Failed(LARGE.format(most=export.MOST_STORE >> 20)) from None
    trail = await asyncio.to_thread(head, data)
    store = await asyncio.to_thread(export.packed, data)
    del data
    handing, wrap = recipients is None, None
    if recipients is None:
        document, hosts, wrap, recipient = await ctx.wrapped()
        recipients = (recipient,)
    else:
        document, hosts = await ctx.exported()
    made = time.time()
    plain = archive(store, document, trail, made, hosts, wrap, kept)
    del wrap, store
    cipher = await asyncio.to_thread(sealed, plain, recipients)
    save = f"{ctx.id}-1"
    with ctx.created(SEALED) as out:
        out.write(cipher)
    digest = hashlib.sha256(cipher).hexdigest()
    record = {
        "save": save, "vm": None, "host": None, "at": made, "size": len(cipher), "digest": digest,
        "opened": hashlib.sha256(plain).hexdigest(), "sessions": None, "kind": "export",
    }  # fmt: skip
    ctx.write(RECORD, json.dumps(record))
    said = WRITTEN.format(save=save, size=len(cipher), count=len(recipients))
    if handing:
        said = HANDED.format(save=save, size=len(cipher))
    ctx.emit(EXPORTED, None, said, save=save, size=len(cipher), digest=digest)
    if trail["broken"] is not None:
        said = BREAKS.format(count=trail["breaks"], seq=trail["broken"])
        ctx.emit(BROKEN, None, said, seq=trail["broken"], count=trail["breaks"])
    return "succeeded"
