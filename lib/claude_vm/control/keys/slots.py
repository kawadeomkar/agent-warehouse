"""The machine slot: a slot of the key holder's store whose secret systemd hands the key holder at its start, sealed by
systemd-creds to this machine's host key and to its TPM wherever the kernel has one, with no PCR bound; the drop-in that
hands it to the key holder's unit and the record of its key, both only while the slot exists; and, under ask, the
identity carried across the key holder's own restart in systemd's descriptor store
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import base64
import binascii
import contextlib
import fcntl
import json
import os
import socket
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from claude_vm import store as atomic
from claude_vm.control import names
from claude_vm.control.keys import store
from claude_vm.control.service.api import JSONRPC, LINE_MOST, Refused
from claude_vm.secret import Secret

if TYPE_CHECKING:
    from claude_vm.control.keys.service import Holder

HOST: Final = "host"
TPM2: Final = "tpm2"
HOST_TPM2: Final = "host+tpm2"
NONE: Final = "none"
KEYS: Final[Mapping[bytes, str]] = MappingProxyType(
    {
        bytes.fromhex("5a1c6a86df9d4096b1d5a65e0862f19a"): HOST,
        bytes.fromhex("0c7cc07b117645919c4b0bea08bc20fe"): TPM2,
        bytes.fromhex("93a894094874449090caf2fc93cab553"): HOST_TPM2,
    }
)
ID_BYTES: Final = 16
DEVICE: Final = "/dev/tpmrm0"
NEEDED: Final = ("driver", "libraries")
SECRET_BYTES: Final = 32
SECRET_MOST: Final = 4096
RECORD_MOST: Final = 64
FILE_MODE: Final = 0o644
FDNAME: Final = "identity"
FDS_START: Final = 3
CREDS: Final = ("systemd-creds",)
SYSTEMCTL: Final = ("systemctl",)
WAIT: Final = 60
F_ADD_SEALS: Final = 1033
F_GET_SEALS: Final = 1034
F_SEAL_SEAL, F_SEAL_SHRINK, F_SEAL_GROW, F_SEAL_WRITE = 0x1, 0x2, 0x4, 0x8
SEALS: Final = F_SEAL_SEAL | F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE

type Ask = Callable[[str, Mapping[str, str]], object]


class Unmade(Exception):
    """The machine slot was not made or not taken out: the sentence says why and holds no secret."""


def judged(said: str, device: bool) -> str:
    """The key a slot is sealed to: the host's and the TPM where device (the kernel's TPM device is there) and said,
    has-tpm2's output, has the lines +driver and +libraries, whatever its exit status; the host's alone where there is
    no device; Unmade where the device is there and a line is missing."""
    if not device:
        return HOST
    lines = {line.strip() for line in said.splitlines()}
    missing = [f"+{part}" for part in NEEDED if f"+{part}" not in lines]
    if missing:
        raise Unmade(
            f"This machine has a TPM, but systemd-creds has-tpm2 does not say {' or '.join(missing)}: install the TPM"
            " libraries (libtss2-esys, libtss2-rc and libtss2-mu), then make the slot again."
        )
    return HOST_TPM2


def key_of(credential: bytes) -> str:
    """The key a credential of systemd-creds encrypt, base64 or binary, rests on, by the key type its header's first 16
    bytes name; store.Unreadable where they name none of KEYS'."""
    try:
        data = base64.b64decode(b"".join(credential.split()), validate=True)
    except binascii.Error:
        data = credential
    key = KEYS.get(data[:ID_BYTES])
    if key is None:
        raise store.Unreadable("the machine slot's credential names no key this code knows")
    return key


def recorded(path: str | Path = names.SLOT_KEY) -> str:
    """The key the machine slot rests on, as make read it from the credential's header; NONE where no slot is made;
    store.Unreadable where the record says none of KEYS'."""
    try:
        with open(path, "rb") as handle:
            said = handle.read(RECORD_MOST).decode(errors="replace").strip()
    except FileNotFoundError:
        return NONE
    if said not in KEYS.values():
        raise store.Unreadable("the machine slot's record names no key this code knows")
    return said


def drop_in(credential: str, key: str) -> str:
    """The key holder's unit's drop-in that has systemd hand it the credential so named from its credential store, and
    where key rests on the TPM lets systemd open DEVICE for it under the unit's device policy, its private /dev kept."""
    allowed = f"DeviceAllow={DEVICE} rw\n" if key != HOST else ""
    return f"[Service]\nImportCredential={credential}\n{allowed}"


def asked(method: str, params: Mapping[str, str], path: str | Path = names.KEYS_SOCKET) -> object:
    """The key holder's result for method with params, asked on its socket at path as root; Refused with the code of an
    error it answers and the facts it names."""
    request = json.dumps({"jsonrpc": JSONRPC, "id": 1, "method": method, "params": dict(params)}) + "\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(WAIT)
        connection.connect(str(path))
        connection.sendall(request.encode())
        with connection.makefile("rb") as reader:
            answer = json.loads(reader.readline(LINE_MOST + 1))
    if "error" in answer:
        data = answer["error"]["data"]
        facts = {key: value for key, value in data.items() if key != "code" and isinstance(value, str)}
        raise Refused(str(data["code"]), **facts)
    return answer["result"]


def make(
    ask: Ask = asked,
    *,
    creds: Sequence[str] = CREDS,
    systemctl: Sequence[str] = SYSTEMCTL,
    device: str | Path = DEVICE,
    credential: str | Path = names.SLOT_CREDENTIAL,
    record: str | Path = names.SLOT_KEY,
    unit: str | Path = names.SLOT_DROP_IN,
) -> str:
    """The machine slot made by root where none is: a new secret sealed by systemd-creds to judged's key, the key read
    back from the credential's header, the slot added to the store (unsealed), then the key recorded, the key holder's
    drop-in written and systemd told. Returns the key; Unmade, with what it wrote taken out, where a step fails."""
    if Path(credential).exists() or Path(unit).exists():
        raise Unmade("A machine slot is there already: take it out first.")
    there = Path(device).exists()
    key = judged(_run("systemd-creds has-tpm2", [*creds, "has-tpm2"], checked=False) if there else "", there)
    secret = base64.b64encode(os.urandom(SECRET_BYTES)).decode()
    words = [*creds, "encrypt", f"--name={names.SLOT_CREDENTIAL_NAME}", f"--with-key={key}"]
    words += ["--tpm2-pcrs=", "-", str(credential)] if key != HOST else ["-", str(credential)]
    added = written = False
    try:
        _run("systemd-creds encrypt", words, given=secret)
        try:
            rested = key_of(Path(credential).read_bytes())
        except store.Unreadable:
            raise Unmade("systemd-creds wrote a machine slot whose header names no key this code knows.") from None
        if rested != key:
            raise Unmade(f"systemd-creds sealed the machine slot to the key {rested}, where {key} was named.")
        _ask(ask, secret)
        added = True
        atomic.replace(record, f"{key}\n", FILE_MODE)
        written = True
        atomic.replace(unit, drop_in(names.SLOT_CREDENTIAL_NAME, key), FILE_MODE)
        _run("systemctl daemon-reload", [*systemctl, "daemon-reload"])
    except BaseException:
        for path in (unit, record):
            Path(path).unlink(missing_ok=True)
        if written:
            with contextlib.suppress(Unmade):
                _run("systemctl daemon-reload", [*systemctl, "daemon-reload"])
        if added:
            with contextlib.suppress(Unmade):
                _ask(ask, None)
        Path(credential).unlink(missing_ok=True)
        raise
    return key


def remove(
    ask: Ask = asked,
    *,
    systemctl: Sequence[str] = SYSTEMCTL,
    credential: str | Path = names.SLOT_CREDENTIAL,
    record: str | Path = names.SLOT_KEY,
    unit: str | Path = names.SLOT_DROP_IN,
) -> None:
    """The machine slot taken out by root: the drop-in and the record, systemd told, then the slot from the store and
    the credential last; a part already gone passes. Unmade where a step fails."""
    for path in (unit, record):
        Path(path).unlink(missing_ok=True)
    _run("systemctl daemon-reload", [*systemctl, "daemon-reload"])
    _ask(ask, None)
    Path(credential).unlink(missing_ok=True)


def opened(holder: Holder, credentials: str | Path | None, handle: int | None = None) -> str | None:
    """holder's store unsealed at the key holder's start with no person: by the machine slot, its secret read in the
    folder credentials where the store has the slot, else by the identity in handle, the descriptor store's; which
    opened it (store.MACHINE or FDNAME), or None. handle is closed; store.Unreadable where the store's file changed."""
    try:
        held = holder.store
        if held is None or not held.sealed:
            return None
        secret = credential(credentials) if store.MACHINE in held.slots else None
        identity = None if secret is None else _machine(held, Secret(secret))
        if identity is not None:
            held.hold(identity)
            return store.MACHINE
        kept = None if handle is None else held.restored(os.pread(handle, SECRET_MOST, 0).decode(errors="replace"))
        if kept is not None:
            held.hold(kept)
            return FDNAME
        return None
    finally:
        if handle is not None:
            os.close(handle)
        holder.kept()


def _machine(held: store.Store, secret: Secret) -> store.Identity | None:
    """The identity the machine slot opens to with secret, or None, also where store.opened refused it as busy."""
    try:
        return held.opened(store.MACHINE, secret)
    except Refused as refused:
        if refused.code != "unlock.busy":
            raise
        return None


def stored(environ: Mapping[str, str], pid: int | None = None) -> int | None:
    """The descriptor systemd handed back from the unit's descriptor store as FDNAME, by LISTEN_PID, LISTEN_FDS and
    LISTEN_FDNAMES in environ, where LISTEN_PID is pid (this process's by default); None otherwise."""
    if environ.get("LISTEN_PID") != str(os.getpid() if pid is None else pid):
        return None
    count = environ.get("LISTEN_FDS", "")
    given = environ.get("LISTEN_FDNAMES", "").split(":")[: int(count) if count.isdigit() else 0]
    return FDS_START + given.index(FDNAME) if FDNAME in given else None


class Keeper:
    """The key holder's keep under systemd: an identity sent as a sealed memory file to the descriptor store on the
    notify socket notify, as FDNAME, the one before taken out first; None takes it out."""

    def __init__(self, notify: str) -> None:
        self.address = "\0" + notify[1:] if notify.startswith("@") else notify

    def __call__(self, identity: store.Identity | None) -> None:
        self._send(f"FDSTOREREMOVE=1\nFDNAME={FDNAME}")
        if identity is None:
            return
        handle = os.memfd_create(FDNAME, os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
        try:
            data = memoryview(str(identity).encode())
            while data:
                data = data[os.write(handle, data) :]
            fcntl.fcntl(handle, F_ADD_SEALS, SEALS)
            self._send(f"FDSTORE=1\nFDNAME={FDNAME}", handle)
        finally:
            os.close(handle)

    def _send(self, message: str, handle: int | None = None) -> None:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_CLOEXEC) as connection:
            connection.connect(self.address)
            if handle is None:
                connection.send(message.encode())
            else:
                socket.send_fds(connection, [message.encode()], [handle])


def keeper(environ: Mapping[str, str]) -> Keeper | None:
    """The keep of a key holder systemd started with a notify socket (NOTIFY_SOCKET in environ); None otherwise."""
    notify = environ.get("NOTIFY_SOCKET")
    return Keeper(notify) if notify else None


def credential(credentials: str | Path | None) -> str | None:
    """The machine slot's secret systemd hands the key holder in credentials, its credentials folder; None where it
    hands none."""
    if credentials is None:
        return None
    folder = os.open(credentials, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        handle = os.open(names.SLOT_CREDENTIAL_NAME, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=folder)
    except FileNotFoundError:
        return None
    finally:
        os.close(folder)
    with os.fdopen(handle, "rb") as file:
        return file.read(SECRET_MOST).decode(errors="replace")


def _ask(ask: Ask, secret: str | None) -> None:
    from claude_vm.control.keys.service import SLOT_ADD, SLOT_REMOVE

    method = SLOT_REMOVE if secret is None else SLOT_ADD
    params = {"slot": store.MACHINE} if secret is None else {"slot": store.MACHINE, "secret": secret}
    try:
        ask(method, params)
    except Refused as refused:
        if not (secret is None and refused.code == "slot.unknown"):
            raise Unmade(f"The key holder refused {method} of the machine slot: {refused.code}.") from None
    except (OSError, ValueError) as error:
        raise Unmade(f"The key holder could not be asked {method}: {error}.") from None


def _run(what: str, words: Sequence[str], *, given: str | None = None, checked: bool = True) -> str:
    import subprocess

    try:
        done = subprocess.run(words, input=given or "", capture_output=True, text=True, timeout=WAIT, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Unmade(f"{what} did not run: {error}.") from None
    if checked and done.returncode != 0:
        last = (done.stderr.strip().splitlines() or [""])[-1]
        raise Unmade(f"{what} ended with exit {done.returncode}: {last}")
    return done.stdout + done.stderr
