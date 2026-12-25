"""The saves a destroy sealed on a controller, collected at its client (docs/architecture/engine/11-control.md §16.11):
each fetched down the bridge's bulk channel into a file of its own, held to its header's size and digest, opened with
this computer's key (KEY, in the client's state folder) and unpacked by guest/export.py's bounded unpacker into this
computer's destroy_sessions_dir (root), then removed on the controller by the digest of what it sealed: each a destroy
said (after), every save waiting (sync), an export kept whole (exported); at the hand-over, KEY and a recovery key."""

from __future__ import annotations

import contextlib
import hashlib
import os
import stat
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import IO, TYPE_CHECKING, Final, cast

from claude_vm.control.client import state, transport
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.fleet.sealed import Identity
    from claude_vm.guest.export import Unsealed

KEY: Final = "saves_key"
KEY_MOST: Final = 4096
KEY_LINE: Final = "AGE-SECRET-KEY-1"
LIST: Final = "save.list"
KIND: Final = "kind"
COLLECTED: Final = "save.collected"
BULK: Final = "bulk {save}"
PART: Final = ".{save}.sealed"
STEP: Final = 1 << 20
COLLECTED_LINE: Final = "{vm}: collected from the controller's save {save}. {line}"
WAITS: Final = (
    "{vm}: its Claude Code sessions wait on the controller as save {save}, sealed to the computer that holds its key,"
    " which collects them."
)
UNCOLLECTED: Final = (
    "{vm}: its Claude Code sessions wait on the controller as save {save}: they could not be collected here ({why})."
)
KEPT: Final = (
    "{vm}: the controller still keeps save {save}, collected here, as it could not be told so ({why}); it is collected"
    " again later."
)
KEYLESS: Final = "error: this computer holds no key to the controller's saves: nothing was collected"
UNREADABLE: Final = "this computer's key to the controller's saves, {path}, cannot be read: {why}"
UNKEYED: Final = "error: {why}: nothing was collected"
UNNAMED: Final = "error: the controller named a save of {vm} that is no save's name ({save}): it was not collected"
STOPPED: Final = "error: the collection was stopped: the saves not collected here wait on the controller"
UNLISTED: Final = "error: the controller's saves could not be listed ({why}): nothing was collected"
EXPORT: Final = "export"
HANDBACK: Final = "handback"
EXPORT_FILE: Final = "export-{stamp}-{save}.age"
HANDBACK_FILE: Final = "handback-{stamp}-{save}.age"
EXPORT_COLLECTED: Final = (
    "The control VM's export {save} is collected into {path}: copy it apart from this computer, as the recovery key"
    " opens it without it."
)
EXPORT_WAITS: Final = (
    "The control VM's export {save} waits there: name a folder of this computer's in the setting control_export_dir"
    " for control sync to collect it into."
)
EXPORT_UNCOLLECTED: Final = "The control VM's export {save} waits there: it could not be collected here ({why})."
EXPORT_UNFLEETED: Final = (
    "The control VM's export {save} was made before the control VM was handed the fleet, so {take_over} refuses it:"
    " the control VM makes its next export at {due}; run {sync} again after then."
)
EXPORT_UNFLEETED_UNDUE: Final = (
    "The control VM's export {save} was made before the control VM was handed the fleet, so {take_over} refuses it:"
    " run {sync} again once the control VM has made its next export."
)

Opening = Callable[[str], transport.Session]
Connect = Callable[[state.Controller, Path], transport.Session]


class Failed(Exception):
    """Why a save was not collected, one sentence."""


def root(environ: Mapping[str, str] | None = None) -> Path:
    """Where a save is collected: this computer's own destroy_sessions_dir (its client.yml), held as a destroy at a
    computer holds it (destroy.sessions_dir), its default where it is empty; ValueError, with why, otherwise."""
    from claude_vm.engine import destroy
    from claude_vm.fleet import overrides, paths

    env = os.environ if environ is None else environ
    settings = overrides.resolve(paths.home(destroy.PROGRAM_ROOT, env), None, environ=env)
    return destroy.sessions_dir(settings, env)


def identity(controller: state.Controller) -> object | None:
    """This computer's key to the controller's saves: KEY in its state folder, the account's alone, in age's identity
    file form (key_of); None where there is none, Failed, with why, where it is there but cannot be read."""
    return _identity(controller.folder / KEY)


def _identity(path: Path) -> object | None:
    if not os.path.lexists(path):
        return None
    try:
        if not state.held(path):
            raise Failed("it is no file of this account's alone")
        with open(path, "rb") as stream:
            return key_of(stream.read(KEY_MOST + 1))
    except OSError as error:
        raise Failed(printer.said(UNREADABLE, {"path": path, "why": error.strerror or error})) from None
    except Failed as failed:
        raise Failed(printer.said(UNREADABLE, {"path": path, "why": failed})) from None


def minted() -> tuple[str, str]:
    """A new age key: its identity file's line, a secret, and its recipient, age1..., what a save is sealed to."""
    from claude_vm.fleet import sealed

    made = sealed.age().x25519.Identity.generate()
    return str(made), _public_of(made)


def _public_of(key: Identity) -> str:
    """key's recipient, age1...: what a save is sealed to, which the controller keeps (Saves.keep); minted's,
    ensured's and recipient_of's alone (the public-half scan, MINTS)."""
    return str(key.to_public())


def recipient_of(key: object) -> str:
    """The recipient of key, an identity as identity reads it: the one rebuilt.read opened an export with (card L73)."""
    return _public_of(cast("Identity", key))


def ensured(folder: Path) -> str:
    """This computer's recipient for the controller's saves: KEY in folder, made at 0600 where none is; Failed, with
    why, where it is there but cannot be read."""
    from claude_vm import store as atomic

    path = folder / KEY
    if not os.path.lexists(path):
        line, made = minted()
        atomic.replace(path, f"# this computer's key to the controller's saves\n{line}\n", 0o600)
        return made
    found = _identity(path)
    if found is None:
        raise Failed(printer.said(UNREADABLE, {"path": path, "why": "it is gone"}))
    return _public_of(cast("Identity", found))


def key_of(data: bytes) -> object:
    """The key of an age identity file, the form age-keygen writes and age -d -i reads, which KEY is written in: lines
    of # and blank lines passed over, then exactly one KEY_LINE line; Failed, with why, otherwise."""
    from claude_vm.fleet import sealed

    if len(data) > KEY_MOST:
        raise Failed(f"it is longer than the {KEY_MOST} bytes a key's file is")
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        raise Failed("it is not plain text") from None
    keys = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
    if len(keys) != 1 or not keys[0].startswith(KEY_LINE):
        raise Failed(f"it holds {len(keys)} lines besides its comments, not one {KEY_LINE} line")
    age = sealed.age()
    try:
        return age.x25519.Identity.from_str(keys[0])
    except age.IdentityError:
        raise Failed(f"its {KEY_LINE} line is no age key") from None


def collect(save: str, root: Path, key: object, bulk: Opening) -> Unsealed:
    """save fetched on the bulk channel bulk opens into a file of its own under root, held to its header's size and
    digest, then opened with key and unpacked under root (export.unseal): Failed with why, the file this call made
    removed either way. A save not of the service's NAME is refused before any path is made of it."""
    from claude_vm.control.service.saves import NAME
    from claude_vm.guest import export

    if not NAME.fullmatch(save):
        raise Failed("the controller named no save of a save's form")
    _above(root)
    part = root / PART.format(save=save)
    made: list[Path] = []
    try:
        _fetched(save, part, bulk, made)
        with open(part, "rb") as source:
            return export.unseal(source, key, root)
    except export.Failed as failed:
        raise Failed(str(failed)) from None
    finally:
        if made:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(part)


def _fetched(save: str, part: Path, bulk: Opening, made: list[Path], most: int | None = None) -> None:
    from claude_vm.guest import export

    said = f"{export.MOST_BYTES >> 30}G" if most is None else f"{most} bytes"
    most = export.sealed_size() if most is None else most
    try:
        session = bulk(save)
    except transport.Lost as lost:
        raise Failed(f"the controller could not be reached: {lost.why}") from None
    try:
        try:
            head = session.head()
        except transport.Lost as lost:
            raise Failed(f"the controller sent no save: {lost.why}") from None
        size, digest = head.get("size"), head.get("digest")
        if head.get("save") != save or type(size) is not int or size < 0 or not isinstance(digest, str):
            raise Failed("the controller sent no header of its size and digest")
        if size > most:
            raise Failed(f"its header says {size} bytes, more than a sealed save of {said} may be")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        try:
            handle = os.open(part, flags, 0o600)
        except OSError as error:
            raise Failed(f"{part} could not be made: {error.strerror or error}") from None
        made.append(part)
        with os.fdopen(handle, "wb") as out:
            got = _copied(session, out, size)
    finally:
        session.close()
    if got > size:
        raise Failed("the controller sent more than its header says")
    if got != size:
        raise Failed(f"the controller sent {got} of the {size} bytes its header says")
    if _digest(part) != digest:
        raise Failed("what the controller sent is not what its header's digest says")


def _copied(session: transport.Session, out: IO[bytes], size: int) -> int:
    got = 0
    while chunk := session.take(min(STEP, size - got + 1)):
        got += len(chunk)
        if got > size:
            break
        out.write(chunk)
    return got


def _digest(path: Path) -> str:
    found = hashlib.sha256()
    with open(path, "rb") as stream:
        while block := stream.read(STEP):
            found.update(block)
    return found.hexdigest()


def exports_root(environ: Mapping[str, str] | None = None) -> Path | None:
    """Where a control VM's export is collected: control_export_dir (this computer's client.yml), absolute, in neither
    the fleet's folder nor a git work tree, which a person copies or a commit may publish; None where it is empty;
    Failed, with why, otherwise."""
    from claude_vm.engine import destroy
    from claude_vm.fleet import export, overrides, paths

    env = os.environ if environ is None else environ
    home = paths.home(destroy.PROGRAM_ROOT, env)
    try:
        folder = str(overrides.resolve(home, None, environ=env)["control_export_dir"].value or "")
    except ValueError as error:
        raise Failed(str(error)) from None
    if not folder:
        return None
    if paths.inside(folder, paths.fleet_dir(home)):
        raise Failed("control_export_dir is in the fleet's folder, which a person copies and may publish")
    there = Path(folder)
    while not there.is_dir() and there.parent != there:
        there = there.parent
    top = export.work_tree(there)
    if top is not None:
        raise Failed(f"control_export_dir is in the git work tree {top}, which a commit may publish")
    return Path(folder)


def exported(save: str, root: Path, key: object, bulk: Opening) -> tuple[Path, str]:
    """The export save fetched on the bulk channel into root as a file of its own, held to its header's size and
    digest, opened with key by the base's reader (fleet/export.py's read) as a control VM's, then kept whole under a
    name of its own, never over a file: its path and the SHA-256 of what it seals. Failed with why, the file it
    fetched into removed either way."""
    kept, opened, _ = _exported(save, root, key, bulk)
    return kept, opened


def _exported(save: str, root: Path, key: object, bulk: Opening) -> tuple[Path, str, dict[str, bytes]]:
    """exported's path and digest, and the fleet's folder the export carries by member name."""
    from claude_vm.control.service.saves import NAME
    from claude_vm.fleet import export
    from claude_vm.secret import Secret

    if not NAME.fullmatch(save):
        raise Failed("the controller named no save of a save's form")
    _above(root)
    part = root / PART.format(save=save)
    made: list[Path] = []
    try:
        _fetched(save, part, bulk, made, export.MOST_SOURCE)
        with open(part, "rb") as source:
            data = source.read(export.MOST_SOURCE + 1)
        try:
            members, opened = export.read_digested(data, [Secret(str(key))], lambda: None)
        except export.Refused as refused:
            raise Failed(str(refused).removeprefix("error: ")) from None
        if export.manifest_of(members).get("mode") != export.CONTROLLER:
            raise Failed("it opens to no control VM's export")
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        kept = root / EXPORT_FILE.format(stamp=stamp, save=save)
        try:
            os.link(part, kept, follow_symlinks=False)
        except OSError as error:
            raise Failed(f"{kept} could not be made: {error.strerror or error}") from None
        return kept, opened, _fleet_folder(members)
    finally:
        if made:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(part)


def _fleet_folder(members: Mapping[str, bytes]) -> dict[str, bytes]:
    """The members of an export's fleet's folder (export.folder_member), by name: a function of its own (§16.8)."""
    from claude_vm.fleet import export

    return {name: data for name, data in members.items() if export.folder_member(name)}


def handed_back(controller: state.Controller, control_dir: Path, save: str, bulk: Opening | None = None) -> Path:
    """The retire's hand-back save (HANDBACK) fetched on the bulk channel into the controller's client folder, held to
    its header's size and digest, kept whole under a name of its own and never opened here: the import opens it once
    (§16.11). Its path; Failed with why, the file it fetched into removed either way."""
    from claude_vm.control.service.saves import NAME
    from claude_vm.fleet import export

    if not NAME.fullmatch(save):
        raise Failed("the controller named no save of a save's form")
    root = controller.folder
    _above(root)
    part = root / PART.format(save=save)
    made: list[Path] = []
    try:
        _fetched(save, part, bulk or _bulk(controller, control_dir), made, export.MOST_SOURCE)
        kept = root / HANDBACK_FILE.format(stamp=time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), save=save)
        try:
            os.link(part, kept, follow_symlinks=False)
        except OSError as error:
            raise Failed(f"{kept} could not be made: {error.strerror or error}") from None
        return kept
    finally:
        if made:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(part)


def _above(root: Path) -> None:
    """root and each folder above it made where missing, 0700; Failed where root is no folder."""
    for each in [folder for folder in reversed([root, *root.parents]) if not folder.is_dir()]:
        _folder(each, root)
    if not stat.S_ISDIR(os.lstat(root).st_mode):
        raise Failed(f"{root} is not a folder")


def _folder(path: Path, root: Path) -> None:
    try:
        path.mkdir(0o700)
        path.chmod(0o700)
    except OSError as error:
        raise Failed(f"{root} could not be made here: {error.strerror or error}") from None


def _one(
    vm: str, save: str, root: Path, key: object, bulk: Opening, connect: Callable[[], transport.Session], err: IO[str]
) -> bool:
    """save collected and removed on the controller, each said: whether it was collected. A save another collection
    removed first (UNKNOWN) is removed."""
    from claude_vm.control.service.saves import UNKNOWN
    from claude_vm.engine import destroy

    try:
        unsealed = collect(save, root, key, bulk)
    except Failed as failed:
        print(printer.said(UNCOLLECTED, {"vm": vm, "save": save, "why": str(failed)}), file=err)
        return False
    print(printer.said(COLLECTED_LINE, {"vm": vm, "save": save, "line": destroy.saved_line(unsealed.saved)}), file=err)
    try:
        session = connect()
        try:
            session.call(COLLECTED, {"save": save, "opened": unsealed.opened})
        finally:
            session.close()
    except transport.Answered as answered:
        if answered.code != UNKNOWN:
            print(printer.said(KEPT, {"vm": vm, "save": save, "why": str(answered)}), file=err)
    except (transport.Lost, transport.Skewed) as error:
        print(printer.said(KEPT, {"vm": vm, "save": save, "why": str(error)}), file=err)
    return True


def _named(vm: object, save: object, err: IO[str]) -> tuple[str, str] | None:
    """vm as plain text and save held to the service's NAME, as the controller named them; None, said, for a save of
    another form."""
    from claude_vm.control.service.saves import NAME

    plain = one_line(vm, 64) or "a VM"
    if isinstance(save, str) and NAME.fullmatch(save):
        return plain, save
    print(printer.said(UNNAMED, {"vm": plain, "save": one_line(save, 64)}), file=err)
    return None


def after(
    controller: state.Controller,
    control_dir: Path,
    saved: Sequence[Mapping[str, object]],
    root: Path,
    *,
    err: IO[str],
    bulk: Opening | None = None,
    connect: Connect | None = None,
) -> None:
    """Each save a destroy's job said (drawn.SAVED events), collected into root where this computer holds the key,
    else said to wait for the computer that does, or for its key to be read."""
    try:
        key, unread = identity(controller), None
    except Failed as failed:
        key, unread = None, str(failed)
    opening = bulk or _bulk(controller, control_dir)
    seen: set[str] = set()
    for event in saved:
        data = event.get("data")
        named = _named(event.get("machine"), data.get("save") if isinstance(data, dict) else None, err)
        if named is None or named[1] in seen:
            continue
        vm, save = named
        seen.add(save)
        if unread is not None:
            print(printer.said(UNCOLLECTED, {"vm": vm, "save": save, "why": unread}), file=err)
        elif key is None:
            print(printer.said(WAITS, {"vm": vm, "save": save}), file=err)
        else:
            _one(vm, save, root, key, opening, lambda: (connect or transport.connect)(controller, control_dir), err)


def sync(
    controller: state.Controller,
    control_dir: Path,
    root: Path,
    *,
    err: IO[str],
    bulk: Opening | None = None,
    connect: Connect | None = None,
) -> int:
    """Every save waiting on the controller collected into root with this computer's key: done where each was, failed
    where one was not, refused where this computer holds no key or cannot read it; the newest export collected said
    where it was made before the hand-over (EXPORT_UNFLEETED), with when the next is due."""
    from claude_vm.control.service.saves import NEXT_EXPORT

    try:
        key = identity(controller)
    except Failed as failed:
        print(printer.said(UNKEYED, {"why": failed}), file=err)
        return EXITS["refused"]
    if key is None:
        print(KEYLESS, file=err)
        return EXITS["refused"]

    def connected() -> transport.Session:
        return (connect or transport.connect)(controller, control_dir)

    try:
        session = connected()
        try:
            answer = session.call(LIST, {})
        finally:
            session.close()
    except (transport.Lost, transport.Answered, transport.Skewed) as error:
        print(printer.said(UNLISTED, {"why": str(error)}), file=err)
        return EXITS["failed"]
    listed = answer.get("saves") if isinstance(answer, dict) else None
    waiting = [each for each in listed or () if isinstance(each, dict)]
    opening = bulk or _bulk(controller, control_dir)
    exports = [each.get("save") for each in waiting if each.get(KIND) == EXPORT]
    sessions = [each for each in waiting if each.get(KIND) not in (EXPORT, HANDBACK)]
    named = [_named(each.get("vm"), each.get("save"), err) for each in sessions]
    collected = [each is not None and _one(*each, root, key, opening, connected, err) for each in named]
    done = [(save, *_export(save, key, opening, connected, err, controller.controller)) for save in exports]
    collected += [ok for _, ok, _ in done]
    newest = [(save, fleeted) for save, _, fleeted in done if fleeted is not None]
    if newest and newest[-1][1] is False:
        due = answer.get(NEXT_EXPORT) if isinstance(answer, dict) else None
        print(_unfleeted(str(newest[-1][0]), due), file=err)
    return EXITS["done"] if all(collected) else EXITS["failed"]


def _unfleeted(save: str, due: object) -> str:
    """EXPORT_UNFLEETED for save, the next export's time due (seconds since the epoch) in UTC, where it is one."""
    from claude_vm.control.client.bridged import DEAD

    try:
        when = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(due)) if type(due) is int and due >= 0 else None
    except (OverflowError, OSError, ValueError):
        when = None
    sentence = EXPORT_UNFLEETED if when else EXPORT_UNFLEETED_UNDUE
    return printer.said(sentence, {**DEAD, "save": save, "due": when})


def _export(
    save: object, key: object, bulk: Opening, connect: Callable[[], transport.Session], err: IO[str], controller: str
) -> tuple[bool, bool | None]:
    """The export save collected into exports_root and removed on the controller, each said; one left waiting where
    no folder is named: whether nothing failed, and, where it was collected, whether it carries the fleet's record
    naming controller that a take-over reads (restore.fleet_of), else None."""
    from claude_vm.control import restore
    from claude_vm.control.service.saves import NAME, UNKNOWN

    if not (isinstance(save, str) and NAME.fullmatch(save)):
        print(printer.said(UNNAMED, {"vm": "an export", "save": one_line(save, 64)}), file=err)
        return False, None
    try:
        root = exports_root()
        if root is None:
            print(printer.said(EXPORT_WAITS, {"save": save}), file=err)
            return True, None
        kept, opened, folder = _exported(save, root, key, bulk)
    except Failed as failed:
        print(printer.said(EXPORT_UNCOLLECTED, {"save": save, "why": str(failed)}), file=err)
        return False, None
    print(printer.said(EXPORT_COLLECTED, {"save": save, "path": kept}), file=err)
    try:
        restore.fleet_of(folder, controller)
    except restore.Refused:
        fleeted = False
    else:
        fleeted = True
    try:
        session = connect()
        try:
            session.call(COLLECTED, {"save": save, "opened": opened})
        finally:
            session.close()
    except transport.Answered as answered:
        if answered.code != UNKNOWN:
            print(printer.said(KEPT, {"vm": "the export", "save": save, "why": str(answered)}), file=err)
    except (transport.Lost, transport.Skewed) as error:
        print(printer.said(KEPT, {"vm": "the export", "save": save, "why": str(error)}), file=err)
    return True, fleeted


def _bulk(controller: state.Controller, control_dir: Path) -> Opening:
    def opening(save: str) -> transport.Session:
        transport.master(controller, control_dir)
        return transport.Session.open(controller, control_dir, BULK.format(save=save))

    return opening
