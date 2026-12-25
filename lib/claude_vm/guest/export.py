"""A save of what of a machine's Claude Code sessions exists only there (§16.10): `save`
lists it by the helper's verb export, as the machine's account; the machine's own tar sends those names; `receive`
unpacks the stream here under hard bounds, plain files and folders alone, 0700 and 0600, with sessions.json beside them.
`unpack` is claude_sessions_fetch.py's, its bounds kept and a header after a header refused; a failure is a `Failed`.
"""

from __future__ import annotations

import contextlib
import dataclasses
import errno
import json
import os
import re
import stat
import tarfile
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, Protocol

from claude_vm import sessions
from claude_vm.guest import bundle, remote
from claude_vm.ssh import runner

if TYPE_CHECKING:
    import asyncio

    from claude_vm.runs.job import Job

SESSION_ID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
NAME = re.compile(rf"[A-Za-z0-9-]+/(?:{SESSION_ID}(?:\.jsonl)?|memory)")
LISTED = 50
MOST_BYTES = 4 << 30
MOST_ENTRIES = 200_000
MOST_HEADER = 1 << 20
LONG_HEADERS = (
    tarfile.XHDTYPE,
    tarfile.XGLTYPE,
    tarfile.SOLARIS_XHDTYPE,
    tarfile.GNUTYPE_LONGNAME,
    tarfile.GNUTYPE_LONGLINK,
)
PAIR = {tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK}
PART = re.compile(r"[^.\x00-\x1f\x7f][^\x00-\x1f\x7f]*")
PART_BYTES = 255
DEPTH = 16
NAME_SAID = 200
ROOM = 64 << 20
AFTER = 1 << 20
CHUNK = 1 << 16
IDLE = 300
WHOLE = 3600
TAR = ("tar", "-cf", "-", "-C", ".claude/projects", "--null", "-T", "-")
LISTING = runner.Limits(seconds=600.0)
NOTE = (
    "Written on {vm} and saved as it sent them, plain files only: what they say, and what resuming one asks to run, is"
    " that VM's, never checked here. Each resumes with a Claude Code at least as new as its version."
)


class Refused(Exception):
    """An entry of the archive that is not written; the run goes on without it."""


class Stopped(RuntimeError):
    """What ends the save: more than one save may hold, or what tar sends only when asked. Never one of tarfile's own
    errors, some of which its reader takes for the archive's end."""


class Failed(Exception):
    """Why a save failed, one sentence; reached false where the machine could not be reached for its list."""

    def __init__(self, why: str, reached: bool = True) -> None:
        super().__init__(why)
        self.reached = reached


@dataclasses.dataclass(frozen=True)
class Received:
    """What receive wrote: how many files, the first LISTED entries left out with why, and how many were."""

    files: int
    left_out: tuple[Mapping[str, str], ...]
    left_out_count: int


@dataclasses.dataclass(frozen=True)
class Saved:
    """A save that held: its folder (None where nothing of the machine's own was there), sessions.json's sessions and
    memory folders, how many began there and how many were continued copies, the newest Claude Code that wrote one,
    the files written, and the entries left out, the list's refused ones with the receiver's."""

    folder: Path | None
    sessions: tuple[Mapping[str, object], ...]
    memory: tuple[str, ...]
    started: int
    continued: int
    newest: str
    files: int
    left_out: int


@dataclasses.dataclass(frozen=True)
class NotSaved:
    """A save that failed, nothing of it said to be saved: why, and whether the machine was reached for its list."""

    why: str
    reached: bool


def _size(count: int) -> str:
    """count bytes as a setting writes a size: 4G, 512M."""
    for unit, size in (("T", 1 << 40), ("G", 1 << 30), ("M", 1 << 20), ("K", 1 << 10)):
        if count >= size:
            return f"{count / size:g}{unit}"
    return f"{count} bytes"


class _Readable(Protocol):
    def read(self, size: int = -1, /) -> bytes: ...


_Unpacked = tuple[int, list[dict[str, str]], int, set[str]]


class _Header(tarfile.TarInfo):
    """An entry's header, refused in _proc_member, where tarfile reads each one, before it reads more of it than a
    header needs; a long header after another refused there too, but GNU tar's long name and long link, the one pair
    it writes."""

    def _proc_member(self, tarfile_: tarfile.TarFile) -> tarfile.TarInfo:
        if self.type == tarfile.XGLTYPE:
            raise Stopped("the VM sent a global header, which its tar writes only when asked to")
        if self.type in LONG_HEADERS and self.size > MOST_HEADER:
            raise Stopped(f"the VM sent a header of {_size(self.size)}, more than the {_size(MOST_HEADER)} one needs")
        if self.type == tarfile.GNUTYPE_SPARSE:
            raise Stopped("the VM sent a sparse file, which its tar makes only when asked to")
        chain = vars(tarfile_).setdefault("aw_headers", [])
        if self.type in LONG_HEADERS:
            if len(chain) > 1 or (chain and {*chain, self.type} != PAIR):
                raise Stopped("the VM sent a header after a header, which its tar never writes")
            chain.append(self.type)
        try:
            member = super()._proc_member(tarfile_)  # §16.10  # pyrefly: ignore[missing-attribute]
        finally:
            if self.type in LONG_HEADERS:
                chain.pop()
        if member.sparse is not None:
            raise Stopped("the VM sent a sparse file, which its tar makes only when asked to")
        return member

    def _proc_gnusparse_10(
        self, next_: tarfile.TarInfo, pax_headers: Mapping[str, str], tarfile_: tarfile.TarFile
    ) -> None:
        raise Stopped("the VM sent a sparse file, which its tar makes only when asked to")


def _relative(name: str) -> list[str]:
    """The archive name name as a path inside the projects folder, or Refused."""
    path = name
    while path.startswith("./"):
        path = path[2:]
    path = path.rstrip("/")
    if not path or path.startswith("/") or "\0" in path:
        raise Refused("not a path inside the folder")
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise Refused("not a path inside the folder")
    if len(parts) > DEPTH:
        raise Refused("deeper than a session's folder goes")
    for part in parts:
        if not PART.fullmatch(part) or len(part.encode("utf-8", "surrogateescape")) > PART_BYTES:
            raise Refused("not named as Claude Code names its own")
        if part.upper() == "HEAD":
            raise Refused("named as git names a repository's own")
    return parts


def _folder(top: str, parts: Sequence[str]) -> str:
    """Each folder of parts under top made where missing, 0700; one that is there must be a folder."""
    path = top
    for part in parts:
        path = os.path.join(path, part)
        try:
            os.mkdir(path, 0o700)
            os.chmod(path, 0o700)
        except FileExistsError:
            if not stat.S_ISDIR(os.lstat(path).st_mode):
                raise Refused("a file stands where a folder of it is") from None
    return path


def unpack(stream: _Readable, dest: str | None, names: Sequence[str], most: int = MOST_BYTES) -> _Unpacked:
    """The tar stream unpacked into the folder dest (there already, empty), plain files and folders alone, at names or
    inside a folder among them: (files, left_out, left_out_count, arrived); with no dest, read under the same bounds and
    nothing written. Past most bytes of files, or a bound above, Stopped."""
    wanted = {tuple(name.split("/")): name.endswith(".jsonl") for name in names}
    files, written, entries, refused = 0, 0, 0, 0
    left_out: list[dict[str, str]] = []
    arrived: set[str] = set()
    with tarfile.open(fileobj=stream, mode="r|", tarinfo=_Header) as archive:  # §16.10  # pyrefly: ignore[no-matching-overload]
        for member in archive:
            archive.members.clear()
            entries += 1
            if entries > MOST_ENTRIES:
                raise Stopped(f"the VM sent more than {MOST_ENTRIES} entries")
            try:
                parts = _relative(member.name)
                top = next((key for key in wanted if tuple(parts[: len(key)]) == key), None)
                if top is None or (wanted[top] and len(parts) > len(top)):
                    raise Refused("not asked for")
                exact = len(parts) == len(top)
                if member.isdir():
                    if exact and wanted[top]:
                        raise Refused("a folder where a transcript is asked for")
                    if dest is not None:
                        _folder(dest, parts)
                elif member.isreg():
                    if exact and not wanted[top]:
                        raise Refused("a file where a folder is asked for")
                    if written + member.size > most:
                        raise Stopped(
                            f"the VM sent more than the {_size(most)} of files destroy_sessions_max_size allows"
                        )
                    data = archive.extractfile(member)
                    assert data is not None
                    if dest is None:
                        written += _read(data, most - written)
                    else:
                        written += _write(_folder(dest, parts[:-1]), parts[-1], data, member.mtime, most - written)
                    files += 1
                elif member.issym() or member.islnk():
                    raise Refused("a link")
                else:
                    raise Refused("not a plain file or folder")
                if exact:
                    arrived.add("/".join(top))
            except (Refused, OSError) as why:
                if isinstance(why, OSError):
                    if why.errno != errno.ENAMETOOLONG:
                        raise
                    why = Refused("a path longer than this machine takes")
                refused += 1
                if len(left_out) < LISTED:
                    name = "".join(ch if ch.isprintable() else "?" for ch in member.name[:NAME_SAID])
                    left_out.append({"name": name, "why": str(why)})
    return files, left_out, refused, arrived


def _write(folder: str, name: str, data: IO[bytes], mtime: float, room: int) -> int:
    """data written to a new file name in folder, 0600, with mtime; never through a link, and never more than room
    bytes. The bytes written."""
    try:
        handle = os.open(os.path.join(folder, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        raise Refused("named twice, or a folder of that name came first") from None
    size = 0
    with os.fdopen(handle, "wb") as out:
        while block := data.read(1 << 20):
            size += len(block)
            if size > room:
                raise Stopped("the VM sent more of a file than its header said")
            out.write(block)
        out.flush()
        os.fchmod(out.fileno(), 0o600)
        with contextlib.suppress(OverflowError, ValueError, OSError):
            os.utime(out.fileno(), (mtime, mtime))
    return size


def _read(data: IO[bytes], room: int) -> int:
    """data read to its end and dropped, never more than room bytes: the bytes read."""
    size = 0
    while block := data.read(1 << 20):
        size += len(block)
        if size > room:
            raise Stopped("the VM sent more of a file than its header said")
    return size


class _Counted:
    """A stream that counts what is read from it, and stops at most: what the VM sends of entries left out, and of
    headers, is read too; each read handed to sink, where one is given."""

    def __init__(self, stream: _Readable, most: int, sink: Callable[[bytes], object] | None = None) -> None:
        self.stream, self.count, self.most, self.sink = stream, 0, most, sink

    def read(self, size: int = -1) -> bytes:
        data = self.stream.read(size)
        self.count += len(data)
        if self.count > self.most:
            raise Stopped(f"the VM sent more than {_size(self.most)} in all")
        if self.sink is not None and data:
            self.sink(data)
        return data


class _Pulled:
    """A held child's standard output, read from a thread as a file is: each read at most CHUNK bytes, within idle
    seconds of silence and by end, the loop's time whole seconds after the save began, Stopped past either."""

    def __init__(
        self, held: runner.Held, loop: asyncio.AbstractEventLoop, idle: float, whole: float, end: float
    ) -> None:
        self._held, self._loop, self._idle, self._whole, self._end = held, loop, idle, whole, end

    async def _next(self, size: int) -> bytes:
        import asyncio

        left = self._end - self._loop.time()
        if left <= 0:
            raise Stopped(f"the save took more than {self._whole:g} s")
        wanted = min(size, CHUNK) if size > 0 else CHUNK
        try:
            return await asyncio.wait_for(self._held.read(wanted), min(self._idle, left))
        except TimeoutError:
            if self._idle < left:
                raise Stopped(f"the VM sent nothing for {self._idle:g} s") from None
            raise Stopped(f"the save took more than {self._whole:g} s") from None

    def read(self, size: int = -1) -> bytes:
        import asyncio

        return asyncio.run_coroutine_threadsafe(self._next(size), self._loop).result()


def _whole(stream: _Counted, dest: str | None, names: Sequence[str], most: int) -> _Unpacked:
    """unpack's of stream, then what follows the archive's end read to the stream's end, AFTER bytes at most."""
    found = unpack(stream, dest, names, most)
    extra = 0
    while extra <= AFTER:
        block = stream.read(CHUNK)
        if not block:
            break
        extra += len(block)
    if extra > AFTER:
        raise Failed("the VM sent more than the archive")
    if stream.count % 512:
        raise tarfile.ReadError("it stops part way through a block")
    return found


def _said(result: runner.Result | remote.Answer) -> str:
    """What ssh and tar said on standard error, as ": <text>", or ""."""
    said = getattr(result, "said", "")
    return f": {said}" if said else ""


def _made(dest: Path) -> None:
    """dest made, 0700, and each folder above it where missing, 0700: Failed where dest is there or cannot be made."""
    try:
        for above in reversed([dest.parent, *dest.parent.parents]):
            if not above.is_dir():
                above.mkdir(0o700)
                above.chmod(0o700)
        dest.mkdir(0o700)
        dest.chmod(0o700)
    except OSError as error:
        raise Failed(f"{dest} could not be made here: {error.strerror or error}") from None


async def receive(
    job: Job,
    target: runner.Target,
    dest: Path,
    names: Sequence[str],
    *,
    most: int = MOST_BYTES,
    env: Mapping[str, str],
    idle: float = IDLE,
    whole: float = WHOLE,
    person: str = "",
    become_exe: str = remote.SUDO,
) -> Received:
    """names of the account's ~/.claude/projects sent by the machine's tar (TAR), as the account, and unpacked into
    dest, made here: at most most bytes of files, within idle seconds of silence and whole in all. Failed where
    anything of it fails, what arrived before kept in dest."""
    _asked(names, most)
    _made(dest)

    def unpacked(stream: _Counted) -> _Unpacked:
        return _whole(stream, str(dest), list(names), most)

    held = f"; what arrived before is in {dest}"
    files, left_out, refused, _ = await _streamed(
        job,
        target,
        names,
        unpacked,
        most=most,
        env=env,
        idle=idle,
        whole=whole,
        held=held,
        into=f"written in {dest}",
        person=person,
        become_exe=become_exe,
    )
    return Received(files, tuple(left_out), refused)


def tar(person: str = "", become_exe: str = remote.SUDO) -> list[str]:
    """TAR as the account, or as person through its sudo (become_exe) from person's home (remote.person_command), so
    the files and the archive stay person's (card L88, F23)."""
    if not person:
        return list(TAR)
    return remote.person_command([remote.SH, "-c", 'cd && exec "$@"', "sh", *TAR], person, become_exe)


def _asked(names: Sequence[str], most: object) -> None:
    """Failed where a name is no transcript, session's folder or memory folder, or most no number of bytes above 0."""
    for name in names:
        if not NAME.fullmatch(name):
            raise Failed(f"{name!r} is not a Claude Code transcript, a session's folder or a memory folder.")
    if not isinstance(most, int) or isinstance(most, bool) or most < 1:
        raise Failed(f"the most a save may hold is a number of bytes above 0, not {most!r}")


async def _streamed(
    job: Job,
    target: runner.Target,
    names: Sequence[str],
    consume: Callable[[_Counted], _Unpacked],
    *,
    most: int,
    env: Mapping[str, str],
    idle: float,
    whole: float,
    held: str,
    into: str,
    person: str = "",
    become_exe: str = remote.SUDO,
) -> _Unpacked:
    """The machine's tar (TAR) of names, as the account, its stream handed to consume in a thread, at most 2 * most +
    ROOM bytes, within idle seconds of silence and whole in all: what consume found. Failed where anything of it fails,
    held said after a bound's sentence, and into, what a write failed to do."""
    import asyncio

    loop = asyncio.get_running_loop()
    end = loop.time() + whole
    child = await runner.hold(job, target, tar(person, become_exe), env, deadline=whole)
    feeding = work = None
    try:

        async def feed() -> None:
            with contextlib.suppress(runner.Ended):
                await child.write(b"".join(f"./{name}".encode() + b"\0" for name in names))
            await child.close()

        feeding = asyncio.ensure_future(feed())
        stream = _Counted(_Pulled(child, loop, idle, whole, end), 2 * most + ROOM)
        work = asyncio.ensure_future(asyncio.to_thread(consume, stream))
        try:
            found = await asyncio.shield(work)
        except tarfile.TarError as error:
            await child.end()
            ended = await child.result()
            if isinstance(ended, runner.TimedOut):
                raise Failed(f"the save took more than {whole:g} s{held}") from None
            raise Failed(f"what came back is not a whole archive ({error}){_said(ended)}") from None
        except Stopped as error:
            raise Failed(f"{error}{held}") from None
        except OSError as error:
            raise Failed(f"what came back could not be {into}: {error.strerror or error}") from None
        except Failed:
            raise
        except Exception as error:
            await child.end()
            said = _said(await child.result())
            raise Failed(f"what came back is not a whole archive (unread: {type(error).__name__}){said}") from None
        result = await child.result()
    finally:
        await child.end()
        for task in (work, feeding):
            if task is not None:
                if not task.done():
                    await asyncio.wait([task])
                if not task.cancelled():
                    task.exception()
    said = _said(result)
    if isinstance(result, runner.TimedOut):
        raise Failed(f"the save took more than {whole:g} s{held}")
    if isinstance(result, runner.Unreachable):
        raise Failed(f"its ssh exited 255{said}")
    missing = sorted(set(names) - found[3])
    if missing:
        raise Failed(f"{', '.join(missing)} did not arrive{said}")
    if not isinstance(result, runner.Done) or result.status not in (0, 1):
        raise Failed(f"tar exited {getattr(result, 'status', '?')}{said}")
    return found


def manifest(projects: str = "", editor_files: str = "") -> str:
    """Where aw code's manifest of its copies is on a machine, from vm_projects_dir and editor_files_dir, as
    sessions.py names the folders: under ~, which the helper expands there, where neither names one."""
    return f"{sessions.just_code_dir(sessions.projects_dir(projects, '~'), editor_files)}/claude-sessions/manifest.json"


async def listed(
    job: Job,
    target: runner.Target,
    *,
    manifest: str,
    env: Mapping[str, str],
    python: str = bundle.PYTHON,
    person: str = "",
    become_exe: str = remote.SUDO,
) -> tuple[list[Mapping[str, object]], list[str]]:
    """The helper's export run as the account, its sessions and memory folders, the manifest at manifest read there;
    Failed where it gave none, reached false where the machine could not be reached."""
    answer = await remote.helper(
        job,
        target,
        "export",
        asked={"manifest": manifest},
        as_root=False,
        limits=LISTING,
        env=dict(env),
        python=python,
        person=person,
        become_exe=become_exe,
    )
    if isinstance(answer, remote.NotAnswered):
        raise Failed(f"its sessions could not be read: {answer.why}", answer.reached)
    if isinstance(answer, remote.NotRun):
        raise Failed(f"its sessions could not be read: {answer.said}")
    document = answer.lines[0] if answer.status == 0 and len(answer.lines) == 1 else None
    if isinstance(document, dict) and isinstance(document.get("error"), str):
        raise Failed(f"its sessions could not be read: {document['error']}")
    found = document.get("sessions") if isinstance(document, dict) else None
    memory = document.get("memory") if isinstance(document, dict) else None
    if not (isinstance(found, list) and all(isinstance(one, dict) for one in found)):
        raise Failed(f"its sessions could not be read: the helper's export answered with no list{_said(answer)}")
    if not (isinstance(memory, list) and all(isinstance(one, str) for one in memory)):
        raise Failed(f"its sessions could not be read: the helper's export answered with no list{_said(answer)}")
    return found, memory


def _listed_beside(folder: Path, vm: str, host: str | None, chosen: Mapping[str, object]) -> None:
    """sessions.json written in folder, 0600, a new file: each session saved and what continues it here."""
    memory = chosen["memory"]
    assert isinstance(memory, list)
    document = {
        "vm": vm,
        "host": host or None,
        "note": NOTE.format(vm=vm),
        "newest_version": chosen["newest"],
        "sessions": chosen["sessions"],
        "memory": [f"{folder}/projects/{name}/memory" for name in memory],
    }
    text = json.dumps(document, indent=4, sort_keys=True, ensure_ascii=False)
    try:
        handle = os.open(folder / "sessions.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
            os.fchmod(out.fileno(), 0o600)
    except OSError as error:
        raise Failed(f"sessions.json could not be written in {folder}: {error.strerror or error}") from None


async def save(
    job: Job,
    target: runner.Target,
    folder: Path,
    *,
    vm: str,
    host: str | None = None,
    manifest: str,
    most: int = MOST_BYTES,
    env: Mapping[str, str],
    python: str = bundle.PYTHON,
    idle: float = IDLE,
    whole: float = WHOLE,
    person: str = "",
    become_exe: str = remote.SUDO,
) -> Saved | NotSaved:
    """What of vm's Claude Code sessions exists only there, saved into folder (made here, 0700, only where there is
    some): each with a message that is not a copy still as aw code wrote it, its folder, and every auto memory folder
    (sessions.claude_sessions_saved), under folder/projects, with sessions.json beside it. host is vm's Proxmox host,
    for sessions.json; manifest the helper's; most, idle and whole receive's; person, the account each read is made as
    through target's sudo where it is not target's own (a controller's reach of a VM's automation account)."""
    folder = Path(folder)
    try:
        found, memory = await listed(
            job, target, manifest=manifest, env=env, python=python, person=person, become_exe=become_exe
        )
        chosen = sessions.claude_sessions_saved(found, memory, str(folder))
        if not chosen["files"]:
            return Saved(None, (), (), 0, 0, "", 0, chosen["refused"])
        received = await receive(
            job,
            target,
            folder / "projects",
            chosen["files"],
            most=most,
            env=env,
            idle=idle,
            whole=whole,
            person=person,
            become_exe=become_exe,
        )
        _listed_beside(folder, vm, host, chosen)
    except Failed as failed:
        return NotSaved(str(failed), failed.reached)
    return Saved(
        folder,
        tuple(chosen["sessions"]),
        tuple(chosen["memory"]),
        chosen["started"],
        chosen["continued"],
        chosen["newest"],
        received.files,
        received.left_out_count + chosen["refused"],
    )


SEALED_FORMAT = 1
SEALED_HEAD = 16 << 20
SEALED_AT_MOST = 1 << 33
ENDED = 1.0


@dataclasses.dataclass(frozen=True)
class Sealed:
    """A save sealed whole at a controller: its name, the VM and its host, when, its bytes and their SHA-256, that of
    what it seals (opened), and the counts its line says: sessions, begun there, continued there, memory folders, the
    newest Claude Code that wrote one, and the files read."""

    name: str
    vm: str
    host: str | None
    at: float
    size: int
    digest: str
    opened: str
    sessions: int
    started: int
    continued: int
    memory: int
    newest: str
    files: int


class Sealing(Protocol):
    """Where a save is sealed in place of a folder here (§16.10): the age recipients it is sealed to; a new file for a
    VM's save, with its name; a save's file dropped by its name; and a save kept, sealed whole."""

    recipients: tuple[str, ...]

    def opened(self, vm: str) -> tuple[str, IO[bytes]]: ...

    def dropped(self, name: str) -> None: ...

    def kept(self, sealed: Sealed) -> None: ...


def sealed_size(most: int = MOST_BYTES) -> int:
    """The most bytes a save sealed under most may be: its first line, the archive unpack reads at most, and age's."""
    plain = SEALED_HEAD + 2 * most + ROOM
    return plain + 16 * (plain // CHUNK + 1) + CHUNK


class _Hashed:
    """A file written through, its bytes counted and hashed."""

    def __init__(self, out: IO[bytes]) -> None:
        import hashlib

        self.out, self.size, self.digest = out, 0, hashlib.sha256()

    def write(self, data: bytes) -> int:
        self.out.write(data)
        self.size += len(data)
        self.digest.update(data)
        return len(data)

    def flush(self) -> None:
        self.out.flush()


async def seal(
    job: Job,
    target: runner.Target,
    sealing: Sealing,
    *,
    vm: str,
    host: str | None = None,
    manifest: str,
    most: int = MOST_BYTES,
    env: Mapping[str, str],
    python: str = bundle.PYTHON,
    idle: float = IDLE,
    whole: float = WHOLE,
    person: str = "",
    become_exe: str = remote.SUDO,
) -> Sealed | Saved | NotSaved:
    """What save saves of vm's sessions, sealed instead: its list on a first line, then the machine's tar of it under
    receive's bounds, piped into age encryption to sealing's recipients, into the file sealing opens, dropped where
    anything of it fails; a Saved of no folder where nothing of vm's own is there."""
    try:
        found, memory = await listed(
            job, target, manifest=manifest, env=env, python=python, person=person, become_exe=become_exe
        )
        chosen = sessions.claude_sessions_saved(found, memory, "")
        if not chosen["files"]:
            return Saved(None, (), (), 0, 0, "", 0, chosen["refused"])
        _asked(chosen["files"], most)
        if most > MOST_BYTES:
            raise Failed(f"a sealed save holds {_size(MOST_BYTES)} at most, the most a computer collects")
        recipients = _recipients(sealing.recipients)
        at = time.time()
        head = {"format": SEALED_FORMAT, "vm": vm, "host": host or None, "at": at, "most": most}
        line = json.dumps({**head, "sessions": found, "memory": memory}, separators=(",", ":")).encode() + b"\n"
        if len(line) > SEALED_HEAD:
            raise Failed(f"its list of sessions is more than the {_size(SEALED_HEAD)} a sealed save's first line holds")
        try:
            name, out = sealing.opened(vm)
        except OSError as error:
            raise Failed(f"the sealed save could not be made: {error.strerror or error}") from None
        try:
            with out:
                files, size, digest, opened = await _sealed(
                    job,
                    target,
                    out,
                    line,
                    recipients,
                    chosen["files"],
                    most=most,
                    env=env,
                    idle=idle,
                    whole=whole,
                    person=person,
                    become_exe=become_exe,
                )
        except BaseException:
            sealing.dropped(name)
            raise
    except Failed as failed:
        return NotSaved(str(failed), failed.reached)
    made = Sealed(
        name, vm, host or None, at, size, digest, opened, len(chosen["sessions"]), chosen["started"],
        chosen["continued"], len(chosen["memory"]), chosen["newest"], files,
    )  # fmt: skip
    try:
        sealing.kept(made)
    except OSError as error:
        sealing.dropped(name)
        return NotSaved(f"the sealed save could not be recorded: {error.strerror or error}", True)
    return made


def sealed_to(data: bytes, given: Sequence[str]) -> bytes:
    """data sealed in memory to each of given, age's X25519 recipients, as age's binary file; Failed as _recipients."""
    from claude_vm.fleet import sealed

    return sealed.age().encrypt(data, _recipients(given))


def _recipients(given: Sequence[str]) -> list[object]:
    """given as age's X25519 recipients; Failed where there is none, or one is not one."""
    from claude_vm.fleet import sealed

    age = sealed.age()
    try:
        made = [age.x25519.Recipient.from_str(each) for each in given]
    except age.RecipientError:
        raise Failed("a key a save is sealed to is not an age recipient") from None
    if not made:
        raise Failed("no key is given to seal the save to")
    return made


async def _sealed(
    job: Job,
    target: runner.Target,
    out: IO[bytes],
    line: bytes,
    recipients: Sequence[object],
    names: Sequence[str],
    *,
    most: int,
    env: Mapping[str, str],
    idle: float,
    whole: float,
    person: str = "",
    become_exe: str = remote.SUDO,
) -> tuple[int, int, str, str]:
    """line, then names sent by the machine's tar under receive's bounds, sealed to recipients into out, made whole on
    the disk: the files read, the bytes written, their SHA-256 and that of what they seal."""
    import hashlib
    import threading

    from claude_vm.fleet import sealed

    written, plain = _Hashed(out), hashlib.sha256()

    def sealing(stream: _Counted) -> _Unpacked:
        reading, writing = os.pipe()
        failed: list[BaseException] = []

        def encrypt() -> None:
            try:
                with os.fdopen(reading, "rb") as source:
                    sealed.age().encrypt_io(source, written, recipients)
            except BaseException as error:
                failed.append(error)

        thread = threading.Thread(target=encrypt, name="seal", daemon=True)
        thread.start()
        try:
            with os.fdopen(writing, "wb") as sink:

                def fed(data: bytes) -> None:
                    plain.update(data)
                    sink.write(data)

                fed(line)
                stream.sink = fed
                found = _whole(stream, None, names, most)
        except OSError:
            thread.join()
            if failed:
                raise Failed(f"what came back could not be sealed: {failed[0]}") from None
            raise
        finally:
            thread.join()
        if failed:
            raise Failed(f"what came back could not be sealed: {failed[0]}")
        return found

    found = await _streamed(
        job,
        target,
        names,
        sealing,
        most=most,
        env=env,
        idle=idle,
        whole=whole,
        held="",
        into="sealed",
        person=person,
        become_exe=become_exe,
    )
    out.flush()
    os.fsync(out.fileno())
    return found[0], written.size, written.digest.hexdigest(), plain.hexdigest()


@dataclasses.dataclass(frozen=True)
class Unsealed:
    """A sealed save opened here: the save it unpacked, as save's, and the SHA-256 of what it sealed (opened)."""

    saved: Saved
    opened: str


class _Plain:
    """A stream whose every byte read is hashed into digest."""

    def __init__(self, stream: IO[bytes], digest: Any) -> None:
        self.stream, self.digest = stream, digest

    def read(self, size: int = -1) -> bytes:
        data = self.stream.read(size)
        self.digest.update(data)
        return data

    def readline(self, size: int = -1) -> bytes:
        data = self.stream.readline(size)
        self.digest.update(data)
        return data


def _free(root: Path, name: str) -> Path:
    """root/name, else the first of name-2 to name-99 not there: a save collected twice kept twice, never mixed."""
    for each in (name, *(f"{name}-{n}" for n in range(2, 100))):
        if not os.path.lexists(root / each):
            return root / each
    raise Failed(f"{root} holds {name} and 98 more of its name")


def unseal(source: IO[bytes], identity: object, root: Path) -> Unsealed:
    """A save sealed at a controller, read from source and opened with identity, unpacked as save unpacks one: into
    <vm>-<time> under root, its first line held to its form, its archive to the most it names under unpack's bounds,
    sessions.json beside it. Failed where anything of it fails, what arrived before kept in its folder."""
    import hashlib
    import threading

    from claude_vm.fleet import sealed

    reading, writing = os.pipe()
    failed: list[BaseException] = []

    def decrypt() -> None:
        try:
            with os.fdopen(writing, "wb") as sink:
                sealed.age().decrypt_io(source, sink, [identity])
        except BaseException as error:
            failed.append(error)

    thread = threading.Thread(target=decrypt, name="unseal", daemon=True)
    thread.start()
    plain, folder = hashlib.sha256(), None
    try:
        with os.fdopen(reading, "rb") as stream:
            try:
                hashed = _Plain(stream, plain)
                vm, host, at, most, found, memory = _head(hashed.readline(SEALED_HEAD + 1))
                folder = _free(root, f"{vm}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(at))}")
                chosen = sessions.claude_sessions_saved(found, memory, str(folder))
                if not chosen["files"]:
                    raise Failed("it holds no session and no memory folder")
                _asked(chosen["files"], most)
                _made(folder / "projects")
                counted = _Counted(hashed, 2 * most + ROOM)
                files, _, refused, arrived = _whole(counted, str(folder / "projects"), chosen["files"], most)
            except (tarfile.TarError, Stopped, OSError, Failed):
                thread.join(ENDED)
                if failed:
                    raise Failed(f"it could not be opened with this computer's key: {failed[0]}") from None
                raise
    except Failed:
        raise
    except Stopped as error:
        raise Failed(f"{error}; what arrived before is in {folder}") from None
    except OSError as error:
        raise Failed(f"what it holds could not be written in {folder}: {error.strerror or error}") from None
    except tarfile.TarError as error:
        raise Failed(f"what it holds is not a whole archive ({error}); what arrived before is in {folder}") from None
    finally:
        thread.join()
    if failed:
        raise Failed(f"it could not be opened with this computer's key: {failed[0]}")
    missing = sorted(set(chosen["files"]) - arrived)
    if missing:
        raise Failed(f"{', '.join(missing)} did not arrive; what arrived before is in {folder}")
    _listed_beside(folder, vm, host, chosen)
    saved = Saved(
        folder, tuple(chosen["sessions"]), tuple(chosen["memory"]), chosen["started"], chosen["continued"],
        chosen["newest"], files, refused + chosen["refused"],
    )  # fmt: skip
    return Unsealed(saved, plain.hexdigest())


def _head(line: bytes) -> tuple[str, str | None, float, int, list[Mapping[str, object]], list[str]]:
    """A sealed save's first line, held to its form: the VM, its host, when (a time the clock can say), the most it
    names, and its list."""
    from claude_vm.schema import patterns

    try:
        said = json.loads(line) if line.endswith(b"\n") else None
    except (ValueError, RecursionError):
        said = None
    if not isinstance(said, dict) or said.get("format") != SEALED_FORMAT:
        raise Failed(f"its first line is not a sealed save's of format {SEALED_FORMAT}")
    vm, host, at, most = (said.get(name) for name in ("vm", "host", "at", "most"))
    found, memory = said.get("sessions"), said.get("memory")
    if not (isinstance(vm, str) and patterns.full("vm_name", vm)):
        raise Failed("its first line names no VM")
    if not (host is None or isinstance(host, str) and patterns.full("current_host", host)):
        raise Failed("its first line names no host")
    if not (isinstance(at, (int, float)) and not isinstance(at, bool) and 0 <= at < SEALED_AT_MOST):
        raise Failed("its first line says no time")
    if not (isinstance(most, int) and not isinstance(most, bool) and 1 <= most <= MOST_BYTES):
        raise Failed(f"its first line names no most up to the {_size(MOST_BYTES)} a computer collects")
    if not (isinstance(found, list) and all(isinstance(one, dict) for one in found)):
        raise Failed("its first line lists no sessions")
    if not (isinstance(memory, list) and all(isinstance(one, str) for one in memory)):
        raise Failed("its first line lists no memory folders")
    return vm, host, float(at), most, found, memory
