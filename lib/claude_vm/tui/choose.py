"""A question with a few answers picked with the arrow keys: just init's yes-or-no and choice questions, asked as a
menu at the terminal while the live region steps aside (docs/architecture/custom-code.md §7.8).

The answers travel with the question from Ansible's worker to the main process in built-in types only: the action
playbooks/action_plugins/ask.py hands prompt_until a complete_input of Enter's two bytes and one entry more, MARKER
and the menu as JSON (marked). A class of the project's there would need the main process to import the project's
code to unpickle the prompt, and where it cannot, Ansible's results thread dies on the message and the worker waits
for its answer for good. Where nothing hooks the prompt, Ansible compares one key at a time with the list, which
never equals the marker: the typed answer still works.

The menu (ask) draws with screen.py's lines, palette and cut, as every live output does: each line cut short of the
terminal's width, so none wraps, the cursor never hidden, one write per redraw in synchronized output. It reads the
keys from the stdin it is given, never /dev/tty: up and down (CSI and SS3 forms), Home and End, a digit for the
answer it numbers, an answer's first letter, Enter to choose, Esc to decide later; the terminal's interrupt key
raises Interrupted, which the hook turns into what prompt_until raises, so pause's continue-or-abort follows. The
terminal's settings are restored whatever happens. Once chosen, the menu is erased; the hook says the answer on one
line (collapsed).

The same menu, its keys read by a caller's coroutine (asked): the new engine's questions, which read on the run's
event loop, never in a thread (docs/architecture/engine.md §16.8). Its keys come as a read gives them, several at once
or a sequence in parts, and are split as ask reads them one at a time (split); the drawing (Shown) and the terminal's
settings (raw) are ask's own, each change of the settings is TCSAFLUSH's, which discards what was typed and not read,
and a change a signal interrupts is made again (live_region's set_terminal). The question's words above the menu are
written once the terminal is raw, where a Ctrl-C is a key and throws nothing the terminal has not read away; the change
back is made with the run's signals held off till it is made, and only while the run is the terminal's foreground
(live_region's put_back).

Stdlib only; imported as claude_vm.tui.choose (docs/architecture/custom-code.md §7.10).
"""

from __future__ import annotations

import json
import os
import select
import termios
from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import IO, TypedDict

from . import screen
from .live_region import SYNC_OFF, SYNC_ON, Settings, can_draw, change, put_back, uninterrupted

# The mark of a prompt whose answers ride along: a NUL each side, so no key a person types is ever it.
MARKER = b"\x00agent-warehouse:choices\x00"
HINT = "↑ ↓ to move · Enter to choose · Esc to decide later"
# The keys of the CSI and SS3 sequences a terminal sends for the arrows, Home and End, in either cursor mode.
SEQUENCES = {
    b"\x1b[A": "up",
    b"\x1bOA": "up",
    b"\x1b[B": "down",
    b"\x1bOB": "down",
    b"\x1b[H": "home",
    b"\x1bOH": "home",
    b"\x1b[1~": "home",
    b"\x1b[7~": "home",
    b"\x1b[F": "end",
    b"\x1bOF": "end",
    b"\x1b[4~": "end",
    b"\x1b[8~": "end",
}
# How long after Esc the rest of a sequence may come before it is Esc alone.
SEQUENCE_SECONDS = 0.05
# How often, while nobody types, the terminal's size is read again: a resize redraws the menu for the new width.
IDLE_SECONDS = 0.25


class Interrupted(Exception):
    """The terminal's interrupt key, Ctrl-C, typed at the menu."""


class Option(TypedDict):
    """One answer of a menu: the value given back, its text and a note beside it."""

    value: str
    text: str
    note: str


class Menu(TypedDict):
    """A menu as menu_of holds it to its shape."""

    title: str
    label: str
    options: list[Option]
    chosen: int


# --- the menu as data ---------------------------------------------------------------------------------------------
def marked(menu: Mapping[str, object]) -> list[bytes]:
    """prompt_until's complete_input for a menu: Enter's two bytes, then MARKER and the menu as JSON. menu is
    {"title", "label", "options": [{"value", "text", "note"}], "chosen"}: the title the collapsed line says, the
    prompt's last words, each answer - the value given back, its text and a note beside it - and the one marked
    first."""
    return [b"\r", b"\n", MARKER + json.dumps(menu, sort_keys=True).encode()]


def menu_of(complete_input: Iterable[object] | None) -> Menu | None:
    """The menu a prompt's complete_input carries, held to its shape, or None: a prompt like any other."""
    for entry in complete_input or ():
        if not isinstance(entry, bytes) or not entry.startswith(MARKER):
            continue
        try:
            menu = json.loads(entry[len(MARKER) :])
        except ValueError:
            return None
        options = menu.get("options") if isinstance(menu, dict) else None
        if not isinstance(options, list) or not options:
            return None
        if not all(isinstance(o, dict) and isinstance(o.get("value"), str) and o.get("text") for o in options):
            return None
        chosen = menu.get("chosen", 0)
        return {
            "title": str(menu.get("title") or ""),
            "label": str(menu.get("label") or ""),
            "options": [
                {"value": o["value"], "text": str(o["text"]), "note": str(o.get("note") or "")} for o in options
            ],
            "chosen": chosen if isinstance(chosen, int) and 0 <= chosen < len(options) else 0,
        }
    return None


def question(msg: object, menu: Menu) -> str:
    """What is said above the menu: the prompt's text without its last words and their colon, which the menu takes
    the place of."""
    text = str(msg)
    tail = f"{menu['label']}:"
    if menu["label"] and text.rstrip().endswith(tail):
        text = text.rstrip()[: -len(tail)]
    return text.rstrip("\n")


def collapsed(menu: Menu, value: object) -> str:
    """The one line the menu leaves: the title and the answer's text, or that it is left for later."""
    answer = next((o["text"] for o in menu["options"] if o["value"] == value), "") if value else ""
    said = answer or "left for later"
    title = menu["title"]
    if not title:
        return said
    return f"{title} {said}" if title.endswith("?") else f"{title}: {said}"


# --- the keys -----------------------------------------------------------------------------------------------------
def step(menu: Menu, chosen: int, key: str) -> tuple[str, int | str]:
    """Where a key leaves the menu: ("move", index), ("choose", value), ("later", ""), or ("stay", chosen)."""
    options = menu["options"]
    last = len(options) - 1
    if key in ("\r", "\n"):
        return "choose", options[chosen]["value"]
    if key in ("esc", "\x04"):
        return "later", ""
    if key == "up":
        return "move", max(0, chosen - 1)
    if key == "down":
        return "move", min(last, chosen + 1)
    if key == "home":
        return "move", 0
    if key == "end":
        return "move", last
    if len(key) == 1 and key.isdigit() and 1 <= int(key) <= len(options):
        return "move", int(key) - 1
    if len(key) == 1 and key.isalpha():
        # The next answer after this one whose text starts with the letter, round again from the top.
        order = list(range(chosen + 1, len(options))) + list(range(0, chosen + 1))
        found = [i for i in order if options[i]["text"][:1].lower() == key.lower()]
        if found:
            return "move", found[0]
    return "stay", chosen


def key_of(sequence: bytes) -> str:
    """A sequence read as a key: one of SEQUENCES', Esc alone, or the character typed."""
    if sequence in SEQUENCES:
        return SEQUENCES[sequence]
    if sequence == b"\x1b":
        return "esc"
    if sequence.startswith(b"\x1b"):
        return ""  # a sequence the menu has no use for: a function key, a mouse report
    return sequence.decode(errors="replace")


# --- the frame ----------------------------------------------------------------------------------------------------
def frame(menu: Menu, chosen: int, cols: int, rows: int) -> list[screen.Line]:
    """The menu's lines, each cut short of cols so none wraps: a window of the answers around the one marked, as many
    as the terminal's rows leave room for, then the hint."""
    options = menu["options"]
    room = max(1, min(len(options), rows - 3))
    top = 0 if chosen < room else chosen - room + 1
    width = max(len(o["text"]) for o in options)
    lines: list[screen.Line] = []
    for index in range(top, top + room):
        option = options[index]
        marker, style = ("› ", "c") if index == chosen else ("  ", "")
        line = [screen.seg(marker, "c"), screen.seg(f"{option['text']:<{width}}", "b" if style else "")]
        if option["note"]:
            line.append(screen.seg(f"  {option['note']}", "d"))
        lines.append(screen.cut(line, cols - 1))
    hint = HINT if room == len(options) else f"{HINT} · {chosen + 1} of {len(options)}"
    lines.append(screen.cut([screen.seg(hint, "d")], cols - 1))
    return lines


# --- at the terminal ----------------------------------------------------------------------------------------------
def can_choose(stdin: IO[str], stdout: IO[str], environ: Mapping[str, str] | None = None) -> bool:
    """Whether a menu can be asked here: stdin a terminal of this process's foreground, and stdout one that can draw."""
    try:
        fd = stdin.fileno()
        foreground = os.isatty(fd) and os.getpgrp() == os.tcgetpgrp(fd)
    except (AttributeError, ValueError, OSError):
        return False
    return foreground and can_draw(stdout, environ)


def raw(settings: Settings) -> Settings:
    """The terminal's settings while a menu is up, from those found: no echo, no line, no signal keys, no flow control,
    a carriage return read as typed, and each key read as it comes."""
    quiet = list(settings)
    quiet[0] = settings[0] & ~(termios.ICRNL | termios.IXON)
    quiet[3] = settings[3] & ~(termios.ECHO | termios.ICANON | termios.IEXTEN | termios.ISIG)
    quiet[6] = list(settings[6])
    quiet[6][termios.VMIN], quiet[6][termios.VTIME] = 1, 0
    return quiet


def interrupt_of(settings: Settings) -> bytes:
    """The bytes the terminal's interrupt key, Ctrl-C, is read as once raw has turned its signal off."""
    interrupt = settings[6][termios.VINTR]
    return interrupt if isinstance(interrupt, bytes) else bytes([interrupt])


class Shown:
    """The menu on the screen, from the cursor down: drawn in place, one write per redraw in synchronized output, each
    line cut short of the terminal's width; drawn again where the terminal's size changed; and erased."""

    def __init__(self, menu: Menu, stdout: IO[str], color: bool) -> None:
        self.menu, self.stdout, self.color = menu, stdout, color
        self.drawn = 0  # the lines on the screen
        self.size: tuple[int, ...] | None = None  # the terminal's (cols, rows) when it was last drawn

    def _size(self) -> tuple[int, ...] | None:
        try:
            return tuple(os.get_terminal_size(self.stdout.fileno()))
        except (OSError, ValueError):
            return None

    def draw(self, chosen: int) -> None:
        cols, rows = self._size() or (80, 24)
        lines = [screen.render(line, self.color) for line in frame(self.menu, chosen, cols, rows)]
        up = f"\x1b[{self.drawn - 1}A" if self.drawn > 1 else ""
        self.stdout.write(SYNC_ON + up + "\r" + "\x1b[K\n".join(lines) + "\x1b[K\x1b[J" + SYNC_OFF)
        self.stdout.flush()
        self.drawn = len(lines)
        self.size = (cols, rows)

    def resized(self, chosen: int) -> None:
        """Drawn again where the terminal's size is not what it was drawn for; left where it cannot be read."""
        now = self._size()
        if now is not None and now != self.size:
            self.draw(chosen)

    def erase(self):
        if self.drawn:
            self.stdout.write((f"\x1b[{self.drawn - 1}A" if self.drawn > 1 else "") + "\r\x1b[J")
            self.stdout.flush()
            self.drawn = 0


def _end_of(typed: bytes, at: int) -> int | None:
    """Where the escape sequence that starts at `at` ends, by _keys's rule: a CSI at its final byte, an SS3 after the
    one byte that follows its O, any other after its second byte; None where typed ends first."""
    kind = typed[at + 1 : at + 2]
    if not kind:
        return None
    if kind == b"O":
        return at + 3 if len(typed) >= at + 3 else None
    if kind == b"[":
        for end in range(at + 2, len(typed)):
            if 0x40 <= typed[end] <= 0x7E:
                return end + 1
        return None
    return at + 2


def split(typed: bytes) -> tuple[list[bytes], bytes]:
    """What a read gave, as the keys _keys would have read one at a time: each byte, and each escape sequence whole;
    and what is left of a sequence typed has not yet ended (b"" where none is), which the next read may end."""
    keys: list[bytes] = []
    at = 0
    while at < len(typed):
        if typed[at : at + 1] != b"\x1b":
            keys.append(typed[at : at + 1])
            at += 1
            continue
        end = _end_of(typed, at)
        if end is None:
            return keys, typed[at:]
        keys.append(typed[at:end])
        at = end
    return keys, b""


def _keys(fd: int) -> bytes | None:
    """The next key's bytes: one byte, or an escape sequence whole; b"" at the end of the input; None when nobody
    typed for IDLE_SECONDS."""
    ready, _, _ = select.select([fd], (), (), IDLE_SECONDS)
    if not ready:
        return None
    first = os.read(fd, 1)
    if first != b"\x1b":
        return first
    sequence = first
    while select.select([fd], (), (), SEQUENCE_SECONDS)[0]:
        sequence += os.read(fd, 1)
        # A CSI ends at its final byte, an SS3 after the one byte that follows its O.
        if sequence[1:2] == b"O" and len(sequence) == 3:
            break
        if sequence[1:2] == b"[" and len(sequence) > 2 and 0x40 <= sequence[-1] <= 0x7E:
            break
        if sequence[1:2] not in (b"[", b"O"):
            break
    return sequence


def ask(menu: Menu, stdin: IO[str], stdout: IO[str], color: bool = True) -> str:
    """Ask the menu at the terminal and return the chosen answer's value, or "" to decide later. Raises Interrupted
    at the terminal's interrupt key. The terminal is left as it was found, and the menu erased."""
    stdin_fd = stdin.fileno()
    settings = termios.tcgetattr(stdin_fd)
    interrupt = interrupt_of(settings)
    shown = Shown(menu, stdout, color)
    # Keys typed before the question was there are not its answer.
    termios.tcflush(stdin_fd, termios.TCIFLUSH)
    termios.tcsetattr(stdin_fd, termios.TCSANOW, raw(settings))
    try:
        return _answered(menu, stdin_fd, shown, interrupt)
    finally:
        shown.erase()
        termios.tcsetattr(stdin_fd, termios.TCSADRAIN, settings)


def _answered(menu: Menu, stdin_fd: int, shown: Shown, interrupt: bytes) -> str:
    """ask's answer, the menu drawn and its keys read from stdin_fd. A loop of its own, never in ask's try, whose back
    edge CPython 3.14 can leave outside the try's exception table (tests/unit/test_aw_back_edges.py)."""
    chosen = menu["chosen"]
    shown.draw(chosen)
    while True:
        sequence = _keys(stdin_fd)
        if sequence is None:
            shown.resized(chosen)
            continue
        if sequence == b"":
            return ""
        if sequence == interrupt:
            raise Interrupted
        what, then = step(menu, chosen, key_of(sequence))
        if what == "move" and then != chosen:
            assert isinstance(then, int)
            chosen = then
            shown.draw(chosen)
        elif what in ("choose", "later"):
            assert isinstance(then, str)
            return then


async def asked(
    menu: Menu,
    read: Callable[[float], Awaitable[bytes | None]],
    stdin: IO[str],
    stdout: IO[str],
    color: bool = True,
    above: str = "",
) -> str:
    """ask, with the keys read by read(seconds), a coroutine function of the caller's: what was typed since the last
    read, b"" at the end of the input, or None where nothing was typed within seconds. The same menu, keys and answers,
    and the same end: Interrupted at the terminal's interrupt key, read as a byte, the menu erased and the terminal left
    as it was found whatever happens, its interrupt key's signal back among it, a change a signal interrupted made again
    (live_region.set_terminal). Each change is TCSAFLUSH's, as getpass makes them: the keys typed before the menu and
    whatever is still unread once it is answered are discarded, never an answer and never left for the shell. above,
    the question's words, is written once the terminal is raw, before the menu is first drawn. The change back is made
    with the run's signals held off till it is made, and only while this process is the terminal's foreground
    (live_region.put_back). A read's error, or its cancellation, goes through as itself. Stdin's descriptor is read
    only through read."""
    stdin_fd = stdin.fileno()
    settings = termios.tcgetattr(stdin_fd)
    interrupt = interrupt_of(settings)
    shown = Shown(menu, stdout, color)
    # TCSAFLUSH, as getpass sets and puts back: the keys typed before flushed in the call that makes the terminal raw,
    # and what is still unread once the menu is answered discarded with the change back, never left for the shell.
    # Made at once: a run in the background waits for the terminal there (SIGTTOU), as the menu needs it.
    change(stdin_fd, termios.TCSAFLUSH, raw(settings), wait=True)
    try:
        if above:
            stdout.write(above)
            stdout.flush()
        return await _answered_by(menu, read, shown, interrupt)
    finally:
        with uninterrupted():
            try:
                shown.erase()
            finally:
                put_back(stdin_fd, termios.TCSAFLUSH, settings)


async def _answered_by(
    menu: Menu, read: Callable[[float], Awaitable[bytes | None]], shown: Shown, interrupt: bytes
) -> str:
    """asked's answer, the menu drawn and its keys read through read. A loop of its own, never in asked's try, whose
    back edge CPython 3.14 can leave outside the try's exception table (tests/unit/test_aw_back_edges.py)."""
    chosen = menu["chosen"]
    shown.draw(chosen)
    left = b""  # the start of a sequence a read has not yet ended
    while True:
        got = await read(SEQUENCE_SECONDS if left else IDLE_SECONDS)
        if got is None and not left:
            shown.resized(chosen)
            continue
        if got is None:
            # Nothing ended it in time: Esc alone, or a sequence the menu has no use for.
            keys, left = [left], b""
        elif got == b"":
            return ""
        else:
            keys, left = split(left + got)
        for sequence in keys:
            if sequence == interrupt:
                raise Interrupted
            what, then = step(menu, chosen, key_of(sequence))
            if what == "move" and then != chosen:
                assert isinstance(then, int)
                chosen = then
                shown.draw(chosen)
            elif what in ("choose", "later"):
                assert isinstance(then, str)
                return then
