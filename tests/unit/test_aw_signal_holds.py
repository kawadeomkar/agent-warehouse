"""The holds of the signals that block them for a while and put the mask back: proc.py's three holds of HELD, cancel's
around its SIGSTOP and SIGKILL (runs/stop.py), a run's hold of TAKEN till its ladder's handlers are set
(runs/__init__.py) and the display's of SIGTTOU (tui/live_region.py). A handler that raises in one, between its block
and its put-back, would leave the signals blocked in the thread for every program it starts after (card C52)."""

from __future__ import annotations

import _signal
import contextlib
import dis
import signal
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest
import raises

from claude_vm import proc, runs
from claude_vm.runs import attached, stop
from claude_vm.runs import job as jobs
from claude_vm.tui import live_region

TREE = {4242: (1, "Mon Dec  1 10:00:00 2026", 4242), 4243: (4242, "Mon Dec  1 10:00:01 2026", 4242)}
REMEMBERED = {4243: TREE[4243][1]}


class _Through(Exception):
    """The run's job made: what the stand-in of jobs.create raises, the hold of TAKEN being all that is swept."""


def _proc(monkeypatch: pytest.MonkeyPatch) -> None:
    """The table, the marks' read, the root's group and the signals stood in for, and every system on macOS's road (no
    /proc to read the environments from, the one ps standing in), so the points swept are the same whatever the
    machine runs, a process at the root's pid or none."""
    monkeypatch.setattr(proc, "_table", lambda: dict(TREE))
    monkeypatch.setattr(proc.os, "getpgid", lambda _pid: 4242)
    monkeypatch.setattr(proc, "_signal", lambda *_args: None)
    monkeypatch.setattr(proc, "ENVIRON", "/nonexistent/{pid}/environ")
    monkeypatch.setattr(proc, "_carrying", lambda *_args: [])
    monkeypatch.setattr(proc, "_shown_table", lambda _mark: (dict(TREE), []))


def _end(monkeypatch: pytest.MonkeyPatch, _tmp: Path) -> Callable[[], object]:
    _proc(monkeypatch)
    return lambda: proc.end(4242, remembered=REMEMBERED)


def _end_under(monkeypatch: pytest.MonkeyPatch, _tmp: Path) -> Callable[[], object]:
    _proc(monkeypatch)
    return lambda: proc.end_under(4242, REMEMBERED)


def _end_left(monkeypatch: pytest.MonkeyPatch, _tmp: Path) -> Callable[[], object]:
    _proc(monkeypatch)
    return lambda: proc.end_left(REMEMBERED)


def _cancel(monkeypatch: pytest.MonkeyPatch, _tmp: Path) -> Callable[[], object]:
    _proc(monkeypatch)
    monkeypatch.setattr(stop, "os", SimpleNamespace(kill=lambda *_args: None))
    monkeypatch.setattr(stop, "_send", lambda *_args: None)
    return lambda: stop._killed(SimpleNamespace(id="1"), 4242, REMEMBERED)


def _run(monkeypatch: pytest.MonkeyPatch, tmp: Path) -> Callable[[], object]:
    def made(*_args: object, **_kwargs: object) -> None:
        raise _Through

    monkeypatch.setattr(jobs, "create", made)
    draft = runs.Draft(
        tmp, "deploy", "aw deploy alpha", "pve", [], {"kind": "terminal"}, True, values={"names": ["alpha"]}
    )

    def run() -> None:
        with contextlib.suppress(_Through):
            runs.run(draft, lambda _context: None)

    return run


def _unstopped(_monkeypatch: pytest.MonkeyPatch, _tmp: Path) -> Callable[[], object]:
    return lambda: live_region._unstopped(lambda: None)


HOLDS = {
    "end": (_end, proc.HELD, proc._held_off, (proc,)),
    "end_under": (_end_under, proc.HELD, proc._held_off, (proc,)),
    "end_left": (_end_left, proc.HELD, proc._held_off, (proc,)),
    "cancel": (_cancel, (*proc.HELD, signal.SIGQUIT), stop._killed, (stop._killed, proc)),
    "run": (_run, attached.TAKEN, runs.run, (runs.run,)),
    "unstopped": (_unstopped, (signal.SIGTTOU,), live_region._unstopped, (live_region._unstopped,)),
}


def _blocked() -> set[int]:
    return set(_signal.pthread_sigmask(signal.SIG_BLOCK, ()))


@pytest.mark.parametrize("hold", HOLDS)
def test_a_raise_anywhere_in_a_hold_of_the_signals_leaves_the_thread_s_mask_as_found(
    hold: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A handler that raises (a Ctrl-C's KeyboardInterrupt) runs wherever Python takes a signal: raised at each such
    point of the hold in turn (tests/unit/raises.py, a loop's backward jump among them), none leaves the hold's signals
    blocked, read while the raise is in flight and again after it. A block made before the try that puts it back, a
    put-back through signal.pthread_sigmask (Python's wrapper of the C call), or a loop in the function that holds the
    try (3.14's exception table can leave a loop's backward jump out, and a raise there passes the finally by) leaves
    them blocked. The loop is refused outright, since the sweep takes only the stand-ins' path: a run's, to its job."""
    made, held, holder, owners = HOLDS[hold]
    assert [each.offset for each in dis.get_instructions(holder) if each.opname == "JUMP_BACKWARD"] == []
    op = made(monkeypatch, tmp_path)
    signums = {int(signum) for signum in held}
    found = set(_signal.pthread_sigmask(signal.SIG_UNBLOCK, signums))
    holding: list[bool] = []
    in_flight: list[set[int]] = []
    left: list[tuple[tuple[str, int] | None, set[int], set[int]]] = []

    def raise_() -> None:
        holding.append(signums <= _blocked())
        raise raises.Raised()

    def checked() -> None:
        try:
            op()
        except BaseException:
            in_flight.append(signums & _blocked())
            raise
        in_flight.append(set())

    try:
        calls = []
        for call in raises.raising(checked, raises.codes(*owners, signal.pthread_sigmask), raise_, most=2000):
            calls.append(call)
            after = _blocked()
            if in_flight[-1] or after != found - signums:
                left.append((call.where, in_flight[-1], after))
            _signal.pthread_sigmask(signal.SIG_SETMASK, found - signums)
    finally:
        _signal.pthread_sigmask(signal.SIG_SETMASK, found)
    assert calls[-1].where is None and calls[-1].raised is None, calls[-1]
    assert [call for call in calls[:-1] if call.raised is not raises.Raised] == []
    assert any(holding), holding
    assert left == []
