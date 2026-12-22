"""The machine slot, lib/claude_vm/control/keys/slots.py, with the key holder's keep in keys/service.py
(docs/architecture/engine/11-control.md §16.11).

Root makes the slot: a new secret sealed by systemd-creds to the host's key and, wherever the kernel's TPM device is
there, to the TPM with no PCR bound (--with-key=host+tpm2 --tpm2-pcrs=), never auto, which on a VM without UEFI quietly
seals to the host's key alone; the TPM is judged by the device and has-tpm2's +driver and +libraries lines, never its
exit status, which is 1 on such a VM with a working TPM (experiment X33). The key is read back from the credential's
header and recorded for the health record; the slot goes into the store; and the key holder's drop-in, which exists only
while the slot does, hands the credential to its unit, so that at its start the key holder opens the store with no
person. Under ask (no machine slot) the identity is carried across the key holder's own restart in systemd's descriptor
store, and dropped at a lock or once a machine slot exists. systemd-creds and systemctl are a stand-in of the test's
own, which seals as X33 found the real one does; the real thing is L17's scenario's.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import fcntl
import functools
import hashlib
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from claude_vm.control import names
from claude_vm.control.keys import slots, store
from claude_vm.control.keys.service import Holder, Peer
from claude_vm.control.names import Role
from claude_vm.control.service import api
from claude_vm.fleet import sealed
from claude_vm.secret import Secret

ME = os.getuid()
PASSPHRASE = "made up passphrase l12"
PROBE = f"-----BEGIN {store.ARMOR}\nbDEyY2FubmVkcHJvYmVrZXk=\n-----END {store.ARMOR}\n"
SERVICE = Peer(101, Role.SERVICE)
ROOT = Peer(0, Role.ROOT)
HOST_ID = "5a1c6a86df9d4096b1d5a65e0862f19a"
TPM2_ID = "0c7cc07b117645919c4b0bea08bc20fe"
HOST_TPM2_ID = "93a894094874449090caf2fc93cab553"
REDIRECT = (
    "The 'systemd-creds has-tpm2' command has been replaced by 'systemd-analyze has-tpm2'. Redirecting invocation."
)
LIBRARIES_259 = "  +libtss2-esys.so.0\n  {}libtss2-rc.so.0\n  +libtss2-mu.so.0"
OVMF_255 = ("yes\n+firmware\n+driver\n+system\n+subsystem\n+libraries", 0)
OVMF_255_BARE = ("partial\n+firmware\n+driver\n+system\n+subsystem\n-libraries", 16)
SEABIOS_259 = (
    f"{REDIRECT}\npartial\n-firmware\n+driver\n+system\n+subsystem\n+libraries\n{LIBRARIES_259.format('+')}",
    1,
)
SEABIOS_259_BARE = (
    f"{REDIRECT}\npartial\n-firmware\n+driver\n+system\n+subsystem\n-libraries\n{LIBRARIES_259.format('-')}",
    17,
)
NO_TPM_255 = ("partial\n-firmware\n-driver\n+system\n+subsystem\n+libraries", 3)
NO_TPM_255_BARE = ("partial\n-firmware\n-driver\n+system\n+subsystem\n-libraries", 19)
STAND_IN = f"""
import base64, json, struct, sys
from pathlib import Path

here = Path(__file__).parent
case = json.loads((here / "case.json").read_text())
with (here / "calls.jsonl").open("a") as calls:
    calls.write(json.dumps(sys.argv[1:]) + "\\n")
program, verb, *rest = sys.argv[1:]
if program == "systemctl":
    with (here / "reloads.jsonl").open("a") as reloads:
        reloads.write(json.dumps({{part: Path(case[part]).exists() for part in ("credential", "unit")}}) + "\\n")
    sys.exit(case["reload"])
if verb == "has-tpm2":
    print(case["said"])
    sys.exit(case["status"])
options = dict(word.split("=", 1) for word in rest if word.startswith("--"))
files = [word for word in rest if not word.startswith("--")]
ids = {{"host": "{HOST_ID}", "tpm2": "{TPM2_ID}", "host+tpm2": "{HOST_TPM2_ID}"}}
if verb == "encrypt":
    key = options["--with-key"]
    if key == "auto" or case.get("rests_on"):
        key = case.get("rests_on") or ("host+tpm2" if case["status"] == 0 else "host")
    if "tpm2" in key and not case["tpm"]:
        print("No TPM2 device found.", file=sys.stderr)
        sys.exit(1)
    body = json.dumps({{"name": options["--name"], "sealed": base64.b64encode(sys.stdin.buffer.read()).decode()[::-1]}})
    header = bytes.fromhex(ids[key]) + struct.pack("<4I", 32, 16, 12, 16) + bytes(16)
    Path(files[1]).write_bytes(base64.b64encode(header + body.encode()) + b"\\n")
elif verb == "decrypt":
    body = json.loads(base64.b64decode(Path(files[0]).read_bytes())[48:])
    if body["name"] != options["--name"]:
        sys.exit(1)
    Path(files[1]).write_bytes(base64.b64decode(body["sealed"][::-1]))
"""


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each slot wrapped by a stand-in for age's passphrase, whose scrypt takes seconds (the real wrap is
    test_control_keys.py's)."""

    def wrapped(identity: object, secret: Secret) -> str:
        return json.dumps([str(identity), hashlib.sha256(secret.reveal().encode()).hexdigest()])

    def unwrapped(wrapped: str, secret: Secret) -> object:
        identity, digest = json.loads(wrapped)
        if digest != hashlib.sha256(secret.reveal().encode()).hexdigest():
            return None
        return sealed.age().x25519.Identity.from_str(identity)

    monkeypatch.setattr(store, "_wrapped", wrapped)
    monkeypatch.setattr(store, "_unwrapped", unwrapped)


class Machine:
    """A machine for make and remove, in a folder of the test's: the stand-in told what has-tpm2 says and whether a TPM
    is there, the device there where it is, and the paths make writes."""

    def __init__(
        self, folder: Path, said: tuple[str, int], *, tpm: bool, rests_on: str | None = None, reload: int = 0
    ) -> None:
        self.folder = folder
        self.stand_in = folder / "stand_in.py"
        self.stand_in.write_text(STAND_IN)
        self.device = folder / "tpmrm0"
        if tpm:
            self.device.write_text("")
        self.credential = folder / "credstore" / names.SLOT_CREDENTIAL_NAME
        self.record = folder / "record"
        self.unit = folder / "drop-ins" / "slot.conf"
        for each in (self.credential, self.unit):
            each.parent.mkdir()
        case = {"said": said[0], "status": said[1], "tpm": tpm, "rests_on": rests_on, "reload": reload}
        case |= {"credential": str(self.credential), "unit": str(self.unit)}
        (folder / "case.json").write_text(json.dumps(case))

    def program(self, name: str) -> tuple[str, ...]:
        return (sys.executable, "-I", str(self.stand_in), name)

    def paths(self) -> dict[str, Path]:
        return {"credential": self.credential, "record": self.record, "unit": self.unit}

    def calls(self) -> list[list[str]]:
        with contextlib.suppress(FileNotFoundError):
            return [json.loads(line) for line in (self.folder / "calls.jsonl").read_text().splitlines()]
        return []

    def reloads(self) -> list[dict[str, bool]]:
        """Whether the credential and the drop-in were there at each daemon-reload."""
        with contextlib.suppress(FileNotFoundError):
            return [json.loads(line) for line in (self.folder / "reloads.jsonl").read_text().splitlines()]
        return []

    def made(self, ask: slots.Ask) -> str:
        made = functools.partial(slots.make, ask, creds=self.program("systemd-creds"), device=self.device)
        return made(systemctl=self.program("systemctl"), **self.paths())

    def removed(self, ask: slots.Ask) -> None:
        slots.remove(ask, systemctl=self.program("systemctl"), **self.paths())

    def started(self, into: Path) -> None:
        """What systemd does at the unit's start: the credential decrypted into the unit's credentials folder."""
        into.mkdir()
        words = [*self.program("systemd-creds"), "decrypt", f"--name={names.SLOT_CREDENTIAL_NAME}"]
        subprocess.run([*words, str(self.credential), str(into / names.SLOT_CREDENTIAL_NAME)], check=True, timeout=30)


@contextlib.asynccontextmanager
async def _listening(holder: Holder) -> AsyncIterator[str]:
    with tempfile.TemporaryDirectory(prefix="slots-", dir="/tmp") as folder:
        path = str(Path(folder) / "s")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.bind(path)
            sock.listen()
            server = await holder.serve(sock)
            try:
                yield path
            finally:
                server.close()
                server.abort_clients()
                await server.wait_closed()


async def _ok(holder: Holder, peer: Peer, method: str, **params: object) -> dict[str, object]:
    reply = await holder.dispatch(api.Request(method, params), peer)
    assert "result" in reply, reply
    result = reply["result"]
    assert isinstance(result, dict)
    return result


def _made(folder: Path) -> tuple[Holder, store.Store]:
    """A key holder, root's peer by this test's uid, and its store, made in folder with the passphrase's slot and the
    probe key put: unsealed."""
    holder = Holder({ME: Role.ROOT}, folder)
    holder.store = made = store.Store.create(folder, {store.PASSPHRASE: Secret(PASSPHRASE)})
    made.put(store.PROBE_KEY, Secret(PROBE))
    return holder, made


@pytest.mark.parametrize(
    ("said", "device", "key"),
    [
        (OVMF_255, True, slots.HOST_TPM2),
        (SEABIOS_259, True, slots.HOST_TPM2),
        (OVMF_255_BARE, True, "+libraries"),
        (SEABIOS_259_BARE, True, "+libraries"),
        (NO_TPM_255, True, "+driver"),
        (NO_TPM_255, False, slots.HOST),
        (NO_TPM_255_BARE, False, slots.HOST),
        (SEABIOS_259, False, slots.HOST),
    ],
)
def test_the_tpm_is_judged_by_its_device_and_has_tpm2_s_lines_never_its_exit_status(
    said: tuple[str, int], device: bool, key: str
) -> None:
    """X33's outputs of has-tpm2 on 255 and 259: on a VM without UEFI with a working TPM it says partial and exits 1,
    and the slot is sealed to the TPM all the same; a TPM whose libraries are missing is refused, never sealed past."""
    if key.startswith("+"):
        with pytest.raises(slots.Unmade, match=rf"does not say \{key}\b"):
            slots.judged(said[0], device)
    else:
        assert slots.judged(said[0], device) == key


def test_a_slot_on_the_tpm_lets_systemd_open_the_tpm_for_the_key_holder_s_start_and_nothing_more() -> None:
    """X19's fourth bug (card L46p): on systemd 255 the credential is decrypted under the unit's device policy, which
    PrivateDevices=yes closes, so /dev/tpmrm0 is refused (243/CREDENTIALS) at every start once the slot rests on the
    TPM. The drop-in allows that device alone, and only for a slot on the TPM; the unit keeps PrivateDevices=yes and its
    whole sandbox, whose private /dev holds no TPM."""
    from claude_vm.control import install

    head = f"[Service]\nImportCredential={names.SLOT_CREDENTIAL_NAME}\n"
    for key in (slots.HOST_TPM2, slots.TPM2):
        assert slots.drop_in(names.SLOT_CREDENTIAL_NAME, key) == f"{head}DeviceAllow=/dev/tpmrm0 rw\n"
    assert slots.drop_in(names.SLOT_CREDENTIAL_NAME, slots.HOST) == head
    unit = install.units("1.2.3", "control.stand-in.ts.net", 255)[names.KEYS_UNIT].splitlines()
    assert set(install.SANDBOX) <= set(unit) and "PrivateDevices=yes" in unit
    assert not any(line.startswith(("DeviceAllow=", "DevicePolicy=")) for line in unit)


def test_the_plan_says_every_backup_holds_the_tpm_s_state_which_opens_nothing_without_the_disk() -> None:
    """X19's case 6 (card L46p, from L50): Proxmox refuses backup=0 on tpmstate0, so every vzdump of the control VM
    holds its TPM's state; the plan says so where the VM is made, and that the slot needs the disk
    too."""
    from claude_vm.control import bootstrap

    gateway = "192.0.2.1"
    plan = bootstrap.Plan("pve", "pve", 9000, "pool", "local", "scsi0", "c", "192.0.2.20/24", gateway, gateway, True)
    [said] = [line for line in bootstrap.lines(plan, 9100) if "virtual TPM's state" in line]
    assert "no backup=0 there, so every backup holds that state, from which" in said and "EFI" not in said
    assert "sealed to beside its disk's host secret" in said and "does not open without the disk" in said


def test_a_credential_s_header_and_the_record_say_the_key_the_slot_rests_on(tmp_path: Path) -> None:
    """The header's first 16 bytes name the key type (X33's three, the IDs systemd gives them), in base64 as
    systemd-creds writes a file, or binary; anything else is refused. The record says it as make wrote it, none where no
    slot is made."""
    sizes = struct.pack("<4I", 32, 16, 12, 16)
    for ident, key in [(HOST_ID, slots.HOST), (TPM2_ID, slots.TPM2), (HOST_TPM2_ID, slots.HOST_TPM2)]:
        data = bytes.fromhex(ident) + sizes + bytes(40)
        assert slots.key_of(data) == key
        assert slots.key_of(base64.b64encode(data) + b"\n") == key
    for data in [b"", bytes(64), base64.b64encode(bytes.fromhex(HOST_ID)[::-1] + sizes)]:
        with pytest.raises(store.Unreadable):
            slots.key_of(data)
    record = tmp_path / "record"
    assert slots.recorded(record) == slots.NONE
    record.write_text("host+tpm2\n")
    assert slots.recorded(record) == slots.HOST_TPM2
    record.write_text("auto\n")
    with pytest.raises(store.Unreadable):
        slots.recorded(record)


@pytest.mark.anyio
@pytest.mark.usefixtures("quick")
@pytest.mark.parametrize(
    ("said", "tpm", "key", "words"),
    [
        (SEABIOS_259, True, slots.HOST_TPM2, ["--with-key=host+tpm2", "--tpm2-pcrs=", "-"]),
        (NO_TPM_255, False, slots.HOST, ["--with-key=host", "-"]),
    ],
)
async def test_the_slot_is_made_used_at_the_key_holder_s_start_and_removed(
    tmp_path: Path, said: tuple[str, int], tpm: bool, key: str, words: list[str]
) -> None:
    """With a TPM on a VM without UEFI (has-tpm2 exits 1) the slot is sealed to the host's key and the TPM, no PCR
    bound; with none, to the host's key alone, and the record says so. At the key holder's next start it opens the store
    with no person, and a re-key is refused until the slot is taken out; removed, the drop-in and the record go first
    and the credential last."""
    machine, folder = Machine(tmp_path, said, tpm=tpm), tmp_path / "keys"
    holder, held = _made(folder)
    async with _listening(holder) as path:
        ask = functools.partial(slots.asked, path=path)
        assert await asyncio.to_thread(machine.made, ask) == key
        credential = machine.credential.read_bytes()
        assert slots.key_of(credential) == key and slots.recorded(machine.record) == key
        assert machine.unit.read_text() == slots.drop_in(names.SLOT_CREDENTIAL_NAME, key)
        assert [oct(each.stat().st_mode & 0o777) for each in (machine.record, machine.unit)] == ["0o644", "0o644"]
        assert sorted(held.slots) == [store.MACHINE, store.PASSPHRASE]
        encrypt = ["encrypt", f"--name={names.SLOT_CREDENTIAL_NAME}", *words, str(machine.credential)]
        assert machine.calls() == [*([["systemd-creds", "has-tpm2"]] if tpm else []), ["systemd-creds", *encrypt]] + [
            ["systemctl", "daemon-reload"]
        ]
        machine.started(tmp_path / "credentials")
        restarted = Holder({}, folder)
        assert slots.opened(restarted, tmp_path / "credentials") == store.MACHINE
        assert restarted.store is not None and restarted.store.get(store.PROBE_KEY)[0].reveal() == PROBE
        with pytest.raises(api.Refused) as refused:
            await asyncio.to_thread(ask, "rekey", {"secret": PASSPHRASE})
        assert refused.value.code == "slot.machine"
        await asyncio.to_thread(machine.removed, ask)
        assert await asyncio.to_thread(ask, "rekey", {"secret": PASSPHRASE}) == {}
    assert not any(each.exists() for each in machine.paths().values())
    assert slots.recorded(machine.record) == slots.NONE and sorted(held.slots) == [store.PASSPHRASE]
    assert machine.calls()[-1] == ["systemctl", "daemon-reload"]
    assert machine.reloads() == [{"credential": True, "unit": True}, {"credential": True, "unit": False}]
    assert slots.opened(Holder({}, folder), tmp_path / "credentials") is None


@pytest.mark.usefixtures("quick")
def test_a_machine_slot_age_refuses_as_busy_at_the_start_leaves_the_store_sealed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, credentials = tmp_path / "keys", tmp_path / "credentials"
    store.Store.create(folder, {store.PASSPHRASE: Secret(PASSPHRASE), store.MACHINE: Secret("made up machine l70")})
    credentials.mkdir()
    (credentials / names.SLOT_CREDENTIAL_NAME).write_text("made up machine l70")

    def busy(wrapped: str, secret: Secret) -> object:
        raise api.Refused("unlock.busy")

    monkeypatch.setattr(store, "_unwrapped", busy)
    holder = Holder({}, folder)
    assert slots.opened(holder, credentials) is None
    assert holder.store is not None and holder.store.sealed


@pytest.mark.anyio
@pytest.mark.usefixtures("quick")
@pytest.mark.parametrize(
    ("rests_on", "locked", "reload", "said"),
    [
        (None, True, 0, "refused slot.add of the machine slot: store.sealed"),
        (slots.HOST, False, 0, "sealed the machine slot to the key host, where host\\+tpm2 was named"),
        # test: a slot on the TPM alone, whose state every backup holds, refused (card L46p, from L50)
        (slots.TPM2, False, 0, "sealed the machine slot to the key tpm2, where host\\+tpm2 was named"),
        (None, False, 1, "systemctl daemon-reload ended with exit 1"),
    ],
)
async def test_a_slot_not_made_leaves_nothing_of_it(
    tmp_path: Path, rests_on: str | None, locked: bool, reload: int, said: str
) -> None:
    """A store still sealed, a credential whose header names another key than the one asked for (what auto does on a
    VM without UEFI; the TPM's alone, which a backup's TPM state would open), or a reload that fails is refused with
    nothing left: no credential, record, drop-in or slot, systemd told again once the drop-in is out and before the
    credential goes. A slot already there is taken out first."""
    machine = Machine(tmp_path, SEABIOS_259, tpm=True, rests_on=rests_on, reload=reload)
    holder, held = _made(tmp_path / "keys")
    if locked:
        held.lock()
    async with _listening(holder) as path:
        with pytest.raises(slots.Unmade, match=said):
            await asyncio.to_thread(machine.made, functools.partial(slots.asked, path=path))
    assert not any(each.exists() for each in machine.paths().values())
    assert sorted(held.slots) == [store.PASSPHRASE]
    told = [{"credential": True, "unit": True}, {"credential": True, "unit": False}]
    assert machine.reloads() == (told if reload else [])
    machine.unit.write_text("")
    with pytest.raises(slots.Unmade, match="take it out first"):
        machine.made(functools.partial(slots.asked, path=tmp_path / "none"))


@pytest.mark.anyio
@pytest.mark.usefixtures("quick")
@pytest.mark.skipif(not hasattr(os, "memfd_create"), reason="systemd's descriptor store is Linux's")
async def test_under_ask_the_identity_is_kept_in_the_descriptor_store_and_dropped_at_a_lock_or_a_machine_slot(
    tmp_path: Path,
) -> None:
    """An unlock sends the identity as a sealed memory file named identity, the one before taken out first; a key
    holder started with it is unsealed; a lock, or a machine slot added, takes it out, and a lock that cannot is
    answered with an error; one not this store's is refused as the file changed."""
    with tempfile.TemporaryDirectory(prefix="notify-", dir="/tmp") as short:
        notify = str(Path(short) / "n")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as manager:
            manager.bind(notify)
            manager.settimeout(10)
            holder, held = _made(tmp_path / "keys")
            holder.keep, faults = slots.Keeper(notify), []
            holder.fault = lambda method, error: faults.append(f"{method}: {error!r}")
            held.lock()
            given = {"slot": store.PASSPHRASE, "secret": PASSPHRASE}
            unlocked = await holder.dispatch(api.Request("unlock", given), SERVICE)
            assert (faults, unlocked.get("result")) == ([], {"sealed": False})
            assert manager.recv(1024) == b"FDSTOREREMOVE=1\nFDNAME=identity"
            message, handles, _, _ = socket.recv_fds(manager, 1024, 1)
            assert (message, len(handles)) == (b"FDSTORE=1\nFDNAME=identity", 1)
            assert fcntl.fcntl(handles[0], slots.F_GET_SEALS) == slots.SEALS
            with pytest.raises(PermissionError):
                os.write(handles[0], b"x")
            restarted = Holder({}, tmp_path / "keys")
            assert slots.opened(restarted, None, handles[0]) == slots.FDNAME
            assert restarted.store is not None and restarted.store.get(store.PROBE_KEY)[0].reveal() == PROBE
            with pytest.raises(OSError):
                os.fstat(handles[0])
            await _ok(holder, SERVICE, "lock")
            assert manager.recv(1024) == b"FDSTOREREMOVE=1\nFDNAME=identity"
            holder.keep = slots.Keeper(f"{notify}-gone")
            await _ok(holder, SERVICE, "unlock", slot=store.PASSPHRASE, secret=PASSPHRASE)
            locked = await holder.dispatch(api.Request("lock", {}), SERVICE)
            assert (locked.get("error", {}).get("data", {}).get("code"), held.sealed) == ("store.kept", True)
            holder.keep = slots.Keeper(notify)
            await _ok(holder, SERVICE, "unlock", slot=store.PASSPHRASE, secret=PASSPHRASE)
            for _ in range(2):
                for handle in socket.recv_fds(manager, 1024, 1)[1]:
                    os.close(handle)
            await _ok(holder, ROOT, "slot.add", slot=store.MACHINE, secret=PASSPHRASE)
            assert manager.recv(1024) == b"FDSTOREREMOVE=1\nFDNAME=identity"
            manager.setblocking(False)
            with pytest.raises(BlockingIOError):
                manager.recv(1024)
    other = os.memfd_create("identity")
    os.write(other, str(sealed.age().x25519.Identity.generate()).encode())
    with pytest.raises(store.Unreadable):
        slots.opened(Holder({}, tmp_path / "keys"), None, other)


@pytest.mark.parametrize(
    ("environ", "handle"),
    [
        ({"LISTEN_PID": "7", "LISTEN_FDS": "2", "LISTEN_FDNAMES": "keys:identity"}, 4),
        ({"LISTEN_PID": "7", "LISTEN_FDS": "1", "LISTEN_FDNAMES": "identity"}, 3),
        ({"LISTEN_PID": "8", "LISTEN_FDS": "2", "LISTEN_FDNAMES": "keys:identity"}, None),
        ({"LISTEN_PID": "7", "LISTEN_FDS": "1", "LISTEN_FDNAMES": "keys:identity"}, None),
        ({"LISTEN_PID": "7", "LISTEN_FDS": "x", "LISTEN_FDNAMES": "identity"}, None),
        ({"LISTEN_PID": "7", "LISTEN_FDS": "1", "LISTEN_FDNAMES": "keys"}, None),
    ],
)
def test_the_descriptor_store_s_identity_is_found_by_its_name_for_this_process_alone(
    environ: dict[str, str], handle: int | None
) -> None:
    assert slots.stored(environ, 7) == handle
    keeper = slots.keeper({"NOTIFY_SOCKET": "@abstract"})
    assert slots.keeper({}) is None and isinstance(keeper, slots.Keeper) and keeper.address == "\0abstract"
