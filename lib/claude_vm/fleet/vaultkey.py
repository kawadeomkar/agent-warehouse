"""The vault's key (§16.9): `make_key` writes one, `O_EXCL` at 0600; `open` finds it in one
order, the override's file, the person's command (`vault_key_command`, ended with all it started at its limit, a stop or
a signal) or the key file, and gives it back once it opens the vault, else one sentence that never says it; `rotate`
seals the vault to a new key in the fleet's own key file, which `open` finishes where a rotation was cut short; nothing
is looked for or made before `undumpable`."""

from __future__ import annotations

import contextlib
import os
import re
import stat
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from claude_vm.fleet import files, paths, record, sealed, secrets
from claude_vm.schema.printer import quoted, said
from claude_vm.schema.words import PLACEHOLDER, Line
from claude_vm.secret import Secret
from claude_vm.text import one_line, plain_text

if TYPE_CHECKING:
    import subprocess

# The one override: the path of a file that holds the key, for a script and for the agents' server, which `aw mcp
# --vault-key-file` records at registration and hands each run as this variable.
VARIABLE = "AGENT_WAREHOUSE_VAULT_KEY_FILE"
# The places, in their order: the variable's file, the person's command, the key file.
OVERRIDE, COMMAND, FILE = "variable", "command", "file"
# The most of a key's file that is read: an age key is one line of 74 characters.
MOST = 1024
# What of a key file's mode opens it to another account: any bit of the group's or others', to read, to write or to
# run, as ssh refuses a private key (its 077). A file with any is refused before anything of it is read: one who could
# read it has every secret, and one who could write it could put a key of theirs in its place.
OPEN_TO_OTHERS = 0o077
PR_SET_DUMPABLE = 4
KEY_COMMAND_LIMIT = 30.0
KEY_COMMAND_LIMIT_AT_A_TERMINAL = 120.0
STEP = 0.05
LAST_LINE = 200
NEW, OLD = ".new", ".old"
NAMED = "the command vault_key_command names"
WHERE_ASKED = (
    "where it asked, a dialog may wait on the screen after it has ended, and in a session with no screen of its own,"
    " as over SSH, a keychain is often locked for that session"
)
RESET = Line("settings", {"name": "vault_key_command", "reset": True})
ROTATE_VARIABLE = (
    "error: {variable} names the file the vault's key is read from here, and a key named there is not changed from"
    " here: unset it for {rotate}; nothing was changed"
)
ROTATE_COMMAND = (
    "error: the vault's key comes from the command vault_key_command names, and is yours to change where that command"
    " reads it: put the key it prints in {file} (vault_key_file) and run {reset} to take the command out, then"
    " {rotate} makes a new key there, which you put where your command reads it; nothing was changed"
)
ROTATE_OLD = (
    "error: {old} is there already, the old key an earlier {rotate} kept: move it away, or delete it once no vault"
    " opens with it, then run {rotate} again; nothing was changed"
)
ROTATE_SHARED = (
    "error: the fleet at {home} opens its vault with the key file {file} too, so {rotate} would leave that vault"
    " unopened: give one of the two fleets a key file of its own, the key copied there with chmod 600 and named in its"
    " vault_key_file, then run {rotate} again; nothing was changed"
)
ROTATE_NEWER = (
    "error: the fleet at {home} keeps {what} in a format newer than this program reads, so whether its vault opens"
    " with this key file too cannot be seen, and nothing was changed: {way}"
)
ROTATE_NEW = (
    "error: {new} is there already, a new key an earlier {rotate} left, and another fleet's vault may open with it"
    " alone: move it away, keep it while any vault opens with it, then run {rotate} again; nothing was changed"
)
ROTATE_OVERTAKEN = "{refusal}; nothing was sealed, and the key file {file} is as it was"
KEPT_OLD = (
    "the old key, kept in {old}, opens the vault no more, so keep a copy of the new one where you kept the old, and"
    " delete the old once no other vault opens with it"
)
OLD_OPENS = (
    "error: {whose} does not open {vault}, and {old} does, the old key an earlier {rotate} kept beside the key file"
    " this fleet shares with another: copy it to a key file of this fleet's own, chmod 600, and name that file in"
    " vault_key_file; nothing else is tried"
)
RESEALED_NEW = (
    "error: {rotate} was cut short ({why}) once the vault was sealed to its new key, which is in {new}: the next run"
    f" that opens the vault moves it to {{file}}; {KEPT_OLD}"
)
RESEALED = (
    "error: {rotate} was cut short ({why}) once the vault was sealed to its new key, which is in {file}:"
    f" {KEPT_OLD}"
)
NO_CORE = (
    "error: this process could not be kept from writing its memory to a core file ({why}), so the vault's key is not"
    " opened in it: nothing was read or made"
)
STOPPED_AT = (
    f"error: {NAMED} was stopped at the terminal (a Ctrl-Z), so it was ended with everything it started and the"
    " terminal given back: nothing else is tried"
)
WITH_NUL = f"error: {NAMED} has a word that holds a NUL byte, which no command can be given: nothing was run"
ENDED_AT = (
    f"error: {NAMED} was ended with everything it started, at {{signal}} sent to this process: nothing else is tried"
)
KEY_RUN = re.compile(secrets.KEY_DATA + "{32}", re.IGNORECASE)
EXITED, STOPPED = "exited", "stopped"

type Aside = Callable[[], contextlib.AbstractContextManager[object]]


# The key cannot be found, read or used: one sentence, never the key. One class with the vault's own refusals.
Refused = sealed.Refused


class Misplaced(Refused):
    """A key file named inside a folder the key is never kept in: nothing is read there."""


class NoKey(Refused):
    """No place exists that could give the key: the sentence says what would."""


class Failed(Refused):
    """The place that exists could not give a key: said in its own words, made one line. Nothing else is tried."""


class WrongKey(Refused):
    """The place answered, and what it gave does not open this vault. Nothing else is tried."""


class NoVaultYet(Refused):
    """The fleet has no vault yet, and the place that exists is the variable's file or a command, not the key file: a
    new fleet's vault is sealed to the key in its own key file alone, so nothing is read or run."""


class Resealed(Refused):
    """A rotation cut short once the vault was sealed to its new key: the sentence says where that key is; interrupted,
    whether a Ctrl-C cut it."""

    def __init__(self, sentence: str, *, interrupted: bool) -> None:
        super().__init__(sentence)
        self.interrupted = interrupted


class _Ended(BaseException):
    """A SIGTERM, SIGHUP or SIGQUIT came to this process while the key's command ran (_Outside)."""

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


@dataclass(frozen=True)
class Source:
    """The first place that exists: `place` is OVERRIDE, COMMAND or FILE; `path` the file read, for OVERRIDE and FILE;
    `words` the command, for COMMAND; `default` whether the file is the home's own key file, not one a person named."""

    place: str
    path: Path | None = None
    words: tuple[str, ...] = ()
    default: bool = False

    def said(self) -> str:
        """The place as a sentence names it: the file by its path, the command never by its words."""
        if self.place == COMMAND:
            return "the command vault_key_command names"
        shown = _shown(self.path)
        if self.place == OVERRIDE:
            return f"{shown}, the file {VARIABLE} names"
        return f"the key file {shown}" if self.default else f"{shown}, the file vault_key_file names"


def _shown(path: str | os.PathLike[str] | None) -> str:
    return plain_text(str(path))


def _words(error: OSError) -> str:
    """What the system said of a failure, made one line: its own words, never the path, which the sentence names."""
    return one_line(error.strerror or type(error).__name__)


def _absolute(given: str | os.PathLike[str], environ: Mapping[str, str], named: str) -> Path:
    """given as an absolute path, ~ or ~/ at its start the user's home. A value still relative is refused naming
    named, and never said: a key pasted where its file's path goes would be on the screen."""
    text = os.fspath(given)
    if not isinstance(text, str):
        raise TypeError(f"{named} is a path, not {type(text).__name__}")
    if text == "~" or text.startswith("~/"):
        try:
            text = str(paths.user_home(environ)) + text[1:]
        except paths.Refused as error:
            raise Failed(f"error: {named} starts with ~, and the home it names is not known here ({error})") from None
    if not os.path.isabs(text):
        raise Failed(
            f"error: {named} is not an absolute path: name the file that holds the vault's key from / or from ~,"
            " and the value given is not said"
        )
    return Path(os.path.normpath(text))


def _apart(where: paths.Home) -> list[tuple[Path, str]]:
    """The folders a key file is never in, each with why: the fleet's folder, the state folder, and the home itself
    where its own key is kept outside it (the installed program's config folder)."""
    folders = [
        (paths.fleet_dir(where), "the fleet's folder, which is copied to another computer"),
        (paths.state(where), "the state folder, which a cleanup may remove"),
    ]
    if not paths.inside(paths.key_file(where), where.root):
        folders.append((where.root, "the installed program's config folder, which people publish"))
    return folders


def _held(where: paths.Home, path: Path, named: str) -> Path:
    """path, held to lie in none of the folders a key file is never in; Misplaced, by name, where it does. Decided by
    paths.inside, so a link or a disk that ignores case spells no folder past it."""
    for folder, why in _apart(where):
        if paths.inside(path, folder):
            raise Misplaced(
                f"error: {named} is {_shown(path)}, inside {_shown(folder)}, {why}: the vault's key is kept apart from"
                " it, so nothing is read there; name a file outside it"
            )
    return path


def place(
    where: paths.Home, key_file: str | os.PathLike[str] | None, *, environ: Mapping[str, str] | None = None
) -> Path:
    """The file vault_key_file names for the fleet at where: its value as the caller resolved it, `""` (or None) the
    home's own key file, `paths.key_file`; held to lie in no folder a key file is never in (Misplaced)."""
    env = os.environ if environ is None else environ
    if key_file is None or os.fspath(key_file) == "":
        return paths.key_file(where)
    return _held(where, _absolute(key_file, env, "vault_key_file"), "vault_key_file")


def taken_out(
    where: paths.Home,
    key_file: str | os.PathLike[str] | None,
    key_command: Sequence[str],
    *,
    environ: Mapping[str, str] | None = None,
) -> bool:
    """The vault's key for where taken out once the fleet's vault is gone from this computer (card L19c), where no
    key_file names it and no key_command gives it, so it lies at the home's own place: whether it was so, and so taken
    out."""
    found = place(where, key_file, environ=environ)
    if key_command or key_file or found != paths.key_file(where):
        return False
    found.unlink(missing_ok=True)
    return True


def source(
    where: paths.Home,
    *,
    key_file: str | os.PathLike[str] | None,
    key_command: Sequence[str],
    environ: Mapping[str, str] | None = None,
) -> Source | None:
    """The first place that exists, in the one order: the variable's file where the variable is set, the command where
    vault_key_command names one, the file vault_key_file names where anything is there; None where none does. A place
    named in a folder the key is never kept in is refused (Misplaced), and a value that is no path (Failed).
    ANSIBLE_VAULT_PASSWORD_FILE is never read."""
    env = os.environ if environ is None else environ
    given = env.get(VARIABLE, "")
    if given:
        return Source(OVERRIDE, _held(where, _absolute(given, env, VARIABLE), VARIABLE))
    if isinstance(key_command, str) or not all(isinstance(word, str) for word in key_command):
        raise TypeError("vault_key_command is a list of words")
    if key_command:
        return Source(COMMAND, words=tuple(key_command))
    found = place(where, key_file, environ=env)
    if not os.path.lexists(found):
        return None
    return Source(FILE, found, default=found == paths.key_file(where))


def _open_to_others(found: Source, mode: int) -> str:
    """The sentence for a key file open to another account: its mode, and the chmod that makes it this account's alone,
    as ssh says of a private key it refuses."""
    assert found.path is not None
    return (
        f"error: {found.said()} is open to other accounts (its mode is {mode:04o}), and the vault's key is read only"
        " from a file you alone can read or change, as ssh reads a private key: chmod 600"
        f" {quoted(_shown(found.path))}; nothing else is tried"
    )


def undumpable() -> None:
    """This process kept from dumping core from here on: RLIMIT_CORE none, soft and hard, and on Linux PR_SET_DUMPABLE
    0. Failed, saying why, where either cannot be set."""
    import resource
    import sys

    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (OSError, ValueError) as error:
        raise Failed(NO_CORE.format(why=one_line(str(error)))) from None
    if sys.platform.startswith("linux"):
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        prctl: Callable[..., int] = libc.prctl
        if prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
            raise Failed(NO_CORE.format(why=os.strerror(ctypes.get_errno())))


def _held_file(found: Source, status: os.stat_result) -> None:
    """Failed where the file of found, as status reads it, is no file or is open to another account."""
    if not stat.S_ISREG(status.st_mode):
        raise Failed(f"error: {found.said()} is not a file: nothing else is tried")
    if status.st_mode & OPEN_TO_OTHERS:
        raise Failed(_open_to_others(found, stat.S_IMODE(status.st_mode)))


def usable(
    where: paths.Home,
    *,
    key_file: str | os.PathLike[str],
    key_command: Sequence[str],
    environ: Mapping[str, str] | None = None,
) -> None:
    """The key's place held as `open` holds it, with nothing of it read or run: NoKey where none exists, Misplaced, and
    Failed where its file cannot be looked at, is no file or is open to another account; a command passes."""
    env = os.environ if environ is None else environ
    found = source(where, key_file=key_file, key_command=key_command, environ=env)
    if found is None:
        raise NoKey(_nothing(where, place(where, key_file, environ=env)))
    if found.path is None:
        return
    try:
        status = os.stat(found.path)
    except OSError as error:
        raise Failed(f"error: {found.said()} cannot be read ({_words(error)}): nothing else is tried") from None
    _held_file(found, status)


def _read(found: Source) -> bytes:
    """What the file of found holds, at most MOST and a byte: Failed, in the system's words, where it cannot be read or
    is no file, and before anything of it is read where it is open to another account (OPEN_TO_OTHERS). Opened to
    read and never run, whatever its owner's run bit, and without waiting on a pipe."""
    assert found.path is not None
    try:
        handle = os.open(found.path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as error:
        raise Failed(f"error: {found.said()} cannot be read ({_words(error)}): nothing else is tried") from None
    try:
        _held_file(found, os.fstat(handle))
        data = b""
        while len(data) <= MOST:
            more = os.read(handle, MOST + 1 - len(data))
            if not more:
                break
            data += more
        return data
    except OSError as error:
        raise Failed(f"error: {found.said()} cannot be read ({_words(error)}): nothing else is tried") from None
    finally:
        os.close(handle)


def _is_age_key(text: str) -> bool:
    pyrage = sealed.age()
    try:
        pyrage.x25519.Identity.from_str(text)
    except pyrage.IdentityError:
        return False
    return True


def _key(found: Source, data: bytes) -> Secret:
    """The key data holds, white space at its ends aside; WrongKey, never saying what data holds, where it is none."""
    try:
        text = data.decode("ascii").strip(" \t\r\n") if len(data) <= MOST else ""
    except UnicodeDecodeError:
        text = ""
    if not text or not _is_age_key(text):
        raise WrongKey(
            f"error: {found.said()} holds no age key, so it does not open the fleet's vault: the file holds the key"
            " alone, one line that starts AGE-SECRET-KEY-1; nothing else is tried"
        )
    return Secret(text)


def _ended(status: int) -> str:
    """How a command ended, as a sentence says it: its exit, or the signal that ended it by its name."""
    if status >= 0:
        return f"exit {status}"
    import signal

    try:
        return f"ended by {signal.Signals(-status).name}"
    except ValueError:
        return f"ended by signal {-status}"


def _holds_a_key(text: str) -> bool:
    """Whether text, as written or made plain, its line breaks taken out, holds an age key's start (KEY_START, in any
    case) or a run of its data's alphabet as long as KEY_RUN's, so that a key split over lines or cut by an escape is
    seen and a keyring's own words are not."""
    texts = (text.replace("\n", ""), plain_text(text).replace("\n", ""))
    return any(secrets.KEY_START in each.upper() or KEY_RUN.search(each) is not None for each in texts)


def _last(err: bytes) -> str | None:
    """The last line a command said on its standard error, made plain and one line, at most LAST_LINE characters; None
    where what was kept of it holds an age key (_holds_a_key), split over lines as it may be."""
    text = err.decode(errors="replace")
    if _holds_a_key(text):
        return None
    lines = [line for line in text.splitlines() if line.strip()]
    return one_line(plain_text(lines[-1]), limit=LAST_LINE) if lines else ""


def _failed(status: int, err: bytes | None) -> str:
    """The sentence for a command that ended without a key: in its own last line where it said one with no terminal,
    withheld where what it said holds a key (_last); as a keyring's command that says nothing where it said
    nothing; its words above it at a terminal."""
    if err is None:
        return (
            f"error: {NAMED} failed ({_ended(status)}), and anything it said is above ({WHERE_ASKED}): nothing else is"
            " tried"
        )
    last = _last(err)
    if last is None:
        return (
            f"error: {NAMED} failed ({_ended(status)}), and what it said on its standard error held what may be part of"
            " a key, so it is withheld: nothing else is tried"
        )
    if last:
        return f"error: {NAMED} failed ({_ended(status)}: {last}): nothing else is tried"
    if status < 0:
        return f"error: {NAMED} failed ({_ended(status)}): nothing else is tried"
    return (
        f"error: {NAMED} printed no key and ended with {_ended(status)}, saying nothing, as a keyring's command does"
        f" for an item it does not hold or a keyring locked with nobody to unlock it ({WHERE_ASKED}): nothing else is"
        " tried"
    )


def _gave_no_key(limit: float) -> str:
    return (
        f"error: {NAMED} gave no key within {limit:g} s, and was ended with everything it started: a command that waits"
        f" for a person has nobody to answer it here ({WHERE_ASKED}), and the key file vault_key_file names opens the"
        " vault with nobody there; nothing else is tried"
    )


def _drained(fd: int) -> bytes:
    """What fd holds now, read without waiting, up to its end or what is not written yet."""
    import select

    got = b""
    while len(got) <= MOST * 4 and select.select([fd], [], [], 0)[0]:
        more = os.read(fd, 4096)
        if not more:
            break
        got += more
    return got


def _at_defaults() -> None:
    """In the command, before its exec: a Ctrl-C's, a hangup's, a stop's and the terminal's own signals at their
    defaults and none blocked, whatever this process ignored or held; signal.signal and pthread_sigmask alone, as
    runs/children.py's are."""
    import signal

    for number in (
        signal.SIGINT,
        signal.SIGQUIT,
        signal.SIGTERM,
        signal.SIGHUP,
        signal.SIGTSTP,
        signal.SIGTTIN,
        signal.SIGTTOU,
    ):
        with contextlib.suppress(OSError, ValueError):
            signal.signal(number, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_SETMASK, ())


def _state(pid: int, stops: bool) -> str | None:
    """EXITED once the child pid has ended, left unreaped, so that its pid still names its group until it is waited
    for; with stops, STOPPED once a signal has stopped it (a Ctrl-Z at the terminal); None while it runs."""
    flags = os.WEXITED | os.WNOHANG | os.WNOWAIT | (os.WSTOPPED if stops else 0)
    found = os.waitid(os.P_PID, pid, flags)
    if found is None:
        return None
    return STOPPED if found.si_code == os.CLD_STOPPED else EXITED


class _Outside:
    """SIGTERM, SIGHUP and SIGQUIT, in the main thread while the key's command runs: raised as _Ended once armed, noted
    before; at the end each handler put back and the first that came raised again by it. Nothing off the main thread,
    whose run ends the command itself (runs/attached.py), and nothing for a signal ignored on the way in."""

    def __init__(self) -> None:
        self.came: list[int] = []
        self.armed = False
        self._swapped: dict[int, Any] = {}

    def __enter__(self) -> _Outside:
        import signal
        import threading

        main = threading.current_thread() is threading.main_thread()
        outside = (signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT) if main else ()
        for signum in [each for each in outside if signal.getsignal(each) not in (None, signal.SIG_IGN)]:
            self._swapped[signum] = signal.getsignal(signum)
            signal.signal(signum, self._noted)
        return self

    def _noted(self, signum: int, _frame: object) -> None:
        self.came.append(signum)
        if self.armed:
            self.armed = False
            raise _Ended(signum)

    def arm(self) -> None:
        """From here a signal that comes is raised, and one that came already is raised now."""
        if self.came:
            raise _Ended(self.came[0])
        self.armed = True

    def __exit__(self, kind: object, error: BaseException | None, trace: object) -> None:
        import signal

        self.armed = False
        while self._swapped:
            signum, handler = self._swapped.popitem()
            signal.signal(signum, handler)
        if self.came:
            signal.raise_signal(self.came[0])
        if isinstance(error, _Ended):
            raise Failed(ENDED_AT.format(signal=signal.Signals(error.signum).name)) from None


def _ran(words: Sequence[str], aside: Aside | None = None, *, terminal: bool = True) -> bytes:
    """What the command printed, once it ended with exit 0: run at the run's terminal (runs/ask.py's) where terminal,
    aside() held around it there and the terminal lent to it (runs/attached.py's lent), or with none; ended with
    everything it started at the limit, a stop, a signal from outside (_Outside) or any raise. Failed, in one sentence,
    where it cannot be run, fails, is stopped, prints more than MOST, or gives no key within the limit."""
    import signal
    import subprocess
    import time

    from claude_vm import proc
    from claude_vm.runs import ask, attached

    if any("\0" in word for word in words):
        raise Failed(WITH_NUL)
    tty = ask.terminal() if terminal else None
    limit = KEY_COMMAND_LIMIT if tty is None else KEY_COMMAND_LIMIT_AT_A_TERMINAL
    stepped = contextlib.nullcontext() if tty is None or aside is None else aside()
    lending = contextlib.nullcontext() if tty is None else attached.lent(tty)
    with _Outside() as outside, stepped, lending:
        started = time.monotonic()
        try:
            process = subprocess.Popen(
                list(words),
                stdin=subprocess.DEVNULL if tty is None else tty,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE if tty is None else None,
                start_new_session=tty is None,
                process_group=None if tty is None else 0,
                preexec_fn=_at_defaults,
            )
        except OSError as error:
            raise Failed(f"error: {NAMED} cannot be run ({_words(error)}): nothing else is tried") from None
        assert process.stdout is not None
        try:
            if tty is not None:
                attached.hand(tty, process.pid)
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(process.pid, signal.SIGCONT)
            outside.arm()
            out, err = _output(process, started + limit, limit, stops=tty is not None)
            outside.armed = False
        except BaseException:
            outside.armed = False
            proc.end(process.pid)
            process.wait()
            raise
        finally:
            process.stdout.close()
            if process.stderr is not None:
                process.stderr.close()
        status = process.wait()
    if status != 0:
        raise Failed(_failed(status, None if tty is not None else err))
    return out


def _output(process: subprocess.Popen[bytes], deadline: float, limit: float, *, stops: bool) -> tuple[bytes, bytes]:
    """What process printed on its standard output and error, read until it has ended with its output closed: Failed
    at deadline, past MOST, or with stops once it is stopped. A function of its own, so that a raise at its loop's back
    edge comes out at the call (tests/unit/test_aw_back_edges.py)."""
    import select
    import time

    assert process.stdout is not None
    out_fd = process.stdout.fileno()
    reading = [out_fd] if process.stderr is None else [out_fd, process.stderr.fileno()]
    out, err = b"", b""
    while (state := _state(process.pid, stops)) != EXITED or out_fd in reading:
        if state == STOPPED:
            raise Failed(STOPPED_AT)
        left = deadline - time.monotonic()
        if left <= 0:
            raise Failed(_gave_no_key(limit))
        if not reading:
            time.sleep(min(left, STEP))
            continue
        wait = left if out_fd in reading and not stops else min(left, STEP)
        for fd in select.select(reading, [], [], wait)[0]:
            more = os.read(fd, 4096)
            if not more:
                reading.remove(fd)
            elif fd == out_fd:
                out += more
            else:
                err = (err + more)[-MOST * 4 :]
        if len(out) > MOST:
            raise Failed(f"error: {NAMED} printed more than {MOST} bytes, which no key is: nothing else is tried")
    if reading:
        err = (err + _drained(reading[0]))[-MOST * 4 :]
    return out, err


def _from_command(found: Source, aside: Aside | None, *, terminal: bool) -> Secret:
    """The key the command of found printed (_ran, aside and terminal given on), one line end taken off, CRLF or LF as
    a key file's: Failed where it printed nothing, and WrongKey, never saying what it printed, where that is no age
    key."""
    data = _ran(found.words, aside, terminal=terminal)
    data = data.removesuffix(b"\r\n") if data.endswith(b"\r\n") else data.removesuffix(b"\n")
    if not data:
        raise Failed(f"error: {NAMED} printed nothing, so there is no key: nothing else is tried")
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        text = ""
    if not text or not _is_age_key(text):
        raise WrongKey(
            f"error: {NAMED} printed no age key, so it does not open the fleet's vault: it prints the key alone, one"
            " line that starts AGE-SECRET-KEY-1; nothing else is tried"
        )
    return Secret(text)


def _nothing(where: paths.Home, file: Path) -> str:
    """The first sentence: no place exists, and what would open the vault, by the key file vault_key_file names and
    never the variable, which is a script's and the agents' server's."""
    vault = sealed.path(where)
    if os.path.lexists(vault):
        # Said whole, the vault a field: the sentence ends in a line, which nothing is joined to (schema/printer.py).
        return said(
            "error: nothing here opens {vault}: the key file {file} (vault_key_file) is not there, and"
            " vault_key_command names no command: copy the key file of the computer that made the fleet to {file}, or"
            " name the file that holds it in vault_key_file: {settings}",
            {
                "vault": _shown(vault),
                "file": _shown(file),
                "settings": Line("settings", {"name": "vault_key_file", "value": PLACEHOLDER}),
            },
        )
    return "error: nothing here opens the fleet's vault: " + said(
        "it has none yet, and the key file {file} (vault_key_file) is not there: {init} makes the fleet, its key there"
        " and its vault",
        {"file": _shown(file), "init": Line("init")},
    )


def _unmade(found: Source, file: Path) -> str:
    """The sentence for a fleet with no vault yet where the place that exists is the variable's file or a command."""
    if found.place == COMMAND:
        undo = said("{reset} takes it out", {"reset": RESET})
        named, nothing = "vault_key_command names a command", "nothing is run"
    else:
        named, undo, nothing = f"{VARIABLE} names {_shown(found.path)}", f"unset {VARIABLE}", "nothing is read"
    return f"error: {named}, and the fleet has no vault yet: " + said(
        "a new fleet's vault is sealed to the key in its own key file, {file} (vault_key_file), which {init} makes,"
        " and never to one named elsewhere: {undo} for {init}; {nothing}",
        {"file": _shown(file), "init": Line("init"), "undo": undo, "nothing": nothing},
    )


def open(
    where: paths.Home,
    *,
    key_file: str | os.PathLike[str] | None,
    key_command: Sequence[str],
    environ: Mapping[str, str] | None = None,
    aside: Aside | None = None,
    terminal: bool = True,
) -> Secret:
    """The vault's key, from the first place that exists (`source`), once the fleet's vault at where opens with it, or
    with no vault yet once it is an age key from the key file; a command run with aside() around it at a terminal (a
    run's live view's), or with none where terminal is False. Raises NoKey, Failed, WrongKey, Misplaced, or NoVaultYet,
    one sentence each, and the vault's own refusals as sealed.py raises them. Undumpable before the key is sought."""
    undumpable()
    env = os.environ if environ is None else environ
    found = source(where, key_file=key_file, key_command=key_command, environ=env)
    if found is None:
        raise NoKey(_nothing(where, place(where, key_file, environ=env)))
    if found.place != FILE and not os.path.lexists(sealed.path(where)):
        raise NoVaultYet(_unmade(found, place(where, key_file, environ=env)))
    key = _from_command(found, aside, terminal=terminal) if found.place == COMMAND else _key(found, _read(found))
    try:
        opened = sealed.read(where, key)
    except sealed.NotOpened:
        finished = _finished(where, found) if found.place == FILE else None
        if finished is None:
            raise WrongKey(_opens_not(where, found)) from None
        return finished
    if opened is None and found.place != FILE:
        # The vault went between the look above and the read: a key from elsewhere than the key file is given back
        # only for a vault it opened.
        raise NoVaultYet(_unmade(found, place(where, key_file, environ=env)))
    return key


def _opens_not(where: paths.Home, found: Source) -> str:
    whose = f"the key {found.said()} printed" if found.place == COMMAND else f"the key in {found.said()}"
    old = _old_opens(where, found)
    if old is not None:
        filled = {"whose": whose, "vault": _shown(sealed.path(where)), "old": _shown(old)}
        return said(OLD_OPENS, {**filled, "rotate": Line("vault", {"rotate": True})})
    return (
        f"error: {whose} does not open {_shown(sealed.path(where))}: it is another fleet's key, or the vault was"
        " changed after it was written; nothing else is tried"
    )


def _old_opens(where: paths.Home, found: Source) -> Path | None:
    """The old key's file an earlier rotation kept beside found's file (OLD), where the key in it opens the vault at
    where: a fleet that shares a key file another rotated is told where its key went. None otherwise."""
    if found.place == COMMAND or found.path is None:
        return None
    path = _beside(found.path, OLD)
    old = Source(FILE, path)
    try:
        return path if os.path.lexists(path) and sealed.opens(where, _key(old, _read(old))) else None
    except Refused:
        return None


def _beside(path: Path, suffix: str) -> Path:
    """A rotation's file beside the key file, by the file a link there names: the new key's (NEW) or the old's (OLD)."""
    real = Path(os.path.realpath(path))
    return real.with_name(real.name + suffix)


def _finished(where: paths.Home, found: Source) -> Secret | None:
    """Under the vault's short lock, the key file's key where a rotation ended meanwhile, else the key in the new key's
    file of a rotation cut short between its renames, once it opens the vault, its file renamed over the key file;
    None where neither opens it."""
    assert found.path is not None
    with sealed.held(where):
        new = _beside(found.path, NEW)
        newer = [Source(FILE, new, default=True)] if os.path.lexists(new) else []
        return _first_that_opens(where, found, newer)


def _first_that_opens(where: paths.Home, found: Source, newer: list[Source]) -> Secret | None:
    """The key of found, else of the one in newer renamed over found's file, the first that opens the vault; None where
    none does. A function of its own, its loop out of the caller's lock (tests/unit/test_aw_back_edges.py)."""
    assert found.path is not None
    for each in (found, *newer):
        try:
            key = _key(each, _read(each))
            sealed.read(where, key)
        except Refused:
            continue
        if each is not found:
            assert each.path is not None
            _renamed(each.path, found.path)
        return key
    return None


def _renamed(new: Path, path: Path) -> None:
    """new renamed over the file path names, through a link there, and the rename made to last."""
    real = Path(os.path.realpath(path))
    os.replace(new, real)
    _synced(real.parent)


def _theirs(other: paths.Home, environ: Mapping[str, str]) -> Path | None:
    """The real path of the key file other's vault opens with, by its own vault_key_file; None where it has no vault,
    its key comes from a command, or its settings cannot be read, so that no sharing can be seen. Failed, naming other,
    where its record numbers its settings, or is itself, newer than this program reads (§16.9)."""
    from claude_vm.fleet import overrides

    if not os.path.lexists(sealed.path(other)):
        return None
    try:
        found = record.read(other)
        newer = "its settings" if found and found.stores["settings"] > record.KNOWN["settings"] else None
    except record.Newer:
        newer = f"its record ({record.FILE})"
    except (record.Refused, OSError):
        newer = None
    if newer is not None:
        raise Failed(said(ROTATE_NEWER, {"home": _shown(other.root), "what": newer, "way": record.way_out("it")}))
    try:
        key_file, key_command = overrides.vault_key(overrides.resolve(other, None, environ=environ))
        return None if key_command else Path(os.path.realpath(place(other, key_file, environ=environ)))
    except (Refused, overrides.Refused, paths.Refused, OSError):
        return None


def _one_name(theirs: Path | None, real: Path) -> bool:
    """Whether theirs and real, real paths, are one name of one file: a hard link elsewhere is another name, which a
    rename over real leaves as it was."""
    try:
        return (
            theirs is not None
            and theirs.name.casefold() == real.name.casefold()
            and os.path.samefile(theirs.parent, real.parent)
            and os.path.samefile(theirs, real)
        )
    except OSError:
        return False


def _sharing(
    where: paths.Home, path: Path, environ: Mapping[str, str], program_root: str | os.PathLike[str] | None
) -> paths.Home | None:
    """Another fleet of this computer's that paths names (paths.others, the checkout's at program_root too) whose vault
    opens with the key file at path too, by its vault_key_file or a link there; None where none is seen."""
    real = Path(os.path.realpath(path))
    homes = paths.others(where, environ, program_root)
    return next((other for other in homes if _one_name(_theirs(other, environ), real)), None)


def rotatable(
    where: paths.Home,
    *,
    key_file: str | os.PathLike[str] | None,
    key_command: Sequence[str],
    environ: Mapping[str, str] | None = None,
    program_root: str | os.PathLike[str] | None = None,
) -> None:
    """Failed, in one sentence that says how to rotate, where the key comes from the variable's file or a command, the
    person's to change where it is read; where an earlier rotation's old key is still beside the key file; or where
    another fleet of this computer's opens its vault with the same key file (_sharing, a checkout's at program_root
    too). Reads and runs no key."""
    env = os.environ if environ is None else environ
    rotating = Line("vault", {"rotate": True})
    if env.get(VARIABLE, ""):
        raise Failed(said(ROTATE_VARIABLE, {"variable": VARIABLE, "rotate": rotating}))
    found = source(where, key_file=key_file, key_command=key_command, environ=env)
    if found is not None and found.place == COMMAND:
        file = _shown(place(where, key_file, environ=env))
        raise Failed(said(ROTATE_COMMAND, {"file": file, "reset": RESET, "rotate": rotating}))
    if found is None or found.path is None:
        return
    old = _beside(found.path, OLD)
    if os.path.lexists(old):
        raise Failed(said(ROTATE_OLD, {"old": _shown(old), "rotate": rotating}))
    other = _sharing(where, found.path, env, program_root)
    if other is not None:
        filled = {"home": _shown(other.root), "file": _shown(os.path.realpath(found.path)), "rotate": rotating}
        raise Failed(said(ROTATE_SHARED, filled))


def rotate(
    where: paths.Home,
    *,
    key_file: str | os.PathLike[str] | None,
    key_command: Sequence[str],
    environ: Mapping[str, str] | None = None,
    program_root: str | os.PathLike[str] | None = None,
) -> tuple[Path, Path]:
    """The vault sealed to a new key, made in the new key's file beside the key file and renamed over it once the new
    vault is in place, the old key first kept in the old key's file beside it: the key file and the old key's file.
    Refused as rotatable refuses, or where a new key's file is there or the vault cannot be opened or sealed, the key
    file as it was; Resealed where cut short once it was sealed. The caller holds the fleet's lock exclusively."""
    env = os.environ if environ is None else environ
    rotatable(where, key_file=key_file, key_command=key_command, environ=env, program_root=program_root)
    found = source(where, key_file=key_file, key_command=key_command, environ=env)
    key = open(where, key_file=key_file, key_command=key_command, environ=env)
    assert found is not None and found.path is not None
    from claude_vm.tui import live_region

    path, new, old = found.path, _beside(found.path, NEW), _beside(found.path, OLD)
    if os.path.lexists(new):
        raise Failed(said(ROTATE_NEW, {"new": _shown(new), "rotate": Line("vault", {"rotate": True})}))
    mine, new_key = False, None
    try:
        with live_region.uninterrupted():
            _kept(old, found)
            mine = True
            new_key = make_key(new, undone=True)
        sealed.reseal(where, key, new_key, then=lambda: _renamed(new, path))
        return Path(os.path.realpath(path)), old
    except BaseException as error:
        sentence, interrupted = None, isinstance(error, KeyboardInterrupt)
        try:
            with live_region.uninterrupted():
                sentence = _cut(where, new_key, error, (new, path, old if mine else None))
        except KeyboardInterrupt:
            interrupted = True
        if sentence is not None:
            raise Resealed(sentence, interrupted=interrupted) from error
        if interrupted and not isinstance(error, KeyboardInterrupt):
            raise KeyboardInterrupt from error
        if isinstance(error, sealed.Newer):
            filled = {"refusal": str(error), "file": _shown(os.path.realpath(path))}
            raise sealed.Newer(said(ROTATE_OVERTAKEN, filled)) from error
        raise


def _cut(
    where: paths.Home, new_key: Secret | None, error: BaseException, files: tuple[Path, Path, Path | None]
) -> str | None:
    """The sentence for a rotation cut short by error once the vault was sealed to its new key, where the new key and
    the old are (files: the new key's, the key file, the old key's where this rotation made it); None where
    new_key, None before this rotation made it, is still in its file and does not open the vault, what this rotation
    made then taken out."""
    new, path, old = files
    if new_key is None or (os.path.lexists(new) and not sealed.opens(where, new_key)):
        for made in (new if new_key is not None else None, old):
            if made is not None:
                with contextlib.suppress(OSError):
                    os.unlink(made)
        return None
    assert old is not None
    if isinstance(error, KeyboardInterrupt):
        why = "a Ctrl-C"
    elif isinstance(error, OSError):
        why = _words(error)
    else:
        why = one_line(str(error) or type(error).__name__).removeprefix("error: ")
    filled = {
        "rotate": Line("vault", {"rotate": True}),
        "why": why,
        "file": _shown(os.path.realpath(path)),
        "old": _shown(old),
    }
    if os.path.lexists(new):
        return said(RESEALED_NEW, {**filled, "new": _shown(new)})
    return said(RESEALED, filled)


def _kept(old: Path, found: Source) -> None:
    """The key in found's file kept in old beside it before a rotation changes anything: a hard link of its real path,
    else the bytes _read gives written (_written), so the key is never revealed here. Failed, as rotatable says it,
    where anything is there; Refused where it cannot be written whole, what it wrote taken out."""
    assert found.path is not None
    refused = Failed(said(ROTATE_OLD, {"old": _shown(old), "rotate": Line("vault", {"rotate": True})}))
    try:
        os.link(os.path.realpath(found.path), old)
    except FileExistsError:
        raise refused from None
    except OSError:
        try:
            _written(old, _read(found), undone=True)
        except FileExistsError:
            raise refused from None
        return
    _synced(old.parent)


def make_key(path: str | os.PathLike[str], *, undone: bool = False) -> Secret:
    """A new age key, written to path and returned: `O_EXCL`, never through a link, at 0600 whatever the umask, and only
    where nothing is there, so a key is never written over. Its folder is made at 0700 through files.folder where it is
    missing; one that is there is the person's, taken as it is. Refused, with nothing written over, where anything is
    there or the file cannot be made; a write cut short leaves what it wrote, said, or with undone takes it out."""
    undumpable()
    where = Path(os.path.abspath(path))
    text = str(sealed.age().x25519.Identity.generate())
    try:
        _written(where, (text + "\n").encode("ascii"), undone=undone)
    except FileExistsError:
        shown = _shown(where)
        raise Refused(f"error: {shown} is there already: a key is made once, and nothing is written over it") from None
    return Secret(text)


def _written(where: Path, data: bytes, *, undone: bool = False) -> None:
    """data written to where, as make_key says; FileExistsError where anything is there, and Refused where it cannot be
    made or written whole, what it wrote then left, or with undone taken out on any raise once it was made."""
    if not os.path.isdir(where.parent):
        try:
            files.folder(where.parent)
        except files.Unsafe as error:
            raise Refused(str(error)) from None
    shown = _shown(where)
    try:
        handle = os.open(where, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, paths.FILE_MODE)
    except FileExistsError:
        raise
    except OSError as error:
        raise Refused(f"error: {shown} cannot be made ({_words(error)}): no key was made") from None
    left = "what it holds is no key, and it is left as it is; remove it, and make the key again"
    try:
        try:
            os.fchmod(handle, paths.FILE_MODE)
            while data:
                data = data[os.write(handle, data) :]
            os.fsync(handle)
        except OSError as error:
            left = "it was taken out, and nothing was changed" if undone else left
            raise Refused(f"error: {shown} could not be written whole ({_words(error)}): {left}") from None
        finally:
            os.close(handle)
        _synced(where.parent)
    except BaseException:
        if undone:
            with contextlib.suppress(OSError):
                os.unlink(where)
        raise


def _synced(folder: Path) -> None:
    """The new key's name made to last in its folder, where the system can say so: a folder that cannot be flushed is
    left to the system, since the key is written and flushed already."""
    try:
        handle = os.open(folder, os.O_RDONLY | os.O_CLOEXEC)
    except OSError:
        return
    try:
        os.fsync(handle)
    except OSError:
        pass
    finally:
        os.close(handle)
