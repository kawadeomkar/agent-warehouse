"""The run lock on a machine (card L20a): the helper's run-hold (lib/claude_vm/guest/helper/runlock.py) and the
computer's take and Lease (lib/claude_vm/guest/runlock.py); docs/architecture/engine/10-guest.md §16.10, experiment
X75's A3 to A7c and E2.

The verb runs as the test's own account against a folder of the test's own that stands for `/`, the expected owner the
account itself: in this process where a table holds the cases, and through F2's helper on F30's stand-in machine where
the computer's side is held, as test_aw_marker_swap.py runs the marker's verbs.

- Two takes on one machine take turns: one that does not wait is refused at once, naming whose run holds it; one that
  waits says whose run first and takes the lock once the first is given up; its compare-and-write after the wait
  compares again, refused where the first run changed the marker.
- A lock whose session died is free at once; one whose session stopped answering is free once a lease passes with no
  word; a session that ends before the Lease is given up calls lost.
- The lock file is a regular file the owner's alone may write, never a link (the walk to its folder is the marker's,
  walk.py, held by test_aw_marker_swap.py's table over both); what run-hold is asked is held to its words.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest
from aw_machine import target, unbounded
from test_aw_guest_remote import RIGHT, WRONG
from test_aw_marker import FLEET, MARKER, OWNER, _on, _reached
from test_aw_marker import job as job

from claude_vm.guest import marker, remote, runlock
from claude_vm.guest.helper import runlock as verb
from claude_vm.secret import Secret
from claude_vm.ssh import runner

OTHER = "0b7d3c1e-5f2a-4b6c-9d8e-7a1f2c3b4d5e"
ASKED = {"fleet": FLEET, "run": "deploy-1", "lease": 5.0, "wait": False}
BEAT_LEASE = 1.0


# ---------------------------------------------------------------- the lock's stand-ins, for the runs' tests ----


class FreeLease:
    """A run lock a test's stand-in hands at once, nothing held on any machine: released when given up."""

    def __init__(self, holder: runlock.Holder) -> None:
        self.holder = holder
        self.released = False
        self.ended = asyncio.Event()

    async def release(self) -> None:
        self.released = True


def free_lock(monkeypatch, taken: list | None = None) -> None:
    """runlock.take stood in where a test's markers are no machine's: a FreeLease at once, each take kept in taken as
    (identity, fleet, run, wait)."""

    async def take(job, target, *, fleet, run, wait, **_more):
        if taken is not None:
            taken.append((target.identity, fleet, run, wait))
        return FreeLease(runlock.Holder(fleet, run, 0))

    monkeypatch.setattr(runlock, "take", take)


def stood_lock(monkeypatch, roots: Mapping[str, tuple[str, int, int]]) -> None:
    """runlock.take on F30's stand-in machines, each by the folder that stands for its / (roots, by identity, as the
    marker's stand-ins have it), its run/ made the owner's alone, by the machine's sudo-for-lock (lock-sudo.log)."""
    real = runlock.take

    async def take(job, target, **more):
        root = roots[target.identity]
        for folder in (Path(root[0]), Path(root[0], "run")):
            folder.mkdir(mode=0o755, parents=True, exist_ok=True)
            folder.chmod(0o755)
        more.update(stand_in=tuple(root), python="python3", become_exe="sudo-for-lock")
        return await real(job, target, **more)

    monkeypatch.setattr(runlock, "take", take)


def _slash(tmp_path: Path) -> Path:
    """A folder that stands for /, with run/ in it, neither another's to write whatever the umask."""
    root = tmp_path / "machine" / "slash"
    (root / "run").mkdir(parents=True)
    for folder in (root, root / "run"):
        folder.chmod(0o755)
    return root


def _lock(root: Path) -> Path:
    return root.joinpath(*verb.FOLDER, verb.NAME)


class _Holding(threading.Thread):
    """run-hold's hold in a thread of this process, its standard input a pipe the test writes and closes, each line it
    says kept."""

    def __init__(self, root: Path, **asked: object) -> None:
        super().__init__(daemon=True)
        self.asked = {**ASKED, **asked}
        self.root = root
        self.said: list[dict] = []
        self.status: int | None = None
        self.read, self.write = os.pipe()

    def run(self) -> None:
        try:
            self.status = verb.hold(self.asked, str(self.root), OWNER, self.read, self.said.append)
        finally:
            os.close(self.read)

    def until(self, kind: str, seconds: float = 5.0) -> dict:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            found = [line for line in self.said if kind in line]
            if found:
                return found[0]
            time.sleep(0.01)
        pytest.fail(f"run-hold never said {kind}: {self.said}")

    def released(self) -> int | None:
        os.close(self.write)
        self.join(5)
        return self.status


def test_a_take_that_does_not_wait_is_refused_naming_whose_run_and_one_that_waits_takes_it_next(tmp_path) -> None:
    root = _slash(tmp_path)
    first = _Holding(root)
    first.start()
    mine = first.until("held")["held"]
    assert {key: mine[key] for key in ("fleet", "run")} == {"fleet": FLEET, "run": "deploy-1"}
    assert json.loads(_lock(root).read_text())["fleet"] == FLEET
    found = verb.opened(str(root), OWNER)
    assert isinstance(found, int)
    try:
        refused = verb.taken(found, False, pytest.fail)
    finally:
        os.close(found)
    assert refused == (verb.BUSY, {"error": "held", "by": {k: mine[k] for k in ("fleet", "run", "since")}})
    second = _Holding(root, fleet=OTHER, run="job-7", wait=True)
    second.start()
    assert second.until("waiting")["waiting"]["run"] == "deploy-1"
    time.sleep(0.05)
    assert not [line for line in second.said if "held" in line]
    assert first.released() == verb.HELD and first.said[-1] == {"ended": "input"}
    assert second.until("held")["held"]["fleet"] == OTHER
    assert second.released() == verb.HELD
    assert _lock(root).read_bytes() == b"", "the holder is cleared once the lock is given up"


def test_a_lease_with_no_word_lets_the_lock_go(tmp_path) -> None:
    root = _slash(tmp_path)
    quiet = _Holding(root, lease=0.2)
    began = time.monotonic()
    quiet.start()
    quiet.until("held")
    quiet.join(5)
    assert quiet.status == verb.LAPSED and quiet.said[-1] == {"ended": "lease"}
    assert time.monotonic() - began < 3
    assert _lock(root).read_bytes() == b"", "the holder is cleared at a lapse too"
    os.close(quiet.write)
    # Beats a fifth of a lease apart for a lease and a half: the gap a loaded runner's timer slack adds to each sleep
    # (CI's macOS, A68) stays well inside the lease, and the lock outlives a lease only by the beats.
    beating = _Holding(root, lease=BEAT_LEASE)
    beating.start()
    beating.until("held")
    began = time.monotonic()
    while time.monotonic() - began < 1.5 * BEAT_LEASE:
        os.write(beating.write, b"\n")
        time.sleep(BEAT_LEASE / 5)
    assert beating.status is None, "a line within each lease keeps the lock"
    assert beating.released() == verb.HELD


@pytest.mark.parametrize(
    ("planted", "error"),
    [
        ("lock-link", "link"),
        ("lock-open", verb.UNSAFE),
        ("lock-other", verb.UNSAFE),
        ("lock-owner", verb.UNSAFE),
        ("lock-folder", "directory"),
    ],
)
def test_the_lock_s_file_is_a_regular_file_the_owner_s_alone_may_write(tmp_path, monkeypatch, planted, error) -> None:
    """The lock file (review 625's H2): a link at its name, a file at 0666 or 0646, one of another owner, or a folder,
    each refused. The walk to its folder is test_aw_marker_swap.py's table, run over this walk too."""
    root = _slash(tmp_path)
    folder = root / "run" / "agent-warehouse"
    folder.mkdir(mode=0o755)
    folder.chmod(0o755)
    lock = folder / verb.NAME
    if planted == "lock-link":
        lock.symlink_to(tmp_path / "target")
    elif planted == "lock-folder":
        lock.mkdir()
    else:
        lock.write_text("")
        lock.chmod({"lock-open": 0o666, "lock-other": 0o646}.get(planted, 0o600))
    if planted == "lock-owner":
        seeing = os.fstat

        def another(descriptor: int) -> os.stat_result:
            seen = seeing(descriptor)
            if not stat.S_ISREG(seen.st_mode):
                return seen
            return os.stat_result((*seen[:4], seen.st_uid + 1, *seen[5:10]))

        monkeypatch.setattr(os, "fstat", another)
    found = verb.opened(str(root), OWNER)
    assert found[0] == verb.IN_THE_WAY and found[1] == {"error": error}, found
    assert not (tmp_path / "target").exists()


def test_what_run_hold_takes_and_refuses_as_bad_requests(tmp_path, capsys) -> None:
    root = str(_slash(tmp_path))
    stand_in = {"root": root, "owner": list(OWNER)}
    assert verb.where({**ASKED, **stand_in}) == (ASKED | stand_in, root, OWNER)
    assert verb.where(ASKED) == (ASKED, "/", (0, 0))
    for bad in (
        None,
        {},
        {**ASKED, "lease": 0},
        {**ASKED, "lease": 601},
        {**ASKED, "lease": True},
        {**ASKED, "wait": "yes"},
        {**ASKED, "fleet": ""},
        {**ASKED, "run": "x" * 129},
        {**ASKED, "root": root},
        {**ASKED, "root": "relative", "owner": list(OWNER)},
        {**ASKED, "other": 1},
    ):
        assert verb.where(bad) is None, bad
    assert verb.main("hold", None) == verb.BAD
    assert verb.main("look", ASKED) == verb.BAD
    assert capsys.readouterr().out.splitlines() == ['{"error": "bad-request"}'] * 2


def test_whose_run_is_said_by_its_fleet_run_and_time_and_an_answer_held_to_its_words() -> None:
    held = runlock.holder_of({"fleet": FLEET, "run": "deploy-1", "since": 0})
    assert runlock.whose(held) == f"fleet {FLEET}'s run deploy-1 (since 00:00:00 UTC)"
    assert runlock.whose(None) == "another run"
    named = {"fleet": FLEET, "run": "r", "since": 0}
    # Review 627's L1: a machine's clock far ahead is a holder all the same, said without its time.
    ahead = runlock.holder_of({**named, "since": int(time.time()) + runlock.SINCE_AHEAD + 3600})
    assert ahead is not None and runlock.whose(ahead) == f"fleet {FLEET}'s run r"
    assert runlock.whose(runlock.holder_of({**named, "since": 10**12})) == f"fleet {FLEET}'s run r"
    for bad in (
        None,
        [],
        {"fleet": FLEET, "run": "r"},
        {**named, "since": -1},
        {**named, "since": True},
        {**named, "fleet": "F\x1b[2J\nsecond line"},
        {**named, "run": "x" * 129},
        {**named, "run": ""},
    ):
        assert runlock.holder_of(bad) is None, bad


def _on_machine(tmp_path: Path) -> dict:
    root = _slash(tmp_path)
    return {**_on(), "stand_in": (str(root), *OWNER), "become_exe": "sudo", "password": None}


def test_a_run_and_a_job_on_one_machine_take_turns_and_the_job_compares_its_read_again(
    tmp_path, engine_guard, job
) -> None:
    alpha = _reached(tmp_path, engine_guard)
    on = _on_machine(tmp_path)
    reading = {key: on[key] for key in ("env", "python")}
    marker_root = (on["stand_in"][0], *OWNER)
    Path(marker_root[0], "var", "lib").mkdir(parents=True)
    Path(marker_root[0], "var").chmod(0o755)
    Path(marker_root[0], "var", "lib").chmod(0o755)

    async def turns() -> None:
        run_lost: list[str] = []
        run = await runlock.take(
            job, target(alpha), fleet=FLEET, run="deploy-1", wait=False, lease=0.6, lost=run_lost.append, **on
        )
        assert isinstance(run, runlock.Lease) and run.holder.run == "deploy-1"
        began = time.monotonic()
        while time.monotonic() - began < 1.2:
            await asyncio.sleep(0.1)
        busy = await runlock.take(job, target(alpha), fleet=OTHER, run="job-7", wait=False, **on)
        assert isinstance(busy, runlock.Busy) and busy.holder is not None and busy.holder.run == "deploy-1"
        seen = await marker.read(job, target(alpha), stand_in=marker_root, **reading)
        said: list[str] = []
        waiting = asyncio.ensure_future(
            runlock.take(job, target(alpha), fleet=OTHER, run="job-7", wait=True, said=said.append, **on)
        )

        async def told() -> None:
            while not said:
                await asyncio.sleep(0.02)

        await asyncio.wait_for(told(), 10)
        assert said == [runlock.whose(run.holder)] and not waiting.done()
        changed = {**on, "stand_in": marker_root}
        token = marker.token(seen)
        done = await marker.swap(job, target(alpha), MARKER, token, shown=seen, **changed)
        assert done == marker.Done(True)
        await run.release()
        assert run_lost == [], "a lease given up is no lease lost"
        job_lease = await asyncio.wait_for(waiting, 10)
        assert isinstance(job_lease, runlock.Lease) and job_lease.holder.fleet == OTHER
        again = await marker.swap(job, target(alpha), MARKER, token, shown=seen, **changed)
        assert isinstance(again, marker.Differs), "a take that waited compares its read again under the lock"
        began = time.monotonic()
        await job_lease.release()
        assert time.monotonic() - began < 5, "a release closes the session's input, which ends run-hold at once"

    asyncio.run(turns())
    assert all(entry["n"] for entry in alpha.sudo_calls())


def test_a_lock_whose_session_died_is_free_and_the_run_is_told(tmp_path, engine_guard, job) -> None:
    alpha = _reached(tmp_path, engine_guard)
    on = _on_machine(tmp_path)

    async def died() -> None:
        lost: list[str] = []
        run = await runlock.take(job, target(alpha), fleet=FLEET, run="deploy-1", wait=False, lost=lost.append, **on)
        assert isinstance(run, runlock.Lease)
        run.session.process.kill()
        await asyncio.wait_for(run.ended.wait(), 10)
        assert lost == ["its session ended"]
        began = time.monotonic()
        while True:
            after = await runlock.take(job, target(alpha), fleet=OTHER, run="job-7", wait=False, **on)
            if not isinstance(after, runlock.Busy) or time.monotonic() - began > 5:
                break
            await asyncio.sleep(0.05)
        assert isinstance(after, runlock.Lease), after
        await after.release()
        quiet: list[str] = []
        stopped = await runlock.take(
            job, target(alpha), fleet=FLEET, run="deploy-2", wait=False, lost=quiet.append, lease=0.2, **on
        )
        assert isinstance(stopped, runlock.Lease)
        stopped._beats.cancel()
        await asyncio.wait_for(stopped.ended.wait(), 10)
        assert quiet == ["its lease passed with no word from this run"]

    asyncio.run(died())


def test_a_wrong_password_costs_one_failure_through_a_take_as_through_helper(tmp_path, engine_guard, job) -> None:
    """Review 625's H1, J22's case through take: sudo's asking again ends it by SIGKILL from a connection of its own,
    one failure; the run's next take sends nothing; the right password gives a Lease."""
    alpha = _reached(tmp_path, engine_guard, sudo_password=RIGHT)
    asked: list[int] = []
    wrong = remote.Password(lambda: asked.append(1) or Secret(WRONG))
    on = {**_on_machine(tmp_path), "password": wrong}

    async def takes() -> tuple[object, object, object]:
        first = await runlock.take(job, target(alpha), fleet=FLEET, run="deploy-1", wait=False, **on)
        again = await runlock.take(job, target(alpha), fleet=FLEET, run="deploy-1", wait=False, **on)
        right = remote.Password(lambda: Secret(RIGHT))
        rightly = {**on, "password": right}
        taken = await runlock.take(job, target(alpha), fleet=FLEET, run="deploy-2", wait=False, **rightly)
        if isinstance(taken, runlock.Lease):
            await taken.release()
        return first, again, taken

    first, again, taken = asyncio.run(takes())
    assert isinstance(first, runlock.NotReached) and remote.NOT_TAKEN in first.why, first
    assert alpha.failures() == ["wrong"] and asked == [1] and wrong.refused
    words = [unbounded(call["argv"][-1]) for call in alpha.calls()]
    assert " -S " in words[1] and words[2].startswith("/bin/sh -c 'kill -s KILL "), words[:3]
    assert again == runlock.NotReached("sudo: a password is required", asked=True), again
    assert isinstance(taken, runlock.Lease) and alpha.failures() == ["wrong"]
    assert WRONG not in " ".join(words) and RIGHT not in " ".join(words)


def test_a_shell_that_prints_at_login_is_read_past_under_sudo_n(tmp_path, engine_guard, job) -> None:
    """Review 625's M2: lines a login shell prints before the bootstrap's are dropped, as helper drops them."""
    alpha = _reached(tmp_path, engine_guard)
    (alpha.home / ".bashrc").write_text('echo "Welcome, dev"\necho \'{"user": {}}\'\n')
    on = _on_machine(tmp_path)

    async def taken() -> object:
        got = await runlock.take(job, target(alpha), fleet=FLEET, run="deploy-1", wait=False, **on)
        if isinstance(got, runlock.Lease):
            await got.release()
        return got

    assert isinstance(asyncio.run(taken()), runlock.Lease)


def test_a_waiting_take_cancelled_leaves_no_session_to_take_the_lock(tmp_path, engine_guard, job) -> None:
    """Review 625's L2: a waiting take cancelled ends its session, so once the first lease is given up the next take,
    not waiting, has the lock."""
    alpha = _reached(tmp_path, engine_guard)
    on = _on_machine(tmp_path)

    async def cancelled() -> object:
        first = await runlock.take(job, target(alpha), fleet=FLEET, run="deploy-1", wait=False, **on)
        assert isinstance(first, runlock.Lease)
        said: list[str] = []
        waiting = asyncio.ensure_future(
            runlock.take(job, target(alpha), fleet=OTHER, run="job-7", wait=True, said=said.append, **on)
        )

        async def told() -> None:
            while not said:
                await asyncio.sleep(0.02)

        await asyncio.wait_for(told(), 10)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        await first.release()
        after = await runlock.take(job, target(alpha), fleet=FLEET, run="run-3", wait=False, **on)
        if isinstance(after, runlock.Lease):
            await after.release()
        return after

    after = asyncio.run(cancelled())
    assert isinstance(after, runlock.Lease), after


def test_a_take_cancelled_before_run_hold_answers_leaves_no_session_to_take_it(tmp_path, engine_guard, job) -> None:
    """Review 627's L2: a take cancelled while remote.held waits for the bootstrap's line (a login shell slow to start)
    ends that session, so run-hold never takes the lock as the cancelled run: the next take, not waiting, has it."""
    alpha = _reached(tmp_path, engine_guard)
    (alpha.home / ".bashrc").write_text("sleep 1\n")
    on = _on_machine(tmp_path)

    async def cancelled() -> object:
        taking = asyncio.ensure_future(
            runlock.take(job, target(alpha), fleet=FLEET, run="cancelled-1", wait=False, lease=3.0, **on)
        )
        await asyncio.sleep(0.4)
        taking.cancel()
        with pytest.raises(asyncio.CancelledError):
            await taking
        await asyncio.sleep(1.6)
        after = await runlock.take(job, target(alpha), fleet=OTHER, run="next-1", wait=False, **on)
        if isinstance(after, runlock.Lease):
            await after.release()
        return after

    after = asyncio.run(cancelled())
    assert isinstance(after, runlock.Lease), after


class _Silent:
    """A session that said the bootstrap's line and nothing after it."""

    def __init__(self) -> None:
        self.ended = False

    async def lines(self):
        await asyncio.Event().wait()
        yield ""

    async def end(self) -> None:
        self.ended = True


def test_run_hold_s_first_answer_is_bounded_and_its_session_ended(monkeypatch, job) -> None:
    """Review 625's L3: a take whose run-hold says nothing after the bootstrap's line is NotReached within SECONDS, not
    waited for; its session ended."""
    silent, nowhere = _Silent(), cast(runner.Target, None)

    async def held(*_args, **_given):
        return silent

    monkeypatch.setattr(runlock.remote, "held", held)
    monkeypatch.setattr(runlock.runner, "Held", _Silent)
    monkeypatch.setattr(runlock, "SECONDS", 0.1)
    for wait in (False, True):
        silent.ended = False
        began = time.monotonic()
        taking = runlock.take(job, nowhere, fleet=FLEET, run="r", wait=wait, env={}, password=None)
        got = asyncio.run(taking)
        assert got == runlock.NotReached(runlock.NO_ANSWER.format(seconds=0.1)) and silent.ended, got
        assert time.monotonic() - began < 2
