"""The Proxmox client's storage calls, the seed route's (card B15): an image fetched by URL or a file uploaded, each
held to its SHA-256 on the host, a VM created with its disk imported from such a file, its seed swapped for a cloud-init
drive, and a file's removal (docs/architecture/engine/5-pve.md §16.5). Nothing of 3.0 imports it."""

from __future__ import annotations

import io
import os
import re
import secrets
import threading
from collections.abc import Mapping
from typing import Any, BinaryIO, cast, override

from ..checks import proxmox_name
from ..vendors.transport import Unknown
from . import answers, privileges
from .answers import ProxmoxError, Task, TaskStatus
from .client import VM_NAME, Denied, Proxmox, Refused, TaskFailed, _owned
from .ownership import Owned

__all__ = ["CREATE_KEYS", "Cut", "Files", "Mismatch"]

# §16.5
DIGEST = re.compile(r"[0-9a-f]{64}")
FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}")
SUFFIXES = {"iso": (".iso", ".img"), "import": (".qcow2", ".raw", ".vmdk", ".ova", ".ovf")}
UPLOADS = {"iso": (".iso", ".img"), "import": (".qcow2",)}
DISKS = (".qcow2", ".raw", ".vmdk")
VOLUME = re.compile(r"([a-z][a-z0-9._-]*):(iso|import)/([A-Za-z0-9][A-Za-z0-9._-]{0,200})")
URL = re.compile(r"https?://[!-~]{1,2000}")
# §16.5
UPLOAD_FIELDS = ("content", "checksum-algorithm", "checksum")
UPLOAD_DEADLINE = 1800.0
CREATE_KEYS = frozenset(
    key
    for call in privileges.STORAGE_CALLS
    if call.name == "create_from_import" and call.kinds == privileges.MADE
    for key in call.keys
) - {"name", "description"}
VALUE = re.compile(r"[ -~]{1,500}")
# test: tests/unit/test_aw_pve_storage.py::test_a_wrong_digest_is_a_mismatch_and_keeps_nothing
MISMATCH = re.compile(r"checksum mismatch: got '[0-9a-f]+' != expect '[0-9a-f]+'")
TAGS_AFTER = (
    "a create sends no tags: Proxmox checks them in its task on /vms/<vmid>, which the pool does not reach yet, and"
    " refuses a token of the pool's; tag the VM by a write of its own once it is made"
)


class Cut(ProxmoxError):
    """The upload ended before the whole file arrived, so nothing was kept: the host closes so a large upload whose
    token lacks the storage's privilege (X8), and a dropped or stalled link ends one so too, so it never says which.
    Never the run's own close, which stays the transport's Unknown. A copy or a pickle is made again from what it was
    made of."""

    def __init__(self, asked: str, storage: str) -> None:
        self.asked, self.storage = asked, storage
        lacked = next(call.privileges[0] for call in privileges.STORAGE_CALLS if call.name == "upload")
        super().__init__(
            f"{asked} ended before the whole file arrived, and Proxmox kept none of it: a token without {lacked} on"
            f" /storage/{storage} ends a large upload so, and so does a dropped or stalled connection"
        )

    def __reduce__(self) -> tuple[type[Cut], tuple[str, str]]:
        return type(self), (self.asked, self.storage)


class Mismatch(TaskFailed):
    """A file's task found, once the whole file was there, a SHA-256 that is not the one it was given, and kept
    nothing (X8)."""


class _Body:
    """An upload's multipart/form-data body, read in the transport's blocks: its fields in pveproxy's order, then size
    bytes of file. whole, once every byte of it was read; a file that ends early ends it there, short."""

    def __init__(self, content: str, digest: str, name: str, file: BinaryIO, size: int) -> None:
        fields = zip(UPLOAD_FIELDS, (content, "sha256", digest), strict=True)
        self.boundary = secrets.token_hex(16)
        mark = f"--{self.boundary}\r\nContent-Disposition: form-data; name="
        head = "".join(f'{mark}"{key}"\r\n\r\n{value}\r\n' for key, value in fields)
        head += f'{mark}"filename"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'
        self._head, self._tail = head.encode(), f"\r\n--{self.boundary}--\r\n".encode()
        self._file, self._left = file, size
        self.length = len(self._head) + size + len(self._tail)
        self.read_out = 0

    @property
    def whole(self) -> bool:
        return self.read_out == self.length

    def read(self, size: int = -1) -> bytes:
        want = size if size >= 0 else self.length
        out = bytearray()
        while len(out) < want:
            room = want - len(out)
            if self._head:
                taken, self._head = self._head[:room], self._head[room:]
            elif self._left:
                taken = self._file.read(min(room, self._left))
                if not taken:
                    self._left, self._tail = 0, b""
                    break
                self._left -= len(taken)
            elif self._tail:
                taken, self._tail = self._tail[:room], self._tail[room:]
            else:
                break
            out += taken
        self.read_out += len(out)
        return bytes(out)


def _name(value: str, kind: str) -> str:
    if not proxmox_name(value, kind):
        raise ValueError(f"a {kind} is named as Proxmox names one")
    return value


def _vmid(vmid: int) -> int:
    if isinstance(vmid, bool) or not isinstance(vmid, int) or not answers.LEAST_VMID <= vmid <= answers.MOST_VMID:
        raise ValueError(f"a VMID is a number from {answers.LEAST_VMID} to {answers.MOST_VMID}")
    return vmid


def _file(content: str, name: str, endings: Mapping[str, tuple[str, ...]] = SUFFIXES) -> str:
    if content not in endings:
        raise ValueError(f"a file's content is one of {', '.join(sorted(endings))}")
    if not isinstance(name, str) or not FILE_NAME.fullmatch(name) or not name.endswith(endings[content]):
        raise ValueError(
            f"a file of {content} is named with letters, digits, dots, underscores and hyphens, ending"
            f" {' or '.join(endings[content])}: no other is sent (an image's .img is named .qcow2)"
        )
    return name


def _digest(digest: str) -> str:
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise ValueError("a file's digest is its SHA-256, 64 lowercase hex digits")
    return digest


def _volume(volume: str, content: str, endings: tuple[str, ...] = ()) -> str:
    found = VOLUME.fullmatch(volume) if isinstance(volume, str) else None
    if found is None or found.group(2) != content or not found.group(3).endswith(endings or SUFFIXES[content]):
        raise ValueError(f"a volume is <storage>:{content}/<file>, its file of an ending Proxmox takes for it")
    return volume


class Files(Proxmox):
    """The client with the seed route's storage calls: each sent once, each answering the Task follow() follows, a
    file's naming its volume (storage:content/name). A name already on the storage is replaced without a word, so the
    caller looks before it sends (§16.5)."""

    @classmethod
    def over(cls, client: Proxmox) -> Files:
        """client itself where it is a Files, else a Files on client's own connections, its token and its pin: closing
        either closes both."""
        if isinstance(client, Files):
            return client
        if type(client) is not Proxmox:
            raise TypeError("the storage calls are sent over the API's own client, pve/client.py's Proxmox")
        files = cls.__new__(cls)
        files.__dict__.update(vars(client))
        return files

    def _file_call(
        self,
        method: str,
        path: str,
        form: Mapping[str, Any] | None = None,
        body: tuple[Mapping[str, str], BinaryIO] | None = None,
        last: str | None = None,
        deadline: float | None = None,
    ) -> Any:
        self.version()
        asked = f"{method} {path}" + (f"/{last}" if last else "")
        answer = self._request(method, path, form=form, deadline=deadline, body=body, last=last)
        if answer.status == 200:
            return answers.data(answer.body, asked)
        if answer.status in (401, 403):
            raise Denied(answer.status, asked)
        raise Refused(answer.status, self._words(answer.reason, 200), asked)

    def download_url(
        self, node: str, storage: str, url: str, file_name: str, digest: str, content: str = "import"
    ) -> Task:
        """POST download-url: the host fetches url into storage as content (import unless told) named file_name, held
        to its SHA-256 digest once it is whole; the Task. Asks Datastore.AllocateTemplate on the storage and
        Sys.AccessNetwork on the node."""
        node, storage, name = _name(node, "node"), _name(storage, "storage"), _file(content, file_name)
        if not isinstance(url, str) or not URL.fullmatch(url):
            raise ValueError("a URL to fetch is http:// or https://, with no space")
        form = {"content": content, "filename": name, "url": url, "checksum": _digest(digest)}
        form["checksum-algorithm"] = "sha256"
        upid = self._file_call("POST", f"nodes/{node}/storage/{storage}/download-url", form=form)
        return answers.task(upid, node, "download", 0, volume=f"{storage}:{content}/{name}")

    def upload(
        self,
        node: str,
        storage: str,
        content: str,
        path: str | os.PathLike[str] | bytes,
        digest: str,
        file_name: str | None = None,
        deadline: float = UPLOAD_DEADLINE,
    ) -> Task:
        """POST upload: the file at path, or the bytes path is, streamed into storage as content, named file_name (the
        file's own name unless told), with its SHA-256 digest, which the host holds it to once it is whole; the Task.
        Its name ends as UPLOADS says. Cut where it ended before the body was whole; the transport's Unknown, never
        sent again, where it ended after, or where the run's own close ended it."""
        node, storage, digest = _name(node, "node"), _name(storage, "storage"), _digest(digest)
        given = os.path.basename(path) if file_name is None and not isinstance(path, bytes) else file_name or ""
        name = _file(content, given, UPLOADS)
        route = f"nodes/{node}/storage/{storage}/upload"
        with io.BytesIO(path) if isinstance(path, bytes) else open(path, "rb") as file:
            size = len(path) if isinstance(path, bytes) else os.fstat(file.fileno()).st_size
            body = _Body(content, digest, name, file, size)
            headers = {"Content-Type": f"multipart/form-data; boundary={body.boundary}"}
            headers["Content-Length"] = str(body.length)
            upid, cut = None, False
            try:
                upid = self._file_call("POST", route, body=(headers, cast("BinaryIO", body)), deadline=deadline)
            except Unknown as error:
                if body.whole or error.closed:
                    raise
                cut = True
        if cut:
            raise Cut(f"POST {route}", storage)
        return answers.task(upid, node, "upload", 0, volume=f"{storage}:{content}/{name}")

    def create_from_import(
        self,
        node: str,
        vmid: int,
        pool: str,
        name: str,
        storage: str,
        image: str,
        *,
        cdrom: str | None = None,
        description: str | None = None,
        config: Mapping[str, str | int] | None = None,
    ) -> Task:
        """POST a VM at vmid on node, in pool, named name, its disk (scsi0) imported onto storage from image, an import
        volume, with discard on as E12's import has it, cdrom, an iso volume, as its CD-ROM (ide2), with description and
        config (CREATE_KEYS); the Task. Never tags (TAGS_AFTER). Exists where vmid is taken."""
        node, vmid, pool, storage = _name(node, "node"), _vmid(vmid), _name(pool, "pool"), _name(storage, "storage")
        if not isinstance(name, str) or not VM_NAME.fullmatch(name):
            raise ValueError("a VM's name is one Proxmox takes: letters, digits, dots and dashes")
        form: dict[str, str | int] = {"vmid": vmid, "name": name, "pool": pool}
        form["scsi0"] = f"{storage}:0,import-from={_volume(image, 'import', DISKS)},discard=on"
        if cdrom is not None:
            form["ide2"] = f"{_volume(cdrom, 'iso')},media=cdrom"
        if description is not None:
            if not isinstance(description, str):
                raise TypeError("a description is a str")
            form["description"] = description
        for key, value in (config or {}).items():
            if key == "tags":
                raise ValueError(TAGS_AFTER)
            if key not in CREATE_KEYS:
                raise ValueError(f"a create sends of a VM's configuration {', '.join(sorted(CREATE_KEYS))} alone")
            if isinstance(value, bool) or not (isinstance(value, int) or VALUE.fullmatch(str(value))):
                raise ValueError(f"{key} is a whole number or one line of printable ASCII")
            form[key] = value
        upid = self._send("POST", f"nodes/{node}/qemu", vmid, form=form, newid=vmid)
        return answers.task(upid, node, "create", vmid)

    def cloud_init_drive(self, vm: Owned, storage: str) -> None:
        """PUT vm's CD-ROM (ide2), an Owned's, made a cloud-init drive on storage, its first card's address by DHCP,
        with the digest vm was owned on: the seed's place taken once the build VM stopped (§16.4). Asks
        VM.Config.CDROM and VM.Config.Cloudinit on the VM for ide2 (qemu-server, as X8 read it), and VM.Config.Cloudinit
        for ipconfig0."""
        node, vmid = _owned(vm)
        form = {"ide2": f"{_name(storage, 'storage')}:cloudinit", "ipconfig0": "ip=dhcp", "digest": vm.digest}
        self._send("PUT", f"nodes/{node}/qemu/{vmid}/config", vmid, form=form)

    def remove(self, node: str, storage: str, volume: str) -> Task:
        """DELETE a file, volume (storage:content/name, of storage), from storage; the Task. Asks Datastore.Allocate on
        the storage, which reaches every file there and which the seed route's grant does not hold: nothing on that
        route calls it."""
        node, storage = _name(node, "node"), _name(storage, "storage")
        found = VOLUME.fullmatch(volume) if isinstance(volume, str) else None
        if found is None or found.group(1) != storage:
            raise ValueError(f"a volume to remove from {storage} is {storage}:<content>/<file>")
        upid = self._file_call("DELETE", f"nodes/{node}/storage/{storage}/content", last=volume)
        return answers.task(upid, node, "remove", 0, volume=volume)

    @override
    def follow(self, task: Task, deadline: float | None = None, stop: threading.Event | None = None) -> TaskStatus:
        """Proxmox.follow, but a file's task that ended for a SHA-256 not the one given is Mismatch."""
        try:
            return super().follow(task, deadline, stop)
        except TaskFailed as failed:
            if task.volume is None or not MISMATCH.fullmatch(failed.error.strip()):
                raise
            wrong = failed
        raise Mismatch(wrong.task, wrong.error, wrong.lines)
