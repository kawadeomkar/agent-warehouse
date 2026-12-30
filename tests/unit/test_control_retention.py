"""The service store's retention (card L24c, §16.11): a sweep keeps the store to a bound for years, the audit trail
folded behind a checkpoint it still verifies from, and nothing an open job, a live session or a waiting save needs."""

from __future__ import annotations

import functools
import hashlib
import json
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
            await opened.write(lambda connection: audit.mark(_newest(connection), connection))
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
    """Of jobs ended past JOBS_KEPT, a plain one, its folder and ended sign-in go; one ended within it, a running one,
    one a lock, an open sign-in or the schedules name, the newest of its kind and row, the cap's kinds, one holding a
    save, and one no job's name stay. Expired or revoked devices' sessions, a revoked one's push and editor, a spent
    link, an expired approval and an old consumed one no job names (a refused one too) go; the live ones, a phone's
    link, a pending one and a fresh consumed one stay; one audit row, its record kept for health after a restart."""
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
        "fresh": f"{15:016x}",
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
        _job(connection, names_of["fresh"], names.READ_STATUS, now - 2 * DAY)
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
        connection.execute(approval, ("waiting", laptop, "q4", "pending", now + DAY, None))
        connection.execute(approval, ("fresh", laptop, "q5", "consumed", now - DAY, now - DAY))
        connection.execute(approval, ("refused", laptop, "q6", "consumed", old + DAY, old))
        push = "INSERT INTO push_subscriptions (device, endpoint, key, auth, added_at) VALUES (?, 'e', ?, ?, 0)"
        for device in (laptop, gone):
            connection.execute(push, (device, bytes(65), bytes(16)))
            connection.execute("INSERT INTO editor_machines (device, machine) VALUES (?, 'alpha')", (device,))
        connection.execute("UPDATE jobs SET approval = 'held' WHERE id = ?", (names_of["deploy"],))
        _session(connection, laptop, "live", now - DAY, WEEK * DAY)
        _session(connection, laptop, "expired", old, DAY)
        _session(connection, gone, "revoked", now - DAY, WEEK * DAY)
        link = (
            "INSERT INTO enrolments (digest, device, code, attempts, made_at, expires_at) VALUES (?, ?, 'c', ?, 0, ?)"
        )
        connection.execute(link, (b"live", laptop, 0, now + DAY))
        connection.execute(link, (b"spent", laptop, 9, now + DAY))
        connection.execute(
            "INSERT INTO enrolments (digest, device, code, attempts, made_at, expires_at, kind, name, handle) "
            "VALUES (?, ?, 'c', 0, 0, ?, 'phone', 'phone', 'h1')",
            (b"phone", laptop, old),
        )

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
                [
                    connection.execute(f"SELECT device FROM {table}").fetchall()
                    for table in ("push_subscriptions", "editor_machines")
                ],
                connection.execute("SELECT operation, outcome, detail FROM audit ORDER BY seq DESC LIMIT 1").fetchone(),
            )
        )
        record = await swept.record()
        await trail.aclose()
        again = await retention.Retention(opened, _lasting, trail, folder).record()
    jobs, signs, approvals, sessions, links, devices, row = left
    assert jobs == sorted({*names_of.values(), "not-a-job"} - {names_of["plain"], names_of["signed"]})
    assert (signs, approvals, sessions, links) == (["s1"], ["fresh", "held", "waiting"], 1, [b"live", b"phone"])
    assert devices == [[(1,)], [(1,)]] and again == record
    gone = {names_of["plain"], names_of["signed"]}
    assert sorted(path.name for path in folder.iterdir()) == sorted(set(names_of.values()) - gone)
    counts = {"jobs": 2, "approvals": 3, "sessions": 2, "links": 1, "devices": 2, "folded": 0}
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
        await opened.write(functools.partial(audit.mark, 3))
        sent = await opened.write(lambda connection: audit.fold(connection, before, before, 100))
        await opened.write(functools.partial(audit.mark, 10))
        folded = await opened.write(lambda connection: audit.fold(connection, before, before, 100))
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
            "DELETE FROM audit_folds",
            "INSERT INTO audit (seq, at, account, operation, outcome, prev_hash, hash) "
            "VALUES (2, 0, 'a', 'o', 'admitted', x'00', x'00')",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                await opened.write(lambda connection, sql=refused: connection.execute(sql))
    head = exporting.head(path.read_bytes())
    assert (sent, folded) == ((3, None), (2, None)) and after == ([6, 7, 8, 9, 10], [(3,), (5,)], [], None)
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
        stopped = audit.fold(connection, 11 * DAY, 0, 100)
    connection.close()
    assert (forged, changed, stopped) == ([6], [8], (2, 8))


def _rows(connection: sqlite3.Connection, ats: list[int]) -> None:
    for at in ats:
        audit.append(Entry(None, "aw-service", "test.act", ADMITTED, f"at {at}"), at, connection)


def _seqs(connection: sqlite3.Connection) -> list[int]:
    return [seq for (seq,) in connection.execute("SELECT seq FROM audit ORDER BY seq")]


@pytest.mark.anyio
async def test_the_fold_takes_only_rows_the_store_marks_sent_and_each_start_sends_again_from_the_mark(
    tmp_path: Path,
) -> None:
    """Rows journald's socket never took (no journal, or committed just before a stop) stay unsent through a restart,
    so a sweep a year on folds none of them; the next start sends every row past the store's mark again and moves it,
    and only then are they folded. A copy of the store, as an export makes it, carries its mark: what it marks sent is
    what it folds, and a fold past it is refused."""
    from test_control_audit import _drained, _journal

    now = retention.AUDIT_KEPT + 40 * DAY
    with _journal() as (path, bind):
        async with await store.Store.open(tmp_path / "store.sqlite") as opened:
            trail = await _trail(opened, Path(path), lambda: DAY)
            caller = api.Caller(frozenset({"test.act"}), role=names.Role.SERVICE)
            for _ in range(3):
                await trail.act(caller, "test.act", ADMITTED)
            await trail.aclose()
            await opened.write(lambda connection: _rows(connection, [2 * DAY, now]))
            unsent = await opened.read(audit.marked)
            again = await _trail(opened, Path(path), lambda: now)
            none = (await retention.Retention(opened, _lasting, again, tmp_path, clock=lambda: now).sweep())["folded"]
            await again.aclose()
            journal = bind()
            sending = await _trail(opened, Path(path), lambda: now)
            await sending.flush()
            resent = len(list(_drained(journal)))
            swept = retention.Retention(opened, _lasting, sending, tmp_path, clock=lambda: now)
            folded = (await swept.sweep())["folded"]
            await sending.aclose()
    original, copy = tmp_path / "original.sqlite", tmp_path / "copy.sqlite"
    async with await store.Store.open(original) as opened:
        await opened.write(lambda connection: _rows(connection, [day * DAY for day in range(1, 7)]))
        await opened.write(functools.partial(audit.mark, 3))
        await opened.backup(copy)
    async with await store.Store.open(copy) as restored:
        carried = await restored.read(audit.marked)
        kept = await restored.write(lambda connection: audit.fold(connection, now, now, 100))
        with pytest.raises(sqlite3.IntegrityError):
            await restored.write(
                lambda connection: connection.execute(
                    "INSERT INTO audit_folds (seq, hash, at) SELECT seq, hash, 0 FROM audit WHERE seq = 4"
                )
            )
    assert (unsent, none, resent, folded) == (0, 0, 6, 4)
    assert (carried, kept) == (3, (3, None))


@pytest.mark.anyio
async def test_the_trail_keeps_a_year_and_never_folds_a_standing_copied_passkey_s_alarm(tmp_path: Path) -> None:
    """A row 366 days old is folded and one 364 days old stays; but while a passkey with a counter that did not rise
    stands, the trail is never folded past that row, so its passkey.copied item stays on the list past a year; once
    the passkey is revoked, the next sweep folds it."""
    from claude_vm.control.service import approvals, attention

    now, key = 500 * DAY, b"\x01\x02"
    subject = approvals.PASSKEY + key.hex()
    copied = (attention._COPIED, (approvals.PASSKEY, approvals.COUNTER))

    def made(connection: sqlite3.Connection) -> None:
        device = _device(connection, "laptop")
        connection.execute(
            "INSERT INTO passkeys (id, device, credential, counter, backup_eligible, backed_up, added_at) "
            "VALUES (?, ?, x'00', 1, 0, 0, 0)",
            (key, device),
        )
        audit.append(Entry(device, "aw-service", "approval.approve", approvals.COUNTER, subject), DAY, connection)
        _rows(connection, [now - 366 * DAY, now - 364 * DAY, now])
        audit.mark(_newest(connection), connection)

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(made)
        trail = await _trail(opened, tmp_path / "no-journal", lambda: now)
        swept = retention.Retention(opened, _lasting, trail, tmp_path, clock=lambda: now)
        held = (await swept.sweep())["folded"]
        standing = await opened.read(lambda connection: connection.execute(*copied).fetchall())
        await opened.write(lambda connection: connection.execute("UPDATE passkeys SET revoked_at = ?", (now,)))
        await opened.write(lambda connection: audit.mark(_newest(connection), connection))
        folded = (await swept.sweep())["folded"]
        left = await opened.read(_seqs)
        await trail.aclose()
    assert (held, standing) == (0, [(subject, "laptop")])
    assert (folded, left[0]) == (2, 3)


@pytest.mark.anyio
async def test_a_sweep_that_frees_a_quarter_of_the_file_vacuums_it_smaller(tmp_path: Path) -> None:
    """Old jobs whose rows are a quarter of the file and more, swept, leave free pages that VACUUM gives back: the
    record says vacuumed, and the file is smaller after."""
    old, now = 0, retention.JOBS_KEPT + 10 * DAY

    def made(connection: sqlite3.Connection) -> None:
        for n in range(1, 1501):
            _job(connection, f"{n:016x}", names.READ_STATUS, old, arguments=json.dumps({"pad": "x" * 600}))

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(made)
        before = (await opened.read(retention._pages))[2]
        trail = await _trail(opened, tmp_path / "no-journal", lambda: now)
        record = await retention.Retention(opened, _lasting, trail, tmp_path / "jobs", clock=lambda: now).sweep()
        await trail.aclose()
    assert record["jobs"] == 1499 and record["vacuumed"] is True and cast(int, record["size"]) < before // 2


@pytest.mark.anyio
async def test_a_row_missing_at_the_fold_s_bound_stops_the_fold_before_it_and_the_record_says_where(
    tmp_path: Path,
) -> None:
    """Rows 1 to 10, row 9 removed by hand: the sweep folds through 8 and raises nothing, the record and the sweep's row
    name the fold and the break it stopped at, and a sweep after folds no further."""
    now = retention.AUDIT_KEPT + 40 * DAY
    path = tmp_path / "store.sqlite"
    async with await store.Store.open(path) as opened:
        await opened.write(lambda connection: _rows(connection, [seq * DAY for seq in range(1, 11)]))
        await opened.write(functools.partial(audit.mark, 10))
    with sqlite3.connect(path, autocommit=True) as connection:
        connection.execute("DROP TRIGGER audit_not_deleted")
        connection.execute("DELETE FROM audit WHERE seq = 9")
    connection.close()
    async with await store.Store.open(path) as opened:
        trail = await _trail(opened, tmp_path / "no-journal", lambda: now)
        swept = retention.Retention(opened, _lasting, trail, tmp_path, clock=lambda: now)
        first = await swept.sweep()
        second = await swept.sweep()
        row = await opened.read(
            lambda connection: connection.execute(
                "SELECT subject FROM audit WHERE operation = ? ORDER BY seq LIMIT 1", (retention.SWEEP,)
            ).fetchone()
        )
        await trail.aclose()
    assert (first["folded"], first["fold"], first["stopped"]) == (8, 8, 9)
    assert (second["folded"], second["fold"], second["stopped"]) == (0, 8, 9) and row == ("fold 8",)
