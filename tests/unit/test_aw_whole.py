"""An end at once in the run's thread never splits a lock's take from its release (lib/claude_vm/runs/whole.py, with
runs/textlog.py, runs/locks.py, runs/attached.py and tui/live_region.py's uninterrupted; docs/architecture/engine.md
§16.8).

Each op here is called once for each point where Python takes a signal, with an end at once raised at that point
(tests/unit/raises.py) as the ladder's handler raises one: through the hold, which keeps it for the hold's end. After
each, nothing is left held: the text log's lock, a short lock's in-process lock and its file's descriptor, a section's
entry and descriptor, a shared entry counted into another task's hold (which it leaves as it was), the executor's guard
and its calls, the ladder's mask and depth, and the handlers the terminal's hold swapped; and an end at once raised at a
point is raised by the op, never swallowed. On CPython 3.14 a `with` calls
`__enter__` at a point before its exit is armed (review 224's offset 114 of TextLog._write): each test of a lock fails
there with its hold taken out, and the terminal's hold's at its swap's jump back, where 3.14 leaves the try.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import raises
from harness import REPO

from claude_vm.fleet import paths
from claude_vm.runs import attached, lock_sets, locks, textlog, whole
from claude_vm.runs import job as jobs
from claude_vm.tui import live_region

NEXTID = lock_sets.section_name(lock_sets.NEXTID, "pve")
TEMPLATE = lock_sets.section_name(lock_sets.TEMPLATE, "pve")
# How long a lock let go is waited for by a second taker before the test fails: far past any take.
FREE = 5


def _end_at_once() -> None:
    """What the ladder's handler does at an end at once while its loop runs: Abandoned raised, or kept by the hold."""
    whole.HOLD.end_at_once(raises.Raised())


def _calls(op: Callable[[], object], *owners: object) -> Iterator[raises.Call]:
    """op called once a point, raised at through the hold, each call checked to raise what was raised at it."""
    for call in raises.raising(op, raises.codes(whole, *owners, op, _end_at_once), _end_at_once):
        assert whole.HOLD.depth == 0 and whole.HOLD.kept is None, call
        if call.where is not None:
            assert call.raised is raises.Raised, call
        yield call


def _descriptors_of(path: Path) -> list[int]:
    """The descriptors of this process open on path's file, by its identity."""
    try:
        found = os.stat(path)
    except FileNotFoundError:
        return []
    held = []
    for name in os.listdir("/dev/fd"):
        with contextlib.suppress(OSError, ValueError):
            each = os.fstat(int(name))
            if (each.st_dev, each.st_ino) == (found.st_dev, found.st_ino):
                held.append(int(name))
    return held


def _goes_through(op: Callable[[], object]) -> bool:
    """Whether op, called in a thread of its own, returns within FREE seconds: nothing it waits for was left held."""
    done = threading.Event()

    def call() -> None:
        op()
        done.set()

    threading.Thread(target=call, daemon=True).start()
    return done.wait(FREE)


@pytest.fixture
def made(home: Path) -> Iterator[jobs.Job]:
    """A job made in the test's own process, as a run's is; dropped at the end."""
    state = paths.state(paths.home(REPO))
    job = jobs.create(state / paths.JOBS, "deploy", "aw deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True)
    try:
        yield job
    finally:
        if job._held_here() is not None:
            jobs.drop(job)


def test_the_hold_keeps_an_end_at_once_for_its_outermost_end_and_raises_it_there() -> None:
    hold = whole.Whole()
    with pytest.raises(raises.Raised):
        hold.end_at_once(raises.Raised())
    seen = []
    with pytest.raises(raises.Raised) as raised:
        with hold:
            with hold:
                hold.end_at_once(raises.Raised("first"))
                hold.end_at_once(raises.Raised("second"))
                seen.append("inner went on")
            seen.append("outer went on")
    assert str(raised.value) == "first" and seen == ["inner went on", "outer went on"]
    assert hold.depth == 0 and hold.kept is None

    # Another thread's hold holds nothing: no signal's handler runs there, and the run's thread's depth is its own.
    depths = []

    def elsewhere() -> None:
        with hold:
            depths.append(hold.depth)

    thread = threading.Thread(target=elsewhere)
    thread.start()
    thread.join()
    assert depths == [0]


def test_a_raise_at_any_point_of_the_text_log_s_write_leaves_its_lock_free(tmp_path) -> None:
    held = os.open(tmp_path / "log", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    log = textlog.TextLog(tmp_path / "log", held)
    try:
        raised = 0
        for call in _calls(lambda: log._write(["a line"]), textlog.TextLog):
            assert not log._lock.locked(), call
            raised += call.where is not None
        assert raised > 1
        assert _goes_through(lambda: log._write(["the last line"]))
    finally:
        if log._lock.acquire(timeout=FREE):
            log._lock.release()
            log.close()


def test_a_raise_at_any_point_of_a_short_lock_leaves_nothing_held(home, tmp_path) -> None:
    state = paths.state(paths.home(REPO))
    target = tmp_path / "target"
    target.write_text("a file a short write changes")
    path = locks._short_path(state, target)
    key = os.path.realpath(path)

    def op() -> None:
        with locks.short(state, target):
            pass

    raised = 0
    for call in _calls(op, locks, contextlib):
        inside = locks._INSIDE.get(key)
        assert inside is None or not inside.locked(), call
        assert key not in locks._SHORT_BY and _descriptors_of(path) == [], call
        assert not [name for name in locks._IN_BLOCKS.values() if "short lock" in name], call
        raised += call.where is not None
    assert raised > 1
    assert _goes_through(op)


# A raise between contextlib's `anext(gen)` and its await leaves that step unawaited, the section not yet begun.
@pytest.mark.filterwarnings("ignore:coroutine method 'asend' of 'section' was never awaited:RuntimeWarning")
def test_a_raise_at_any_point_of_a_section_leaves_nothing_held(made) -> None:
    ctx = SimpleNamespace(job=made, emit=made.emit, cancelled=asyncio.Event())
    path = locks._folder(locks._state_of(made)) / NEXTID
    before = dict(locks.locks_held())

    async def entering() -> None:
        async with locks.section(ctx, NEXTID):  # type: ignore[arg-type]
            pass

    def op() -> None:
        asyncio.run(entering())

    raised = 0
    for call in _calls(op, locks, contextlib, entering):
        assert locks.locks_held() == before and locks._ENTERED == {}, call
        assert _descriptors_of(path) == [], call
        raised += call.where is not None
    assert raised > 1
    assert _goes_through(op)


# A raise between contextlib's `anext(gen)` and its await leaves that step unawaited, the section not yet begun.
@pytest.mark.filterwarnings("ignore:coroutine method 'asend' of 'section' was never awaited:RuntimeWarning")
def test_a_raise_at_any_point_of_a_shared_entry_counted_in_leaves_the_first_s_hold_as_it_was(made) -> None:
    ctx = SimpleNamespace(job=made, emit=made.emit, cancelled=asyncio.Event())
    path = locks._folder(locks._state_of(made)) / TEMPLATE
    key = os.path.realpath(path)
    before = dict(locks.locks_held())
    entered, leave = threading.Event(), threading.Event()

    async def first() -> None:
        async with locks.section(ctx, TEMPLATE, shared=True):  # type: ignore[arg-type]
            entered.set()
            await asyncio.to_thread(leave.wait)

    async def entering() -> None:
        async with locks.section(ctx, TEMPLATE, shared=True):  # type: ignore[arg-type]
            pass

    def op() -> None:
        asyncio.run(entering())

    holder = threading.Thread(target=asyncio.run, args=(first(),), daemon=True)
    holder.start()
    try:
        assert entered.wait(FREE)
        held, entry = dict(locks.locks_held()), locks._ENTERED[key]
        raised = 0
        for call in _calls(op, locks, contextlib, entering):
            assert locks.locks_held() == held and locks._ENTERED == {key: entry} and entry.count == 1, call
            assert len(_descriptors_of(path)) == 1, call
            raised += call.where is not None
        assert raised > 1
        assert _goes_through(op)
    finally:
        leave.set()
        holder.join(FREE)
    assert locks.locks_held() == before and locks._ENTERED == {} and _descriptors_of(path) == []


def test_a_raise_at_any_point_of_a_call_s_hand_over_to_its_thread_leaves_nothing_held() -> None:
    threads = attached._Threads()

    def op() -> None:
        threads.submit(lambda: None)

    raised = 0
    for call in _calls(op, attached._Threads):
        assert not threads._guard.locked(), call
        deadline = time.monotonic() + FREE
        while threads.calling() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert threads.calling() == 0, call
        raised += call.where is not None
    assert raised > 1
    assert _goes_through(lambda: threads.shutdown(wait=False))


def test_a_raise_at_any_point_of_the_ladder_s_hold_puts_the_mask_back() -> None:
    # The ladder's own hold, its handler taking note while it is deep in one and raising otherwise, as `signalled` does;
    # signal's pthread_sigmask is Python's, a point after its C call has blocked the signals.
    ladder = SimpleNamespace(holding=0, noted=[])

    def taking_note() -> None:
        if ladder.holding:
            ladder.noted.append(signal.SIGTERM)
        else:
            raise raises.Raised()

    def take_noted() -> None:
        if ladder.noted and not ladder.holding:
            ladder.noted.clear()
            raise raises.Raised()

    ladder._take_noted = take_noted
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, [])

    def op() -> None:
        with attached._Ladder._held(ladder):  # type: ignore[arg-type]
            pass

    raised = 0
    watched = raises.codes(attached._Ladder._held, signal.pthread_sigmask, contextlib, op, take_noted)
    for call in raises.raising(op, watched, taking_note):
        assert signal.pthread_sigmask(signal.SIG_BLOCK, []) == mask, call
        assert ladder.holding == 0 and ladder.noted == [], call
        if call.where is not None:
            assert call.raised is raises.Raised, call
        raised += call.where is not None
    assert raised > 1


def test_a_raise_at_any_point_of_the_terminal_s_hold_puts_every_handler_back() -> None:
    # One handler of Python's per signal of HELD but SIGHUP, ignored as under nohup: the swap's if goes both ways.
    def handled(_signum: int, _frame: object) -> None:
        return None

    found = {signum: signal.getsignal(signum) for signum in live_region.HELD}
    try:
        for signum in live_region.HELD:
            signal.signal(signum, signal.SIG_IGN if signum == signal.SIGHUP else handled)
        before = {signum: signal.getsignal(signum) for signum in live_region.HELD}

        def op() -> None:
            with live_region.uninterrupted():
                pass

        def raising() -> None:
            raise raises.Raised()

        raised = 0
        watched = raises.codes(
            live_region.uninterrupted, live_region._in_place_of, signal.signal, signal.getsignal, contextlib, op
        )
        for call in raises.raising(op, watched, raising):
            assert {signum: signal.getsignal(signum) for signum in live_region.HELD} == before, call
            if call.where is not None:
                assert call.raised is raises.Raised, call
            raised += call.where is not None
        assert raised > 1
    finally:
        for signum, handler in found.items():
            signal.signal(signum, signal.SIG_DFL if handler is None else handler)
