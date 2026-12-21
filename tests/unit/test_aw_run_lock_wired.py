"""The run lock taken by the runs that change a listed machine (card L20e): lib/claude_vm/engine/runlocks.py, as
engine/deploy.py's `adopting` and `walk` and engine/login.py's `deciding` hold it; docs/architecture/engine/10-guest.md
§16.10, "A machine's run lock".

Against the fake Proxmox on E4's fleet folder, F30's stand-in machines listed in machines.yml (test_aw_adopt.py's), each
marker read and written by J5's helper and each run lock taken by run-hold, over the stand-in ssh in a folder of the
test's own that stands for /. In this process, in one loop: a controller's DEPLOY job, which has no terminal, and a
person's run at one take a machine's lock in turn, the run waiting and saying whose it waits for, the job refused naming
the run; every take reads the marker again, in the host keys' order, one not reached changing nothing; a run's end says
a marker another fleet wrote during it; a run cancelled gives its locks up; a login's start leaves a machine another run
holds, or waits at a terminal. Through deploy's walk: a lock lost stops the run and fails it (X75's known gap).
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import re
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from types import SimpleNamespace

import pytest
from aw_machine import SSH_FOLDER
from harness import REPO
from test_aw_adopt import OTHER, _fleet_id, _four, _listed, _marker, _planted, _reports, _stood, _three, _touched
from test_aw_adopt import job as job
from test_aw_adopt import made as made
from test_aw_adopt import pki as pki
from test_aw_adopt import worker_fleet as worker_fleet
from test_aw_create import _open

from claude_vm.engine import adoption, configure, create, deploy, fleet, login, routes, runlocks
from claude_vm.fleet import hosts, paths
from claude_vm.guest import marker, remote, runlock
from claude_vm.hosts.model import Request
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.schema.words import EXITS
from claude_vm.ssh import runner

SINCE = r"\(since \d\d:\d\d:\d\d UTC\)"
MOVED = "box: its marker changed before this run held its run lock, so this run changes nothing there. Run "


@pytest.fixture
def other(made) -> Iterator[jobs.Job]:
    """A second run of the fleet's: a controller's DEPLOY job, which has no terminal."""
    made_job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy box", fleet.LISTED, ["box"], {"kind": "detach"}, False
    )
    rundir.make(made_job)
    yield made_job
    rundir.remove(made_job)
    jobs.drop(made_job)


def _ctx(job: jobs.Job, stops: list[str] | None = None) -> SimpleNamespace:
    """A run's context in this process, its stop (Context.stop) kept in stops and cancelling it as a first Ctrl-C."""
    ctx = SimpleNamespace(job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit, shield=_open)

    def stop(why: str) -> None:
        if stops is not None:
            stops.append(why)
        ctx.cancelled.set()

    ctx.stop = stop
    return ctx


@contextlib.asynccontextmanager
async def _host(fleet_id: str) -> AsyncIterator[fleet.Host]:
    where = paths.home(REPO)
    with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
        yield dataclasses.replace(opened, fleet=dataclasses.replace(opened.fleet, fleet=fleet_id))


def _asked(*names: str, **asked: bool) -> deploy.Asked:
    return deploy.Asked(None, names, create.Plan(), configure.Plan(), machines=names, **asked)


def _waits(heard: list[jobs.Event]) -> bool:
    return any("waiting for its run lock" in text for text in _reports(heard))


async def _until(done: Callable[[], bool], what: str, seconds: float = 30) -> None:
    for _ in range(int(seconds * 20)):
        if done():
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"not within {seconds} s: {what}")


def test_a_job_and_a_run_at_a_terminal_take_a_machine_s_run_lock_in_turn(
    made, job, other, engine_guard, monkeypatch
) -> None:
    """The job takes box's lock at its decision and holds it to its end; the run, at a terminal, waits for it saying
    whose run holds it, and takes it once the job ends; the job, with no terminal, is then refused box naming the run,
    which machine_refused ends, box unchanged."""
    machines = _listed(made, "box")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    planted = _four("box", mine)
    _planted(machines, box=planted)
    heard: list[jobs.Event] = []
    job.listen(heard.append)

    async def body() -> tuple[deploy.Adopting, deploy.Adopting, deploy.Adopting, bool]:
        async with _host(mine) as host:
            first = await deploy.adopting(_ctx(other), host, _asked("box"))
            assert first is not None
            waiting = asyncio.ensure_future(deploy.adopting(_ctx(job), host, _asked("box", terminal=True)))
            await _until(lambda: waiting.done() or _waits(heard), "the wait said")
            waited = not waiting.done()
            await first.held.ended()
            run = await asyncio.wait_for(waiting, 60)
            assert run is not None
            try:
                # The job has no terminal, so it never waits: held, a wait would last the test out.
                refused = await asyncio.wait_for(deploy.adopting(_ctx(other), host, _asked("box")), 60)
                assert refused is not None
                await refused.held.ended()
            finally:
                await run.held.ended()
            return first, run, refused, waited

    first, run, refused, waited = asyncio.run(body())
    said = _reports(heard)
    assert waited and [each.outcome for each in (*first.decisions, *run.decisions)] == [adoption.Outcome.CHANGE] * 2
    waits = rf"box: waiting for its run lock, which fleet {mine}'s run {other.id} {SINCE} holds\."
    assert any(re.fullmatch(waits, text) for text in said), said
    [decision] = refused.decisions
    assert decision.outcome is adoption.Outcome.REFUSE, decision
    assert re.fullmatch(
        rf"box: fleet {mine}'s run {job.id} {SINCE} holds its run lock, so this run changes nothing there\. Run \S*aw"
        r" deploy box again once that run ends\.",
        decision.sentence,
    ), decision.sentence
    assert adoption.run_exit(refused.decisions, failed=refused.failed) == EXITS["machine_refused"]
    assert _marker(machines["box"]).read_bytes() == planted


def test_a_run_that_waited_leaves_a_marker_changed_meanwhile_and_one_s_end_says_another_fleet_s(
    made, job, other, engine_guard, monkeypatch
) -> None:
    """X75's E2: box's marker rewritten by another fleet while the job holds its lock and the run waits; the job's end
    reads box again and says it (a check only: nas, unchanged, is not said), and the run, its lock taken, reads the
    marker again and leaves box, which it decided on the marker before, giving its lock up at once (FD)."""
    machines = _listed(made, "box", "nas")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    _planted(machines, box=_four("box", mine), nas=_four("nas", mine))
    heard: list[jobs.Event] = []
    by_job: list[jobs.Event] = []
    job.listen(heard.append)
    other.listen(by_job.append)

    async def body() -> tuple[deploy.Adopting, dict]:
        async with _host(mine) as host:
            first = await deploy.adopting(_ctx(other), host, _asked("box", "nas"))
            assert first is not None
            waiting = asyncio.ensure_future(deploy.adopting(_ctx(job), host, _asked("box", terminal=True)))
            await _until(lambda: waiting.done() or _waits(heard), "the wait said")
            assert not waiting.done(), _reports(heard)
            _planted(machines, box=_four("box", OTHER))
            await first.held.ended()
            run = await asyncio.wait_for(waiting, 60)
            assert run is not None
            kept = dict(run.held.kept)
            await run.held.ended()
            return run, kept

    run, kept = asyncio.run(body())
    taken = [text for text in _reports(by_job) if "another fleet took" in text]
    assert taken == [runlocks.TAKEN_DURING.format(name="box", other=OTHER)], _reports(by_job)
    [decision] = run.decisions
    assert decision.outcome is adoption.Outcome.REFUSE and decision.sentence.startswith(MOVED), decision
    assert kept == {}, kept
    assert _marker(machines["box"]).read_bytes() == _four("box", OTHER)


def _keyed(machines: dict, *names: str) -> list[str]:
    """names in the run locks' one order: by each machine's host key filed here (runlocks.ordered, review 637's M2)."""
    return sorted(names, key=lambda name: machines[name].key)


def test_takes_go_in_the_host_keys_order_each_reads_the_marker_again_and_one_not_reached_changes_nothing(
    made, job, engine_guard, monkeypatch
) -> None:
    """Review 634's M2, M3 and M4, unattended (no wait): named against their host keys' order, the locks are taken in
    it; nas's take is not reached (its sudo refused), so nas is refused (3) unchanged; pi, decided on no marker, has
    another fleet's written between the read and the take, which the read again under the lock finds (MOVED)."""
    machines = _listed(made, "box", "nas", "pi")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    _planted(machines, box=_four("box", mine), nas=_four("nas", mine))
    order: list[str] = []
    taking, keyed = runlock.take, _keyed(machines, "box", "nas", "pi")
    typed = keyed[::-1]

    async def take(job, target, **more):
        order.append(target.identity)
        if target.identity == runner.listed_identity("nas"):
            return runlock.NotReached("sudo: a password is required")
        if target.identity == runner.listed_identity("pi"):
            _planted(machines, pi=_three("pi", OTHER))
        return await taking(job, target, **more)

    monkeypatch.setattr(runlock, "take", take)

    async def body() -> tuple[deploy.Adopting, list[str]]:
        async with _host(mine) as host:
            run = await asyncio.wait_for(deploy.adopting(_ctx(job), host, _asked(*typed, adopt=True)), 60)
            assert run is not None
            kept = sorted(run.held.kept)
            await run.held.ended()
            return run, kept

    run, kept = asyncio.run(body())
    assert order == [runner.listed_identity(name) for name in keyed], (order, keyed)
    assert kept == [runner.listed_identity("box")], kept
    by_name = dict(zip(typed, run.decisions, strict=True))
    on_pi, on_nas, on_box = by_name["pi"], by_name["nas"], by_name["box"]
    untaken = runlocks.UNTAKEN.format(name="nas", why="sudo: a password is required")
    assert (on_nas.sentence, on_nas.exit) == (untaken, EXITS["machine_refused"]), on_nas
    assert on_pi.sentence.startswith(MOVED.replace("box", "pi")), on_pi
    assert on_box.outcome is adoption.Outcome.CHANGE, on_box
    assert adoption.run_exit(run.decisions, failed=run.failed) == EXITS["machine_refused"]
    assert _marker(machines["nas"]).read_bytes() == _four("nas", mine)
    assert _marker(machines["pi"]).read_bytes() == _three("pi", OTHER)


def test_a_read_again_under_the_lock_that_does_not_reach_the_machine_is_said_so(
    made, job, engine_guard, monkeypatch
) -> None:
    """L3 of review 637: pi's read again under its lock not reached leaves pi, said as not read (UNREAD), never as a
    marker that changed (MOVED), its lock given up and its marker as it was."""
    machines = _listed(made, "pi")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    _planted(machines, pi=_four("pi", mine))
    reading, reads = marker.read, []

    async def read(*args, **more):
        reads.append(True)
        if len(reads) == 2:
            return marker.NotReached("ssh: connect to host pi port 22: Connection refused")
        return await reading(*args, **more)

    monkeypatch.setattr(marker, "read", read)

    async def body() -> tuple[deploy.Adopting, dict]:
        async with _host(mine) as host:
            run = await asyncio.wait_for(deploy.adopting(_ctx(job), host, _asked("pi")), 60)
            assert run is not None
            kept = dict(run.held.kept)
            await run.held.ended()
            return run, kept

    run, kept = asyncio.run(body())
    [decision] = run.decisions
    why = "ssh: connect to host pi port 22: Connection refused"
    unread = f"pi: its marker was not read again under its run lock ({why}), so this run changes nothing there. Run "
    assert decision.sentence.startswith(unread), decision.sentence
    assert (decision.exit, kept) == (EXITS["machine_refused"], {}), (decision, kept)
    assert _marker(machines["pi"]).read_bytes() == _four("pi", mine)


def test_a_run_cancelled_while_it_waits_gives_up_the_lock_it_holds(made, job, other, engine_guard, monkeypatch):
    """L2 of review 634 (FC): at a terminal, named against their host keys' order, the run holds the first's lock and
    waits for the second's, which the job holds; cancelled there, it gives the first's up: another run takes it."""
    machines = _listed(made, "box", "nas")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    _planted(machines, box=_four("box", mine), nas=_four("nas", mine))
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    at: dict[str, runner.Target] = {}
    taking, (first, second) = runlock.take, _keyed(machines, "box", "nas")

    async def take(job, target, **more):
        at[target.identity] = target
        return await taking(job, target, **more)

    monkeypatch.setattr(runlock, "take", take)

    async def body() -> object:
        async with _host(mine) as host:
            holder = await deploy.adopting(_ctx(other), host, _asked(second))
            assert holder is not None
            try:
                run = deploy.adopting(_ctx(job), host, _asked(second, first, terminal=True))
                waiting = asyncio.ensure_future(run)
                await _until(lambda: waiting.done() or _waits(heard), "the wait said")
                assert not waiting.done(), _reports(heard)
                waiting.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.wait_for(waiting, 60)
            finally:
                await holder.held.ended()
            password = remote.Password(lambda: host.password)
            freed = at[runner.listed_identity(first)]
            free = await runlock.take(
                job, freed, fleet=OTHER, run="after", wait=False, env=dict(host.environ), password=password
            )
            if isinstance(free, runlock.Lease):
                await free.release()
            return free

    free = asyncio.run(body())
    assert any(text.startswith(f"{second}: waiting for its run lock") for text in _reports(heard)), _reports(heard)
    assert isinstance(free, runlock.Lease), free


def test_a_login_s_start_leaves_a_machine_whose_run_lock_another_run_holds(
    made, job, other, engine_guard, monkeypatch
) -> None:
    """Q1 of card L20e: login's start takes the lock of each machine it signs in, at its decision, in the host keys'
    order (M2); with no terminal pi, which another run holds, is left, said and refused (3, L1), box taken; at a
    terminal it waits for that run's end and takes pi (M1). Each bounded (L3)."""
    machines = _listed(made, "pi", "box")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    _planted(machines, pi=_four("pi", mine), box=_four("box", mine))
    keyed = _keyed(machines, "pi", "box")
    asked = login.Asked(tuple(keyed[::-1]), None, False, (), False, False, machines=tuple(keyed[::-1]))
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    order: list[str] = []
    taking = runlock.take

    async def take(at_job, target, **more):
        if at_job is job:
            order.append(target.identity)
        return await taking(at_job, target, **more)

    monkeypatch.setattr(runlock, "take", take)

    async def body() -> tuple[login.Deciding, login.Deciding, list[str]]:
        async with _host(mine) as host:
            holder = await deploy.adopting(_ctx(other), host, _asked("pi"))
            assert holder is not None
            ctx = _ctx(job)
            route = await routes.settle(ctx, host, vms=False)
            try:
                left = await asyncio.wait_for(login.deciding(ctx, host, route, asked), 60)
                assert left is not None
                await left.held.ended()
                at_a_terminal = dataclasses.replace(asked, answers=True)
                waiting = asyncio.ensure_future(login.deciding(ctx, host, route, at_a_terminal))
                await _until(lambda: waiting.done() or _waits(heard), "the wait said")
                assert not waiting.done(), _reports(heard)
            finally:
                await holder.held.ended()
            taken = await asyncio.wait_for(waiting, 60)
            assert taken is not None
            held = sorted(taken.held.kept)
            await taken.held.ended()
            return left, taken, held

    left, taken, held = asyncio.run(body())
    identity, box = runner.listed_identity("pi"), runner.listed_identity("box")
    assert order[:2] == [runner.listed_identity(name) for name in keyed], (order, keyed)
    assert held == sorted([box, identity]), held
    assert (left.unreached, left.refused) == (0, 1) and list(left.left) == [identity], left
    assert "pi" not in left.decided.reads and "box" in left.decided.reads, left
    assert re.fullmatch(
        rf"pi: fleet {mine}'s run {other.id} {SINCE} holds its run lock, so this run changes nothing there\. Run \S*aw"
        r" login pi again once that run ends\.",
        left.left[identity][1],
    ), left.left
    assert (taken.unreached, dict(taken.left)) == (0, {}) and "pi" in taken.decided.reads, taken


def test_a_lost_lock_stops_the_run_and_fails_it_and_the_write_already_sent_stands(
    made, job, engine_guard, monkeypatch
) -> None:
    """Q2 of card L20e and X75's known gap: pi's lock lost once its adoption's marker write was sent (its session
    ended, as a dropped connection ends it): the run is stopped as a first Ctrl-C (Context.stop) with LOST, says it, and
    fails; the write stands and nothing is configured; at the end the lock is free for another run."""
    machines = _listed(made, "pi")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    leases: list[runlock.Lease] = []
    at: list[runner.Target] = []
    taking, writing = runlock.take, marker.write

    async def kept(job, target, **more):
        found = await taking(job, target, **more)
        if isinstance(found, runlock.Lease):
            leases.append(found)
            at.append(target)
        return found

    async def written_then_lost(*args, **more):
        found = await writing(*args, **more)
        await leases[0].session.end()
        await leases[0].ended.wait()
        return found

    monkeypatch.setattr(runlock, "take", kept)
    monkeypatch.setattr(marker, "write", written_then_lost)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    stops: list[str] = []

    async def body() -> tuple[int, object]:
        async with _host(mine) as host:
            status = await deploy.walk(_ctx(job, stops), host, _asked("pi", adopt=True))
            assert len(leases) == 1, leases
            password = remote.Password(lambda: host.password)
            free = await runlock.take(
                job, at[0], fleet=OTHER, run="after", wait=False, env=dict(host.environ), password=password
            )
            if isinstance(free, runlock.Lease):
                await free.release()
            return status, free

    status, free = asyncio.run(body())
    sentence = runlocks.LOST.format(name="pi", why="its session ended")
    assert (status, stops) == (EXITS["failed"], [sentence]), _reports(heard)
    assert sentence in _reports(heard) and isinstance(free, runlock.Lease), free
    assert _marker(machines["pi"]).read_bytes() == _three("pi", mine)
    assert not any(_touched(machines["pi"], part) for part in configure.SYSTEM_PARTS)
