"""The kind names.EXPORT_BACKUP (card L24): the service's checked backup the job was handed, the key holder's store as
ciphertext on the grant (store.export) with the VMs' public host keys it files, and the audit trail's head, one archive
of the base's export (fleet/export.py's CONTROLLER_TOP) sealed in memory to the recipients the saves are sealed to and
written as a save the computer collects (control/service/saves.py), so nothing but ciphertext reaches the job's folder
(§16.11)."""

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
    store: bytes, document: str, trail: dict[str, object], made: float, hosts: Mapping[str, str] | None = None
) -> bytes:
    """The export's plaintext: the base's archive of its manifest (mode CONTROLLER, no fleet's ID), store as
    export.packed packs it, document, trail's head and, where given, hosts, each VM's public host key by identity."""
    from claude_vm.fleet import export

    members = {
        export.MANIFEST: export.manifest(None, made, export.CONTROLLER),
        export.SERVICE_STORE: store,
        export.KEYS_STORE: document.encode(),
        export.AUDIT_HEAD: (json.dumps(trail, sort_keys=True) + "\n").encode(),
    }
    if hosts is not None:
        members[export.VM_HOST_KEYS] = export.vm_host_keys_member(hosts)
    return export.archive(members, made)


def sealed(plain: bytes, recipients: tuple[str, ...]) -> bytes:
    """plain sealed in memory to each of recipients, as a save is (guest/export.py's sealed_to)."""
    from claude_vm.guest import export

    return export.sealed_to(plain, recipients)


async def work(ctx: Context) -> str:
    """The export written as the job's one save, or the job failed with why; a trail that breaks is said as an event
    (BROKEN) by the row it breaks at, which the attention list keeps one item of, the export written all the same."""
    import asyncio

    from claude_vm.control.job import main as job_main
    from claude_vm.fleet import export

    recipients = verbs.recipients_of(ctx.arguments.get(verbs.SEALED))
    if not recipients:
        raise Failed(UNSEALED)
    try:
        data = ctx.handed(export.MOST_STORE)
    except job_main.Longer:
        raise Failed(LARGE.format(most=export.MOST_STORE >> 20)) from None
    trail = await asyncio.to_thread(head, data)
    store = await asyncio.to_thread(export.packed, data)
    del data
    document, hosts = await ctx.exported()
    made = time.time()
    plain = archive(store, document, trail, made, hosts)
    del store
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
    ctx.emit(EXPORTED, None, said, save=save, size=len(cipher), digest=digest)
    if trail["broken"] is not None:
        said = BREAKS.format(count=trail["breaks"], seq=trail["broken"])
        ctx.emit(BROKEN, None, said, seq=trail["broken"], count=trail["breaks"])
    return "succeeded"
