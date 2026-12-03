"""tui/typed.py: a line typed at a terminal for a verb of the new engine that is no run, read so that a Ctrl-C due as
its wait begins is taken within STEP, never once a line is typed, and so that nothing of the process's is left changed
however the read ends (card C55; review/code/C53.md 2 to 4). Each verb's own read is held in that verb's tests,
through aw_kit's ctrl_c_as_the_read_begins."""

from __future__ import annotations

import os
import signal
import threading

import raises
from aw_kit import RETURNED_FIRST, ctrl_c_as_the_read_begins

from claude_vm.tui import typed


def test_a_line_is_read_up_to_its_enter_or_up_to_the_input_s_end() -> None:
    """Review 247's low 4: a read that ends with no newline (a Ctrl-D in mid-line) is not yet the answer, which goes on
    to its Enter; and an input that ends first gives what was typed."""
    read, written = os.pipe()
    try:
        os.write(written, b"y")
        enter = threading.Timer(0.05, os.write, (written, b"\n"))
        enter.start()
        try:
            assert typed.line(read) == b"y\n"
        finally:
            enter.join()
        os.write(written, b"n")
        os.close(written)
        written = -1
        assert typed.line(read) == b"n"
    finally:
        os.close(read)
        if written != -1:
            os.close(written)


def _open() -> list[str]:
    return sorted(os.listdir("/dev/fd"))


def _raised() -> None:
    raise raises.Raised


def test_a_raise_anywhere_in_the_read_leaves_no_descriptor_open_and_the_wakeup_as_found() -> None:
    """Review 247's lows 2 and 3: C53's read made a pipe and swapped the signals' wakeup for it, and a Ctrl-C at the
    swap or before its try left the wakeup naming a closed pipe, or the pipe's ends open. A raise at each point where
    Python runs a handler (raises.py: a call's start and its C calls' returns, and the loop's back edge) leaves every
    descriptor as found and the wakeup the one found, read once each raise has come out."""
    found = signal.set_wakeup_fd(-1)
    signal.set_wakeup_fd(found)
    before = _open()

    def op() -> bytes:
        read, written = os.pipe()
        try:
            os.write(written, b"y\n")
            return typed.line(read)
        finally:
            os.close(read)
            os.close(written)

    left = []
    calls = 0
    for call in raises.raising(op, raises.codes(typed.line), _raised):
        calls += 1
        wakeup = signal.set_wakeup_fd(found)
        if wakeup != found or _open() != before:
            left.append((call.where, wakeup, sorted(set(_open()) - set(before))))
    assert calls > 3 and left == [], left


def test_the_kit_sends_no_ctrl_c_to_a_read_that_has_returned() -> None:
    """Review 253's 3: the kit's Ctrl-C, sent 0.05 s after the question's wait is called, reached a read that had
    returned by then, raising out of the kit itself or passing a case that never waited. A read whose line is there
    before it returns at once and is sent none, its Ctrl-C held back up to a second so no stall reaches it."""
    read, written = os.pipe()
    try:
        os.write(written, b"y\n")
        assert ctrl_c_as_the_read_begins(lambda _stdin: typed.line(read), after=1) == (b"y\n", RETURNED_FIRST)
    finally:
        os.close(read)
        os.close(written)
