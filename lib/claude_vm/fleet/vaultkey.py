"""The vault's key: an age key in a file of this computer's own, found in one order (docs/architecture/engine.md
§16.9).

The key that opens the vault (fleet/sealed.py) is a random age key, `AGE-SECRET-KEY-1...`, one line in a file that
holds it and nothing else. By default that file is `paths.key_file`: `vault-key` at the top of a checkout's `.aw/`,
beside `client.yml`, or in the data folder for the installed program. It is never in the fleet's folder, which a person
copies to another computer and may publish, nor in the state folder, which can be made again and which a cleanup may
remove, nor, for the installed program, in its config folder, which people publish: a file named in one of them is
refused by name (`Misplaced`). What a person backs up is the fleet's folder and, apart from it, the key.

`make_key(path)` makes a key with `pyrage` and writes it to path, `O_EXCL` at 0600, only where nothing is there, and
never writes over one; it returns the key. Nothing here removes, moves or rewrites a key file.

**One order.** `source(where, ...)` returns the first place that exists, from the values its caller gives it (the
caller reads `vault_key_file` and `vault_key_command` through `overrides.resolve`), so this module reads no file of
settings:

1. `AGENT_WAREHOUSE_VAULT_KEY_FILE`, the one override, for a script and for the agents' server: the path of a file
   that holds the key and nothing else, read and never run, even where its mode lets it run.
2. `vault_key_command`, a command of the person's whose output is the key: run as an argument list, never through a
   shell, at the run's terminal where it has one, in a group of its own that is the terminal's foreground, and with
   none in a session of its own with standard input `/dev/null`; ended with everything it started at
   `KEY_COMMAND_LIMIT` (`KEY_COMMAND_LIMIT_AT_A_TERMINAL` at one), its output read no further.
3. The file `vault_key_file` names, `""` the default above.

`ANSIBLE_VAULT_PASSWORD_FILE`, which opens today's ansible-vault file, is never read and is no refusal.

**A key file open to another account is refused, as ssh refuses such a private key.** Whichever place it is, a file
whose mode gives the group or others any right to it, to read, write or run (`OPEN_TO_OTHERS`, ssh's own 077), is
refused before anything of it is read, in one sentence that names its mode and says `chmod 600 <file>` (`Failed`): the
key opens every secret of the fleet, so it is taken only from a file this account alone can read, and one who could
write it could put a key of theirs in its place. `make_key` makes its file so.

**A new fleet's vault is sealed to its own key file's key.** Where the fleet has no vault yet, a key is given back only
from the key file (`place`), which `aw init` makes: the variable's file and a command are refused there, in one
sentence (`NoVaultYet`), and nothing is read or run, so that the vault `init` makes is never sealed, with no word, to a
key named by a leftover export, a script's environment, or a project's settings, which reach every command Claude Code
runs there.

**One sentence when the vault cannot be opened.** `open(where, ...)` returns the key, a `Secret`, once the fleet's vault
opens with it (where there is no vault yet, once the key file holds an age key), or raises one of three sentences:
nothing here can open the vault, with what would, the key file `vault_key_file` names (`NoKey`); the place that exists
failed, in its own words made one line, or is a file open to another account (`Failed`); the place answered and what
it gave does not open this vault (`WrongKey`). A place that exists and fails is a refusal: the next place is never
tried, and nothing is tried again. The vault's own refusals (no `fleet.json`, a newer format, a file that is no vault)
are sealed.py's, raised as they are.
Every refusal is a `sealed.Refused`, so a caller catches the vault's and the key's as one, and exits 1, or 3 from
`status`. No refusal says the key, a value given where a path goes, or anything a file held. A run with nobody at the
terminal opens the vault as one at a terminal does: nothing here reads the terminal or asks.

**`rotate` seals the vault to a new key.** The new key is written beside the key file (`vault-key.new`, `O_EXCL`,
0600), the vault sealed again to it under its short lock and renamed over the old, and then the new key's file over the
key file; a run that finds the vault does not open with the key file and `vault-key.new` there opens it with that and
finishes the rename. A key from the variable's file or a command is the person's to change, and is refused.

**A process that holds the key dumps no core.** Before the key is looked for or a key made, `undumpable` sets this
process's core limit to none, soft and hard, which its children inherit, and on Linux takes away its dumpable flag
(`PR_SET_DUMPABLE`), since a `core_pattern` piped to a program is handed the core whatever the limit; where either
cannot be set, nothing is read or made (`Failed`).

Standard library only at import, with fleet/ and the printer; `pyrage` is imported inside the functions that need it.
"""

from __future__ import annotations

import contextlib
import os
import stat
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from claude_vm.fleet import files, paths, sealed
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
NEW = ".new"
NAMED = "the command vault_key_command names"
ROTATE_VARIABLE = (
    "error: {variable} names the file the vault's key is read from here, and a key named there is not changed from"
    " here: unset it for {rotate}; nothing was changed"
)
ROTATE_COMMAND = (
    "error: the vault's key comes from the command vault_key_command names, and is yours to change where that command"
    " reads it: put the key it prints in {file} (vault_key_file) and take vault_key_command out of client.yml, then"
    " {rotate} makes a new key there, which you put where your command reads it; nothing was changed"
)
NO_CORE = (
    "error: this process could not be kept from writing its memory to a core file ({why}), so the vault's key is not"
    " opened in it: nothing was read or made"
)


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


def source(
    where: paths.Home,
    *,
    key_file: str | os.PathLike[str] | None,
    key_command: Sequence[str],
    environ: Mapping[str, str] | None = None,
) -> Source | None:
    """The first place that exists, in the one order: the variable's file where the variable is set, the command where
    vault_key_command names one, the file vault_key_file names where anything is there; None where none does. A place
    named in a folder the key is never kept in is refused (Misplaced), and a value that is no path (Failed)."""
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
        status = os.fstat(handle)
        if not stat.S_ISREG(status.st_mode):
            raise Failed(f"error: {found.said()} is not a file: nothing else is tried")
        if status.st_mode & OPEN_TO_OTHERS:
            raise Failed(_open_to_others(found, stat.S_IMODE(status.st_mode)))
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


def _last(err: bytes) -> str:
    """The last line a command said on its standard error, made plain and one line, at most LAST_LINE characters."""
    lines = [line for line in err.decode(errors="replace").splitlines() if line.strip()]
    return one_line(plain_text(lines[-1]))[:LAST_LINE] if lines else ""


def _failed(status: int, err: bytes | None) -> str:
    """The sentence for a command that ended without a key: in its own last line where it said one with no terminal;
    as a keyring's command that says nothing where it said nothing; its words above it at a terminal."""
    if err is None:
        return f"error: {NAMED} failed ({_ended(status)}), and what it said is above: nothing else is tried"
    last = _last(err)
    if last:
        return f"error: {NAMED} failed ({_ended(status)}: {last}): nothing else is tried"
    if status < 0:
        return f"error: {NAMED} failed ({_ended(status)}): nothing else is tried"
    return (
        f"error: {NAMED} printed no key and ended with {_ended(status)}, saying nothing, as a keyring's command does"
        " for an item it does not hold or a keyring locked with nobody to unlock it: nothing else is tried"
    )


def _gave_no_key(limit: float) -> str:
    return (
        f"error: {NAMED} gave no key within {limit:g} s, and was ended with everything it started: a command that waits"
        " for a person has nobody to answer it here, and the key file vault_key_file names opens the vault with nobody"
        " there; nothing else is tried"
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
    """In the command, before its exec: a Ctrl-C's, a hangup's and a stop's signals at their defaults and none blocked,
    whatever this process ignored or held; signal.signal and pthread_sigmask alone, as runs/children.py's are."""
    import signal

    for number in (signal.SIGINT, signal.SIGQUIT, signal.SIGTERM, signal.SIGHUP, signal.SIGTSTP, signal.SIGTTIN):
        with contextlib.suppress(OSError, ValueError):
            signal.signal(number, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_SETMASK, ())


def _exited(pid: int) -> bool:
    """Whether the child pid has ended, left unreaped, so that its pid still names its group until it is waited for."""
    return os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None


def _ran(words: Sequence[str]) -> bytes:
    """What the command printed, once it ended with exit 0: run at the run's terminal (runs/ask.py's) or with none,
    and ended with everything it started at the limit or on any raise. Failed, in one sentence, where it cannot be
    run, fails, prints more than MOST, or gives no key within the limit."""
    import signal
    import subprocess
    import time

    from claude_vm import proc
    from claude_vm.runs import ask

    tty = ask.terminal()
    limit = KEY_COMMAND_LIMIT if tty is None else KEY_COMMAND_LIMIT_AT_A_TERMINAL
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
    owner = os.getpgrp()
    settings = None if tty is None else _settings(tty)
    try:
        if tty is not None:
            _foreground(tty, process.pid)
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGCONT)
        out, err = _output(process, started + limit, limit)
    except BaseException:
        proc.end(process.pid)
        process.wait()
        raise
    finally:
        if tty is not None:
            _foreground(tty, owner, settings)
        process.stdout.close()
        if process.stderr is not None:
            process.stderr.close()
    status = process.wait()
    if status != 0:
        raise Failed(_failed(status, None if tty is not None else err))
    return out


def _output(process: subprocess.Popen[bytes], deadline: float, limit: float) -> tuple[bytes, bytes]:
    """What process printed on its standard output and error, read until it has ended with its output closed: Failed
    at deadline, or past MOST. A function of its own, so that a raise at its loop's back edge comes out at the call
    (tests/unit/test_aw_back_edges.py)."""
    import select
    import time

    assert process.stdout is not None
    out_fd = process.stdout.fileno()
    reading = [out_fd] if process.stderr is None else [out_fd, process.stderr.fileno()]
    out, err = b"", b""
    while out_fd in reading or not _exited(process.pid):
        left = deadline - time.monotonic()
        if left <= 0:
            raise Failed(_gave_no_key(limit))
        if not reading:
            time.sleep(min(left, STEP))
            continue
        for fd in select.select(reading, [], [], left if out_fd in reading else min(left, STEP))[0]:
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


def _settings(tty: int) -> list[Any] | None:
    import termios

    try:
        return termios.tcgetattr(tty)
    except termios.error:
        return None


def _foreground(tty: int, group: int, settings: list[Any] | None = None) -> None:
    """group made the terminal's foreground, and settings put back where given, SIGTTOU blocked in this thread
    meanwhile so that a process in the background may do both; a group gone already is let be."""
    import signal
    import termios

    held = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTTOU})
    try:
        with contextlib.suppress(OSError):
            os.tcsetpgrp(tty, group)
        if settings is not None:
            with contextlib.suppress(termios.error):
                termios.tcsetattr(tty, termios.TCSANOW, settings)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, held)


def _from_command(found: Source) -> Secret:
    """The key the command of found printed, one trailing newline taken off: Failed where it printed nothing, and
    WrongKey, never saying what it printed, where that is no age key."""
    data = _ran(found.words)
    if data.endswith(b"\n"):
        data = data[:-1]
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
        named, undo, nothing = "vault_key_command names a command", "take it out of client.yml", "nothing is run"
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
) -> Secret:
    """The vault's key, from the first place that exists (`source`), once the fleet's vault at where opens with it, or
    with no vault yet once it is an age key from the key file. Raises NoKey, Failed or WrongKey, one sentence each,
    Misplaced, or NoVaultYet where there is no vault yet and the place is the variable's file or a command; the vault's
    own refusals are sealed.py's, raised as they are. This process is undumpable before the key is looked for."""
    undumpable()
    env = os.environ if environ is None else environ
    found = source(where, key_file=key_file, key_command=key_command, environ=env)
    if found is None:
        raise NoKey(_nothing(where, place(where, key_file, environ=env)))
    if found.place != FILE and not os.path.lexists(sealed.path(where)):
        raise NoVaultYet(_unmade(found, place(where, key_file, environ=env)))
    key = _from_command(found) if found.place == COMMAND else _key(found, _read(found))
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
    return (
        f"error: {whose} does not open {_shown(sealed.path(where))}: it is another fleet's key, or the vault was"
        " changed after it was written; nothing else is tried"
    )


def _new(path: Path) -> Path:
    """The new key's file of a rotation: beside the key file, by the file a link there names."""
    real = Path(os.path.realpath(path))
    return real.with_name(real.name + NEW)


def _finished(where: paths.Home, found: Source) -> Secret | None:
    """The key in the new key's file of a rotation cut short between its renames, once it opens the vault, its file
    renamed over the key file under the vault's short lock; the key file's own where the rotation ended meanwhile.
    None where neither opens it."""
    assert found.path is not None
    new = _new(found.path)
    if not os.path.lexists(new):
        return None
    with sealed.held(where):
        return _first_that_opens(where, found, Source(FILE, new, default=True))


def _first_that_opens(where: paths.Home, found: Source, new: Source) -> Secret | None:
    """The key of found, else of new renamed over found's file, the first that opens the vault; None where neither
    does. A function of its own, its loop out of the caller's lock (tests/unit/test_aw_back_edges.py)."""
    assert found.path is not None and new.path is not None
    for each in (found, new):
        try:
            key = _key(each, _read(each))
            sealed.read(where, key)
        except Refused:
            continue
        if each is new:
            _renamed(new.path, found.path)
        return key
    return None


def _renamed(new: Path, path: Path) -> None:
    """new renamed over the file path names, through a link there, and the rename made to last."""
    real = Path(os.path.realpath(path))
    os.replace(new, real)
    _synced(real.parent)


def _opens(where: paths.Home, key: Secret) -> bool:
    try:
        sealed.read(where, key)
    except Refused:
        return False
    return True


def rotatable(
    where: paths.Home,
    *,
    key_file: str | os.PathLike[str] | None,
    key_command: Sequence[str],
    environ: Mapping[str, str] | None = None,
) -> None:
    """Failed, in one sentence, where the key comes from the variable's file or a command: the person's to change where
    it is read, never here. Reads and runs nothing."""
    env = os.environ if environ is None else environ
    rotating = Line("vault", {"rotate": True})
    if env.get(VARIABLE, ""):
        raise Failed(said(ROTATE_VARIABLE, {"variable": VARIABLE, "rotate": rotating}))
    found = source(where, key_file=key_file, key_command=key_command, environ=env)
    if found is not None and found.place == COMMAND:
        raise Failed(said(ROTATE_COMMAND, {"file": _shown(place(where, key_file, environ=env)), "rotate": rotating}))


def rotate(
    where: paths.Home,
    *,
    key_file: str | os.PathLike[str] | None,
    key_command: Sequence[str],
    environ: Mapping[str, str] | None = None,
) -> Path:
    """The vault sealed to a new key, made in the new key's file beside the key file and renamed over it once the new
    vault is in place: the key file, which holds the new key. Refused where the key comes from the variable's file or
    a command, where it does not open the vault, or where the vault cannot be sealed, the key file then as it was.
    The caller holds the fleet's lock (runs/locks.py's exclusive)."""
    env = os.environ if environ is None else environ
    rotatable(where, key_file=key_file, key_command=key_command, environ=env)
    found = source(where, key_file=key_file, key_command=key_command, environ=env)
    key = open(where, key_file=key_file, key_command=key_command, environ=env)
    assert found is not None and found.path is not None
    path, new = found.path, _new(found.path)
    with contextlib.suppress(OSError):
        os.unlink(new)
    new_key = make_key(new)
    try:
        sealed.reseal(where, key, new_key, then=lambda: _renamed(new, path))
    except BaseException:
        if _opens(where, key):
            with contextlib.suppress(OSError):
                os.unlink(new)
        raise
    return Path(os.path.realpath(path))


def make_key(path: str | os.PathLike[str]) -> Secret:
    """A new age key, written to path and returned: `O_EXCL`, never through a link, at 0600 whatever the umask, and only
    where nothing is there, so a key is never written over. Its folder is made at 0700 through files.folder where it is
    missing; one that is there is the person's, taken as it is. Refused, with nothing written over, where anything is
    there or the file cannot be made; a write cut short leaves what it wrote, said, and never removed here."""
    undumpable()
    x25519 = sealed.age().x25519
    where = Path(os.path.abspath(path))
    if not os.path.isdir(where.parent):
        try:
            files.folder(where.parent)
        except files.Unsafe as error:
            raise Refused(str(error)) from None
    shown = _shown(where)
    try:
        handle = os.open(where, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, paths.FILE_MODE)
    except FileExistsError:
        raise Refused(f"error: {shown} is there already: a key is made once, and nothing is written over it") from None
    except OSError as error:
        raise Refused(f"error: {shown} cannot be made ({_words(error)}): no key was made") from None
    text = str(x25519.Identity.generate())
    try:
        os.fchmod(handle, paths.FILE_MODE)
        data = (text + "\n").encode("ascii")
        while data:
            data = data[os.write(handle, data) :]
        os.fsync(handle)
    except OSError as error:
        raise Refused(
            f"error: {shown} could not be written whole ({_words(error)}): what it holds is no key, and it is left as"
            " it is; remove it, and make the key again"
        ) from None
    finally:
        os.close(handle)
    _synced(where.parent)
    return Secret(text)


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
