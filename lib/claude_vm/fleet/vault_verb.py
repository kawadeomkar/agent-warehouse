"""aw vault: each secret of the closed list set or not set, one put, typed hidden at the terminal or from a file, or
taken out, with no name every secret in the person's editor, and --rotate the vault sealed to a new key (§16.9). Each
write is one write of the whole vault through sealed.py, under its short lock; no value is said, and the editor's
document, at 0600 in a folder of its own, is deleted once the editor ends, or by its guard once this process is gone.
Standard library, fleet/, the locks and the printer at import; the editor, the guard and the terminal when used."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import signal
import stat
import sys
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from claude_vm.fleet import editor, hosts, overrides, paths, sealed, secrets, vaultkey
from claude_vm.hosts import model
from claude_vm.runs import lock_sets, locks
from claude_vm.schema import patterns, printer
from claude_vm.schema.printer import said
from claude_vm.schema.words import EXITS, PLACEHOLDER, Line
from claude_vm.secret import Secret
from claude_vm.text import one_line, plain_text
from claude_vm.tui import screen

PROGRAM_ROOT = Path(__file__).resolve().parents[3]
WIDTH = 100
MOST = 8192
DOCUMENT = "vault.yml"
PREFIX = "aw-vault-"
LEFT = re.compile(r"aw-vault-([1-9][0-9]{0,9})-[a-z0-9_]+\Z")
SHM = "/dev/shm"
GUARD = "import shutil, sys; sys.stdin.buffer.read(); shutil.rmtree(sys.argv[1], ignore_errors=True)"

MISSING = "error: {vault} missing. Run: {init}"
ROTATED = (
    "The vault is sealed to a new key, in {file}: the old key opens it no more, so keep a copy of this one where you"
    " kept the old. The old key is kept in {old}: delete it once no other vault opens with it."
)
ROTATED_NAMED = (
    " Anything else that read the old key from {file}, which vault_key_file names, finds the new one there now."
)
NO_TERMINAL = "error: {vault} opens your editor, at a terminal: none is here, so nothing was opened"
NO_VALUE = (
    "error: {put} reads the value hidden at a terminal, and none is here: give it in a file, {from_file};"
    " nothing was written"
)
NO_HOST = "error: {name} is each host's own, and the fleet has no host yet to keep it: nothing was written"
EMPTY = "error: nothing was typed, and a secret is never empty: nothing was written ({remove} takes one out)"
TYPED_NOT_TEXT = "error: what was typed is not UTF-8 text: nothing was written"
FILE_UNREAD = "error: the file --file names cannot be read ({why}): nothing was written"
FILE_LONG = "error: the file --file names holds more than {most} bytes, which no secret is: nothing was written"
FILE_NOT_TEXT = "error: the file --file names is not UTF-8 text: nothing was written"
OPEN_TO_OTHERS = (
    "warning: other accounts can read or write the file --file names (mode {mode}): the secret is in the vault now,"
    " so delete the file, or chmod 600 it"
)
NO_GUARD = (
    "error: the guard that deletes the document should this command be killed could not be started ({why}):"
    " nothing was opened"
)
UNDELETED = "warning: {folder} could not be deleted ({why}), and it holds the secrets in the clear: delete it"
SWEPT = (
    "warning: deleted {folder}, which this verb left with the secrets in the clear when it was killed with its editor"
    " open"
)
ASK = "{secret}, typed hidden, then Enter: "
PUT = "Put {secret} in the vault."
TAKEN_OUT = "Took {secret} out of the vault."
NOT_THERE = "{secret} is not in the vault: nothing was written."
NOTHING = "Nothing was written."
UNCHANGED = "Nothing was changed: nothing was written."
AGAIN = "Open it again to put them right? [Y/n] "
MEANWHILE = (
    "another command wrote the vault while the editor was open: nothing was written, and your document is kept, its"
    " changes those you made to what it first showed"
)
AGAIN_MEANWHILE = "Open it again, to write its changes over the vault as it is now? [Y/n] "
NOT_A_LINE = "not one secret's name, then a colon and its value"
NOT_HERE = "the text before its colon names no secret of this document, which holds {names}"
TWICE = "{name} is given on line {first} too: give it once"
NOT_OF_ITS_KIND = "that value of {name} is not {kind}"
HEAD = (
    "The vault's secrets{whose}. Each line is a secret's name, a colon and its value: the text after the colon,"
    " without the spaces around it. Leave a value empty, or take its line out, and that secret is taken out of the"
    " vault. Nothing is written until the editor ends, and then only if every line can be: a line refused is said by"
    " its number. This file holds the values in the clear, and is deleted once the editor ends."
)


class _Refused(Exception):
    """A refusal of the verb's own: its sentence."""


REFUSALS = (
    overrides.Refused,
    paths.Refused,
    sealed.Refused,
    secrets.Refused,
    editor.Refused,
    _Refused,
)


@dataclass(frozen=True)
class Opened:
    """The vault opened: the fleet's home, its key, its map, and the host whose own secrets are read (given whether
    --host named it; None where the fleet has no host)."""

    home: paths.Home
    key: Secret
    secrets_map: Mapping[str, Secret]
    host: str | None
    given: bool


def _refused(sentence: str) -> int:
    print(f"error: {sentence.removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]


def _plain(value: Secret) -> str:
    """value's text, for the editor's document and to compare with what the editor left."""
    return value.reveal()


def _terminal() -> int | None:
    from claude_vm.runs import ask

    return ask.terminal()


@dataclass(frozen=True)
class _Keyed:
    home: paths.Home
    key_file: str | None
    key_command: tuple[str, ...]
    host: str | None
    missing: str


def _keyed(host: str | None) -> _Keyed:
    """Where the vault's key is found, by the settings of the host --host names or else the fleet's current one,
    reached as the settings verb reaches it. Refused where the vault's file is missing, said as MISSING."""
    environ = os.environ
    home = paths.home(PROGRAM_ROOT, environ)
    vault = sealed.path(home)
    missing = said(MISSING, {"vault": plain_text(str(vault)), "init": Line("init", host_flag=host or "")})
    if not os.path.lexists(vault):
        raise _Refused(missing)
    layout = hosts.Layout(home, environ)
    reached = None
    if host or layout.folders():
        reached = hosts.reach(layout, model.Request(host=host or "", lenient=True))
        for note in reached.notes:
            print(f"{note.level}: {note.text}", file=sys.stderr)
    name = None if reached is None else reached.host.name
    key_file, key_command = overrides.vault_key(overrides.resolve(home, name, environ=environ))
    return _Keyed(home, key_file, tuple(key_command), name, missing)


def open_vault(host: str | None) -> Opened:
    """The vault opened with the key the settings name (vaultkey.open), found as _keyed finds it. Refused where the
    vault's file is missing, said as MISSING."""
    keyed = _keyed(host)
    home, name, missing = keyed.home, keyed.host, keyed.missing
    key = vaultkey.open(home, key_file=keyed.key_file, key_command=keyed.key_command, environ=os.environ)
    opened = sealed.read(home, key)
    if opened is None:
        raise _Refused(missing)
    return Opened(home, key, opened, name, bool(host))


def _said(each: secrets.Row, host: str | None) -> str:
    return f"the host {host}'s {each.name}" if each.scope == "host" else each.name


def _row(name: str, host: str | None) -> secrets.Row:
    """name's row, once the vault keeps it at a scope --host may name: refused otherwise, before the vault is read."""
    each = secrets.row(name)
    if each is None or each.scope == "global":
        secrets.entry(name, host=host)
    assert each is not None
    return each


def _owner(each: secrets.Row, opened: Opened) -> str | None:
    if each.scope == "global":
        return None
    if opened.host is None:
        raise _Refused(NO_HOST.format(name=each.name))
    return opened.host


def _state(each: secrets.Row, opened: Opened) -> str:
    """Whether each is set, by the entries the vault holds, never a value."""
    if each.scope == "global":
        return "set" if secrets.entry(each.name) in opened.secrets_map else "not set"
    if opened.host is None:
        return "not set: the fleet has no host yet"
    there = secrets.entry(each.name, host=opened.host) in opened.secrets_map
    return f"{'set' if there else 'not set'} for the host {opened.host}"


def listing(opened: Opened) -> int:
    """--list: each name of the closed list, or with --host each of a host's own, set or not set."""
    rows = [each for each in secrets.ROWS if each.scope == "host" or not opened.given]
    widest = max(len(each.name) for each in rows)
    for each in rows:
        print(f"{each.name.ljust(widest)}  {_state(each, opened)}")
    return EXITS["done"]


def _from_file(given: str) -> str:
    """The value the file holds, its one line's end taken off: said by --file and never by its path."""
    import errno

    try:
        fd = os.open(os.path.expanduser(given), os.O_RDONLY | os.O_NOCTTY)
    except OSError as error:
        raise _Refused(FILE_UNREAD.format(why=error.strerror or type(error).__name__)) from None
    try:
        mode = os.fstat(fd).st_mode
        if stat.S_ISDIR(mode):
            raise _Refused(FILE_UNREAD.format(why=os.strerror(errno.EISDIR)))
        chunks: list[bytes] = []
        size = 0
        while size <= MOST and (chunk := os.read(fd, MOST + 1 - size)):
            chunks.append(chunk)
            size += len(chunk)
    except OSError as error:
        raise _Refused(FILE_UNREAD.format(why=error.strerror)) from None
    finally:
        os.close(fd)
    if size > MOST:
        raise _Refused(FILE_LONG.format(most=MOST))
    try:
        text = b"".join(chunks).decode("utf-8")
    except UnicodeDecodeError:
        raise _Refused(FILE_NOT_TEXT) from None
    if stat.S_ISREG(mode) and stat.S_IMODE(mode) & 0o077:
        print(OPEN_TO_OTHERS.format(mode=f"{stat.S_IMODE(mode):04o}"), file=sys.stderr)
    return text.removesuffix("\n").removesuffix("\r")


def _write(text: str) -> None:
    sys.stderr.write(text)
    sys.stderr.flush()


def _typed(fd: int, prompt: str) -> str:
    """One line read at the terminal fd with its echo off, the terminal's settings put back as found however it ends
    (tui/live_region.py's change and put_back, as runs/ask.py's hidden answer)."""
    import termios

    from claude_vm.tui import live_region, typed

    found = termios.tcgetattr(fd)
    mode = list(found)
    mode[3] = (found[3] | termios.ICANON | termios.ISIG) & ~(termios.ECHO | termios.ECHONL)
    live_region.change(fd, termios.TCSAFLUSH, mode, wait=True, back=lambda: _write(prompt))
    got = b""
    try:
        _write(prompt)
        got = typed.line(fd)
    finally:
        with live_region.uninterrupted():
            try:
                _write("\n")
            finally:
                live_region.put_back(fd, termios.TCSAFLUSH, found)
    try:
        return got.decode("utf-8").rstrip("\r\n")
    except UnicodeDecodeError:
        raise _Refused(TYPED_NOT_TEXT) from None


def put(name: str, host: str | None, file: str | None) -> int:
    """One secret put: from file where it is given, else typed hidden at the terminal, and refused where there is
    none; held to its kind and written by sealed.put."""
    each = _row(name, host)
    fd = None if file else _terminal()
    if not file and fd is None:
        put_line = Line("vault", {"name": each.name}, host_flag=host or "")
        from_file = Line("vault", {"name": each.name, "file": PLACEHOLDER}, host_flag=host or "")
        return _refused(said(NO_VALUE, {"put": put_line, "from_file": from_file}))
    opened = open_vault(host)
    owner = _owner(each, opened)
    if file:
        value = _from_file(file)
    else:
        assert fd is not None
        with _quit_as_ctrl_c():
            value = _typed(fd, ASK.format(secret=_said(each, owner)))
    if not value:
        remove = Line("vault", {"name": each.name, "remove": True}, host_flag=host or "")
        return _refused(said(EMPTY, {"remove": remove}))
    sealed.put(opened.home, opened.key, each.name, Secret(value), host=owner)
    print(PUT.format(secret=_said(each, owner)))
    return EXITS["done"]


def removal(name: str, host: str | None) -> int:
    """One secret taken out by sealed.remove; one that is not there is said so, with nothing written."""
    each = _row(name, host)
    opened = open_vault(host)
    owner = _owner(each, opened)
    if sealed.remove(opened.home, opened.key, each.name, host=owner):
        print(TAKEN_OUT.format(secret=_said(each, owner)))
    else:
        print(NOT_THERE.format(secret=_said(each, owner)))
    return EXITS["done"]


def _rows(opened: Opened) -> list[tuple[secrets.Row, str]]:
    """The document's secrets, each with its entry: the fleet's, or with --host that host's own."""
    if opened.given:
        return [(each, secrets.entry(each.name, host=opened.host)) for each in secrets.ROWS if each.scope == "host"]
    return [(each, secrets.entry(each.name)) for each in secrets.ROWS if each.scope == "global"]


def document(opened: Opened, rows: Sequence[tuple[secrets.Row, str]]) -> str:
    """The secrets as one document: its head, then each secret under its description, with its value or none."""
    whose = f" of the host {opened.host}" if opened.given else ""
    lines = [f"# {piece}" for piece in screen.fill(HEAD.format(whose=whose), WIDTH - 2)]
    for each, entry in rows:
        lines.append("")
        lines += [f"# {piece}" for piece in screen.fill(one_line(each.description, 4000), WIDTH - 2)]
        there = opened.secrets_map.get(entry)
        lines.append(f"{each.name}:" if there is None else f"{each.name}: {_plain(there)}")
    return "\n".join(lines) + "\n"


def changes(
    text: str, rows: Sequence[tuple[secrets.Row, str]], opened: Mapping[str, Secret]
) -> tuple[list[tuple[str, Secret | None]], list[str]]:
    """What the document changes, each entry with its new value or None to take it out; and each line refused, by its
    number, never saying a value."""
    listed = {each.name: each for each, _entry in rows}
    seen: dict[str, int] = {}
    given: dict[str, str] = {}
    refusals: list[str] = []
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        name, colon, value = (part.strip() for part in stripped.partition(":"))
        if not colon or not patterns.full("secret_name", name) or len(name) > secrets.SAID_MOST:
            refusals.append(f"line {number}: {NOT_A_LINE}")
        elif name not in listed:
            refusals.append(f"line {number}: {NOT_HERE.format(names=', '.join(listed))}")
        elif name in seen:
            refusals.append(f"line {number}: {TWICE.format(name=name, first=seen[name])}")
        elif value and not secrets.held(listed[name], value):
            seen[name] = number
            kind = secrets.KINDS[listed[name].kind].said
            refusals.append(f"line {number}: {NOT_OF_ITS_KIND.format(name=name, kind=kind)}")
        else:
            seen[name] = number
            given[name] = value
    found: list[tuple[str, Secret | None]] = []
    for each, entry in rows:
        value, there = given.get(each.name, ""), opened.get(entry)
        if not value and there is not None:
            found.append((entry, None))
        elif value and (there is None or _plain(there).strip() != value):
            found.append((entry, Secret(value)))
    return found, refusals


def _lives(pid: int) -> bool:
    """Whether pid is a process now: one of another account's is; one that is gone is not."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OverflowError):
        return True
    return True


def _private(folder: str) -> bool:
    """Whether folder is a folder at 0700 this account owns."""
    try:
        found = os.stat(folder)
    except OSError:
        return False
    return stat.S_ISDIR(found.st_mode) and found.st_uid == os.getuid() and stat.S_IMODE(found.st_mode) == 0o700


def _places(environ: Mapping[str, str] | None = None) -> list[Path]:
    """Where the document's folder is made, the first, and where swept looks: XDG_RUNTIME_DIR of environ (this
    process's unless given) where it is an absolute path to a folder at 0700 this account owns, a link followed to the
    folder it names, SHM where this account can write there, then the per-user temporary directory; each once, by its
    real path."""
    import tempfile

    found: list[Path] = []
    runtime = (os.environ if environ is None else environ).get("XDG_RUNTIME_DIR", "")
    if os.path.isabs(runtime) and _private(runtime):
        found.append(Path(runtime))
    if os.path.isdir(SHM) and os.access(SHM, os.W_OK | os.X_OK):
        found.append(Path(SHM))
    found.append(Path(tempfile.gettempdir()))
    unique: dict[str, Path] = {}
    for each in found:
        unique.setdefault(os.path.realpath(each), each)
    return list(unique.values())


def swept() -> None:
    """Each folder in each of _places an aw vault left whose guard was killed with it, or its orphaned editor made
    again: by its name, LEFT, the person's own, a folder and no link, whatever its mode, whose pid is no process now;
    deleted, and said."""
    for root in _places():
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            found = LEFT.fullmatch(name)
            if found is None or int(found.group(1)) == os.getpid():
                continue
            folder = root / name
            try:
                mode = os.lstat(folder)
            except OSError:
                continue
            own = stat.S_ISDIR(mode.st_mode) and mode.st_uid == os.getuid()
            if not own or _lives(int(found.group(1))):
                continue
            try:
                shutil.rmtree(folder)
            except OSError as error:
                print(UNDELETED.format(folder=plain_text(str(folder)), why=error.strerror), file=sys.stderr)
            else:
                print(SWEPT.format(folder=plain_text(str(folder))), file=sys.stderr)


def _guard(folder: Path) -> Callable[[], None]:
    """A guard started on folder (GUARD), which deletes it once the write end of its pipe, which this process alone
    holds, is closed: by the call returned, which then waits for it, or by the kernel however this process ends.
    _Refused, NO_GUARD, where it cannot be started."""
    from claude_vm.runs import children

    end, held = os.pipe()
    try:
        guard = children.start_guard([sys.executable, "-I", "-c", GUARD, str(folder)], os.environ, end)
    except OSError as error:
        os.close(held)
        raise _Refused(NO_GUARD.format(why=error.strerror or error)) from None
    finally:
        os.close(end)

    def release() -> None:
        os.close(held)
        guard.wait()

    return release


def _edited_once(text: str, words: Sequence[str]) -> str:
    """text in a file at 0600 in a folder of its own named for this process, in the first of _places, under a guard
    (_guard), the editor run on it, and what it left; the folder deleted once the editor ends, however it ends, with a
    SIGTERM or SIGHUP held off till then (editor.held), then the guard let go of."""
    import tempfile

    with editor.held() as hold:
        folder = Path(tempfile.mkdtemp(prefix=f"{PREFIX}{os.getpid()}-", dir=_places()[0]))
        release: Callable[[], None] | None = None
        try:
            release = _guard(folder)
            path = folder / DOCUMENT
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                os.fchmod(out.fileno(), 0o600)
                out.write(text)
            return editor.edited(path, words, hold)
        finally:
            try:
                shutil.rmtree(folder)
            except OSError as error:
                print(UNDELETED.format(folder=plain_text(str(folder)), why=error.strerror), file=sys.stderr)
            if release is not None:
                release()


def _quitting(_number: int, _frame: object) -> None:
    raise KeyboardInterrupt


@contextlib.contextmanager
def _quit_as_ctrl_c() -> Iterator[None]:
    """SIGQUIT, a Ctrl-\\, raised as a KeyboardInterrupt for the block, as a Ctrl-C is, the handler found put back at
    its end; in the main thread alone."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = signal.signal(signal.SIGQUIT, _quitting)
    try:
        yield
    finally:
        signal.signal(signal.SIGQUIT, signal.SIG_DFL if previous is None else previous)


def _applied(current: Mapping[str, Secret], found: Sequence[tuple[str, Secret | None]]) -> dict[str, Secret]:
    """current with each change of found made: a value put, or None taken out."""
    written = dict(current)
    for entry, value in found:
        if value is None:
            written.pop(entry, None)
        else:
            written[entry] = value
    return written


def edit(host: str | None) -> int:
    """No name: the document in the editor, and once it ends its changes to what it showed written as one write of
    the whole vault, compare-and-swap on the map last read (sealed.write). A line refused is said by its number, and
    a write another command made meanwhile (sealed.Changed) by MEANWHILE, the vault read again; either way the
    document is offered again as left. Refused with no terminal, before anything is read."""
    from claude_vm.tui import typed

    if _terminal() is None:
        return _refused(said(NO_TERMINAL, {"vault": Line("vault", host_flag=host or "")}))
    words = editor.private(editor.command())
    opened = open_vault(host)
    rows = _rows(opened)
    current = opened.secrets_map
    text = document(opened, rows)
    while True:
        text = _edited_once(text, words)
        found, refusals = changes(text, rows, opened.secrets_map)
        question = AGAIN
        if not refusals and not found:
            print(UNCHANGED)
            return EXITS["done"]
        if not refusals:
            try:
                sealed.write(opened.home, opened.key, _applied(current, found), expect=current)
                break
            except sealed.Changed:
                reread = sealed.read(opened.home, opened.key)
                if reread is None:
                    raise
                current, refusals, question = reread, [MEANWHILE], AGAIN_MEANWHILE
        for each in refusals:
            print(f"error: {each}", file=sys.stderr)
        with _quit_as_ctrl_c():
            _write(question)
            answer = typed.read(sys.stdin)
        if not answer or answer.strip().lower() in ("n", "no"):
            print(NOTHING, file=sys.stderr)
            return EXITS["refused"]
    for entry, value in found:
        each, owner = secrets.parsed(entry)
        print((TAKEN_OUT if value is None else PUT).format(secret=_said(each, owner)))
    return EXITS["done"]


def rotation(host: str | None) -> int:
    """--rotate: the vault sealed to a new key by vaultkey.rotate, the fleet's lock held exclusively meanwhile, so
    that no run lives while it rotates and none starts. Held, raised, where a run holds the fleet. Cut short once the
    vault is sealed to the new key, where that key is is said, exit 130 for a Ctrl-C and 2 for any other raise."""
    keyed = _keyed(host)
    named = {"key_file": keyed.key_file, "key_command": keyed.key_command, "environ": os.environ}
    vaultkey.rotatable(keyed.home, **named, program_root=PROGRAM_ROOT)
    typed = printer.line("vault", {"rotate": True}, refused=False)
    rotated = None
    try:
        with locks.exclusive(paths.state(keyed.home), typed):
            rotated = vaultkey.rotate(keyed.home, **named, program_root=PROGRAM_ROOT)
        print(_rotated(keyed, rotated))
    except vaultkey.Resealed as cut:
        print(str(cut), file=sys.stderr)
        return EXITS["cancelled"] if cut.interrupted else EXITS["failed"]
    except KeyboardInterrupt:
        if rotated is None:
            raise
        print(_rotated(keyed, rotated))
        return EXITS["cancelled"]
    return EXITS["done"]


def _rotated(keyed: _Keyed, rotated: tuple[Path, Path]) -> str:
    """ROTATED for the key file and the old key's file rotated gives, with ROTATED_NAMED where vault_key_file names
    the key file, which something else may read too."""
    file = plain_text(str(rotated[0]))
    said_ = ROTATED.format(file=file, old=plain_text(str(rotated[1])))
    named = vaultkey.place(keyed.home, keyed.key_file, environ=os.environ) != paths.key_file(keyed.home)
    return said_ + ROTATED_NAMED.format(file=file) if named else said_


def vault(run: Any, **given: Any) -> int:
    """aw vault's handler, as words.py's row names it: --list lists, a name puts one or with --remove takes it out, no
    name opens the editor, and --rotate seals the vault to a new key. Returns the exit status."""
    name, host = given.get("name") or None, given.get("host") or None
    swept()
    try:
        if lock_sets.locks_for("vault", {"rotate": given.get("rotate") is True}) == lock_sets.FLEET:
            return rotation(host)
        if given.get("list") is True:
            return listing(open_vault(host))
        if name is None:
            return edit(host)
        if given.get("remove") is True:
            return removal(name, host)
        return put(name, host, given.get("file") or None)
    except editor.Stopped:
        print(editor.STOPPED, file=sys.stderr)
        return EXITS["cancelled"]
    except KeyboardInterrupt:
        print(NOTHING, file=sys.stderr)
        return EXITS["cancelled"]
    except model.Refused as refused:
        for note in refused.notes:
            print(f"{note.level}: {note.text}", file=sys.stderr)
        return _refused(str(refused))
    except REFUSALS as refused:
        return _refused(str(refused))
