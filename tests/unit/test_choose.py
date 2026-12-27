"""lib/claude_vm/tui/choose.py, the menu a yes-or-no or a choice is asked as (runs/ask.py, cli/habits.py). The live
engine's hook that asked it inside an Ansible run went with 2.x's live engine (claude_vm.ansible.engine, K27).

What these hold: the line the menu leaves; each key moves or answers as it should; every frame fits short of the width,
the window keeps the answer marked in sight, and the hint says where it is in a long list; at a pseudo-terminal of its
own the menu answers down and Enter, a digit, a letter and Esc, raises at Ctrl-C, never hides the cursor, never wraps,
is erased once answered and leaves the terminal as it found it.
"""

from __future__ import annotations

import itertools
import json
import os
import sys
import time
from pathlib import Path

import pytest
from harness import _at_a_pseudo_terminal, _in_raw_mode
from vt import VT

from claude_vm.tui import choose, screen

REPO = Path(__file__).resolve().parents[2]
LIB = REPO / "lib"
YES_NO = {
    "title": "Use Tailscale on the VMs?",
    "label": "Use Tailscale on the VMs? y or n",
    "options": [{"value": "y", "text": "yes", "note": ""}, {"value": "n", "text": "no", "note": ""}],
    "chosen": 0,
}
STORAGES = {
    "title": "Storage",
    "label": "Number, Enter to decide later",
    "options": [
        {"value": name, "text": name, "note": f"{index} GiB free on a pool whose name runs long"}
        for index, name in enumerate(["local-lvm", "nfs-fast", "nfs-slow", "zfs"], 1)
    ],
    "chosen": 0,
}


# ------------------------------------------------------------------- the data ---
def test_the_line_the_menu_leaves():
    assert choose.collapsed(YES_NO, "n") == "Use Tailscale on the VMs? no"
    assert choose.collapsed(STORAGES, "zfs") == "Storage: zfs"
    assert choose.collapsed(STORAGES, "") == "Storage: left for later"


# ------------------------------------------------------------------- the keys ---
@pytest.mark.parametrize(
    ("sequence", "key"),
    [
        (b"\x1b[A", "up"),
        (b"\x1bOA", "up"),
        (b"\x1b[B", "down"),
        (b"\x1bOB", "down"),
        (b"\x1b[H", "home"),
        (b"\x1b[4~", "end"),
        (b"\x1b", "esc"),
        (b"\x1b[15~", ""),
        (b"n", "n"),
        (b"\r", "\r"),
    ],
)
def test_each_sequence_is_its_key(sequence, key):
    assert choose.key_of(sequence) == key


def _model(texts: list[str], chosen: int, key: str) -> tuple[str, int | str]:
    """What a key does in a menu of texts, written apart from choose.step: Enter chooses, Esc or Ctrl-D leaves it for
    later, the arrows, Home and End move within the list, a digit moves to its answer, a letter to the next answer
    after this one whose text starts with it, round again from the top; anything else stays."""
    moves = {"up": max(0, chosen - 1), "down": min(len(texts) - 1, chosen + 1), "home": 0, "end": len(texts) - 1}
    if key in ("\r", "\n"):
        return "choose", texts[chosen]
    if key in ("esc", "\x04"):
        return "later", ""
    if key in moves:
        return "move", moves[key]
    if key in [str(number) for number in range(1, len(texts) + 1)]:
        return "move", int(key) - 1
    starting = [(chosen + ahead) % len(texts) for ahead in range(1, len(texts) + 1) if key.isalpha() and len(key) == 1]
    return next((("move", i) for i in starting if texts[i][0].lower() == key.lower()), ("stay", chosen))


@pytest.mark.parametrize(
    ("chosen", "key", "then"),
    [
        (0, "down", ("move", 1)),
        (3, "down", ("move", 3)),
        (0, "up", ("move", 0)),
        (2, "home", ("move", 0)),
        (0, "end", ("move", 3)),
        (0, "3", ("move", 2)),
        (0, "9", ("stay", 0)),
        (0, "n", ("move", 1)),
        (1, "n", ("move", 2)),  # round again among those the letter starts
        (0, "q", ("stay", 0)),
        (2, "\r", ("choose", "nfs-slow")),
        (2, "esc", ("later", "")),
    ],
)
def test_each_key_moves_or_answers(chosen, key, then):
    assert choose.step(STORAGES, chosen, key) == then


def test_each_key_moves_or_answers_in_every_menu_of_one_to_six_answers():
    """Every key key_of gives - each sequence's, Esc alone, an unknown sequence's "" and characters typed - at every
    position of every menu of 1 to 6 answers whose texts start with n, N or z, as the model says."""
    keys = {*choose.SEQUENCES.values(), choose.key_of(b"\x1b"), choose.key_of(b"\x1b[15~")}
    keys |= {choose.key_of(typed.encode()) for typed in "\r\n\x04 0123456789nNzZq?"}
    for size in range(1, 7):
        for initials in itertools.product("nNz", repeat=size):
            texts = [f"{initial}{index}" for index, initial in enumerate(initials)]
            menu = {"title": "t", "label": "l", "options": [{"value": t, "text": t, "note": ""} for t in texts]}
            for chosen, key in itertools.product(range(size), sorted(keys)):
                assert choose.step(menu, chosen, key) == _model(texts, chosen, key), (texts, chosen, key)


# ------------------------------------------------------------------ the frame ---
@pytest.mark.parametrize(("cols", "rows"), [(100, 30), (40, 30), (24, 6)])
def test_every_line_fits_short_of_the_width_and_the_marked_answer_is_in_the_window(cols, rows):
    for chosen in range(len(STORAGES["options"])):
        lines = choose.frame(STORAGES, chosen, cols, rows)
        assert all(screen.width(line) <= cols - 1 for line in lines), lines
        shown = [screen.plain(line) for line in lines[:-1]]
        assert any(line.startswith("› " + STORAGES["options"][chosen]["text"]) for line in shown), shown
        assert len(lines) <= max(2, rows - 2)


def test_a_long_list_says_where_the_marked_answer_is():
    long = {**STORAGES, "options": [{"value": str(n), "text": f"item {n}", "note": ""} for n in range(1, 13)]}
    hint = screen.plain(choose.frame(long, 9, 80, 8)[-1])
    assert hint.endswith("10 of 12") and hint.startswith(choose.HINT)
    assert screen.plain(choose.frame(YES_NO, 0, 80, 30)[-1]) == choose.HINT


# ------------------------------------------------------- at a pseudo-terminal ---
ASK = """
import json, sys, termios
sys.path.insert(0, sys.argv[1])
from claude_vm.tui import choose
try:
    value = choose.ask(json.loads(sys.argv[2]), sys.stdin, sys.stdout)
except choose.Interrupted:
    value = "<interrupted>"
print("answer=" + json.dumps(value))
print("canonical=" + str(bool(termios.tcgetattr(0)[3] & termios.ICANON)))
"""


def _asked(menu, keys, cols=60, rows=12):
    screen_ = VT(cols, rows)
    typed = []

    def act(chunk, output, master, process):
        screen_.feed(chunk)
        # Once a frame is drawn and the terminal is the menu's: the hint may be cut at a narrow one.
        if not typed and choose.SYNC_OFF.encode() in output and _in_raw_mode(master):
            typed.append(True)
            for key in keys:
                os.write(master, key)
                time.sleep(0.15)

    rc, raw = _at_a_pseudo_terminal(
        [sys.executable, "-I", "-c", ASK, str(LIB), json.dumps(menu)],
        REPO,
        {"PATH": "/usr/bin:/bin", "TERM": "xterm-256color", "PYTHONUTF8": "1"},
        size=(cols, rows),
        act=act,
        timeout=60,
    )
    text = raw.decode(errors="replace")
    answer = json.loads(text.split("answer=", 1)[1].split("\n", 1)[0].strip())
    return rc, raw, answer, screen_, text


@pytest.mark.parametrize(
    ("keys", "answer"),
    [
        ([b"\x1b[B", b"\r"], "n"),
        ([b"\x1bOB", b"\x1bOA", b"\r"], "y"),
        ([b"n", b"\r"], "n"),
        ([b"2", b"\r"], "n"),
        ([b"\x1b"], ""),
        ([b"\x03"], "<interrupted>"),
    ],
)
def test_the_menu_answers_at_a_terminal_and_leaves_it_as_it_found_it(keys, answer):
    rc, raw, got, vt, text = _asked(YES_NO, keys)
    assert rc == 0, text
    assert got == answer, text
    assert "canonical=True" in text, text
    assert b"\x1b[?25l" not in raw, "the cursor is never hidden"
    assert vt.frame_wraps == 0
    # Erased once answered: no hint left on the screen or above it.
    assert not [line for line in vt.transcript() if choose.HINT in line], vt.transcript()


def test_a_long_note_at_a_narrow_terminal_is_cut_never_wrapped():
    rc, _, got, vt, text = _asked(STORAGES, [b"\x1b[F", b"\r"], cols=30, rows=6)
    assert rc == 0 and got == "zfs", text
    assert vt.frame_wraps == 0 and vt.unknown == set(), vt.unknown
