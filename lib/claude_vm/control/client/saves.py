"""The saves a destroy sealed on a controller, collected at its client (docs/architecture/engine/11-control.md §16.11):
each fetched down the bridge's bulk channel into a file of its own, held to its header's size and digest, opened with
this computer's key (KEY, in the client's state folder) and unpacked by guest/export.py's bounded unpacker as a save at
a computer is, then removed on the controller by the digest of what it sealed; at a destroy's end, each its job said
(collected), and every save waiting (sync)."""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import IO, TYPE_CHECKING, Final

from claude_vm.control.client import state, transport
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS

if TYPE_CHECKING:
    from claude_vm.guest.export import Unsealed

KEY: Final = "saves_key"
KEY_MOST: Final = 4096
LIST: Final = "save.list"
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
UNLISTED: Final = "error: the controller's saves could not be listed ({why}): nothing was collected"

Opening = Callable[[str], transport.Session]
Connect = Callable[[state.Controller, Path], transport.Session]


class Failed(Exception):
    """Why a save was not collected, one sentence."""


def identity(controller: state.Controller) -> object | None:
    """This computer's key to the controller's saves: KEY in its state folder, the account's alone, an age identity;
    None where there is none."""
    from claude_vm.fleet import sealed

    path = controller.folder / KEY
    if not state.held(path):
        return None
    try:
        with open(path, "rb") as stream:
            text = stream.read(KEY_MOST + 1)
    except OSError:
        return None
    age = sealed.age()
    try:
        return age.x25519.Identity.from_str(text.decode("ascii", "replace").strip())
    except age.IdentityError:
        return None


def collect(save: str, root: Path, key: object, bulk: Opening) -> Unsealed:
    """save fetched on the bulk channel bulk opens into a file of its own under root, held to its header's size and
    digest, then opened with key and unpacked under root (export.unseal): Failed with why, the file removed either
    way."""
    from claude_vm.guest import export

    _above(root)
    part = root / PART.format(save=save)
    try:
        _fetched(save, part, bulk)
        with open(part, "rb") as source:
            return export.unseal(source, key, root)
    except export.Failed as failed:
        raise Failed(str(failed)) from None
    finally:
        try:
            os.unlink(part)
        except FileNotFoundError:
            pass


def _fetched(save: str, part: Path, bulk: Opening) -> None:
    from claude_vm.guest import export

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
        if size > export.sealed_size():
            raise Failed(f"its header says {size} bytes, more than a sealed save of {export.MOST_BYTES >> 30}G may be")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        try:
            handle = os.open(part, flags, 0o600)
        except OSError as error:
            raise Failed(f"{part} could not be made: {error.strerror or error}") from None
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
    """save collected and removed on the controller, each said: whether it was collected."""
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
    except (transport.Lost, transport.Answered, transport.Skewed) as error:
        print(printer.said(KEPT, {"vm": vm, "save": save, "why": str(error)}), file=err)
    return True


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
    else said to wait for the computer that does."""
    key = identity(controller)
    opening = bulk or _bulk(controller, control_dir)
    seen: set[str] = set()
    for event in saved:
        data = event.get("data")
        save = data.get("save") if isinstance(data, dict) else None
        vm = event.get("machine")
        if not isinstance(save, str) or not isinstance(vm, str) or save in seen:
            continue
        seen.add(save)
        if key is None:
            print(printer.said(WAITS, {"vm": vm, "save": save}), file=err)
            continue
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
    where one was not, refused where this computer holds no key."""
    key = identity(controller)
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
    collected = [
        _one(str(each.get("vm")), str(each.get("save")), root, key, opening, connected, err) for each in waiting
    ]
    return EXITS["done"] if all(collected) else EXITS["failed"]


def _bulk(controller: state.Controller, control_dir: Path) -> Opening:
    def opening(save: str) -> transport.Session:
        transport.master(controller, control_dir)
        return transport.Session.open(controller, control_dir, BULK.format(save=save))

    return opening
