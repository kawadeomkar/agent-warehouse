"""init --import's files (§16.9): an export opened with this computer's own key or the passphrase asked (export.read),
its files staged in a folder beside the fleet's place and read there by the fleet's own readers, what is shown of its
hosts before the yes, and the folder renamed into its place with the vault sealed to a key of this computer's own.
Every refusal is a `Refused`, one sentence; a staging that ends unwritten leaves the home as it was."""

from __future__ import annotations

import contextlib
import os
import shutil
import stat
import tempfile
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from claude_vm.fleet import export, files, hosts, machines, mark, overrides, paths, record, registry, sealed, vaultkey
from claude_vm.pve import pin
from claude_vm.schema.printer import said
from claude_vm.schema.words import PLACEHOLDER, Line
from claude_vm.secret import Secret
from claude_vm.text import one_line, plain_text

NOT_STAGED = (export.MANIFEST, export.KEY, export.HOP_KEYS)
SAID_MOST = 100
MOST_IMPORTED = 2 * export.MOST_TOTAL
NOTHING = "nothing is imported"

HERE = (
    "error: {folder} holds the fleet {here} already, and the export is the fleet {there}'s: {nothing}; import it into a"
    " home of its own, which {variable} names"
)
HERE_ALREADY = (
    "error: {folder} holds the fleet {fleet} already, which is the export's: {nothing}, and it is kept as it is"
)
HERE_UNREAD = "error: {folder} is there already, and holds no fleet this program reads: {nothing}"
DIFFERS = "error: the export's {manifest} names the fleet {named}, and its {record} the fleet {held}: {nothing}"
NO_HOST = "error: the export holds no host's folder: {nothing}"
CONTROLLERS = (
    "error: the export is a control VM's scheduled export, which a computer's import does not read: {nothing}; a"
    " control VM made again reads it"
)
MARK = "error: the host {name}'s pool {pool}: {sentence}; {nothing}"
SHOWN = "The export holds the fleet {fleet}, made {made} by {version}:"
KEY_LISTED = "this computer's public key ({file}) is in vm_ssh_public_keys, which the VMs take at configure"
KEY_UNLISTED = (
    "this computer's public key ({file}) is not in vm_ssh_public_keys as the fleet's files set it: on a computer the"
    " VMs take a key of already, add it there ({settings}), then {configure} puts it on them"
)
NO_KEY = (
    "this computer has no public key at {file}, which vm_ssh_public_keys gives the VMs when the fleet's files list"
    " none: make one with ssh-keygen -t ed25519, add it to vm_ssh_public_keys on a computer the VMs take a key of"
    " already ({settings}), then {configure} puts it on them"
)
ALIASES = "{line}   writes the aliases of the VMs on {host} to this computer's SSH config"
NOT_CURRENT = "the fleet has several hosts and none is this computer's current one: {host} makes one current"


class Refused(ValueError):
    """The export cannot be imported as asked: the sentence says why, never a secret."""


@dataclass(frozen=True)
class Export:
    """An export opened: its fleet's ID, when and by which program it was made, the members to stage (all but the
    manifest, the export's own key and its hops' keys), that key, which opens the vault the export carries, and the
    hops' keys member as it lies, which a controller's import keeps (control/handover.py's _hops_kept)."""

    fleet: str
    made: str
    version: str | None
    members: Mapping[str, bytes]
    key: Secret
    hops: bytes = b""


def _said(found: str | os.PathLike[str]) -> str:
    return plain_text(os.fspath(found))


def sentence(error: BaseException) -> str:
    """error's sentence, said once as an error."""
    return f"error: {str(error).removeprefix('error: ')}"


def source(path: Path) -> bytes:
    """path's bytes, MOST_IMPORTED at most, a fleet's export's bound (a control VM's, larger, is no import's); Refused
    where it is no plain file, is larger by its size before a byte is read, or cannot be read."""
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as error:
        why = plain_text(error.strerror or type(error).__name__)
        raise Refused(f"error: {_said(path)} cannot be read ({why}): {NOTHING}") from None
    with os.fdopen(handle, "rb") as stream:
        seen = os.fstat(stream.fileno())
        if not stat.S_ISREG(seen.st_mode):
            raise Refused(f"error: {_said(path)} is no plain file: {NOTHING}")
        if seen.st_size > MOST_IMPORTED:
            raise Refused(f"error: {_said(path)} is larger than a fleet's export, {MOST_IMPORTED} bytes: {NOTHING}")
        return stream.read(MOST_IMPORTED + 1)


def own_key(home: paths.Home, environ: Mapping[str, str]) -> tuple[Secret | None, Path]:
    """This computer's key for the fleet at home, as every run finds it (vaultkey.open, client.yml's vault_key_file and
    vault_key_command), or None where there is none; and the place make_key writes one. Refused as vaultkey refuses."""
    try:
        key_file, key_command = overrides.vault_key(overrides.resolve(home, None, environ=environ))
        place = vaultkey.place(home, key_file, environ=environ)
        try:
            return vaultkey.open(home, key_file=key_file, key_command=key_command, environ=environ), place
        except vaultkey.NoKey:
            return None, place
    except (sealed.Refused, overrides.Refused, paths.Refused) as error:
        raise Refused(sentence(error)) from None


def opened(data: bytes, keys: Sequence[Secret], ask: Callable[[], Secret | None]) -> Export:
    """The export data, opened with the first of keys or the passphrase ask gives (export.read). Refused as read
    refuses."""
    try:
        members = export.read(data, keys, ask)
    except export.Refused as refused:
        raise Refused(str(refused)) from None
    manifest = export.manifest_of(members)
    if manifest.get("mode") == export.CONTROLLER:
        raise Refused(CONTROLLERS.format(nothing=NOTHING))
    try:
        key = members[export.KEY].decode("ascii").strip()
    except UnicodeDecodeError:
        raise Refused(f"error: the export's {export.KEY} is no age key: {NOTHING}") from None
    made, version = manifest.get("made"), manifest.get("version")
    return Export(
        str(manifest["fleet"]),
        one_line(made if isinstance(made, str) else "at a time it does not say", SAID_MOST),
        one_line(version, SAID_MOST) if isinstance(version, str) else None,
        {name: data for name, data in members.items() if name not in NOT_STAGED},
        Secret(key),
        members.get(export.HOP_KEYS, b""),
    )


def present(home: paths.Home, fleet: str) -> None:
    """Refused where home holds a fleet folder already: another fleet's, naming both, this one's, or none read."""
    folder = paths.fleet_dir(home)
    if not os.path.lexists(folder):
        return
    try:
        found = record.read(home)
    except record.Refused:
        found = None
    if found is None:
        raise Refused(HERE_UNREAD.format(folder=_said(folder), nothing=NOTHING))
    if found.fleet == fleet:
        raise Refused(HERE_ALREADY.format(folder=_said(folder), fleet=fleet, nothing=NOTHING))
    raise Refused(
        HERE.format(folder=_said(folder), here=found.fleet, there=fleet, nothing=NOTHING, variable=paths.VARIABLE)
    )


def _missing(path: Path) -> list[Path]:
    """path and each folder above it that is not there, the deepest first."""
    found = []
    while not os.path.lexists(path) and path.parent != path:
        found.append(path)
        path = path.parent
    return found


def _new(path: Path, data: bytes, mode: int) -> None:
    """data in a new file at path, O_EXCL and never through a link, at mode whatever the umask."""
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        os.fchmod(handle, mode)
        view = memoryview(data)
        while view:
            view = view[os.write(handle, view) :]
    finally:
        os.close(handle)


def _members_written(where: paths.Home, members: Mapping[str, bytes]) -> None:
    """Each member export.read returned, by its name, under where's fleet folder: an anchor at the mode the hosts'
    writer gives one, any other file at FILE_MODE."""
    folder = paths.fleet_dir(where)
    for name, data in members.items():
        if name in NOT_STAGED:
            continue
        path = folder / name
        files.folder(path.parent)
        mode = hosts.ANCHOR_MODE if path.name in (hosts.ANCHOR, hosts.STAGED) else paths.FILE_MODE
        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
        with os.fdopen(handle, "wb") as stream:
            os.fchmod(handle, mode)
            stream.write(data)


def swept(root: Path) -> None:
    """Each staging folder in root that no live import holds (its lock is free, runs/locks.py's folder_held), taken
    out: what an import killed past its handlers left. Nothing else of root is opened."""
    from claude_vm.runs import locks

    try:
        entries = list(os.scandir(root))
    except OSError:
        return
    for entry in entries:
        if not entry.name.startswith(paths.STAGED_PREFIX) or not entry.is_dir(follow_symlinks=False):
            continue
        try:
            handle = locks.folder_held(entry.path)
        except OSError:
            continue
        if handle is not None:
            try:
                shutil.rmtree(entry.path, ignore_errors=True)
            finally:
                locks.folder_let_go(handle)


def _held_folder(root: Path) -> tuple[Path, int]:
    """A new staging folder in root, locked by this process until locks.folder_let_go (swept's lock); made again where a
    sweep took it between its making and its lock, and taken out where it cannot be locked."""
    from claude_vm.runs import locks

    for _ in range(3):
        folder = Path(tempfile.mkdtemp(prefix=paths.STAGED_PREFIX, dir=root))
        try:
            handle = locks.folder_held(folder)
        except FileNotFoundError:
            continue
        except OSError as error:
            shutil.rmtree(folder, ignore_errors=True)
            raise OSError(f"the staging folder {_said(folder)} could not be locked ({error})") from None
        if handle is None:
            continue
        with contextlib.suppress(FileNotFoundError):
            if os.path.samestat(os.fstat(handle), os.lstat(folder / locks.FOLDER_LOCK)):
                return folder, handle
        locks.folder_let_go(handle)
    raise OSError(f"no staging folder of its own could be made in {_said(root)}")


class Interrupts:
    """The import's one handler of SIGINT, SIGTERM, SIGHUP and SIGQUIT, set once by taken() in the main thread, the
    handlers found put back at its end (§16.9): the first is a Ctrl-C (KeyboardInterrupt), those after it none, one
    ignored on the way in stays ignored. Within held() it only takes note, and the first noted is raised as the
    outermost hold ends, as the run's ladder holds its own (runs/attached.py's _held)."""

    SIGNALS = ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT")

    def __init__(self) -> None:
        self.found: dict[int, Any] = {}
        self.holding = 0
        self.noted: list[int] = []
        self.came = False

    @contextlib.contextmanager
    def taken(self) -> Generator[Interrupts]:
        import signal
        import threading

        self.noted.clear()
        self.came = False
        try:
            if threading.current_thread() is threading.main_thread():
                self._set()
            yield self
        finally:
            while self.found:
                number, handler = self.found.popitem()
                signal.signal(number, signal.SIG_DFL if handler is None else handler)

    def _set(self) -> None:
        """The handler set for each of SIGNALS not ignored, the one found kept first: a function of its own, so a raise
        at its loop's back edge comes out at taken()'s call, which its try covers (§16.8)."""
        import signal

        for name in self.SIGNALS:
            number = getattr(signal, name)
            if (previous := signal.getsignal(number)) is not signal.SIG_IGN:
                self.found[number] = previous
                signal.signal(number, self._handled)

    def _handled(self, signum: int, _frame: object) -> None:
        if self.holding:
            self.noted.append(signum)
            return
        self._raised()

    def _raised(self) -> None:
        if not self.came:
            self.came = True
            raise KeyboardInterrupt

    @contextlib.contextmanager
    def held(self) -> Generator[None]:
        self.holding += 1
        try:
            yield
        finally:
            self.ended()

    def ended(self) -> None:
        """A hold ended: the first signal noted under it raised, where no hold is left."""
        self.holding -= 1
        if not self.holding and self.noted:
            self.noted.clear()
            self._raised()


INTERRUPTS = Interrupts()


@contextlib.contextmanager
def staged(home: paths.Home, found: Export) -> Generator[paths.Home]:
    """found's files written into a new folder in home's root (paths.staging), locked as its own, with this computer's
    client.yml beside them for the readers, for the block; the folder taken out at its end, and each folder made for it
    above. Its making and its removal are each held whole (INTERRUPTS): a signal is raised once either ends. The
    removal's count goes up as the finally's first statement, no call before it where a pending signal would be run."""
    from claude_vm.runs import locks

    missing = _missing(home.root)
    folder, handle = None, None
    try:
        with INTERRUPTS.held():
            try:
                files.folder(home.root)
                folder, handle = _held_folder(home.root)
            except (files.Unsafe, OSError) as error:
                said_error = sentence(error) if isinstance(error, files.Unsafe) else f"error: {error}: {NOTHING}"
                raise Refused(said_error) from None
        try:
            where = paths.staging(home, folder)
            _members_written(where, found.members)
            client = paths.client_file(home)
            if os.path.isfile(client) and not os.path.islink(client):
                _new(paths.client_file(where), client.read_bytes(), paths.FILE_MODE)
            yield where
        except OSError as error:
            staging = f"the export's files could not be staged in {_said(folder)} ({error})"
            raise Refused(f"error: {staging}: {NOTHING}") from None
    finally:
        INTERRUPTS.holding += 1
        try:
            _taken_out(folder, missing)
            if handle is not None:
                locks.folder_let_go(handle)
        finally:
            INTERRUPTS.ended()


def _taken_out(folder: Path | None, missing: Sequence[Path]) -> None:
    """folder removed whole, then each of missing that is empty, the deepest first."""
    if folder is not None:
        shutil.rmtree(folder, ignore_errors=True)
    for made in missing:
        with contextlib.suppress(OSError):
            os.rmdir(made)


def held(where: paths.Home, found: Export) -> record.FleetRecord:
    """The staged fleet.json, once it is in a format this program reads and names the manifest's fleet."""
    try:
        kept = record.read(where)
    except record.Refused as error:
        raise Refused(sentence(error)) from None
    if kept is None:
        raise Refused(f"error: the export lacks {record.FILE}: {NOTHING}")
    refusal = record.refuse_newer(kept, record.KNOWN)
    if refusal is not None:
        raise Refused(sentence(ValueError(refusal)))
    if kept.fleet != found.fleet:
        raise Refused(
            DIFFERS.format(
                manifest=export.MANIFEST, named=found.fleet, record=record.FILE, held=kept.fleet, nothing=NOTHING
            )
        )
    return kept


def pinned(name: str, fields: hosts.HostFile, anchor: str | None) -> str:
    """What a host's files pin its API's certificate to, as the import shows it before the yes: each certificate its
    anchor's context verifies against (pin.anchor_fingerprints), and the one it must present where one is recorded."""
    if anchor is None:
        return (
            "no anchor in the export: its API is checked against this computer's own certificate authorities"
            " (certifi's and tls_ca_file's), its name checked"
        )
    try:
        loaded = pin.anchor_fingerprints(anchor)
    except ValueError:
        raise Refused(f"error: the host {name}'s anchor holds no certificate this program can use: {NOTHING}") from None
    kind = "its node's certificate" if fields.trust_kind == "node" else "its CA"
    said_loaded = ", ".join(f"SHA-256 {each}" for each in loaded)
    count = "1 certificate" if len(loaded) == 1 else f"{len(loaded)} certificates"
    line = f"its anchor ({kind}) pinned, verified against {count}: {said_loaded}"
    if fields.fingerprint:
        line += f"; the certificate it presents must be SHA-256 {fields.fingerprint.upper()}"
    return line


def names(where: paths.Home, environ: Mapping[str, str]) -> list[str]:
    """The staged hosts' names; Refused where there is none."""
    found = hosts.Layout(where, environ).folders()
    if not found:
        raise Refused(NO_HOST.format(nothing=NOTHING))
    return found


def shown(where: paths.Home, found: Export, environ: Mapping[str, str]) -> list[str]:
    """What is shown before the yes: the fleet, each host's address with the certificate it pins, and each listed
    machine's address, read from the staged files by their own readers. Refused as they refuse."""
    from claude_vm.hosts import model

    layout = hosts.Layout(where, environ)
    version = f"the release {found.version}" if found.version else "a checkout"
    lines = [SHOWN.format(fleet=found.fleet, made=found.made, version=version)]
    try:
        for name in names(where, environ):
            reached = hosts.reach(layout, model.Request(host=name, lenient=True))
            fields = reached.fields
            lines.append(f"  host {name} at {fields.address}:{fields.api_port}, {pinned(name, fields, reached.anchor)}")
        for machine in machines.load(where, vms=()):
            lines.append(f"  machine {machine.name} at {machine.address}")
    except (hosts.Refused, machines.Refused, overrides.Refused, paths.Refused) as error:
        raise Refused(f"{sentence(error)}: {NOTHING}") from None
    return lines


def mark_refusal(name: str, pool: str, comment: str, kept: record.FleetRecord) -> str | None:
    """None where the pool's comment carries the staged fleet's mark with no control VM (mark.refusal); else the
    import's sentence, naming the host and its pool."""
    refusal = mark.refusal(comment, kept)
    if refusal is None:
        return None
    return MARK.format(name=name, pool=pool, sentence=refusal.removeprefix("error: "), nothing=NOTHING)


def written(
    home: paths.Home,
    where: paths.Home,
    found: Export,
    own: Secret | None,
    place: Path,
    command: str,
    environ: Mapping[str, str],
    then: Callable[[], None] = lambda: None,
) -> list[str]:
    """where's fleet folder renamed into home's, its vault sealed first to own, or to a key make_key writes at place
    (the key's making, and the rename with then called as it returns, each whole under the run's HOLD), under home's
    fleet lock, home held to have no fleet folder again; then client.yml's current host, where none is set and the
    fleet has one host. What was written, as lines say it. Refused, nothing left of it, where it cannot be: a made key
    goes, but beside a fleet folder."""
    from claude_vm.runs import locks
    from claude_vm.runs.whole import HOLD

    made = False
    try:
        with locks.exclusive(paths.state(home), command):
            present(home, found.fleet)
            try:
                key = own
                if key is None:
                    with HOLD:
                        key, made = vaultkey.make_key(place, undone=True), True
                sealed.reseal(where, found.key, key, then=lambda: None)
                with HOLD:
                    os.rename(paths.fleet_dir(where), paths.fleet_dir(home))
                    then()
            except BaseException:
                if made and not os.path.lexists(paths.fleet_dir(home)):
                    with contextlib.suppress(OSError):
                        os.unlink(place)
                raise
    except (sealed.Refused, locks.Held) as error:
        raise Refused(f"{sentence(error)}: {NOTHING}") from None
    except OSError as error:
        raise Refused(f"error: {_said(paths.fleet_dir(home))} could not be written ({error}): {NOTHING}") from None
    lines = [f"wrote {_said(paths.fleet_dir(home))}: the fleet {found.fleet}, its vault sealed to this computer's key"]
    lines.append(f"{'kept' if own is not None else 'made'} this computer's key, {_said(place)}")
    return [*lines, *_current(home, environ)]


def _current(home: paths.Home, environ: Mapping[str, str]) -> list[str]:
    layout = hosts.Layout(home, environ)
    folders = layout.folders()
    try:
        if layout.current_name():
            return []
        if len(folders) > 1:
            return [said(NOT_CURRENT, {"host": Line("host", {"name": PLACEHOLDER})})]
        hosts.make_current(layout, folders[0], overrides.read(home, None, environ=environ).client.digest)
    except (hosts.Refused, overrides.Refused, paths.Refused) as error:
        return [f"note: client.yml's current host is not set ({str(error).removeprefix('error: ')})"]
    return [f"wrote {_said(paths.client_file(home))}: {folders[0]} is this computer's current host"]


def _key_words(line: str) -> tuple[str, ...]:
    return tuple(line.split()[:2])


def key_said(home: paths.Home, host: str, environ: Mapping[str, str], *, several: bool) -> str:
    """Whether this computer's public key is in vm_ssh_public_keys as the fleet's files set it for host, in one line:
    its lines name host where the fleet has several."""
    flag = host if several else ""
    file = paths.user_home(environ) / ".ssh" / "id_ed25519.pub"
    mine = registry.this_computers_key(user_home=paths.user_home(environ))
    value = overrides.resolve(home, host, environ=environ)["vm_ssh_public_keys"]
    fields = {
        "file": _said(file),
        "settings": Line("settings", {"name": "vm_ssh_public_keys", "value": PLACEHOLDER}, host_flag=flag),
        "configure": Line("deploy", {"only": "configure"}, host_flag=flag),
    }
    if not mine:
        return said(NO_KEY, fields)
    listed = value.value if value.layer != "default" and isinstance(value.value, (list, tuple)) else ()
    if _key_words(mine[0]) in {_key_words(str(each)) for each in listed}:
        return said(KEY_LISTED, fields)
    return said(KEY_UNLISTED, fields)


def aliases(names_given: Sequence[str]) -> list[str]:
    """The line that writes the aliases, for each host, its flag where the fleet has several."""
    several = len(names_given) > 1
    return [
        said(ALIASES, {"line": Line("deploy", {"only": "ssh-config"}, host_flag=name if several else ""), "host": name})
        for name in names_given
    ]
