"""The audit trail: one row for every act the service admits or refuses, written in the act's own transaction into a
table the store's triggers keep from a bug's update or delete, each row's hash covering the one before, which shows an
edit made outside the service's code; and a copy of each committed row sent to journald, the one evidence against the
service's own account, which can rewrite the table and every hash (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import socket
import sqlite3
import struct
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.service import approvals, jobs

if TYPE_CHECKING:
    import asyncio

    from claude_vm.control.service.api import Caller
    from claude_vm.control.service.store import Store

GENESIS: Final = bytes(32)
IDENTIFIER: Final = "agent-warehouse-audit"
PRIORITY: Final = "5"
ADMITTED: Final = "admitted"
REFUSED: Final = "refused"
ENDED: Final = "ended"
ACTED: Final = frozenset({(approvals.REFUSE, approvals.REFUSED)})
MESSAGE_IDS: Final = MappingProxyType(
    {
        ADMITTED: "f7b6033731b04d299a4bf52ba528f989",
        REFUSED: "7b5b0f8444d04e95a00b06582f331b5c",
        ENDED: "7d0f2b6522f04614a840856df06c675f",
    }
)
FIELDS: Final = (
    "MESSAGE",
    "PRIORITY",
    "SYSLOG_IDENTIFIER",
    "MESSAGE_ID",
    "AW_SEQ",
    "AW_HASH",
    "AW_DEVICE",
    "AW_OPERATION",
    "AW_SUBJECT",
    "AW_JOB",
    "AW_OUTCOME",
)
BATCH: Final = 256
_ROW: Final = "seq, at, device, account, operation, subject, job, approval, outcome, detail"
_SENT: Final = (
    "SELECT audit.seq, audit.hash, devices.name, audit.operation, audit.subject, audit.job, audit.outcome "
    "FROM audit LEFT JOIN devices ON devices.id = audit.device WHERE audit.seq > ? ORDER BY audit.seq LIMIT ?"
)

Sent = tuple[int, bytes, str | None, str, str | None, str | None, str]


@dataclass(frozen=True)
class Entry:
    """An act as its row records it: the asking device's row, the peer's account, the method, its outcome (admitted, a
    refusal's code or the state its job ended in), what it acted on, its job and approval, and a detail in the service's
    own words, never a secret a request carries, a machine's text or an address."""

    device: int | None
    account: str
    operation: str
    outcome: str
    subject: str | None = None
    job: str | None = None
    approval: str | None = None
    detail: str | None = None


def _now() -> int:
    return int(time.time())


def digest(previous: bytes, row: Sequence[object]) -> bytes:
    """SHA-256 of the previous row's hash and the row, its seq to its detail, as canonical JSON."""
    canonical = json.dumps(list(row), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(previous + canonical.encode()).digest()


def append(entry: Entry, at: int, connection: sqlite3.Connection) -> int:
    """entry written as the trail's next row in the transaction connection is in, chained to the last row; its seq."""
    taken = connection.execute("SELECT seq FROM sqlite_sequence WHERE name = 'audit'").fetchone()
    last = connection.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
    previous = GENESIS if last is None else bytes(last[0])
    seq = 1 if taken is None else int(taken[0]) + 1
    row = (seq, at, entry.device, entry.account, entry.operation, entry.subject, entry.job, entry.approval)
    row += (entry.outcome, entry.detail)
    connection.execute(
        f"INSERT INTO audit ({_ROW}, prev_hash, hash) VALUES ({', '.join('?' * 12)})",
        (*row, previous, digest(previous, row)),
    )
    return seq


def verify(connection: sqlite3.Connection) -> int | None:
    """The first seq where the chain fails: a row missing, removed from the end too, or not the row its hash was made
    of; None where the file holds no such break, which a writer that rehashes leaves too (§16.11, L24)."""
    found = breaks(connection)
    return found[0] if found else None


def breaks(connection: sqlite3.Connection, last: int | None = None) -> list[int]:
    """Every seq where the chain fails, in order, as verify finds the first, from the newest fold's row and hash on
    (anchor), to last where given: past each break the row's stored hash is the next row's anchor (after rows missing,
    the next row's own prev_hash), so a later change is found beside an earlier one (L24, L24c)."""
    found: list[int] = []
    previous, expected = anchor(connection)
    rows = connection.execute(f"SELECT {_ROW}, prev_hash, hash FROM audit WHERE seq >= ? ORDER BY seq", (expected,))
    for seq, *rest in rows:
        if last is not None and seq > last:
            return found
        *values, before, hashed = rest
        if seq != expected:
            found.append(expected)
            previous = bytes(before)
        elif bytes(before) != previous:
            found.append(seq)
            previous = bytes(before)
        if bytes(hashed) != digest(previous, (seq, *values)) and found[-1:] != [seq]:
            found.append(seq)
        previous, expected = bytes(hashed), seq + 1
    if last is not None:
        return found
    taken = connection.execute("SELECT seq FROM sqlite_sequence WHERE name = 'audit'").fetchone()
    return [*found, expected] if taken is not None and int(taken[0]) >= expected else found


def anchor(connection: sqlite3.Connection) -> tuple[bytes, int]:
    """The hash the trail's first row held is chained to, and that row's seq: the newest fold's, past which every row
    stands, or GENESIS and 1 where none is."""
    newest = connection.execute("SELECT seq, hash FROM audit_folds ORDER BY seq DESC LIMIT 1").fetchone()
    return (GENESIS, 1) if newest is None else (bytes(newest[1]), int(newest[0]) + 1)


def fold(
    connection: sqlite3.Connection, before: int, at: int, most: int, held: int | None = None
) -> tuple[int, int | None]:
    """The trail's rows written before before folded, in the transaction connection is in: the longest run from the
    anchor of at most most rows, each before held and before, marked sent (marked), chained whole, never the last row;
    its last row's seq and hash kept as a fold at at, the rows removed. The rows folded, and the break it stopped at."""
    first = anchor(connection)[1]
    young = connection.execute("SELECT min(seq) FROM audit WHERE at >= ? AND seq >= ?", (before, first)).fetchone()[0]
    newest = _last(connection)
    bound = min(marked(connection), newest - 1, first + most - 1, *(int(seq) - 1 for seq in (young, held) if seq))
    present = connection.execute("SELECT max(seq) FROM audit WHERE seq <= ?", (bound,)).fetchone()[0]
    through = first - 1 if present is None else int(present)
    found = breaks(connection, through)
    stopped = found[0] if found else (through + 1 if first <= bound and through < bound else None)
    through = min(through, found[0] - 1) if found else through
    if through < first:
        return 0, stopped
    hashed = connection.execute("SELECT hash FROM audit WHERE seq = ?", (through,)).fetchone()[0]
    connection.execute("INSERT INTO audit_folds (seq, hash, at) VALUES (?, ?, ?)", (through, hashed, at))
    return connection.execute("DELETE FROM audit WHERE seq <= ?", (through,)).rowcount, stopped


def marked(connection: sqlite3.Connection) -> int:
    """The last seq journald's socket took, as the store keeps it (mark); 0 where none is kept."""
    return int(connection.execute("SELECT coalesce(max(seq), 0) FROM audit_sent").fetchone()[0])


def mark(seq: int, connection: sqlite3.Connection) -> None:
    """seq kept as the last row journald's socket took, never moved back."""
    connection.execute(
        "INSERT INTO audit_sent (one, seq) VALUES (1, ?) ON CONFLICT (one) DO UPDATE SET seq = max(seq, excluded.seq)",
        (seq,),
    )


def kind(operation: str, outcome: str) -> str:
    """The kind of event an operation's outcome is, which names its MESSAGE_ID: an act admitted where it is admitted
    or an approval given, or where ACTED names the two (a person's refusal of an approval, whose outcome is the refusal
    it ends the request with), a job's end, else a refusal."""
    if outcome in (ADMITTED, approvals.APPROVED) or (operation, outcome) in ACTED:
        return ADMITTED
    return ENDED if outcome in jobs.ENDED else REFUSED


def fields(
    seq: int, hashed: bytes, device: str | None, operation: str, subject: str | None, job: str | None, outcome: str
) -> list[tuple[str, str]]:
    """A committed row's copy, FIELDS in order: a sentence, the priority, the identifier, its kind's ID, then the row's
    seq, hash, device by name, operation, subject, job and outcome, an empty value where the row has none."""
    sentence = f"{operation} {outcome}" + ("" if job is None else f", job {job}")
    return [
        ("MESSAGE", sentence),
        ("PRIORITY", PRIORITY),
        ("SYSLOG_IDENTIFIER", IDENTIFIER),
        ("MESSAGE_ID", MESSAGE_IDS[kind(operation, outcome)]),
        ("AW_SEQ", str(seq)),
        ("AW_HASH", hashed.hex()),
        ("AW_DEVICE", device or ""),
        ("AW_OPERATION", operation),
        ("AW_SUBJECT", subject or ""),
        ("AW_JOB", job or ""),
        ("AW_OUTCOME", outcome),
    ]


def datagram(pairs: Sequence[tuple[str, str]]) -> bytes:
    """pairs in journald's native format: KEY=value and a newline each, or, for a value holding a newline, the key, a
    newline, the value's length as a little-endian 64-bit integer, the value and a newline."""
    out = bytearray()
    for key, value in pairs:
        data = value.encode()
        if b"\n" in data:
            out += key.encode() + b"\n" + struct.pack("<Q", len(data)) + data + b"\n"
        else:
            out += key.encode() + b"=" + data + b"\n"
    return bytes(out)


def send(pairs: Sequence[tuple[str, str]], path: str = names.JOURNAL_SOCKET) -> None:
    """One datagram of pairs to the socket at path, never waited on: OSError where it is not taken."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.setblocking(False)
        sock.sendto(datagram(pairs), path)


def _account(role: str | None, uid: int | None) -> str:
    if role is not None:
        return names.ROLE_ACCOUNTS[names.Role(role)]
    return names.SERVICE if uid is None else str(uid)


def _act(
    caller: Caller, method: str, outcome: str, subject: str | None, at: int, connection: sqlite3.Connection
) -> None:
    found = connection.execute("SELECT id FROM devices WHERE name = ?", (caller.device,)).fetchone()
    device = None if found is None else int(found[0])
    append(Entry(device, _account(caller.role, caller.uid), method, outcome, subject), at, connection)


def _sent(after: int, connection: sqlite3.Connection) -> list[Sent]:
    return [(row[0], bytes(row[1]), *row[2:]) for row in connection.execute(_SENT, (after, BATCH))]


def _last(connection: sqlite3.Connection) -> int:
    return int(connection.execute("SELECT coalesce(max(seq), 0) FROM audit").fetchone()[0])


class Trail:
    """The audit trail of store. job is jobs' hook and refused the API's: each writes its row in the act's transaction;
    each row past the store's mark is then sent to journald at path, in order, and the mark moved once the socket
    took it (mark); a send or read that fails is given to fault, a raising fault passed over, and its row and those
    after wait for the next act's send, or the next start's."""

    def __init__(
        self,
        store: Store,
        sent: int,
        loop: asyncio.AbstractEventLoop,
        path: str = names.JOURNAL_SOCKET,
        clock: Callable[[], int] = _now,
        fault: Callable[[BaseException], None] | None = None,
    ) -> None:
        import asyncio

        self.store = store
        self.sent = sent
        self.path = path
        self.clock = clock
        self.fault = fault
        self._loop = loop
        self._lock = asyncio.Lock()
        self._due = False
        self._tasks: set[asyncio.Task[None]] = set()

    @classmethod
    async def open(
        cls,
        store: Store,
        path: str = names.JOURNAL_SOCKET,
        clock: Callable[[], int] = _now,
        fault: Callable[[BaseException], None] | None = None,
    ) -> Trail:
        """The trail of store, on the running loop, sent from the store's mark: every row past it is sent again."""
        import asyncio

        trail = cls(store, await store.read(marked), asyncio.get_running_loop(), path, clock, fault)
        await trail.flush()
        return trail

    def job(self, connection: sqlite3.Connection, act: jobs.Act) -> None:
        """jobs' Audit: act's row, in the transaction connection is in; its copy sent once that has ended."""
        entry = Entry(
            act.device,
            _account(act.role, None),
            act.method,
            act.outcome,
            act.subject,
            act.job,
            act.approval,
            act.detail,
        )
        append(entry, self.clock(), connection)
        with contextlib.suppress(RuntimeError):
            self._loop.call_soon_threadsafe(self._kick)

    async def refused(self, caller: Caller, method: str, code: str) -> None:
        """The API's Audit: a refusal of admission's, or of an agent's request that its handler wrote no row of, its
        row in a transaction of its own, then its copy sent."""
        await self.act(caller, method, code)

    async def act(self, caller: Caller, method: str, outcome: str, subject: str | None = None) -> None:
        """An act of the page's own, served in process and not by the dispatch (a value handed to the key holder): its
        row, its outcome admitted or a refusal's code, in a transaction of its own, then its copy sent."""
        await self.store.write(functools.partial(_act, caller, method, outcome, subject, self.clock()))
        await self.flush()

    async def flush(self) -> None:
        """Every row committed since the last sent, sent in order."""
        async with self._lock:
            await self._send()

    async def verify(self) -> int | None:
        """verify over the store."""
        return await self.store.read(verify)

    async def aclose(self) -> None:
        """Every send under way ended."""
        import asyncio

        await asyncio.gather(*self._tasks)

    def _kick(self) -> None:
        if not self._due:
            self._due = True
            task = self._loop.create_task(self._due_sent())
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _due_sent(self) -> None:
        async with self._lock:
            self._due = False
            await self._send()

    async def _send(self) -> None:
        try:
            await self._each()
        except Exception as error:
            if self.fault is not None:
                with contextlib.suppress(Exception):
                    self.fault(error)

    async def _each(self) -> None:
        while rows := await self.store.read(functools.partial(_sent, self.sent)):
            taken = self.sent
            try:
                for row in rows:
                    send(fields(*row), self.path)
                    self.sent = row[0]
            finally:
                if self.sent > taken:
                    await self.store.write(functools.partial(mark, self.sent))
