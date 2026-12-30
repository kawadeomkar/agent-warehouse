"""The audit trail, lib/claude_vm/control/service/audit.py (docs/architecture/engine/11-control.md §16.11).

Every act the service admits or refuses leaves one row, written in the act's own transaction; SQLite itself refuses an
update, a delete or a replace of a row by the service's code; each row's hash covers the one before, so a row removed
or changed outside that code, by a raw edit of the file or a row cut by hand, breaks the chain where it was; and each
committed row, and no other, is sent once to journald as one datagram of the documented fields, the only copy out of
the service's own account's reach, since that account can rewrite the table, its sequence and every hash.
No secret, no text a machine printed and no address goes into a row or a datagram.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import inspect
import json
import socket
import sqlite3
import struct
import tempfile
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from test_control_approvals import BY_COMPUTER

from claude_vm.control import names
from claude_vm.control.names import Role
from claude_vm.control.service import api, approvals, audit, jobs, store
from claude_vm.runs import job as runs

SECRET = "zq:canned:secret"
KEY = "SHA256:" + ("zqCannedSecret+/" * 3)[:43]
METHODS = frozenset({"hello", "deploy"})
LAPTOP = api.Caller(METHODS, 1000, Role.BRIDGE, "laptop1")
AGENT = api.Caller(METHODS, 1000, Role.BRIDGE, "agent1")
PAGE = api.Caller(frozenset({"hello"}), None, Role.SERVICE, "laptop1")
STRANGER = api.Caller(frozenset(), 4242)
COLUMNS = "seq, at, device, account, operation, subject, job, approval, outcome, detail"
ROWS = f"SELECT {COLUMNS} FROM audit ORDER BY seq"


def _locks(arguments: Mapping[str, object]) -> jobs.Locks:
    named = arguments.get("names")
    return {f"machine:{name}": jobs.Mode.EXCLUSIVE for name in (named if isinstance(named, list) else ["default"])}


DEPLOY = jobs.Plan(_locks, lambda arguments: ["clone"])


class Unit:
    """The job's unit, stood in: started, alive until ended, its record written at its end."""

    def __init__(self) -> None:
        self.living: set[str] = set()

    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        self.living.add(job)

    def busy(self) -> bool:
        return False

    async def alive(self, job: str) -> bool:
        return job in self.living

    def end(self, job: str, folder: Path, outcome: str) -> None:
        (folder / job / runs.RECORD).write_text(json.dumps({"outcome": outcome}))
        self.living.discard(job)


@dataclass
class Service:
    store: store.Store
    trail: audit.Trail
    jobs: jobs.Jobs
    api: api.Api
    unit: Unit
    folder: Path
    bind: Callable[[], socket.socket]
    journal: socket.socket | None
    faults: list[str] = field(default_factory=list[str])

    async def ask(self, caller: api.Caller, method: str = "deploy", **params: object) -> dict[str, object]:
        return await self.api.dispatch(api.Request(method, params), caller)

    async def rows(self, query: str = ROWS) -> list[tuple[object, ...]]:
        return await self.store.read(lambda connection: connection.execute(query).fetchall())

    async def received(self) -> list[list[tuple[str, str]]]:
        await self.trail.aclose()
        assert self.journal is not None
        return [_parsed(data) for data in _drained(self.journal)]


def _put(connection: sqlite3.Connection) -> None:
    for name, kind in (("laptop1", "computer"), ("agent1", "agent")):
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, enrolled_by)"
            f" VALUES (?, ?, ?, ?, 0, {BY_COMPUTER})",
            (name, kind, f"ssh-ed25519 {name}", f"SHA256:{name}"),
        )


def _parsed(data: bytes) -> list[tuple[str, str]]:
    """A datagram read back as journald reads its native format, either framing; AssertionError for any other."""
    pairs, at = [], 0
    while at < len(data):
        end = data.index(b"\n", at)
        line = data[at:end]
        if b"=" in line:
            key, _, value = line.partition(b"=")
            at = end + 1
        else:
            key, (size,) = line, struct.unpack("<Q", data[end + 1 : end + 9])
            value = data[end + 9 : end + 9 + size]
            assert data[end + 9 + size : end + 10 + size] == b"\n"
            at = end + 10 + size
        pairs.append((key.decode(), value.decode()))
    return pairs


def _drained(sock: socket.socket) -> Iterator[bytes]:
    while True:
        try:
            yield sock.recv(65536)
        except BlockingIOError:
            return


@contextlib.contextmanager
def _journal() -> Iterator[tuple[str, Callable[[], socket.socket]]]:
    """A path for journald's socket, stood in, and the call that binds it, in a folder short enough for its path."""
    with tempfile.TemporaryDirectory(prefix="aud-", dir="/tmp") as folder:
        path = f"{folder}/journal"
        made: list[socket.socket] = []

        def bound() -> socket.socket:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            sock.bind(path)
            sock.setblocking(False)
            made.append(sock)
            return sock

        try:
            yield path, bound
        finally:
            for sock in made:
                sock.close()


@contextlib.asynccontextmanager
async def _service(tmp_path: Path, bind: bool = True, raising: bool = False) -> AsyncIterator[Service]:
    folder = tmp_path / "jobs"
    folder.mkdir(exist_ok=True)
    faults: list[str] = []

    def fault(error: BaseException) -> None:
        faults.append(type(error).__name__)
        if raising:
            raise RuntimeError("the fault hook failed")

    with _journal() as (path, bound):
        journal = bound() if bind else None
        async with await store.Store.open(tmp_path / "store.sqlite") as opened:
            await opened.write(_put)
            trail = await audit.Trail.open(opened, path, clock=lambda: 7, fault=fault)
            unit = Unit()
            made = jobs.Jobs(opened, unit, trail.job, folder, 0.01)
            served = api.Api("3.1.0", (made.operation("deploy", "deploy", DEPLOY),), audit=trail.refused)
            try:
                yield Service(opened, trail, made, served, unit, folder, bound, journal, faults)
            finally:
                await made.aclose()
                await trail.aclose()


async def _admitted(service: Service, caller: api.Caller = LAPTOP, **params: object) -> str:
    reply = await service.ask(caller, **params)
    result = reply["result"]
    assert isinstance(result, dict)
    return str(result["id"])


def _rows(path: Path) -> list[tuple[object, ...]]:
    with contextlib.closing(sqlite3.connect(path)) as connection:
        return connection.execute(ROWS).fetchall()


def _expected(seq: int, digest: bytes, device: str, operation: str, job: str, outcome: str) -> dict[str, str]:
    return {
        "MESSAGE": f"{operation} {outcome}" + (f", job {job}" if job else ""),
        "PRIORITY": "5",
        "SYSLOG_IDENTIFIER": "agent-warehouse-audit",
        "MESSAGE_ID": audit.MESSAGE_IDS[audit.kind(operation, outcome)],
        "AW_SEQ": str(seq),
        "AW_HASH": digest.hex(),
        "AW_DEVICE": device,
        "AW_OPERATION": operation,
        "AW_SUBJECT": "",
        "AW_JOB": job,
        "AW_OUTCOME": outcome,
    }


REFUSED = [
    "UPDATE audit SET outcome = 'succeeded' WHERE seq = 1",
    "UPDATE audit SET prev_hash = hash",
    "DELETE FROM audit WHERE seq = 2",
    "DELETE FROM audit",
    "INSERT OR REPLACE INTO audit SELECT * FROM audit WHERE seq = 1",
    "INSERT INTO audit SELECT * FROM audit WHERE seq = 1 ON CONFLICT (seq) DO UPDATE SET outcome = 'succeeded'",
]


@pytest.mark.anyio
@pytest.mark.parametrize("statement", REFUSED)
async def test_an_update_a_delete_or_a_replace_of_a_row_is_refused_by_sqlite_itself(
    tmp_path: Path, statement: str
) -> None:
    """A bug cannot rewrite history: the store's triggers abort the statement, a replace too, whose delete fires no
    delete trigger of SQLite's."""
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        for outcome in ("admitted", "lock.held"):
            await opened.write(functools.partial(audit.append, audit.Entry(None, names.SERVICE, "deploy", outcome), 7))
        before = await opened.read(lambda connection: connection.execute(ROWS).fetchall())
        with pytest.raises(sqlite3.IntegrityError, match="the audit trail is append-only"):
            await opened.write(lambda connection: connection.execute(statement))
        after = await opened.read(lambda connection: connection.execute(ROWS).fetchall())
        broken = await opened.read(audit.verify)
    assert after == before
    assert broken is None


def _removed(seq: int, connection: sqlite3.Connection) -> None:
    connection.execute("DROP TRIGGER audit_not_deleted")
    connection.execute("DELETE FROM audit WHERE seq = ?", (seq,))


def _added_off_the_chain(connection: sqlite3.Connection) -> None:
    connection.execute(
        f"INSERT INTO audit ({COLUMNS}, prev_hash, hash) VALUES (6, 7, NULL, 'aw-service', 'op.six', NULL, NULL, "
        "NULL, 'admitted', NULL, zeroblob(32), zeroblob(32))"
    )


EDITS: list[tuple[str, Callable[[sqlite3.Connection], None] | None, bytes | None, int | None]] = [
    ("whole", None, None, None),
    ("a row removed within", functools.partial(_removed, 3), None, 3),
    ("the first row removed", functools.partial(_removed, 1), None, 1),
    ("the last row removed", functools.partial(_removed, 5), None, 5),
    ("a row added off the chain", _added_off_the_chain, None, 6),
    ("a row's bytes changed in the file", None, b"op.three", 3),
]


@pytest.mark.anyio
@pytest.mark.parametrize(("edit", "statements", "changed", "where"), EDITS, ids=[row[0] for row in EDITS])
async def test_a_row_removed_or_changed_in_the_file_breaks_the_chain_and_verify_says_where(
    tmp_path: Path,
    edit: str,
    statements: Callable[[sqlite3.Connection], None] | None,
    changed: bytes | None,
    where: int | None,
) -> None:
    """The triggers stop a bug, not the store's owner: whoever can open the file can drop them or change its bytes.
    The chain shows such an edit where it neither rehashes nor moves the sequence, and verify names the first row it
    does not hold; against the service's own account only the journal's copy is evidence (§16.11, L24)."""
    path = tmp_path / "store.sqlite"
    async with await store.Store.open(path) as opened:
        for operation in ("op.one", "op.two", "op.three", "op.four", "op.five"):
            await opened.write(functools.partial(audit.append, audit.Entry(1, names.BRIDGE, operation, "admitted"), 7))
    if statements is not None:
        with contextlib.closing(sqlite3.connect(path, autocommit=True)) as connection:
            statements(connection)
    if changed is not None:
        data = path.read_bytes()
        assert data.count(changed) == 1
        path.write_bytes(data.replace(changed, changed.upper()))
    async with await store.Store.open(path) as opened:
        trail = await audit.Trail.open(opened, "/nonexistent")
        assert await trail.verify() == where


@pytest.mark.anyio
async def test_a_row_written_after_a_cut_tail_is_numbered_past_the_cut(tmp_path: Path) -> None:
    """The next act must not erase a cut: its row takes the next number of SQLite's own sequence, never the last row's
    number and one, so the missing number stays and verify still names it."""
    path = tmp_path / "store.sqlite"
    async with await store.Store.open(path) as opened:
        for operation in ("op.one", "op.two", "op.three"):
            await opened.write(functools.partial(audit.append, audit.Entry(1, names.BRIDGE, operation, "admitted"), 7))
    with contextlib.closing(sqlite3.connect(path, autocommit=True)) as connection:
        _removed(3, connection)
    async with await store.Store.open(path) as opened:
        after = audit.Entry(1, names.BRIDGE, "op.four", "admitted")
        made = await opened.write(functools.partial(audit.append, after, 7))
        broken = await opened.read(audit.verify)
    assert (made, broken) == (4, 3)


def test_each_row_s_hash_covers_the_row_and_the_one_before() -> None:
    """The chain's one rule, held in this process: a hash is SHA-256 of the previous hash and the row's canonical
    JSON, so a change of either changes it."""
    row = (1, 7, None, "aw-service", "deploy", None, None, None, "admitted", None)
    made = audit.digest(audit.GENESIS, row)
    canonical = b'[1,7,null,"aw-service","deploy",null,null,null,"admitted",null]'
    assert made == hashlib.sha256(audit.GENESIS + canonical).digest()
    assert audit.digest(made, row) != made
    assert audit.digest(audit.GENESIS, (2, *row[1:])) != made


@pytest.mark.anyio
async def test_each_committed_row_is_sent_to_journald_as_one_datagram_of_exactly_the_documented_fields(
    tmp_path: Path,
) -> None:
    """journalctl answers "who did what" from the copy even if the store is gone, so the copy is one datagram a row in
    journald's own format with exactly FIELDS, its device by name: an admitted job, a refusal in the act's transaction,
    an admission's refusal of a peer of no role and of the page, and the job's end, each by its account."""
    async with _service(tmp_path) as service:
        job = await _admitted(service, names=["alpha"], request_id="r1")
        await service.ask(AGENT, names=["alpha"], request_id="r2")
        await service.ask(STRANGER)
        await service.ask(PAGE)
        service.unit.end(job, service.folder, "succeeded")
        await service.jobs.settle(job)
        rows = await service.rows()
        hashes = [row[0] for row in await service.rows("SELECT hash FROM audit ORDER BY seq")]
        received = await service.received()
        broken = await service.trail.verify()
    assert [row[2:] for row in rows] == [
        (1, "aw-bridge", "deploy", None, job, None, "admitted", None),
        (2, "aw-bridge", "deploy", None, None, None, "lock.held", None),
        (None, "4242", "deploy", None, None, None, "method.not_admitted", None),
        (1, "aw-service", "deploy", None, None, None, "method.not_admitted", None),
        (None, "aw-service", "deploy", None, job, None, "succeeded", None),
    ]
    assert [[key for key, _ in pairs] for pairs in received] == [list(audit.FIELDS)] * 5
    assert [dict(pairs) for pairs in received] == [
        _expected(1, hashes[0], "laptop1", "deploy", job, "admitted"),
        _expected(2, hashes[1], "agent1", "deploy", "", "lock.held"),
        _expected(3, hashes[2], "", "deploy", "", "method.not_admitted"),
        _expected(4, hashes[3], "laptop1", "deploy", "", "method.not_admitted"),
        _expected(5, hashes[4], "", "deploy", job, "succeeded"),
    ]
    assert len({dict(pairs)["MESSAGE_ID"] for pairs in received}) == 3
    assert broken is None


@pytest.mark.parametrize(
    ("operation", "outcome", "kind"),
    [
        ("deploy", "admitted", audit.ADMITTED),
        ("deploy", "lock.held", audit.REFUSED),
        ("deploy", "method.not_admitted", audit.REFUSED),
        # An approval given, by the passkey or by the names typed at a terminal, is an act admitted.
        (approvals.APPROVE, approvals.APPROVED, audit.ADMITTED),
        # A person's refusal ends the request: an act admitted, though its outcome is the refusal's code.
        (approvals.REFUSE, approvals.REFUSED, audit.ADMITTED),
        # The same code answered to the asker's request sent again is a refusal.
        ("destroy", approvals.REFUSED, audit.REFUSED),
    ]
    + [("deploy", ended, audit.ENDED) for ended in jobs.ENDED],
)
def test_each_outcome_is_the_kind_of_event_its_message_id_names(operation: str, outcome: str, kind: str) -> None:
    assert audit.kind(operation, outcome) == kind


def test_a_value_holding_a_newline_is_framed_by_its_length() -> None:
    """A newline would end a KEY=value field early, so journald's native format gives such a value its length."""
    made = audit.datagram([("MESSAGE", "one\ntwo"), ("AW_SEQ", "1")])
    assert made == b"MESSAGE\n" + struct.pack("<Q", 7) + b"one\ntwo\nAW_SEQ=1\n"
    assert _parsed(made) == [("MESSAGE", "one\ntwo"), ("AW_SEQ", "1")]


@pytest.mark.anyio
async def test_a_canned_secret_in_an_operation_s_arguments_is_in_no_row_and_no_datagram(tmp_path: Path) -> None:
    """A row says who did what to which machine, never with what: the request's other values stay in the job's own
    row, so a secret given as the request's ID and as an argument that is never a subject (a key's fingerprint), to an
    act admitted, repeated, refused by a lock or refused admission, reaches neither the table nor journald."""
    given = {"only": "configure", "remove_key": KEY}
    async with _service(tmp_path) as service:
        await _admitted(service, names=["alpha"], request_id=SECRET, **given)
        await service.ask(LAPTOP, names=["beta"], request_id=SECRET, **given)
        await service.ask(AGENT, names=["alpha"], request_id="r2", **given)
        await service.ask(STRANGER, names=["alpha"], request_id=SECRET, **given)
        await service.ask(PAGE, names=["alpha"], request_id=SECRET, **given)
        rows = await service.rows("SELECT * FROM audit")
        made = await service.rows("SELECT request_id, arguments FROM jobs")
        received = await service.received()
    assert len(rows) == len(received) == 5
    assert SECRET in repr(made) and KEY in repr(made)
    assert SECRET not in repr(rows) and KEY not in repr(rows)
    assert SECRET not in repr(received) and KEY not in repr(received)


@pytest.mark.anyio
async def test_a_row_is_sent_only_once_its_act_s_transaction_has_committed(tmp_path: Path) -> None:
    """The copy is of what the store holds: an act whose transaction rolls back after its row leaves no row and sends
    nothing, and the next act's row takes its place in the chain."""
    async with _service(tmp_path) as service:

        def failed(connection: sqlite3.Connection) -> None:
            service.trail.job(connection, jobs.Act(1, "bridge", "deploy", None, "lock.held"))
            raise sqlite3.OperationalError("the act failed after its row")

        with pytest.raises(sqlite3.OperationalError):
            await service.store.write(failed)
        admitted = jobs.Act(1, "bridge", "deploy", "j", "admitted")
        await service.store.write(lambda connection: service.trail.job(connection, admitted))
        rows = await service.rows("SELECT seq, outcome FROM audit")
        received = await service.received()
    assert rows == [(1, "admitted")]
    assert [(dict(pairs)["AW_SEQ"], dict(pairs)["AW_OUTCOME"]) for pairs in received] == [("1", "admitted")]


@pytest.mark.anyio
async def test_a_send_journald_does_not_take_is_said_and_sent_with_the_next_act_s(tmp_path: Path) -> None:
    """journald restarting must not stop the service's acts nor lose their copies: the act is committed, the failed
    send said (a fault hook that raises passed over), and its row sent, in order, with the next act's."""
    async with _service(tmp_path, bind=False, raising=True) as service:
        refused = await service.ask(STRANGER)
        faults = list(service.faults)
        service.journal = service.bind()
        await service.ask(STRANGER, "hello")
        rows = await service.rows("SELECT seq FROM audit")
        received = await service.received()
    assert refused["error"] == service.api.error("method.not_admitted")
    assert faults == ["FileNotFoundError"]
    assert rows == [(1,), (2,)]
    assert [(dict(pairs)["AW_SEQ"], dict(pairs)["AW_OPERATION"]) for pairs in received] == [
        ("1", "deploy"),
        ("2", "hello"),
    ]


@pytest.mark.anyio
async def test_a_trail_opened_again_chains_on_and_sends_no_row_twice(tmp_path: Path) -> None:
    """A service restarted chains its first row to the last before, and sends only the rows written since."""
    path = tmp_path / "store.sqlite"
    with _journal() as (socket_path, bound):
        journal = bound()
        for caller in (STRANGER, STRANGER, PAGE):
            async with await store.Store.open(path) as opened:
                if caller is PAGE:
                    await opened.write(_put)
                trail = await audit.Trail.open(opened, socket_path)
                await trail.refused(caller, "deploy", "method.not_admitted")
                await trail.aclose()
                broken = await trail.verify()
        received = [dict(_parsed(data))["AW_SEQ"] for data in _drained(journal)]
    rows = _rows(path)
    assert received == ["1", "2", "3"]
    assert [row[0] for row in rows] == [1, 2, 3]
    assert broken is None


def test_the_journal_s_socket_is_names_py_s() -> None:
    """The socket's path is spelled once, in names.py, where L17's units and the scan read it."""
    for call in (audit.send, audit.Trail.open, audit.Trail):
        assert inspect.signature(call).parameters["path"].default == names.JOURNAL_SOCKET
