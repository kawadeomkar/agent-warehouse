"""A helper verb run on a machine: the helper's script sent on the machine's standard input over the SSH runner, and
what it answered read back bounded and typed (docs/architecture/engine/10-guest.md §16.10).

`helper(job, target, verb, words, ...)` is the one way the engine sends a program to a machine. It sends guest/
bundle.py's script, with the verb, its words and what it is asked inside it, then `stdin`, the verb's own input, after
the script's marked end; the command line is the machine's interpreter given the bootstrap and nothing else, so no word
of the verb's, nothing it is asked and nothing of its input is ever on the argument list of the `ssh` child. Given the
run's `Installed` (card F9), where the machine's installed program is this release's and root's alone, read once a run
of each machine, it runs that program instead, the verb its one word on the command line, its words and what it is
asked framed on standard input (bundle.entry); elsewhere the script, said once by an event. It runs under the
runner's limits (a line of 16 MiB, 45 s in all, 20 s to say anything), `limits.seconds` being the call's whole
time, the installed program's read, a second session's and the parse of the answer included, and `LINES` lines at most
where the limits set no bound on them.

As root (`as_root`, the default), through `sudo` by its path, with its messages in the C locale so that its words are
sudo's own: `sudo -n` first; and only where that is refused for want of a password, in sudo's words or sudo-rs's, and
the run's `Password` gives one, a second session with `sudo -S -p ''`, held (the runner's `hold`), its shell saying
first the process sudo runs as (`PROCESS`): the password's line alone, which `sudo` reads to its newline before the
program runs, then nothing more until the bootstrap's line says the program runs, and only then the same input. Where
sudo asks again first (`ASKED_AGAIN`, on its standard error), that process is ended by SIGKILL from a connection of its
own, at once, before its second read ends: so a wrong password costs one failure where PAM counts them (pam_faillock),
never two, and the call ends then; where the kill did not say it ended it, the outcome says so (`NOT_ENDED`), sudo
having read its input's end, a second failure. Where neither has come `REFUSAL_GRACE` before the call's end, standard
input is closed, so that sudo says its own refusal in time. No line of the script is ever read by sudo as a password;
and where it was sent and sudo did not run the program with it, however the session ended, the `Password` is marked
refused and sent to the machine no more in the run, which says so once, in that call's outcome. The run's first send
settles it: calls side by side wait for it, and send it only once sudo took it. Where sudo asks nothing, no password is
sent, since it would reach the program's standard input. The password is a `Secret`, read from it by the runner alone,
in the one write of its line to the child's standard input, and here once, at the run's first ask, to make the forms a
machine may say it back in (`forms_of`: as sent; as the runner reads it, plain and stripped; one plain line; JSON's
escapes; a C string's and a shell's backslashes), each put as its mark (`secret.struck_all`) wherever a machine says it
back: in what it said on its standard error, and an end of that which begins a form where the runner may have cut it
there; in every line before it is parsed, in every string after, and in why it was cut. Not struck: a number a machine
spells another way, a password split across lines or written in another escape. Nothing else secret ever follows the
helper on standard input: a secret goes on the standard input of the one plain command that takes it, so `stdin` is
bytes and never a `Secret`.

`run_as_root(job, target, command, stdin, ...)` runs a plain command (a layer-2 step's, destroy's) as root the same way:
`sudo -n`, then, for want of a password, the second session, sudo running the shell by its path, which says `RAN`, reads
one line and runs the command only where that line is the call's word, saying `GO` first. The engine sends the word once
`RAN` has come, then the command's own input, a `Secret` among it where it has one. So the command reads nothing the
engine did not send it: where sudo asked no password, the shell reads the password's line in place of the word, and
where `RAN` comes late, its input's end; it says `HELD` and runs nothing, `NotRun` with sudo false. The lines up to `GO`
are dropped, and `NotRun` with sudo true says sudo did not run the shell.

What comes back is one of three. `Answer`: the verb ran (the bootstrap's line said so: what comes before it, a shell's
words at login, is dropped, as the bootstrap drops what comes before its mark) and ended by itself, with its exit
status, each line it printed after that parsed as JSON - NaN, Infinity and a nesting past `DEPTH_MOST` refused - and
every string in it, keys too, made one plain line (`text.one_line`), and what it said on its standard error as one
plain line. `NotRun`: the verb never started, no line of the bootstrap's: `sudo` refused it (`sudo` true) or the
machine's interpreter could not be run, with what was said; or its Python is older than the helper's floor
(`bundle.FLOOR`), which the script refuses before it compiles a source, said with the version it sent. `NotAnswered`:
no answer to take - the machine not reached (ssh's own 255, or nothing said within its time: `reached` false), the
verb out of its time (its answer's parse too), ended with what the run started for it and the lines it printed before
kept, parsed, where every one parses within `KEPT_SECONDS`; more than it may send, in bytes or in lines, or a line
that is not JSON: refused whole, nothing of it kept.

Standard library only; asyncio is imported inside the coroutine that runs a verb.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import math
import re
import secrets
import time
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from typing import TYPE_CHECKING

from claude_vm import text
from claude_vm.guest import bundle
from claude_vm.secret import Secret, struck_all, struck_end
from claude_vm.ssh import runner

if TYPE_CHECKING:
    import asyncio
    from asyncio.subprocess import Process

    from claude_vm.runs.job import Job

# The machine's sudo and env, by their paths: a sudo on the account's PATH (~/.local/bin is first there) would be handed
# the password and run as root whatever it is.
SUDO = "/usr/bin/sudo"
ENV = "/usr/bin/env"
# sudo's messages in the C locale: its refusal is read by its words, which a translation would change.
LOCALE = "LC_ALL=C"
# §16.10
SH = "/bin/sh"
RAN = "agent-warehouse: sudo ran the shell"
GO = "agent-warehouse: the shell was given its word, and runs the command"
HELD = "agent-warehouse: the shell was not given its word, and ran nothing"
ASKED_NONE = "sudo asked for no password this time, so the shell read the password's line in place of its word"
LATE = "sudo took longer than {:d} s to run the shell with the password, so it read its input's end, not its word"
# sudo's refusal under -n where it wants a password, a line of its standard error as each sudo a machine may run says
# it: sudo 1.9's (M-2, section 4: under a rule that asks one, and where the account has no rule at all, which only the
# password tells apart), and sudo-rs's, Ubuntu's sudo from 25.10, by either of the names it says itself by.
WANTS_A_PASSWORD = re.compile(r"(?:sudo|sudo-rs): (?:a password is required|interactive authentication is required)")
# The deepest a line's JSON may nest: a verb's answers are a few levels deep, and the walk that makes each string plain
# stops here, whatever the interpreter's own decoder takes.
DEPTH_MOST = 64
# The most lines an answer may hold where the caller's limits set no bound (Limits.lines): a verb sends a few, the probe
# three. Past it the answer is refused whole, and its parse, bounded so in lines as in bytes, ends within the call's
# time to within one line's.
LINES = 4096
# How long what a verb out of its time printed is parsed for, once its time is over: past it, nothing of it is kept.
KEPT_SECONDS = 1.0
# What the run says once, in the call where sudo did not run the program with the password.
NOT_TAKEN = "sudo did not run the program with the password, which is sent to this machine no more in this run"
# §16.10
NOT_ENDED = "sudo could not be ended at its asking again, so it read its input's end, a second failure where PAM counts"
# §16.10
PROCESS = "agent-warehouse: sudo runs as process"
PROCESS_LINE = re.compile(rf"{PROCESS} ([1-9][0-9]{{0,9}})")
NAMED = f'echo "{PROCESS} $$" && exec "$@"'
# §16.10
ASKED_AGAIN = re.compile(r"Sorry, try again\.|(?:sudo|sudo-rs): Authentication failed, try again\.")
# §16.10
END_SECONDS = 10.0
KILL = 'kill -s KILL "$1"'
# How long before the call's end the second session's standard input is closed where the bootstrap's line has not
# come: sudo, waiting on a second prompt after a wrong password, reads its end and says its own refusal within the
# call's time, so the password is marked refused whatever the time left.
REFUSAL_GRACE = 2.0
# Where what a machine said on its standard error comes within this many bytes of its bound (Limits.said), the runner
# may have cut it partway through the password: an end of it that begins one of the password's forms is struck too.
# What the runner keeps of a cut is the bound's bytes, less the control characters and the spaces at the ends it drops.
CUT_NEAR = 1024
# §16.10
PART_MOST = 1000
# §16.10
READ_INSTALLED = (
    "import hashlib, os, pathlib, stat, sys; p, o = sys.argv[1], int(sys.argv[2]); "
    "f = lambda x: os.lstat(x) if os.path.lexists(x) else None; "
    "h = lambda x, k, u=(): (i := f(x)) is not None and k(i.st_mode) and i.st_uid in (o, *u) "
    "and (not i.st_mode & 0o022 or bool(u) and bool(i.st_mode & stat.S_ISVTX)); "
    "d = list(pathlib.PurePosixPath(p).parents); r = lambda x: (x.read(1 << 24), x.close())[0]; "
    "print('missing' if f(p) is None else hashlib.sha256(r(open(p, 'rb'))).hexdigest() "
    "if os.path.isabs(p) and h(p, stat.S_ISREG) and h(str(d[0]), stat.S_ISDIR) "
    "and all(h(str(x), stat.S_ISDIR, (0,)) for x in d[1:]) else 'not held')"
)
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
# The characters bash's printf %q puts a backslash before in printable text (its sh_backslash_quote's table), beside
# a hash first, and a tilde first or after a colon or an equals sign; and the two a C string's escape does.
SHELL_QUOTED = frozenset(" \t\n!\"$&'()*,;<>?[\\]^`{|}")
C_QUOTED = frozenset('\\"')


@dataclasses.dataclass(frozen=True)
class Answer:
    """The verb ran and ended by itself: its exit status, each line it printed after the bootstrap's, parsed, every
    string one plain line, and what it said on its standard error, one plain line."""

    status: int
    lines: tuple[object, ...]
    said: str


@dataclasses.dataclass(frozen=True)
class NotRun:
    """The verb never started: sudo refused it, or the interpreter it ran ended before its bootstrap's line (sudo true:
    under -n, or with the one password sent), asked true where sudo refused for want of a password; or (sudo false)
    the machine's interpreter could not be run or is older than the helper's floor, or the shell sudo ran was not
    given its word. What was said, one plain line."""

    said: str
    sudo: bool
    asked: bool = False


@dataclasses.dataclass(frozen=True)
class NotAnswered:
    """No answer to take: why, in a sentence; reached false where ssh could not reach the machine or it said nothing in
    its time. lines: what a verb out of its time printed before, parsed, where every line parses; () for every other."""

    why: str
    reached: bool
    lines: tuple[object, ...] = ()


Outcome = Answer | NotRun | NotAnswered


class Password:
    """The VM user's sudo password for one machine in one run, handed to each call on it. source, a function that gives
    a Secret or None where none is held, is called at the first call where sudo -n refused for want of one, and never
    again, what it gave kept, with the forms a machine may say it back in; once sudo did not run the program with it
    (refused), it is sent no more. The run's first send settles it: calls side by side wait for it, then send only
    where sudo took it (taken), never where it refused it."""

    def __init__(self, source: Callable[[], Secret | None]) -> None:
        if not callable(source):
            raise runner.Refused("a sudo password is made of a function that gives it, a Secret, or None")
        self._source = source
        self._asked = False
        self._secret: Secret | None = None
        self._forms: tuple[Secret, ...] = ()
        self._refused = False
        self._taken = False
        # The first send's, while it is under way: an asyncio future, done once it is settled.
        self._settling: asyncio.Future[None] | None = None

    @property
    def taken(self) -> bool:
        """Whether sudo ran the program with it, so that calls side by side send it without waiting."""
        return self._taken

    @property
    def refused(self) -> bool:
        """Whether sudo did not run the program with it, so that it is sent no more in the run."""
        return self._refused

    def secret(self) -> Secret | None:
        """The password to send: its source's, which is asked the first time alone; None where it holds none, or once
        sudo did not run the program with it. Refused where the source gives anything but a Secret or None."""
        if not self._asked:
            self._asked = True
            given = self._source()
            if given is not None and not isinstance(given, Secret):
                raise runner.Refused("a sudo password is a Secret")
            self._secret = given
            self._forms = () if given is None else forms_of(given)
        return None if self._refused else self._secret

    def forms(self) -> tuple[Secret, ...]:
        """The password's forms where its source was asked, refused or not, to strike from what a machine says; () where
        it was not, or gave none. It never asks the source."""
        return self._forms

    async def _turn(self, until: float) -> bool | None:
        """Whether this call sends the password first, the run's first send (True: it settles it), or sends it as sudo
        took it already (False); None where sudo refused it meanwhile. A call while the first is under way waits for it;
        TimeoutError where time.monotonic() passes until first."""
        import asyncio

        while not self._refused:
            if self._taken:
                return False
            if self._settling is None:
                self._settling = asyncio.get_running_loop().create_future()
                return True
            await asyncio.wait_for(asyncio.shield(self._settling), until - time.monotonic())
        return None

    def _settled(self, taken: bool | None) -> None:
        """The first send's end: taken where sudo ran the program with it, refused where taken is False, and where it
        is None (nothing told, or the call ended first) neither, so that a call waiting sends first in its place."""
        if taken:
            self._taken = True
        elif taken is not None:
            self._refused = True
        if self._settling is not None:
            if not self._settling.done():
                self._settling.set_result(None)
            self._settling = None


class _Garbled(ValueError):
    """A line of an answer that is not one JSON document of the shape a verb sends."""


class _Late(Exception):
    """The parse of an answer ran past the call's time."""


def _no_number(word: str) -> float:
    raise _Garbled(f"{word} is not a number")


def _finite(word: str) -> float:
    value = float(word)
    return value if math.isfinite(value) else _no_number(word)


def loads(line: str) -> object:
    """One line's JSON, as status reads a VM's (status/reach.py's loads, held equal by
    tests/unit/test_aw_guest_remote.py): Python's parser takes NaN and makes 1e999 infinity, neither an answer."""
    return json.loads(line, parse_float=_finite, parse_constant=_no_number)


def _backslashed(value: str, quoted: frozenset[str], shell: bool = False) -> str:
    """value with a backslash before each character of quoted, and as a shell's printf %q, before a # or a ~ first and
    a ~ after a : or =."""
    out = []
    for at, character in enumerate(value):
        first = at == 0 or value[at - 1] in ":="
        if character in quoted or (shell and ((at == 0 and character == "#") or (first and character == "~"))):
            out.append("\\")
        out.append(character)
    return "".join(out)


def forms_of(secret: Secret) -> tuple[Secret, ...]:
    """The forms a machine may say secret back in, each a Secret: as sent; as the runner reads a line (text.plain_text)
    and its standard error (stripped too), and one plain line (text.one_line); JSON's escape, in ASCII and not; and
    backslashed, as a C string and a shell's printf %q write printable text. Made by Password at its source's first ask,
    and by aw status for a password a VM's sudo did not take: the one place this module reads a secret's value
    (tests/unit/test_aw_guards.py's REVEALS), each form wrapped at once."""
    value = secret.reveal()
    written = {
        value,
        json.dumps(value)[1:-1],
        json.dumps(value, ensure_ascii=False)[1:-1],
        _backslashed(value, C_QUOTED),
        _backslashed(value, SHELL_QUOTED, shell=True),
    }
    read: set[str] = set()
    for each in written:
        made_plain = text.plain_text(each)
        read |= {each, each.strip(), made_plain, made_plain.strip(), text.one_line(each, None)}
    return tuple(Secret(form) for form in sorted(read) if form)


def _until_asked(said: str) -> str:
    """said up to sudo's asking again, where it says so: what came after is the end _end_sudo gave it."""
    asked = ASKED_AGAIN.search(said)
    return said if asked is None else said[: asked.end()]


def asks_again(line: str) -> bool:
    """Whether line, one of sudo's standard error, is its asking for the password again (ASKED_AGAIN), whole."""
    return ASKED_AGAIN.fullmatch(line.strip()) is not None


def ending(process: int) -> list[str]:
    """The words that end process, a sudo that asked again, by SIGKILL as the account (KILL)."""
    return [SH, "-c", KILL, "sh", str(process)]


def not_taken(said: str, forms: tuple[Secret, ...], again: bool = False, ended: bool = False) -> str:
    """What a call says where sudo did not run the program with the password: said as sudo_said says it, then
    NOT_ENDED where it asked again and was not ended, then NOT_TAKEN."""
    said = sudo_said(said, forms, ended=again and ended)
    return " - ".join([*([said] if said else []), *([] if ended or not again else [NOT_ENDED]), NOT_TAKEN])


def sudo_said(said: str, forms: tuple[Secret, ...], near: bool = False, ended: bool = False) -> str:
    """said, sudo's, one plain line, each of forms struck, and an end that begins one where said came near its bound
    (near); cut at sudo's asking again where it was ended there (ended)."""
    said = _one_line(said, forms)
    said = struck_end(said, forms) if near and forms else said
    return _until_asked(said) if ended else said


def _one_line(value: str, forms: tuple[Secret, ...] = ()) -> str:
    """value one plain line (text.one_line, never cut), each of forms put as its mark before it is made plain and
    after, which may join what a machine sent apart."""
    if not forms:
        return text.one_line(value, None)
    return struck_all(text.one_line(struck_all(value, forms), None), forms)


def plain(value: object, depth: int = 0, forms: tuple[Secret, ...] = ()) -> object:
    """value with every string in it, a mapping's keys too, one plain line (text.one_line, never cut), each of forms
    put as its mark in each; _Garbled past DEPTH_MOST levels."""
    if depth > DEPTH_MOST:
        raise _Garbled(f"it nests deeper than {DEPTH_MOST} levels")
    if isinstance(value, str):
        return _one_line(value, forms)
    if isinstance(value, list):
        return [plain(item, depth + 1, forms) for item in value]
    if isinstance(value, dict):
        return {_one_line(key, forms): plain(item, depth + 1, forms) for key, item in value.items()}
    return value


def _parsed(lines: Sequence[str], until: float, forms: tuple[Secret, ...] = ()) -> tuple[object, ...]:
    """Each line parsed and made plain, each of forms struck from each string; _Garbled at the first that is not JSON,
    _Late where time.monotonic() passes until before a line."""
    parsed = []
    for line in lines:
        if time.monotonic() > until:
            raise _Late
        try:
            parsed.append(plain(loads(line), 0, forms))
        except RecursionError:
            raise _Garbled(f"it nests deeper than {DEPTH_MOST} levels") from None
        except ValueError as error:
            raise _Garbled(f"it sent a line that is not JSON ({error})") from None
    return tuple(parsed)


def _started(line: str) -> bool:
    """Whether line is the bootstrap's, the whole of it."""
    return line == bundle.STARTED


def _after_started(lines: Sequence[str]) -> Sequence[str] | None:
    """lines after the first that is the bootstrap's, what came before it dropped; None where none is."""
    for at, line in enumerate(lines):
        if _started(line):
            return lines[at + 1 :]
    return None


def _kept(lines: Sequence[str], forms: tuple[Secret, ...]) -> tuple[object, ...]:
    """What a verb out of its time printed after the bootstrap's line, parsed within KEPT_SECONDS: () where it never
    started, a line does not parse, or the time is over first."""
    after = _after_started(lines)
    if after is None:
        return ()
    try:
        return _parsed(after, time.monotonic() + KEPT_SECONDS, forms)
    except (_Garbled, _Late):
        return ()


def _struck(result: runner.Result, forms: tuple[Secret, ...], bound: int) -> runner.Result:
    """result with each of forms put as its mark wherever the machine said it back: in what it said, and where that
    comes within CUT_NEAR bytes of bound, Limits.said, an end of it that begins a form; in every line before it is
    parsed; and in why it was cut. result itself where no password is held."""
    if not forms:
        return result
    said = struck_all(result.said, forms)
    if len(result.said.encode("utf-8")) >= bound - CUT_NEAR:
        said = struck_end(said, forms)
    if isinstance(result, runner.Silent):
        return runner.Silent(said)
    lines = tuple(struck_all(line, forms) for line in result.lines)
    if isinstance(result, runner.Cut):
        return runner.Cut(struck_all(result.why, forms), lines, said)
    if isinstance(result, runner.TimedOut):
        return runner.TimedOut(lines, said)
    if isinstance(result, runner.Lost):
        return runner.Lost(said, lines)
    if isinstance(result, runner.Unreachable):
        return runner.Unreachable(said, lines)
    assert isinstance(result, runner.Done)
    return runner.Done(result.status, lines, said)


def command(
    python: str, become_exe: str | None, password: bool = False, installed: str | None = None, verb: str = ""
) -> list[str]:
    """The command line that runs the helper's script on a machine: python given the bootstrap, or the program
    installed at installed given verb, as root through become_exe in the C locale where it is given - -n, or with
    password -S -p '' after the shell's line that names sudo's process (NAMED) - and nothing else."""
    run = bundle.command(python, installed, verb)  # noqa: TID251
    if become_exe is None:
        return run
    if password:
        return [SH, "-c", NAMED, "sh", ENV, LOCALE, become_exe, "-S", "-p", "", "-H", *run]
    return [ENV, LOCALE, become_exe, "-n", "-H", *run]


def _wants_a_password(result: runner.Result) -> bool:
    """Whether sudo refused under -n for want of a password: no line of the bootstrap's, and sudo said so in its own
    words."""
    return (
        isinstance(result, runner.Done)
        and _after_started(result.lines) is None
        and any(WANTS_A_PASSWORD.fullmatch(line.strip()) for line in result.said.splitlines())
    )


def _outcome(
    result: runner.Result, limits: runner.Limits, sudo: bool, until: float, forms: tuple[Secret, ...] = ()
) -> Outcome:
    """What a run of the script came back as, its answer parsed until time.monotonic() passes until, forms, the
    password's where one is held, struck from every word of it."""
    result = _struck(result, forms, limits.said)
    said = _one_line(result.said, forms)
    if isinstance(result, runner.Unreachable):
        return NotAnswered(said or "it was not reached (exit 255)", reached=False)
    if isinstance(result, runner.Silent):
        return NotAnswered(f"it took the connection and said nothing for {limits.silent:g} s: timed out", reached=False)
    if isinstance(result, runner.Cut):
        return NotAnswered(_one_line(result.why, forms), reached=True)
    if isinstance(result, runner.TimedOut):
        return NotAnswered(f"it took longer than {limits.seconds:g} s", reached=True, lines=_kept(result.lines, forms))
    assert isinstance(result, runner.Done)
    after = _after_started(result.lines)
    if after is None:
        why = f"it did not answer as the helper does: no line of the bootstrap's (exit {result.status})"
        return NotRun(said or why, sudo=sudo)
    try:
        lines = _parsed(after, until, forms)
    except _Garbled as garbled:
        return NotAnswered(str(garbled), reached=True)
    except _Late:
        return NotAnswered(f"it took longer than {limits.seconds:g} s", reached=True)
    return below(result.status, lines) or Answer(result.status, lines, said)


def below(status: int, lines: tuple[object, ...]) -> NotRun | None:
    """The script's refusal of a Python older than bundle.FLOOR (bundle.FLOOR_REFUSAL) as a NotRun naming the floor,
    and the version it sent where that is VERSION_PARTS whole numbers, each under PART_MOST, below the floor; None
    for any other answer."""
    if status != bundle.BELOW or len(lines) != 1:
        return None
    (document,) = lines
    if not isinstance(document, dict) or set(document) != {bundle.BELOW_KEY}:
        return None
    floor = ".".join(map(str, bundle.FLOOR))
    sent = document[bundle.BELOW_KEY]
    if (
        isinstance(sent, list)
        and len(sent) == bundle.VERSION_PARTS
        and all(type(part) is int and 0 <= part < PART_MOST for part in sent)
        and tuple(sent) < bundle.FLOOR
    ):
        version = ".".join(map(str, sent))
        return NotRun(f"its Python is {version}, older than the helper's floor, Python {floor}", sudo=False)
    return NotRun(f"its Python is older than the helper's floor, Python {floor}", sudo=False)


@dataclasses.dataclass(frozen=True)
class _Heard:
    """What a second session said before its program ran: whether the line that says it runs came in time (let_in),
    whether sudo asked for the password again first (again), and the process sudo runs as, None where its shell's line
    (PROCESS_LINE) never came."""

    let_in: bool
    again: bool
    process: int | None


async def _let_in(held: runner.Held, wait: float, started: Callable[[str], bool]) -> _Heard:
    """What the second session said within wait seconds of the password's (_Heard): the line started takes, or sudo's
    asking again on its standard error, whichever came first. Each other line before them is a shell's at login, read
    and dropped, but the last that names sudo's process."""
    import asyncio

    lines, errors = held.lines(), held.errors()
    assert isinstance(lines, AsyncGenerator) and isinstance(errors, AsyncGenerator)
    until = time.monotonic() + wait
    named: list[int] = []
    came = asyncio.ensure_future(_came(lines, until, started, named))
    again = asyncio.ensure_future(_asked_again(errors))
    try:
        # test: tests/unit/test_aw_back_edges.py::test_no_back_edge_out_of_the_exception_table_skips_a_cleanup
        let_in, asked = await _first(came, again, until)
    finally:
        came.cancel()
        again.cancel()
        await asyncio.gather(came, again, return_exceptions=True)
        await lines.aclose()
        await errors.aclose()
    return _Heard(let_in, asked, named[-1] if named else None)


async def _first(came: asyncio.Future[bool], again: asyncio.Future[bool], until: float) -> tuple[bool, bool]:
    """Which of came and again said yes first, before until (time.monotonic's): (True, False), (False, True), or
    (False, False) where neither did."""
    import asyncio

    pending = {came, again}
    while pending and (left := until - time.monotonic()) > 0:
        done, pending = await asyncio.wait(pending, timeout=left, return_when=asyncio.FIRST_COMPLETED)
        said = {each for each in done if not each.cancelled() and each.exception() is None and each.result()}
        if said:
            return came in said, came not in said
    return False, False


async def _came(
    lines: AsyncGenerator[str], until: float, started: Callable[[str], bool], named: list[int] | None = None
) -> bool:
    """Whether a line of lines that started takes came before until (time.monotonic's), each before it dropped, and
    the last process a line before it names (PROCESS_LINE) kept in named, its one slot."""
    import asyncio

    while (left := until - time.monotonic()) > 0:
        line = await asyncio.wait_for(anext(lines), left)
        if started(line):
            return True
        if named is not None and (found := PROCESS_LINE.fullmatch(line)):
            named[:] = [int(found[1])]
    return False


async def _asked_again(errors: AsyncGenerator[str]) -> bool:
    """Whether sudo said on its standard error that it asks for the password again (asks_again), before its end."""
    async for line in errors:
        if asks_again(line):
            return True
    return False


async def _end_sudo(
    job: Job,
    target: runner.Target,
    process: int,
    env: Mapping[str, str],
    until: float,
    started: Callable[[Process], None] | None,
) -> bool:
    """process, the sudo that asked again, ended by SIGKILL from a connection of its own, as the account, within
    END_SECONDS and until (time.monotonic's): no signal it may catch, nor its input's end, which PAM counts again.
    Whether the kill ran and said it ended it (exit 0)."""
    seconds = min(END_SECONDS, until - time.monotonic())
    if seconds <= 0:
        return False
    limits = runner.Limits(seconds=seconds, silent=None)
    ended = await runner.run(job, target, ending(process), None, limits, env, started)
    return isinstance(ended, runner.Done) and ended.status == 0


@dataclasses.dataclass(frozen=True)
class _Session:
    """A second session's end: how the child ended, whether the password's line was sent (given), whether the line that
    says the program runs came in time (let_in) or sudo asked again first (again), whether _end_sudo ended it then
    (ended), and how long it was waited for."""

    result: runner.Result
    given: bool
    let_in: bool
    wait: float
    again: bool = False
    ended: bool = False


async def _session(
    job: Job,
    target: runner.Target,
    words: list[str],
    sent: runner.Input,
    password: Password,
    secret: Secret,
    limits: runner.Limits,
    until: float,
    env: Mapping[str, str],
    started: Callable[[Process], None] | None,
    runs: Callable[[str], bool],
    proves: bool = True,
) -> _Session:
    """The second session, held: words, sudo -S's, started; the password's line alone, then sent, only once a line runs
    takes says sudo ran the program with it, within the time to say anything and REFUSAL_GRACE before until, or sudo
    ended where it asked again first (_end_sudo); standard input closed, and its end read, all by until. password is
    marked taken once that line comes, where it proves sudo took it (proves)."""
    left = until - time.monotonic()
    admitted = await _admitted(job, target, words, password, secret, limits, until, env, started, runs, proves, left)
    held = admitted.held
    try:
        with contextlib.suppress(runner.Ended):
            if admitted.let_in:
                await held.feed(sent)
        await held.close()
        result = await held.result()
    finally:
        await held.end()
    return _Session(result, admitted.given, admitted.let_in, admitted.wait, admitted.again, admitted.ended)


@dataclasses.dataclass(frozen=True)
class _Admitted:
    """A second session before its program is sent anything: the session, still held, and what _Session says of it."""

    held: runner.Held
    given: bool
    let_in: bool
    wait: float
    again: bool
    ended: bool


async def _admitted(
    job: Job,
    target: runner.Target,
    words: list[str],
    password: Password,
    secret: Secret,
    limits: runner.Limits,
    until: float,
    env: Mapping[str, str],
    started: Callable[[Process], None] | None,
    runs: Callable[[str], bool],
    proves: bool,
    deadline: float | None,
) -> _Admitted:
    """_session's first part, its session left open (ended at deadline seconds, or by its caller where None): the
    password's line alone, then the line runs takes within the time to say anything and REFUSAL_GRACE before until, or
    sudo ended where it asked again first (_end_sudo)."""
    left = until - time.monotonic()
    wait = left - REFUSAL_GRACE if limits.silent is None else min(limits.silent, left - REFUSAL_GRACE)
    bounded = limits if deadline is None else dataclasses.replace(limits, seconds=left)
    held = await runner.hold(job, target, words, env, started, deadline, bounded)
    given = let_in = again = ended = False
    try:
        with contextlib.suppress(runner.Ended):
            await held.send(secret)
            given = True
            heard = await _let_in(held, wait, runs)
            let_in, again = heard.let_in, heard.again
            if let_in and proves:
                # sudo took it: calls side by side send it now, without waiting for this one's end.
                password._settled(True)
            elif again and heard.process is not None:
                ended = await _end_sudo(job, target, heard.process, env, until - REFUSAL_GRACE, started)
    except BaseException:
        await held.end()
        raise
    return _Admitted(held, given, let_in, wait, again, ended)


async def _with_password(
    job: Job,
    target: runner.Target,
    words: list[str],
    sent: bytes,
    password: Password,
    secret: Secret,
    limits: runner.Limits,
    until: float,
    env: Mapping[str, str],
    started: Callable[[Process], None] | None,
) -> Outcome:
    """The second session (_session), the bootstrap's line the one that says sudo ran the program, sent the script and
    the verb's input. password is refused where it was sent and that line never came, however the session ended: its
    outcome then says so, once."""
    session = await _session(job, target, words, sent, password, secret, limits, until, env, started, _started)
    return _decided(session, password, limits, until)


def _decided(session: _Session, password: Password, limits: runner.Limits, until: float) -> Outcome:
    """A second session's outcome, sent the script: password refused where it was sent and the line that says the
    program runs never came, however the session ended, its outcome then saying so, once; taken otherwise."""
    result = session.result
    outcome = _outcome(result, limits, True, until, password.forms())
    if not session.given:
        return outcome
    assert not isinstance(result, runner.Silent)
    if not (session.let_in or _after_started(result.lines) is not None):
        password._settled(False)
        if session.again:
            forms = password.forms()
            said = _struck(result, forms, limits.said).said
            return NotRun(not_taken(said, forms, again=True, ended=session.ended), sudo=True)
        if isinstance(outcome, NotRun):
            return NotRun(f"{outcome.said} - {NOT_TAKEN}" if outcome.said else NOT_TAKEN, sudo=True)
        assert isinstance(outcome, NotAnswered)
        return NotAnswered(f"{outcome.why} - {NOT_TAKEN}", outcome.reached, outcome.lines)
    password._settled(True)
    if not session.let_in and isinstance(result, runner.Done):
        return NotAnswered(
            f"sudo took longer than {session.wait:g} s to run the program with the password: nothing was sent to it",
            reached=True,
        )
    return outcome


def unusable(result: runner.Result, digest: str) -> str:
    """Why READ_INSTALLED's result says the installed program is not one to run, "" where it is: this release's
    (digest), a file root alone may write in folders root alone may write, up to /."""
    if not isinstance(result, runner.Done) or result.status != 0 or len(result.lines) != 1:
        return "could not be read"
    found = result.lines[0].strip()
    if found == "missing":
        return "is not there"
    if found == "not held":
        return "is not a file root alone may change, in a folder root alone may change"
    if not DIGEST.fullmatch(found):
        return "could not be read"
    return "" if found == digest else "is not this release's"


class Installed:
    """The helper configure installs on a machine (bundle.installed), at path, owned by owner and digest's: whether to
    run it read once a run on each machine (usable), and the sent form taken where it is not, said by an event."""

    def __init__(self, path: str = bundle.INSTALLED, digest: str | None = None, owner: int = 0) -> None:
        self.path = path
        self.digest = bundle.installed_digest() if digest is None else digest
        self.owner = owner
        self._found: dict[tuple[str | None, str], bool | asyncio.Task[bool]] = {}

    async def usable(
        self,
        job: Job,
        target: runner.Target,
        env: Mapping[str, str],
        python: str,
        limits: runner.Limits,
        started: Callable[[Process], None] | None,
    ) -> bool:
        """Whether target's installed program is the one to run, read on the first call of the run for target."""
        import asyncio

        key = (target.identity, target.address)
        held = self._found.get(key)
        if isinstance(held, bool):
            return held
        loop = asyncio.get_running_loop()
        if held is None or held.get_loop() is not loop:
            held = self._found[key] = loop.create_task(self._read(job, target, env, python, limits, started))
        found = self._found[key] = await asyncio.shield(held)
        return found

    async def _read(
        self,
        job: Job,
        target: runner.Target,
        env: Mapping[str, str],
        python: str,
        limits: runner.Limits,
        started: Callable[[Process], None] | None,
    ) -> bool:
        argv = [python, "-I", "-B", "-c", READ_INSTALLED, self.path, str(self.owner)]
        why = unusable(await runner.run(job, target, argv, None, limits, env, started), self.digest)
        if why:
            said = f"the helper installed at {self.path} {why}: it is sent on standard input"
            job.emit("step", target.identity, said, helper="sent")
        return not why


async def helper(
    job: Job,
    target: runner.Target,
    verb: str,
    words: Sequence[str] = (),
    *,
    asked: object = None,
    stdin: bytes = b"",
    as_root: bool = True,
    password: Password | None = None,
    limits: runner.Limits = runner.LIMITS,
    env: Mapping[str, str],
    python: str = bundle.PYTHON,
    become_exe: str = SUDO,
    started: Callable[[Process], None] | None = None,
    installed: Installed | None = None,
    person: str = "",
) -> Outcome:
    """verb run with its words on target by the helper's script under limits, as root unless as_root is false, then as
    person where given (person_command, card L46s): asked, what the verb is given, inside the script; stdin after it.
    password, the run's, is sent once at most where sudo -n refused for want of one; started(process) for each ssh;
    installed, the run's, the installed program run where usable. Refused (runner's) where a value is not one the call
    takes, before anything starts."""
    if isinstance(stdin, Secret) or not isinstance(stdin, bytes):
        raise runner.Refused(
            "a verb's standard input is bytes, never a Secret: a secret goes on the standard input of the one plain"
            " command that takes it"
        )
    if not isinstance(verb, str) or isinstance(words, (str, bytes)) or not isinstance(words, Sequence):
        raise runner.Refused("a helper verb is a word, and its words a list of them")
    if not isinstance(as_root, bool):
        raise runner.Refused("whether a verb runs as root is True or False")
    if not isinstance(person, str) or (person and as_root):
        raise runner.Refused("a verb runs as another account by its name, never as root as well")
    if not isinstance(limits, runner.Limits):
        raise runner.Refused("limits is a Limits")
    if password is not None and not isinstance(password, Password):
        raise runner.Refused("a sudo password is the run's Password (remote.Password), made once for the run")
    if installed is not None and not isinstance(installed, Installed):
        raise runner.Refused("an installed helper is the run's Installed (remote.Installed), made once for the run")
    if limits.lines is None:
        limits = dataclasses.replace(limits, lines=LINES)
    try:
        script = bundle.script([verb, *words], {} if asked is None else asked).encode("utf-8")  # noqa: TID251
    except ValueError as error:
        raise runner.Refused(str(error)) from None
    become = become_exe if as_root else None
    until = time.monotonic() + limits.seconds
    path, given = None, limits
    if installed is not None and verb in bundle.VERBS:
        if await installed.usable(job, target, env, python, limits, started):
            path = installed.path
            script = bundle.entry(words, {} if asked is None else asked).encode("utf-8")  # noqa: TID251
        if (left := until - time.monotonic()) <= 0:
            return NotAnswered(f"it took longer than {limits.seconds:g} s", reached=True)
        given = dataclasses.replace(limits, seconds=left)
    run = command(python, become, installed=path, verb=verb)
    run = person_command(run, person, become_exe) if person else run
    first = await runner.run(job, target, run, [script, stdin], given, env, started)
    outcome = _outcome(first, limits, as_root, until, () if password is None else password.forms())
    wants = as_root and _wants_a_password(first)
    if wants and isinstance(outcome, NotRun):
        outcome = dataclasses.replace(outcome, asked=True)
    if not (wants and password is not None):
        return outcome
    if password.secret() is None:
        return outcome
    late = NotAnswered(f"it took longer than {limits.seconds:g} s", reached=True)
    try:
        first_send = await password._turn(until)
    except TimeoutError:
        return late
    try:
        # Refused by a call side by side while this one waited; and none sent with too little time for sudo to say.
        secret = password.secret()
        if first_send is None or secret is None:
            return outcome
        if until - time.monotonic() <= REFUSAL_GRACE:
            return late
        second = command(python, become, password=True, installed=path, verb=verb)
        return await _with_password(job, target, second, script + stdin, password, secret, limits, until, env, started)
    finally:
        if first_send:
            password._settled(None)


async def held(
    job: Job,
    target: runner.Target,
    verb: str,
    *,
    asked: object,
    password: Password | None,
    env: Mapping[str, str],
    seconds: float,
    python: str = bundle.PYTHON,
    become_exe: str = SUDO,
    started: Callable[[Process], None] | None = None,
) -> runner.Held | Outcome:
    """verb run as root on target by the helper's script over a session of its own and held, its standard input open
    after the script for the caller's lines (card L20a): returned once the bootstrap's line came within seconds, under
    sudo -n, or where that is refused for want of a password and password gives one, a second session sent it once by
    helper's _admitted, sudo ended where it asks again. The Outcome where it never ran. Refused (runner's) where asked
    is not JSON. Each session ended wherever none is returned, cancelled too."""
    try:
        script = bundle.script([verb], asked).encode("utf-8")  # noqa: TID251
    except ValueError as error:
        raise runner.Refused(str(error)) from None
    limits = runner.Limits(seconds=seconds, silent=None, lines=LINES)
    until = time.monotonic() + seconds
    first = await runner.hold(job, target, command(python, become_exe, verb=verb), env, started, None, limits)
    try:
        if await _begun(first, script, until):
            return first
        result = await _result(first, until)
    except BaseException:
        await first.end()
        raise
    forms = () if password is None else password.forms()
    if not (_wants_a_password(result) and password is not None and password.secret() is not None):
        outcome = _outcome(result, limits, True, until, forms)
        wants = _wants_a_password(result) and isinstance(outcome, NotRun)
        return dataclasses.replace(outcome, asked=True) if wants else outcome
    try:
        first_send = await password._turn(until)
    except TimeoutError:
        return NotAnswered(f"it took longer than {seconds:g} s", reached=True)
    try:
        secret = password.secret()
        if first_send is None or secret is None:
            return _outcome(result, limits, True, until, forms)
        if until - time.monotonic() <= REFUSAL_GRACE:
            return NotAnswered(f"it took longer than {seconds:g} s", reached=True)
        words = command(python, become_exe, password=True, verb=verb)
        admitted = await _admitted(
            job, target, words, password, secret, limits, until, env, started, _started, True, None
        )
        second = admitted.held
        try:
            if admitted.let_in:
                with contextlib.suppress(runner.Ended):
                    await second.write(script)
                    return second
            ended = await _result(second, until)
        except BaseException:
            await second.end()
            raise
        await second.end()
        session = _Session(ended, admitted.given, admitted.let_in, admitted.wait, admitted.again, admitted.ended)
        return _decided(session, password, limits, until)
    finally:
        if first_send:
            password._settled(None)


async def _begun(session: runner.Held, script: bytes, until: float) -> bool:
    """Whether session, sent script, said the bootstrap's line before until (time.monotonic's), each line before it a
    shell's at login, dropped."""
    lines = session.lines()
    assert isinstance(lines, AsyncGenerator)
    try:
        await session.write(script)
        return await _came(lines, until, _started)
    except (runner.Ended, StopAsyncIteration, TimeoutError):
        return False
    finally:
        await lines.aclose()


async def _result(session: runner.Held, until: float) -> runner.Result:
    """How session ended, its input closed: by itself before until (time.monotonic's), or ended then."""
    import asyncio

    await session.close()
    try:
        return await asyncio.wait_for(session.result(), max(until - time.monotonic(), 0.0))
    except TimeoutError:
        await session.end()
        return await session.result()


def root_command(command: Sequence[str], become_exe: str = SUDO, word: str | None = None) -> list[str]:
    """command as root through become_exe by its path, in the C locale: under -n; or, with word, under -S -p '' after
    the shell's line that names sudo's process (NAMED), the shell by its path saying RAN, then running it in its place
    only where the line it reads is word (_handshake)."""
    if word is not None:
        sudo = [ENV, LOCALE, become_exe, "-S", "-p", "", "-H", "--"]
        return [SH, "-c", NAMED, "sh", *sudo, SH, "-c", _handshake(word), "sh", *command]
    return [ENV, LOCALE, become_exe, "-n", "-H", "--", *command]


def person_command(command: Sequence[str], person: str, become_exe: str = SUDO) -> list[str]:
    """command as person, another account, through become_exe by its path, under -n with person's home: a controller's
    reach of vm_user's steps from a VM's automation account (control/job/reach.py)."""
    return [become_exe, "-n", "-u", person, "-H", "--", *command]


def _handshake(word: str) -> str:
    """The shell's script: RAN, then one line read, and the command run in its place, GO first, only where it is word;
    HELD and exit 1 where it is not, or ends."""
    if not word.isalnum() or not word.isascii():
        raise runner.Refused("the shell's word is letters and digits")
    ran = f"echo '{RAN}' && IFS= read -r go && [ \"$go\" = '{word}' ] && echo '{GO}' && exec \"$@\""
    return f"{ran}; echo '{HELD}'; exit 1"


def _ran(line: str) -> bool:
    return line == RAN


async def run_as_root(
    job: Job,
    target: runner.Target,
    command: Sequence[str],
    stdin: runner.Input,
    limits: runner.Limits,
    env: Mapping[str, str],
    *,
    password: Password | None,
    become_exe: str = SUDO,
) -> runner.Result | NotRun:
    """command run once on target as root, under limits, stdin its own input: sudo -n first, and where that is refused
    for want of a password and password gives one, a second session, as helper's, sent a word once the shell says RAN,
    then stdin (_handshake). NotRun where sudo did not run the shell (sudo true), or the shell ran nothing (false);
    every form of the password struck from what comes back, the lines up to GO dropped."""
    until = time.monotonic() + limits.seconds
    first = await runner.run(job, target, root_command(command, become_exe), stdin, limits, env)
    forms = () if password is None else password.forms()
    wants = (
        isinstance(first, runner.Done)
        and first.status != 0
        and any(WANTS_A_PASSWORD.fullmatch(line.strip()) for line in first.said.splitlines())
    )
    if not wants:
        return _struck(first, forms, limits.said)
    refusal = NotRun(_one_line(first.said, forms), sudo=True, asked=True)
    if password is None or password.secret() is None:
        return refusal
    try:
        first_send = await password._turn(until)
    except TimeoutError:
        return runner.TimedOut((), "")
    try:
        secret = password.secret()
        if first_send is None or secret is None:
            return refusal
        if until - time.monotonic() <= REFUSAL_GRACE:
            return runner.TimedOut((), "")
        word = secrets.token_hex(16)
        sent: list[bytes | str | Secret] = [f"{word}\n"]
        if isinstance(stdin, (list, tuple)):
            sent.extend(stdin)
        elif isinstance(stdin, (bytes, str, Secret)):
            sent.append(stdin)
        words = root_command(command, become_exe, word)
        session = await _session(job, target, words, sent, password, secret, limits, until, env, None, _ran, False)
        return _handed(session, _struck(session.result, password.forms(), limits.said), password)
    finally:
        if first_send:
            password._settled(None)


def _handed(session: _Session, result: runner.Result, password: Password) -> runner.Result | NotRun:
    """run_as_root's second session told, by its lines before the strike: password refused where it was sent and RAN
    never came, taken where GO came after RAN; NotRun where the shell ran nothing; result, the struck one, its lines
    after GO, or after RAN where neither GO nor HELD came before the call ended."""
    lines, kept = tuple(getattr(session.result, "lines", ())), tuple(getattr(result, "lines", ()))
    if session.given and not (session.let_in or RAN in lines):
        password._settled(False)
        said = not_taken(getattr(result, "said", ""), password.forms(), session.again, session.ended)
        return NotRun(said, sudo=True)
    if RAN not in lines:
        return result
    assert not isinstance(result, runner.Silent)
    at = lines.index(RAN) + 1
    if lines[at : at + 1] == (GO,):
        password._settled(True)
        return dataclasses.replace(result, lines=kept[at + 1 :])
    if lines[at : at + 1] == (HELD,) or isinstance(result, runner.Done):
        return NotRun(ASKED_NONE if session.let_in else LATE.format(math.floor(session.wait)), sudo=False)
    return dataclasses.replace(result, lines=kept[at:])
