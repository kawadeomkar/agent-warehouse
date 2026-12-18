"""The service store's retention (card L24c, §16.11): a sweep keeps the store to a bound for years, the audit trail
folded behind a checkpoint it still verifies from, and nothing an open job, a live session or a waiting save needs."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from claude_vm.control import names
from claude_vm.control.job import backup as exporting
from claude_vm.control.service import api, audit, retention, schedule, store
from claude_vm.control.service.audit import ADMITTED, Entry

DAY = retention.DAY
PER_DAY = 12
YEARS = 2
WEEK = 7
BOUND = 2 << 20


def _lasting() -> frozenset[str]:
    return frozenset({names.DEPLOY, names.DESTROY})


def _job(
    connection: sqlite3.Connection, job: str, kind: str, at: int, state: str = "succeeded", **more: object
) -> None:
    row = {"request_id": f"r-{job}", "arguments": "{}", "created_at": at, "ended_at": at + 1, **more}
    if state in ("admitted", "running", "cancelling"):
        row["ended_at"] = None
    keys = ", ".join(["id", "kind", "state", *row])
    marks = ", ".join("?" * (3 + len(row)))
    connection.execute(f"INSERT INTO jobs ({keys}) VALUES ({marks})", (job, kind, state, *row.values()))
    for outcome in ("admitted", state):
        audit.append(Entry(None, "aw-service", kind, outcome, job=job), at, connection)


def _device(connection: sqlite3.Connection, name: str, revoked: int | None = None) -> int:
    made = connection.execute(
        "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, revoked_at) "
        "VALUES (?, 'computer', ?, ?, 0, ?)",
        (name, f"key-{name}", f"print-{name}", revoked),
    )
    return int(made.lastrowid or 0)


def _session(connection: sqlite3.Connection, device: int, said: str, at: int, life: int) -> None:
    digest = hashlib.sha256(said.encode()).digest()
    connection.execute(
        "INSERT INTO sessions (digest, device, node, created_at, expires_at) VALUES (?, ?, 'node', ?, ?)",
        (digest, device, at, at + life),
    )


def _week(week: int, device: int, connection: sqlite3.Connection) -> None:
    """A week of the scheduled jobs, PER_DAY a day, three renewals to a status read, each through its row, and a page
    session a day."""
    for day in range(week * WEEK, (week + 1) * WEEK):
        for n in range(PER_DAY):
            at = day * DAY + n * (DAY // PER_DAY)
            row, kind = ("status", names.READ_STATUS) if n % 4 == 0 else ("renewal", names.RENEW_GITHUB)
            _job(connection, f"{day * 100 + n:016x}", kind, at, request_id=schedule.request_id(row, at))
        _session(connection, device, f"day {day}", day * DAY, WEEK * DAY)


def _counts(connection: sqlite3.Connection) -> tuple[int, int, int, int, list[int]]:
    jobs, trail, sessions, folds = (
        int(connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
        for table in ("jobs", "audit", "sessions", "audit_folds")
    )
    return jobs, trail, sessions, folds, audit.breaks(connection)


def _newest(connection: sqlite3.Connection) -> int:
    return int(connection.execute("SELECT max(seq) FROM audit").fetchone()[0])


async def _trail(opened: store.Store, journal: Path, clock: Callable[[], int] = lambda: 0) -> audit.Trail:
    return await audit.Trail.open(opened, path=str(journal), clock=clock)


@pytest.mark.anyio
async def test_a_store_grown_by_two_years_of_scheduled_jobs_and_sessions_stays_under_a_fixed_bound(
    tmp_path: Path,
) -> None:
    """Two years of scheduled jobs (PER_DAY a day, each a job row and two audit rows) and a page session a day, swept
    each week as the scheduler would: the jobs held to JOBS_KEPT, the trail to AUDIT_KEPT behind its folds, expired
    sessions gone; the trail verifies after every sweep, and the file stays under BOUND, its second year no larger
    than its first's end by a tenth."""
    clock = [0]
    sizes: list[tuple[int, int]] = []
    seen: list[tuple[int, int, int, int, list[int]]] = []
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        device = await opened.write(lambda connection: _device(connection, "laptop"))
        trail = await _trail(opened, tmp_path / "no-journal", lambda: clock[0])
        swept = retention.Retention(opened, _lasting, trail, tmp_path / "jobs", clock=lambda: clock[0])
        for week in range(YEARS * 52):
            await opened.write(lambda connection, week=week: _week(week, device, connection))
            trail.sent = await opened.read(_newest)
            clock[0] = (week + 1) * WEEK * DAY
            record = await swept.sweep()
            sizes.append((week * WEEK, cast(int, record["size"])))
            seen.append(await opened.read(_counts))
        await trail.aclose()
    assert [breaks for *_, breaks in seen] == [[]] * len(seen)
    kept_days = retention.JOBS_KEPT // DAY + WEEK
    trail_days = retention.AUDIT_KEPT // DAY + WEEK
    assert max(jobs for jobs, *_ in seen) <= kept_days * PER_DAY + 4
    assert max(rows for _, rows, *_ in seen) <= trail_days * (2 * PER_DAY + 1)
    assert max(sessions for _, _, sessions, _, _ in seen) <= 2 * WEEK and seen[-1][3] > 0
    settled = [size for day, size in sizes if day >= 400]
    assert max(size for _, size in sizes) <= BOUND and max(settled) <= settled[0] * 1.1, sizes[-1]


@pytest.mark.anyio
async def test_nothing_an_open_job_a_live_session_a_waiting_save_or_the_cap_needs_is_swept(tmp_path: Path) -> None:
    """Of jobs ended past JOBS_KEPT, a plain one, its folder and ended sign-in go; a running one, one a lock, an open
    sign-in or the schedules name, the newest of its kind and of its row, the cap's kinds, one whose folder holds a save
    waiting, and one whose name is no job's stay. Expired and revoked devices' sessions, a spent link, an expired
    approval and a consumed one no job names go; a live session and link and a kept job's approval stay; one audit
    row."""
    old, now = 0, retention.JOBS_KEPT + 10 * DAY
    folder = tmp_path / "jobs"
    names_of = {
        "plain": f"{1:016x}",
        "running": f"{2:016x}",
        "scheduled": f"{3:016x}",
        "deploy": f"{4:016x}",
        "destroy": f"{5:016x}",
        "signing": f"{6:016x}",
        "saved": f"{7:016x}",
        "newest": f"{8:016x}",
        "signed": f"{9:016x}",
        "deployed": f"{10:016x}",
        "destroyed": f"{11:016x}",
        "locked": f"{12:016x}",
        "rowed": f"{13:016x}",
        "renewed": f"{14:016x}",
    }
    for job in names_of.values():
        (folder / job).mkdir(parents=True)
        (folder / job / "events.jsonl").write_text("{}\n")
    (folder / names_of["saved"] / "save-1.age").write_bytes(b"sealed")
    (folder / names_of["saved"] / "save-1.json").write_text("{}")

    def made(connection: sqlite3.Connection) -> None:
        laptop, gone = _device(connection, "laptop"), _device(connection, "old", revoked=old)
        for name in ("plain", "scheduled", "saved", "signed"):
            _job(connection, names_of[name], names.READ_STATUS, old)
        _job(connection, "not-a-job", names.READ_STATUS, old)
        _job(connection, names_of["newest"], names.READ_STATUS, now - DAY)
        _job(connection, names_of["rowed"], names.READ_STATUS, old, request_id=schedule.request_id("status", old))
        _job(connection, names_of["renewed"], names.RENEW_GITHUB, old)
        _job(connection, names_of["running"], names.RENEW_GITHUB, old, "running")
        _job(connection, names_of["locked"], names.READ_STATUS, old)
        locked = "INSERT INTO job_locks (job, resource, mode) VALUES (?1, ?1, 'exclusive')"
        connection.execute(locked, (names_of["running"],))
        connection.execute(locked, (names_of["locked"],))
        _job(connection, names_of["deploy"], names.DEPLOY, old)
        _job(connection, names_of["destroy"], names.DESTROY, old)
        _job(connection, names_of["deployed"], names.DEPLOY, now - DAY)
        _job(connection, names_of["destroyed"], names.DESTROY, now - DAY)
        _job(connection, names_of["signing"], names.READ_STATUS, old)
        signin = (
            "INSERT INTO signins (id, machine, identity, state, job, held, said, created_at) "
            "VALUES (?, 'a', ?, ?, ?, '{}', '', 0)"
        )
        connection.execute(signin, ("s1", "i1", "waiting", names_of["signing"]))
        connection.execute(signin, ("s2", "i2", "signed_in", names_of["signed"]))
        connection.execute(
            "INSERT INTO schedules (name, operation, arguments, job) VALUES ('row', ?, '{}', ?)",
            (names.READ_STATUS, names_of["scheduled"]),
        )
        approval = (
            "INSERT INTO approvals (id, device, role, request_id, operation, digest, nonce, state, expires_at, "
            "consumed_at)"
            " VALUES (?, ?, 'computer', ?, 'deploy', x'00', x'00', ?, ?, ?)"
        )
        connection.execute(approval, ("used", laptop, "q1", "consumed", old, old))
        connection.execute(approval, ("held", laptop, "q2", "consumed", old, old))
        connection.execute(approval, ("lapsed", laptop, "q3", "pending", old, None))
        connection.execute("UPDATE jobs SET approval = 'held' WHERE id = ?", (names_of["deploy"],))
        _session(connection, laptop, "live", now - DAY, WEEK * DAY)
        _session(connection, laptop, "expired", old, DAY)
        _session(connection, gone, "revoked", now - DAY, WEEK * DAY)
        link = (
            "INSERT INTO enrolments (digest, device, code, attempts, made_at, expires_at) VALUES (?, ?, 'c', ?, 0, ?)"
        )
        connection.execute(link, (b"live", laptop, 0, now + DAY))
        connection.execute(link, (b"spent", laptop, 9, now + DAY))

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(made)
        trail = await _trail(opened, tmp_path / "no-journal", lambda: now)
        swept = retention.Retention(opened, _lasting, trail, folder, clock=lambda: now)
        caller = api.Caller(frozenset({retention.SWEEP}), role=names.Role.SERVICE)
        answer = await swept.operation().handler({}, caller)
        left = await opened.read(
            lambda connection: (
                sorted(job for (job,) in connection.execute("SELECT id FROM jobs")),
                sorted(each for (each,) in connection.execute("SELECT id FROM signins")),
                sorted(each for (each,) in connection.execute("SELECT id FROM approvals")),
                len(connection.execute("SELECT 1 FROM sessions").fetchall()),
                sorted(bytes(each) for (each,) in connection.execute("SELECT digest FROM enrolments")),
                connection.execute("SELECT operation, outcome, detail FROM audit ORDER BY seq DESC LIMIT 1").fetchone(),
            )
        )
        record = await swept.record()
        await trail.aclose()
    jobs, signs, approvals, sessions, links, row = left
    assert jobs == sorted({*names_of.values(), "not-a-job"} - {names_of["plain"], names_of["signed"]})
    assert (signs, approvals, sessions, links) == (["s1"], ["held"], 1, [b"live"])
    gone = {names_of["plain"], names_of["signed"]}
    assert sorted(path.name for path in folder.iterdir()) == sorted(set(names_of.values()) - gone)
    counts = {"jobs": 2, "approvals": 2, "sessions": 2, "links": 1, "devices": 0, "folded": 0}
    assert record is not None and answer == record and {key: record[key] for key in counts} == counts
    assert row == (retention.SWEEP, ADMITTED, ", ".join(f"{key} {value}" for key, value in counts.items()))


@pytest.mark.anyio
async def test_the_trail_is_folded_behind_a_checkpoint_it_still_verifies_from_and_never_past_a_break_or_an_unsent_row(
    tmp_path: Path,
) -> None:
    """The rows past AUDIT_KEPT are folded: the fold keeps the last folded row's seq and hash, the rows go, and verify,
    breaks and the export's head verify from it; a row changed after it is found; the fold stops before an unsent row
    and before a break. The store's triggers refuse a row deleted that no fold holds and a fold of another hash, and a
    fold changed by hand breaks the trail at its first row."""
    path = tmp_path / "store.sqlite"
    async with await store.Store.open(path) as opened:

        def grown(connection: sqlite3.Connection) -> None:
            for seq in range(1, 11):
                audit.append(Entry(None, "aw-service", "test.act", ADMITTED, f"row {seq}"), seq * DAY, connection)

        await opened.write(grown)
        before = 6 * DAY
        sent = await opened.write(lambda connection: audit.fold(connection, before, 3, before, 100))
        folded = await opened.write(lambda connection: audit.fold(connection, before, 10, before, 100))
        after = await opened.read(
            lambda connection: (
                [seq for (seq,) in connection.execute("SELECT seq FROM audit ORDER BY seq")],
                connection.execute("SELECT seq FROM audit_folds").fetchall(),
                audit.breaks(connection),
                audit.verify(connection),
            )
        )
        for refused in (
            "DELETE FROM audit WHERE seq = 7",
            "INSERT INTO audit_folds (seq, hash, at) VALUES (7, x'00', 0)",
            "INSERT INTO audit_folds (seq, hash, at) VALUES (10, (SELECT hash FROM audit WHERE seq = 10), 0)",
            "UPDATE audit_folds SET at = 1",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                await opened.write(lambda connection, sql=refused: connection.execute(sql))
    head = exporting.head(path.read_bytes())
    assert (sent, folded) == (3, 2) and after == ([6, 7, 8, 9, 10], [(3,), (5,)], [], None)
    assert (head["seq"], head["broken"], head["breaks"]) == (10, None, 0)
    with sqlite3.connect(path, autocommit=True) as connection:
        for (trigger,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
            connection.execute(f'DROP TRIGGER "{trigger}"')
        (kept,) = connection.execute("SELECT hash FROM audit_folds WHERE seq = 5").fetchone()
        connection.execute("UPDATE audit_folds SET hash = x'00' WHERE seq = 5")
        forged = audit.breaks(connection)
        connection.execute("UPDATE audit_folds SET hash = ? WHERE seq = 5", (kept,))
        connection.execute("UPDATE audit SET subject = 'changed' WHERE seq = 8")
        changed = audit.breaks(connection)
        stopped = audit.fold(connection, 11 * DAY, 10, 0, 100)
    connection.close()
    assert (forged, changed, stopped) == ([6], [8], 2)
