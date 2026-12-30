"""A controller rebuilt from its export (card L24b, docs/architecture/engine/11-control.md §16.11), in this process: the
export opened by the base's reader with the computer's key, its store checked against the trail's head it carries and
taken back with its page sessions, enrolments, pending approvals and push subscriptions cleared and a review of every
device owed to the computer that rebuilt it; the key holder's document, which carries no recipient, loaded and opened
by the passphrase before anything of the service's store is read (review 609's M2), its recipient made afresh at that
first unlock; the restore step stopped after each of its steps and run again; the old controller asked whether it
answers; and the review that answers every device, the page's too, for itself alone until that computer ends it.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import dataclasses
import functools
import hashlib
import io
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_control_admission import ME, _attach, _Connection, _request, _service
from test_control_approvals import Soft, _Read, _unsealed
from test_control_controller_page import _control
from test_control_grants import _Starting
from test_control_handover import KEY, NAME, Tailscale, _asking
from test_control_keys import DEVICES, _call, _log
from test_control_opening import CONTROLLER as OWN_ID
from test_control_passkeys import _code
from test_control_retire_wrap import _handing, _unsummed
from test_control_wiring import Fleet
from test_control_wiring import _service as _wired

from claude_vm.control import handover, layer, names, rebuilt, restore
from claude_vm.control.client import control as later
from claude_vm.control.client import state, transport
from claude_vm.control.job import backup as exporting
from claude_vm.control.job import main as job
from claude_vm.control.job import opening
from claude_vm.control.keys import service as keys_service
from claude_vm.control.keys import store as keys_store
from claude_vm.control.keys.service import Holder
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, approvals, attention, audit, controls, jobs
from claude_vm.control.service import saves as saves_service
from claude_vm.control.service import store as service_store
from claude_vm.control.service.page import control as page_control
from claude_vm.fleet import export, mark, paths, record, sealed
from claude_vm.schema import printer
from claude_vm.schema.words import VERBS, Line
from claude_vm.secret import Secret

PASSPHRASE = "made up passphrase l24b"
OTHER = "another made up passphrase l24b"
AUDIT = "fedcba98-7654-3210-fedc-ba9876543210"
NEW_AUDIT = "aaaaaaaa-7654-3210-fedc-ba9876543210"
GH_HOSTS = "github.com:\n    oauth_token: made-up-l24b\n"
PENDING, APPROVED, CONSUMED, SPENT = ("a" * 32, "b" * 32, "c" * 32, "d" * 32)


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each slot wrapped by a stand-in for age's passphrase, whose scrypt takes seconds (test_control_handover.py's)."""

    def wrapped(identity: object, secret: Secret) -> str:
        return json.dumps([str(identity), hashlib.sha256(secret.reveal().encode()).hexdigest()])

    def unwrapped(wrapped: str, secret: Secret) -> object:
        identity, digest = json.loads(wrapped)
        if digest != hashlib.sha256(secret.reveal().encode()).hexdigest():
            return None
        return sealed.age().x25519.Identity.from_str(identity)

    monkeypatch.setattr(keys_store, "_wrapped", wrapped)
    monkeypatch.setattr(keys_store, "_unwrapped", unwrapped)


def _rows(connection: sqlite3.Connection) -> None:
    """A controller's rows: a computer with its passkey, a page session, an enrolment, a push subscription, approvals
    pending, approved, consumed and approved with a job that spent it, and two rows of the trail."""
    connection.execute(
        "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at) VALUES"
        " ('laptop', 'computer', 'ssh-ed25519 laptop', 'SHA256:laptop', 'nLAPTOP', 1),"
        " ('phone', 'computer', NULL, NULL, 'nPHONE', 1)"
    )
    connection.execute(
        "INSERT INTO passkeys (id, device, credential, counter, backup_eligible, backed_up, added_at)"
        " VALUES (x'01', 1, x'02', 0, 0, 0, 1)"
    )
    connection.execute("INSERT INTO sessions VALUES (x'03', 1, 'nLAPTOP', 1, 99)")
    connection.execute(
        "INSERT INTO enrolments (digest, device, code, attempts, made_at, expires_at) VALUES (x'04', 1, 'c', 0, 1, 99)"
    )
    subscribed = (b"k" * 65, b"a" * 16)
    connection.execute("INSERT INTO push_subscriptions VALUES (1, 'https://push.invalid/1', ?, ?, 1)", subscribed)
    for approval, kept in ((PENDING, "pending"), (APPROVED, "approved"), (CONSUMED, "consumed"), (SPENT, "approved")):
        connection.execute(
            "INSERT INTO approvals (id, device, role, request_id, operation, digest, nonce, state, expires_at)"
            " VALUES (?, 1, 'service', ?, 'deploy', x'05', x'06', ?, 99)",
            (approval, approval[:8], kept),
        )
    connection.execute(
        "INSERT INTO jobs (id, kind, state, device, request_id, arguments, approval, created_at)"
        " VALUES ('j1', 'deploy', 'succeeded', 1, 'r1', '{}', ?, 1)",
        (SPENT,),
    )
    for each in range(2):
        audit.append(audit.Entry(1, "laptop", "test.act", audit.ADMITTED, f"row {each}"), 1 + each, connection)


async def _store(folder: Path, computer: str = "laptop", saves: str = "") -> bytes:
    """_rows in a store of the service's, with computer a computer device of its own where it is not laptop, and saves
    the recipients its saves are sealed to where given (saves.recipients, which the restore's keep reads: card L73)."""
    folder.mkdir(parents=True)
    async with await service_store.Store.open(folder / "store.sqlite") as opened:
        await opened.write(_rows)
        if saves:
            kept = "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, 1)"
            await opened.write(lambda connection: connection.execute(kept, (saves_service.RECIPIENTS, saves)))
        if computer != "laptop":
            added = "INSERT INTO devices (name, kind, public_key, fingerprint, added_at)"
            added += " VALUES (?, 'computer', ?, ?, 1)"
            key = (computer, f"ssh-ed25519 {computer}", f"SHA256:{computer}")
            await opened.write(lambda connection: connection.execute(added, key))
    return (folder / "store.sqlite").read_bytes()


def _document(folder: Path) -> tuple[str, str]:
    """A key holder's store made with the passphrase, an audit token and GitHub's login kept, a machine slot added: the
    document its export carries and its recipient."""
    made = keys_store.Store.create(folder, {keys_store.PASSPHRASE: Secret(PASSPHRASE)})
    made.put("audit_token@lab", Secret(AUDIT))
    made.put(keys_store.GITHUB_LOGIN, Secret(GH_HOSTS))
    made.add_slot(keys_store.MACHINE, Secret("a made up machine secret"))
    assert made.recipient is not None
    return made.exported(), made.recipient


FLEET_ID = "f1ee7000-0000-4000-8000-0000000000f1"
HELD = record.FleetRecord(record.CONTROLLED, FLEET_ID, record.KNOWN, controller=OWN_ID)
FOLDER = {
    record.FILE: record.text(HELD).encode(),
    "machines.yml": b"alpha:\n  address: 192.0.2.60\n  user: pi\n",
    export.HOP_KEYS: b"lab ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMadeUpL78HopKeyOfTheLabHostAAAAAAAAAAAA\n",
    export.TAKEN: b"",
}


def _sealed(
    store: bytes,
    document: str,
    to: object,
    head: Mapping[str, object] | None = None,
    folder: Mapping[str, bytes] = FOLDER,
    hosts: Mapping[str, str] | None = None,
) -> bytes:
    """A control VM's export of store, document and folder, the fleet's folder its controller held (card L78), and
    hosts, each VM's host key it files (card L90)."""
    plain = exporting.archive(
        export.packed(store), document, dict(head or exporting.head(store)), 1_800_000_000.0, hosts, folder=folder
    )
    return exporting.sealed(plain, (str(to.to_public()),))  # type: ignore[attr-defined]


@pytest.fixture
def exported(tmp_path: Path) -> tuple[bytes, object, str, bytes]:
    """A control VM's export sealed to a computer's key, _laptop's, which its saves are sealed to with a recovery key's:
    the export, the key, the old recipient and its store."""
    key = _laptop()
    recovery = sealed.age().x25519.Identity.generate().to_public()
    store = asyncio.run(_store(tmp_path / "service-old", saves=f"{key.to_public()} {recovery}"))
    document, recipient = _document(tmp_path / "keys-old")
    return _sealed(store, document, key), key, recipient, store


def test_an_export_is_read_with_the_computer_s_key_and_its_store_checked_against_its_trail_s_head(
    tmp_path: Path, exported
) -> None:
    """The export opens with the computer's key alone; its store is the controller's, whole and of a schema this program
    reads, and its trail's last row and hash are the head it carries; a head of another row, a fleet's export, a
    key holder's document of no form and a file sealed with a passphrase (L43's sitting) are each refused."""
    data, key, _, store = exported
    found = restore.opened(data, [Secret(str(key))])
    assert (found.store, found.seq, found.broken, found.breaks) == (store, 2, None, 0)
    assert found.made == "2027-01-15T08:00:00Z" and len(found.digest) == 64 and isinstance(found.store, bytearray)
    assert "breaks" not in rebuilt.asked("c0", "x", found)
    broken = restore.Restored(**{**found.__dict__, "broken": 1, "breaks": 2})
    assert rebuilt.BREAKS.format(row=1, breaks=2) in rebuilt.asked("c0", "x", broken)
    assert keys_store.exported_document(found.document)[0].keys() == {keys_store.PASSPHRASE}
    with pytest.raises(restore.Refused):
        restore.opened(data, [Secret(str(sealed.age().x25519.Identity.generate()))])
    empty = json.dumps({"format": 1, "slots": {}, "secrets": {}})
    for head in ({**exporting.head(store), "seq": 1}, {**exporting.head(store), "hash": "0" * 64}):
        with pytest.raises(restore.Refused, match="the store was changed after the export was sealed"):
            restore.opened(_sealed(store, empty, key, head), [Secret(str(key))])
    with pytest.raises(restore.Refused, match="key holder's document"):
        restore.opened(_sealed(store, '{"format": 1}', key), [Secret(str(key))])
    with pytest.raises(restore.Refused, match="no controller's store"):
        restore.checked(b"no store" * 100, (0, "0" * 64))
    fleet = {export.MANIFEST: export.manifest("0123456789abcdef", 0.0), "fleet/x": b""}
    with pytest.raises(restore.Refused):
        fleets = exporting.sealed(export.archive(fleet, 0.0), (str(key.to_public()),))  # type: ignore[attr-defined]
        restore.opened(fleets, [Secret(str(key))])
    # test: L43's sitting, the fleet's own export control writes is sealed with a passphrase, never "none was given"
    first = export.AGE + export.PASSPHRASE + b"c2FsdA 10\n" + bytes(64)
    with pytest.raises(restore.Refused, match="sealed with a passphrase, as the fleet's own export aw control") as got:
        restore.opened(first, [Secret(str(key))])
    assert "none was given" not in str(got.value) and "aw control sync collects" in str(got.value), got.value


def test_the_store_taken_back_clears_sessions_enrolments_pending_approvals_and_push_subscriptions(exported) -> None:
    """Each of the four is gone, an approval a job spent kept with its job; the devices and passkeys stay, a review of
    every device is owed, the export's digest kept, and the trail says the import in a row chained to the last."""
    _, _, _, store = exported
    for device in ("nobody", "phone"):
        with pytest.raises(restore.Refused, match=f"no computer {device} not revoked"):
            restore.cleared(store, "e" * 64, 7, device)
        with pytest.raises(restore.Refused):
            restore.reviewer(store, device)
    restore.reviewer(store, "laptop")
    taken = restore.cleared(store, "e" * 64, 7, "laptop")
    connection = sqlite3.connect(":memory:")
    connection.deserialize(taken)
    count = {
        table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in ("sessions", "enrolments", "push_subscriptions", "devices", "passkeys", "jobs")
    }
    approvals = connection.execute("SELECT id FROM approvals ORDER BY id").fetchall()
    last = connection.execute("SELECT seq, operation, subject FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
    assert count == {"sessions": 0, "enrolments": 0, "push_subscriptions": 0, "devices": 2, "passkeys": 1, "jobs": 1}
    assert approvals == [(CONSUMED,), (SPENT,)]
    assert restore.reviewing(connection) == "laptop" and audit.breaks(connection) == []
    assert last == (3, restore.IMPORT, f"export:{'e' * 16}")
    assert restore.setting(taken, restore.IMPORTED) == "e" * 64


def test_an_export_s_document_loads_with_no_recipient_and_its_first_unlock_makes_one_from_its_identity(
    tmp_path: Path,
) -> None:
    """GitHub's login and the machine slot never leave in the document; loaded, the store takes no secret until its
    first unlock, which opens every secret it keeps and writes the recipient afresh; a secret sealed to another
    identity is refused at that unlock."""
    document, recipient = _document(tmp_path / "old")
    (tmp_path / "new").mkdir()
    (tmp_path / "new" / keys_store.FILE).write_text(document)
    loaded = keys_store.Store.load(tmp_path / "new")
    assert loaded is not None and loaded.recipient is None and set(loaded.slots) == {keys_store.PASSPHRASE}
    assert set(loaded.kept) == {"audit_token@lab"}
    with pytest.raises(keys_store.Refused, match="store.sealed"):
        loaded.put("audit_token@lab", Secret(NEW_AUDIT))
    assert loaded.unlock(keys_store.PASSPHRASE, Secret(PASSPHRASE))
    assert json.loads((tmp_path / "new" / keys_store.FILE).read_text())["recipient"] == recipient
    assert loaded.get("audit_token@lab")[0].reveal() == AUDIT
    forged = json.loads(document)
    other = sealed.age().x25519.Identity.generate()
    resealed = keys_store._sealed(str(other.to_public()), "audit_token@lab", 1, AUDIT)
    forged["secrets"]["audit_token@lab"]["age"] = resealed
    (tmp_path / "new" / keys_store.FILE).write_text(json.dumps(forged))
    with pytest.raises(keys_store.Unreadable):
        again = keys_store.Store.load(tmp_path / "new")
        assert again is not None
        again.unlock(keys_store.PASSPHRASE, Secret(PASSPHRASE))


class Units:
    """systemctl's stand-in: each call's verb and unit kept, the key holder made again from its folder at its restart,
    and the call failing names (once) answered with exit 1."""

    def __init__(self, folder: Path, failing: str = "", loads: bool = True, agent: object = None) -> None:
        self.folder, self.failing, self.calls, self.loads = folder, failing, list[tuple[str, str]](), loads
        self.agent = agent
        self.holder = Holder({}, folder, agent=agent)

    def __call__(self, words: list[str], **given: object) -> subprocess.CompletedProcess[bytes]:
        verb, unit = words[1], words[2]
        self.calls.append((verb, unit))
        if verb == self.failing:
            self.failing = ""
            return subprocess.CompletedProcess(words, 1, b"", b"refused here\n")
        if (verb, unit) == ("restart", names.KEYS_UNIT) and self.loads:
            self.holder = Holder({}, self.folder, agent=self.agent)
        return subprocess.CompletedProcess(words, 0, b"", b"")


async def _restored(units: Units, request: dict, document: bytes, packed: bytes, fleet: bytes, folder: Path) -> dict:
    """The restore step run with units and the key holder they restart, the service's store its own (STORE), a machine
    slot made where the request asks one, as test_control_handover.py's _stored makes it."""
    loop = asyncio.get_running_loop()

    def ask(method: str, params: Mapping[str, str]) -> object:
        return _asking(units.holder, loop)[0](method, params)

    def make() -> str:
        ask("slot.add", {"slot": keys_store.MACHINE, "secret": "a made up machine secret"})
        (folder / "slot-key").write_text("tpm2\n")
        return "tpm2"

    return await asyncio.to_thread(
        handover.restored, request, document, packed, fleet, ask, make, str(folder / "slot-key"), units, units.folder
    )


@functools.cache
def _laptop() -> sealed.Identity:
    """The rebuilding computer's key to the saves, whose recipient the restore step's request names (card L73)."""
    return sealed.age().x25519.Identity.generate()


def _framed(
    found: restore.Restored, passphrase: str = PASSPHRASE, computer: str | None = None, machine: bool = False
) -> tuple[dict, bytes, bytes, bytes]:
    request = {"passphrase": passphrase, "machine": machine, "secrets": {"audit_token@lab": NEW_AUDIT}}
    request |= {"device": "laptop", "controller": OWN_ID}
    request["computer"] = str(_laptop().to_public()) if computer is None else computer
    sized, tail = rebuilt.framed(request, found)
    stored = sized["document"] + sized["store"]
    return sized, tail[: sized["document"]], tail[sized["document"] : stored], tail[stored:]


def _folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The key holder's folder, and the service's store where service/store.py opens it: the new control VM's own,
    empty, with a journal left beside it."""
    for each in ("keys", "service"):
        (tmp_path / each).mkdir()
    monkeypatch.setattr(service_store, "PATH", tmp_path / "service" / "store.sqlite")
    with contextlib.closing(sqlite3.connect(service_store.PATH)) as connection:
        connection.execute("CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT, changed_at INTEGER)")
        connection.commit()
    service_store.PATH.with_name("store.sqlite-journal").write_bytes(b"")
    return tmp_path / "keys"


def _service_store() -> bytes:
    return service_store.PATH.read_bytes()


@pytest.mark.anyio
async def test_the_key_holder_s_store_opens_by_the_passphrase_before_the_service_s_store_is_read_or_replaced(
    tmp_path: Path, exported, monkeypatch
) -> None:
    """A passphrase that does not open the export's document stops the step with the service's store as it was and the
    service never stopped; the right one opens it, re-keys it (review 704's M1, probe P1: so no wrap of the export's
    identity, though handed back after the export was taken, opens what the rebuilt controller seals), puts the new
    token, and only then replaces the service's store, stopped, by the export's cleared one, held by nothing; a run
    again changes nothing, and another export's is refused."""
    data, key, recipient, _ = exported
    found = restore.opened(data, [Secret(str(key))])
    units = Units(_folders(tmp_path, monkeypatch))
    empty = _service_store()
    monkeypatch.setattr(keys_service, "delay", lambda _failures: 0)
    with pytest.raises(handover.Unhanded) as refused:
        await _restored(units, *_framed(found, OTHER), tmp_path)
    assert str(refused.value) == handover.UNOPENED and units.calls == [("restart", names.KEYS_UNIT)]
    assert _service_store() == empty and service_store.PATH.with_name("store.sqlite-journal").exists()
    answer = await _restored(units, *_framed(found), tmp_path)
    assert answer["ok"] and answer["imported"] and answer["made"] is False
    assert units.calls[1:] == [("stop", names.SERVICE_UNIT)]
    assert not service_store.PATH.with_name("store.sqlite-journal").exists()
    held = units.holder.store
    assert held is not None and held.recipient not in (None, recipient)
    token, version = held.get("audit_token@lab")
    assert (token.reveal(), version) == (NEW_AUDIT, 2) and keys_store.GITHUB_LOGIN not in held.kept
    old = keys_store.Store.load(tmp_path / "keys-old")
    released = hashlib.sha256(recipient.encode()).hexdigest()
    assert (units.folder / handover.REKEYED).read_text().split() == [found.digest, released, handover.DONE]
    _, secrets = keys_store.exported_document(held.exported().encode())
    exported_identity = None if old is None else old.opened(keys_store.PASSPHRASE, Secret(PASSPHRASE))
    assert exported_identity is not None
    with pytest.raises(keys_store.Unreadable):
        keys_store._opened(exported_identity, "audit_token@lab", secrets["audit_token@lab"])
    taken = _service_store()
    unheld = [restore.setting(taken, each) for each in (restore.HELD, "retire.rekey", "retire.released")]
    assert unheld == [None, None, None]
    assert restore.setting(taken, restore.IMPORTED) == found.digest
    assert restore.setting(taken, restore.REVIEW) == "laptop"
    again = await _restored(units, *_framed(found), tmp_path)
    assert again["imported"] is False and units.calls[2:] == []
    other = restore.Restored(**{**found.__dict__, "digest": "f" * 64})
    with pytest.raises(handover.Unhanded) as refused:
        await _restored(units, *_framed(other), tmp_path)
    assert str(refused.value) == handover.OTHER_STORE


@pytest.mark.anyio
async def test_a_rebuild_onto_a_control_vm_whose_service_never_started_makes_the_service_s_state_folder(
    tmp_path: Path, exported, monkeypatch
) -> None:
    """The service's folder is made by its unit's StateDirectory= at its first start, which a new control VM's service
    has not had (X19): the restore makes it as the unit does, 0700, and writes the store in it, 0600; with the folder
    above it gone too, the step is refused in its own words and nothing is written."""
    data, key, _, _ = exported
    found = restore.opened(data, [Secret(str(key))])
    units = Units(_folders(tmp_path, monkeypatch))
    folder = service_store.PATH.parent
    shutil.rmtree(folder)
    monkeypatch.setattr(service_store, "PATH", tmp_path / "gone" / "service" / "store.sqlite")
    with pytest.raises(handover.Unhanded) as refused:
        await _restored(units, *_framed(found), tmp_path)
    gone = tmp_path / "gone" / "service"
    assert str(refused.value) == f"{gone}, the service's state folder, was not made: FileNotFoundError."
    assert not (tmp_path / "gone").exists()
    monkeypatch.setattr(service_store, "PATH", folder / "store.sqlite")
    answer = await _restored(units, *_framed(found), tmp_path)
    assert answer["ok"] and answer["imported"]
    assert (stat.S_IMODE(folder.stat().st_mode), stat.S_IMODE(service_store.PATH.stat().st_mode)) == (0o700, 0o600)
    assert restore.setting(_service_store(), restore.IMPORTED) == found.digest


def test_the_service_s_state_folder_is_taken_off_where_it_cannot_be_set_and_one_there_is_left_at_its_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A folder made whose mode cannot be set is taken off again, the step refused naming it; a folder that is there
    already is left as it is, its mode its own (review 655's L2)."""
    made = tmp_path / "service"

    def refused(path: object, mode: int) -> None:
        raise PermissionError(1, "refused here")

    with monkeypatch.context() as patched:
        patched.setattr(os, "chmod", refused)
        with pytest.raises(handover.Unhanded) as said:
            handover._state_folder(made, names.SERVICE)
    assert str(said.value) == f"{made}, the service's state folder, was not made: PermissionError."
    assert not made.exists()
    made.mkdir(0o755)
    made.chmod(0o755)
    handover._state_folder(made, names.SERVICE)
    assert stat.S_IMODE(made.stat().st_mode) == 0o755


@pytest.mark.anyio
@pytest.mark.parametrize("machine", [False, True])
@pytest.mark.parametrize("failing", ["restart", "stop"])
async def test_a_restore_stopped_at_each_unit_s_call_is_finished_by_running_it_again(
    tmp_path: Path, exported, failing: str, machine: bool, monkeypatch
) -> None:
    """The key holder's restart or the service's stop refused ends the step; the same request again goes on from what
    was done and leaves the export's store in place, its key holder opened, the service stopped for the tailnet's
    step to start; with a machine slot made before the stop, the run again re-keys nothing (review 710's L2)."""
    data, key, _, _ = exported
    found = restore.opened(data, [Secret(str(key))])
    units = Units(_folders(tmp_path, monkeypatch), failing)
    with pytest.raises(handover.Unhanded, match=f"systemctl {failing} ended with exit 1"):
        await _restored(units, *_framed(found, machine=machine), tmp_path)
    first = None if units.holder.store is None else units.holder.store.recipient
    answer = await _restored(units, *_framed(found, machine=machine), tmp_path)
    assert units.holder.store is not None and (units.holder.store.recipient == first or failing == "restart")
    assert answer["ok"] and restore.setting(_service_store(), restore.IMPORTED) == found.digest
    assert units.calls.count(("stop", names.SERVICE_UNIT)) == (2 if failing == "stop" else 1)
    assert ("start", names.SERVICE_UNIT) not in units.calls


@pytest.mark.anyio
async def test_a_rebuild_stopped_after_its_re_key_keeps_the_name_it_read_and_names_the_export_s_release_by_it(
    tmp_path: Path, monkeypatch
) -> None:
    """Review 710's L1 and L2 (probe P1b): the rebuild writes the identity it is about to re-key away before the
    re-key, so one stopped before its word that the re-key is done re-keys again on the run again, yet keeps that
    first name; and an export whose service store records a release with no identity is named by it."""
    taken = sqlite3.connect(":memory:")
    key = _laptop()
    taken.deserialize(await _store(tmp_path / "service-old", saves=str(key.to_public())))
    jobs.released(taken, "laptop", 1)
    taken.commit()
    document, recipient = _document(tmp_path / "keys-old")
    found = restore.opened(_sealed(taken.serialize(), document, key), [Secret(str(key))])
    units = Units(_folders(tmp_path, monkeypatch))
    kept = handover._written
    stopped: list[bytes] = []

    def written(path: Path, data: bytes, account: str | None = None) -> None:
        if path.name == handover.REKEYED and data.endswith(b"done\n") and not stopped:
            stopped.append(data)
            raise handover.Unhanded("stopped")
        kept(path, data, account)

    monkeypatch.setattr(handover, "_written", written)
    with pytest.raises(handover.Unhanded, match="stopped"):
        await _restored(units, *_framed(found), tmp_path)
    await _restored(units, *_framed(found), tmp_path)
    released = hashlib.sha256(recipient.encode()).hexdigest()
    assert (units.folder / handover.REKEYED).read_text().split() == [found.digest, released, handover.DONE]
    release = restore.setting(_service_store(), jobs.RELEASED)
    assert release is not None and json.loads(release) == {"device": "laptop", "identity": released}
    assert restore.setting(_service_store(), jobs.REKEY) == "laptop"


@pytest.mark.anyio
async def test_a_store_whose_trail_is_not_its_head_s_is_refused_with_the_service_never_stopped(
    tmp_path: Path, exported, monkeypatch
) -> None:
    """A head the store's trail is not, a computer the store holds none of, and a service's store that cannot be read
    (never taken for one that keeps no export) each refuse the step with the service never stopped."""
    data, key, _, _ = exported
    found = restore.opened(data, [Secret(str(key))])
    units = Units(_folders(tmp_path, monkeypatch))
    sized, document, packed, fleet = _framed(found)
    with pytest.raises(handover.Unhanded, match="trail head is row 1"):
        await _restored(units, {**sized, "seq": 1}, document, packed, fleet, tmp_path)
    with pytest.raises(handover.Unhanded, match="no computer nobody not revoked"):
        await _restored(units, {**sized, "device": "nobody"}, document, packed, fleet, tmp_path)
    for computer in (None, "age1short", str(_laptop())):
        with pytest.raises(handover.Unhanded) as unformed:
            await _restored(units, {**sized, "computer": computer}, document, packed, fleet, tmp_path)
        assert str(unformed.value) == handover.UNRESTORED
    service_store.PATH.write_bytes(b"no store of the service's " * 64)
    with pytest.raises(handover.Unhanded, match="is not read"):
        await _restored(units, sized, document, packed, fleet, tmp_path)
    assert ("stop", names.SERVICE_UNIT) not in units.calls
    (units.folder / keys_store.FILE).unlink()
    (units.folder / handover.IMPORTED).unlink()
    unloaded = Units(units.folder, loads=False)
    with pytest.raises(handover.Unhanded) as refused:
        await _restored(unloaded, sized, document, packed, fleet, tmp_path)
    assert str(refused.value) == handover.UNLOADED and unloaded.calls == [("restart", names.KEYS_UNIT)]


@pytest.mark.anyio
async def test_the_restore_keeps_the_control_vm_s_own_id_by_which_a_job_after_the_rebuild_judges_the_mark(
    tmp_path: Path, exported, monkeypatch
) -> None:
    """Card L72: the restore keeps its request's controller as the control VM's own ID beside the service's store
    (record.SELF_FILE, where the hand-over's import keeps it), 0600 and the service's, on a first run and a run again;
    a request naming none, or no ID, is refused with nothing done; a job handed the fleet's files there judges the
    hand-over's mark by that ID, and with the file gone refuses it in may_change's words, never passes."""
    data, key, _, _ = exported
    found = restore.opened(data, [Secret(str(key))])
    units = Units(_folders(tmp_path, monkeypatch))
    sized, document, packed, fleet = _framed(found)
    root = service_store.PATH.parent
    for given in ({**sized, "controller": "c0c0"}, {name: sized[name] for name in sized if name != "controller"}):
        with pytest.raises(handover.Unhanded) as refused:
            await _restored(units, given, document, packed, fleet, tmp_path)
        assert str(refused.value) == handover.UNRESTORED and units.calls == []
    assert not (root / record.SELF_FILE).exists()
    written: list[tuple[str, str | None]] = []
    real = handover._written

    def kept(path: Path, data: bytes, account: str | None = None) -> None:
        written.append((path.name, account))
        real(path, data, account)

    monkeypatch.setattr(handover, "_written", kept)
    for _ in range(2):
        assert (await _restored(units, sized, document, packed, fleet, tmp_path))["ok"]
    home = paths.held(root)
    assert record.own_id(home) == OWN_ID and stat.S_IMODE((root / record.SELF_FILE).stat().st_mode) == 0o600
    assert written.count((record.SELF_FILE, names.SERVICE)) == 2
    held = record.read(home)
    assert held == HELD
    marked = mark.Mark(FLEET_ID, OWN_ID)

    def judged() -> str | None:
        files = layer.files(home, {"HOME": str(tmp_path / "person")})
        handed = opening._handed(SimpleNamespace(files=files, layers=lambda name: None))
        return mark.refusal(marked.line, record.handed(files[layer.RECORD]), handed.controller)

    assert judged() is None
    (root / record.SELF_FILE).unlink()
    assert judged() == mark.may_change(marked, held) and judged() is not None


@pytest.mark.anyio
async def test_a_rebuild_onto_a_control_vm_with_no_fleet_folder_leaves_the_export_s_and_a_job_after_it_opens_the_fleet(
    tmp_path: Path, exported, monkeypatch
) -> None:
    """Card L78: a new control VM holds no fleet's folder; the restore leaves the one the export carries as the
    controller held it - its record, machines.yml, hops' keys and the VMs taken, each as it lay - the service's, the own
    ID beside it, so a job after the rebuild is handed the record (layer.files), opens the fleet (opening.home, never
    UNHANDED) and passes the hand-over's mark; a run again rewrites none of it, a file the service changed since kept,
    and a folder there before a first restore is replaced whole."""
    data, key, _, _ = exported
    found = restore.opened(data, [Secret(str(key))])
    assert found.folder == FOLDER
    units = Units(_folders(tmp_path, monkeypatch))
    root = service_store.PATH.parent
    home = paths.held(root)
    owners: list[str | None] = []
    real = handover._owned
    monkeypatch.setattr(handover, "_owned", lambda folder, account: owners.append(account) or real(folder, account))
    assert not paths.fleet_dir(home).exists()
    assert (await _restored(units, *_framed(found), tmp_path))["ok"] and owners == [names.SERVICE]
    held = paths.fleet_dir(home)
    assert {str(each.relative_to(held)): each.read_bytes() for each in held.rglob("*") if each.is_file()} == FOLDER
    assert not (root / handover.STAGING).exists()
    assert (units.folder / handover.FLEET_RESTORED).read_text() == f"{found.digest}\n"
    files = layer.files(home, {"HOME": str(tmp_path / "person")})
    handed_files = (files[layer.RECORD], files[layer.LISTED], files[layer.SELF])
    assert handed_files == (record.text(HELD), FOLDER["machines.yml"].decode(), OWN_ID)
    job = SimpleNamespace(files=files, layers=lambda name: None, home=str(tmp_path / "job"))
    os.mkdir(job.home)
    assert record.read(opening.home(job)) == HELD  # type: ignore[arg-type]
    handed = opening._handed(job)  # type: ignore[arg-type]
    assert mark.refusal(mark.Mark(FLEET_ID, OWN_ID).line, HELD, handed.controller) is None
    relisted = "beta:\n  address: 192.0.2.61\n  user: pi\n"
    (held / "machines.yml").write_text(relisted)
    assert (await _restored(units, *_framed(found), tmp_path))["ok"] and owners == [names.SERVICE]
    assert (held / "machines.yml").read_text() == relisted
    (units.folder / handover.FLEET_RESTORED).unlink()
    (held / "hosts" / "gone").mkdir(parents=True)
    await _restored(units, *_framed(found), tmp_path)
    assert sorted(each.name for each in held.iterdir()) == sorted(FOLDER)


@pytest.mark.anyio
@pytest.mark.parametrize("stop", ["staged", "renamed"])
async def test_a_restore_stopped_at_each_step_of_the_fleet_s_folder_is_finished_by_running_it_again(
    tmp_path: Path, exported, monkeypatch, stop: str
) -> None:
    """Card L78: a restore stopped with the export's folder staged (taken off again, none put) or once it is renamed
    into place before its marker is the same request's to finish: run again, the folder is the export's whole, nothing
    staged is left, and the marker names the export."""
    data, key, _, _ = exported
    found = restore.opened(data, [Secret(str(key))])
    units = Units(_folders(tmp_path, monkeypatch))
    root = service_store.PATH.parent
    held = paths.fleet_dir(paths.held(root))
    real_owned, real_written = handover._owned, handover._written
    stopped: list[str] = []

    def owned(folder: Path, account: str | None) -> None:
        if stop == "staged" and not stopped:
            stopped.append(stop)
            raise PermissionError(1, "stopped here")
        real_owned(folder, account)

    def written(path: Path, data: bytes, account: str | None = None) -> None:
        if stop == "renamed" and path.name == handover.FLEET_RESTORED and not stopped:
            stopped.append(stop)
            raise handover.Unhanded("stopped")
        real_written(path, data, account)

    monkeypatch.setattr(handover, "_owned", owned)
    monkeypatch.setattr(handover, "_written", written)
    with pytest.raises(handover.Unhanded) as refused:
        await _restored(units, *_framed(found), tmp_path)
    put = {"staged": f"The export's fleet folder was not put in {root}: PermissionError.", "renamed": "stopped"}
    assert str(refused.value) == put[stop] and not (root / handover.STAGING).exists()
    assert held.exists() == (stop == "renamed") and not (units.folder / handover.FLEET_RESTORED).exists()
    assert not (root / record.SELF_FILE).exists()
    assert (await _restored(units, *_framed(found), tmp_path))["ok"]
    assert {str(each.relative_to(held)): each.read_bytes() for each in held.rglob("*") if each.is_file()} == FOLDER
    assert (units.folder / handover.FLEET_RESTORED).read_text() == f"{found.digest}\n"
    assert record.own_id(paths.held(root)) == OWN_ID and not (root / handover.STAGING).exists()


@pytest.mark.anyio
async def test_an_export_whose_fleet_s_folder_holds_no_record_of_the_controller_s_is_refused_with_nothing_done(
    tmp_path: Path, exported, monkeypatch
) -> None:
    """Card L78: the restore's fleet's folder of no record, a record of another controller's or one handing the fleet
    over, or holding what no folder carries, is refused with the request's form, before the key holder is asked; a
    record, or a store it numbers, newer than this program reads in a sentence of its own (review 714's L2)."""
    data, key, _, _ = exported
    found = restore.opened(data, [Secret(str(key))])
    units = Units(_folders(tmp_path, monkeypatch))
    other = dataclasses.replace(HELD, controller=record.new_id())
    handing = dataclasses.replace(HELD, handing_over=record.HandingOver(OWN_ID, ("alpha",)))
    newer = dataclasses.replace(HELD, stores={**record.KNOWN, "vault": record.KNOWN["vault"] + 1})
    newest = "the export's fleet's folder is newer than this program: this fleet keeps its"
    unfleeted = restore.UNFLEETED.format(controller=OWN_ID).removeprefix("error: ") + "."
    for folder, said in (
        ({name: data for name, data in FOLDER.items() if name != record.FILE}, unfleeted),
        ({**FOLDER, record.FILE: record.text(other).encode()}, unfleeted),
        ({**FOLDER, record.FILE: record.text(handing).encode()}, unfleeted),
        ({**FOLDER, record.FILE: b"\xff"}, unfleeted),
        ({**FOLDER, export.KEY: b"k\n"}, f"the fleet's folder holds {export.KEY}, which a folder never carries"),
        ({**FOLDER, record.FILE: b'{"format": 99}'}, newest),
        ({**FOLDER, record.FILE: record.text(newer).encode()}, newest),
    ):
        given = restore.Restored(**{**found.__dict__, "folder": folder})
        with pytest.raises(handover.Unhanded) as refused:
            await _restored(units, *_framed(given), tmp_path)
        assert str(refused.value).startswith(said.rstrip(".")), refused.value
    sized, document, packed, fleet = _framed(found)
    for given_fleet, sizes, said in (
        (fleet, {**sized, "fleet": len(fleet) + 1}, handover.UNRESTORED),
        (b"", {**sized, "fleet": 0}, "the export ends before its archive does"),
    ):
        with pytest.raises(handover.Unhanded) as refused:
            await _restored(units, sizes, document, packed, given_fleet, tmp_path)
        assert str(refused.value).startswith(said.rstrip(".")), refused.value
    assert units.calls == [] and units.holder.store is None
    assert not paths.fleet_dir(paths.held(service_store.PATH.parent)).exists()


@pytest.mark.anyio
async def test_a_rebuild_folds_each_added_host_s_files_into_the_export_s_folder_and_names_each_it_cannot_read(
    tmp_path: Path, monkeypatch
) -> None:
    """Review 714's M1: the hosts a rebuild adds since the hand-over carry this computer's files beside the export's
    folder - host.yml, settings.yml, the anchor and its hop's key lines - each over any of its name the folder holds,
    so the restore puts them in the rebuilt controller's folder; a host whose host.yml is not there, or a file of which
    cannot be read, is named with why, none of its files given."""
    where = paths.Home(tmp_path / "at", tmp_path / "at" / "state", tmp_path / "at" / "key", "variable")
    hosts_folder = paths.fleet_dir(where) / "hosts"
    two = {
        "host.yml": b"address: 192.0.2.62\napi_port: 8006\ntoken_user: aw@pve\ntoken_id: aw\n",
        "settings.yml": b"proxmox_node: two\n",
        "proxmox-trust.pem": b"an anchor of two's\n",
    }
    for host, files in (("two", two), ("linked", two), ("bare", {"settings.yml": b"proxmox_node: bare\n"})):
        (hosts_folder / host).mkdir(parents=True)
        for name, data in files.items():
            (hosts_folder / host / name).write_bytes(data)
    (hosts_folder / "linked" / "proxmox-trust.pem").unlink()
    (hosts_folder / "linked" / "proxmox-trust.pem").symlink_to(hosts_folder / "two" / "proxmox-trust.pem")
    blob = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"t" * 32
    key = f"ssh-ed25519 {base64.b64encode(blob).decode()}"
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh" / "known_hosts").write_text(f"192.0.2.62 {key}\n")
    carried, unread = rebuilt.added(where, ["two", "linked", "bare"], {"HOME": str(tmp_path)})
    hop = f"two {key}\n".encode()
    assert carried == {**{f"hosts/two/{name}": data for name, data in two.items()}, export.HOP_KEYS: hop}
    assert sorted(unread) == ["bare", "linked"] and unread["bare"] == "its host.yml is not there"
    assert "proxmox-trust.pem" in unread["linked"] and "link" in unread["linked"]
    stale = {"hosts/two/host.yml": b"old\n", "hosts/two/proxmox-trust.pem": b"stale\n"}
    stale["hosts/two/.proxmox-trust.pem.new"] = b"a staged anchor this computer no longer holds\n"
    hops = FOLDER[export.HOP_KEYS] + b"two ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOldKeyOfTwo\n"
    folder = {**FOLDER, **stale, export.HOP_KEYS: hops}
    whole = rebuilt.folded(folder, carried)
    assert whole == {**FOLDER, **carried, export.HOP_KEYS: FOLDER[export.HOP_KEYS] + hop}
    assert rebuilt.folded(FOLDER, {}) == FOLDER
    found = restore.Restored(b"", b"packed", b"{}", 0, "a" * 64, None, 0, None, "b" * 64, folder)
    sized, tail = rebuilt.framed({}, found, carried)
    assert export.folder_read(tail[sized["document"] + sized["store"] :]) == whole
    asked = {**sized, "passphrase": "p", "machine": False, "secrets": {}, "device": "laptop", "controller": OWN_ID}
    asked["computer"] = str(sealed.age().x25519.Identity.generate().to_public())
    stored = sized["document"] + sized["store"]
    assert handover._restore_request(asked, b"{}", b"packed", tail[stored:])[-1] == whole


async def _handed_back(units: Units) -> dict:
    """The rebuilt controller's hand-back asked by the computer that rebuilt it, laptop, the service's device table the
    key holder's (test_control_keys.py's DEVICES): store.export's reply on a retire.handed grant."""
    units.holder.devices = dict(DEVICES)
    return await _call(units.holder, await _handing(units.holder), "store.export")


@pytest.mark.anyio
async def test_a_rebuilt_controller_keeps_the_computer_that_rebuilt_it_and_its_hand_back_is_wrapped_for_it(
    tmp_path: Path, exported, monkeypatch
) -> None:
    """Card L73: the restore step keeps, as root, the device and the recipient its request names, the computer that
    rebuilt the controller and its key to the saves, which opened the export; a run again keeps them again; the rebuilt
    controller's hand-back is answered the store's identity sealed to that key alone, which opens its secrets."""
    data, key, _, _ = exported
    found = restore.opened(data, [Secret(str(key))])
    units = Units(_folders(tmp_path, monkeypatch))
    computer = str(key.to_public())
    answer = await _restored(units, *_framed(found, computer=computer), tmp_path)
    assert answer["ok"] and "keeps this computer's key for the retire's hand-back" in answer["said"]
    again = await _restored(units, *_framed(found, computer=computer), tmp_path)
    assert again["ok"] and again["imported"] is False
    kept = json.loads((units.folder / keys_service.COMPUTER).read_text())
    assert kept == {"format": keys_service.COMPUTER_FORMAT, "device": "laptop", "recipient": computer}
    lines = [line for line in _log(units.folder) if line["verb"] == keys_service.COMPUTER_KEEP]
    assert [(line["device"], line.get("refused"), line["role"]) for line in lines] == [("laptop", None, "root")] * 2
    said = (await _handed_back(units))["result"]
    assert said["recipient"] == computer
    age = sealed.age()
    identity = age.x25519.Identity.from_str(age.decrypt(str(said["wrap"]).encode(), [key]).decode())
    _, secrets = keys_store.exported_document(str(said["store"]).encode())
    assert keys_store._opened(identity, "audit_token@lab", secrets["audit_token@lab"]).reveal() == NEW_AUDIT
    with pytest.raises(age.DecryptError):
        age.decrypt(str(said["wrap"]).encode(), [age.x25519.Identity.generate()])


@pytest.mark.anyio
async def test_a_rebuild_that_kept_no_computer_is_refused_its_hand_back_as_unkept_with_the_way_on(
    tmp_path: Path, exported, monkeypatch
) -> None:
    """Card L73: a restore whose computer the key holder refuses (a recipient whose checksum fails, which the export's
    saves name beside this computer's) stops at the keep, the service's store the export's already, so the rebuilt
    controller keeps none and its hand-back is refused
    wrap.unkept, the sentence naming the roads that exist (review 698's M1): a making stopped before its keep run again
    at the computer that ran it, and a made controller's rebuild from its last export with its control VM stopped; that
    run again keeps the computer, and the hand-back is wrapped."""
    _, key, _, _ = exported
    computer = str(key.to_public())
    store = await _store(tmp_path / "service-unsummed", saves=f"{computer} {_unsummed(computer)}")
    data = _sealed(store, _document(tmp_path / "keys-unsummed")[0], key)
    found = restore.opened(data, [Secret(str(key))])
    units = Units(_folders(tmp_path, monkeypatch))
    with pytest.raises(handover.Unhanded) as stopped:
        await _restored(units, *_framed(found, computer=_unsummed(computer)), tmp_path)
    assert str(stopped.value) == "The key holder refused computer.keep: arguments."
    assert restore.setting(_service_store(), restore.IMPORTED) == found.digest
    assert not (units.folder / keys_service.COMPUTER).exists()
    refused = await _handed_back(units)
    assert _code(refused) == "wrap.unkept"
    sentence = refused["error"]["message"]
    assert "stopped before it kept one is run again at the computer that ran it" in sentence
    assert "rebuilt from its last export with its control VM stopped (control --rebuild)" in sentence
    assert (await _restored(units, *_framed(found, computer=computer), tmp_path))["imported"] is False
    assert (await _handed_back(units))["result"]["recipient"] == computer


@pytest.mark.anyio
async def test_the_restore_keeps_only_a_computer_and_a_key_the_export_holds_on_a_first_run_and_a_run_again(
    tmp_path: Path, exported, monkeypatch
) -> None:
    """Review 698's L1, its probes P1 and P2: a device the export's store holds as no computer not revoked and keyed, or
    a recipient its saves are not sealed to, is refused once the key holder is open (review 609's M2) and before the
    service's store or the keep, on a first run (the service never stopped, its store as it was, nothing kept) and on a
    run again, the store the export's already (the kept computer left as it was)."""
    data, key, _, _ = exported
    found = restore.opened(data, [Secret(str(key))])
    units = Units(_folders(tmp_path, monkeypatch))
    other = str(sealed.age().x25519.Identity.generate().to_public())
    unreviewed = restore.UNREVIEWED.format(device="nobody").removeprefix("error: ") + "."
    unsaved = restore.UNSAVED.removeprefix("error: ") + "."
    sized, document, packed, fleet = _framed(found)
    empty = _service_store()

    async def refused(request: dict) -> str:
        with pytest.raises(handover.Unhanded) as said:
            await _restored(units, request, document, packed, fleet, tmp_path)
        return str(said.value)

    assert await refused({**sized, "device": "nobody"}) == unreviewed
    assert await refused({**sized, "device": "phone"}) == unreviewed.replace("nobody", "phone")
    assert await refused({**sized, "computer": other}) == unsaved
    assert units.calls == [("restart", names.KEYS_UNIT)] and _service_store() == empty
    assert not (units.folder / keys_service.COMPUTER).exists()
    assert (await _restored(units, sized, document, packed, fleet, tmp_path))["imported"]
    kept = (units.folder / keys_service.COMPUTER).read_bytes()
    assert await refused({**sized, "device": "nobody"}) == unreviewed  # P1: on a run again
    assert await refused({**sized, "computer": other}) == unsaved  # P2: on a run again
    assert (units.folder / keys_service.COMPUTER).read_bytes() == kept


FILED_VM = "agent-warehouse-63dcb2dc-0123-4567-89ab-0123456789ab"
NEW_VM = "agent-warehouse-4567abcd-0123-4567-89ab-0123456789ab"
OTHER_VM = "agent-warehouse-89abcdef-0123-4567-89ab-0123456789ab"
REVIEW_OWED = (
    "the controller was rebuilt from an export: until the computer that rebuilt it ends the review of every device, a"
    " device is answered only for that review; that computer ends it with aw control reviewed"
)


def _host_key(seed: int) -> str:
    body = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + bytes([seed]) * 32
    return f"ssh-ed25519 {base64.b64encode(body).decode()}"


@pytest.mark.anyio
async def test_the_restore_files_each_vm_host_key_of_the_export_where_the_key_holder_files_none(
    tmp_path: Path, monkeypatch
) -> None:
    """Card L90, X19b's fail: the export's VM host keys reach the restore step (restore.opened, rebuilt.framed), which
    files each for the fleet key where the key holder files none for that VM, so a rebuilt controller reads inside its
    VMs and deploys to them; another key filed for a VM is left as it is, never refused, a run again files none; a key
    filed under another VM stops the step before computer.keep, the file as it was (review 734's L2); and a request
    whose hosts are of no such form is refused with nothing done."""
    from test_control_take import _Agent

    key = _laptop()
    recovery = sealed.age().x25519.Identity.generate().to_public()
    store = await _store(tmp_path / "service-old", saves=f"{key.to_public()} {recovery}")
    document, _ = _document(tmp_path / "keys-old")
    hosts = {FILED_VM: _host_key(1), NEW_VM: _host_key(2)}
    found = restore.opened(_sealed(store, document, key, hosts=hosts), [Secret(str(key))])
    known = tmp_path / "known_hosts"
    known.write_text(f"{FILED_VM} {_host_key(3)}\n")
    units = Units(_folders(tmp_path, monkeypatch), agent=_Agent(known))
    sized, document_, packed, fleet = _framed(found)
    assert found.hosts == sized["hosts"] == hosts
    for given in ({**hosts, "alpha": _host_key(4)}, {NEW_VM: "ssh-ed25519"}, [NEW_VM]):
        with pytest.raises(handover.Unhanded) as refused:
            await _restored(units, {**sized, "hosts": given}, document_, packed, fleet, tmp_path)
        assert str(refused.value) == handover.UNRESTORED and units.calls == []
    elsewhere = f"{FILED_VM} {_host_key(3)}\n{OTHER_VM} {_host_key(2)}\n"
    known.write_text(elsewhere)
    with pytest.raises(handover.Unhanded) as refused:
        await _restored(units, sized, document_, packed, fleet, tmp_path)
    assert str(refused.value) == "The key holder refused host.file: host.elsewhere."
    assert known.read_text() == elsewhere and not (units.folder / keys_service.COMPUTER).exists()
    known.write_text(f"{FILED_VM} {_host_key(3)}\n")
    filed = f"{FILED_VM} {_host_key(3)}\n{NEW_VM} {_host_key(2)}\n"
    for now in (1, 0):
        answer = await _restored(units, sized, document_, packed, fleet, tmp_path)
        assert known.read_text() == filed
        assert f"the key holder files a host key for each of the export's 2 VMs, {now} filed now;" in answer["said"]


def test_a_request_refused_for_the_rebuild_s_review_names_the_command_that_ends_it() -> None:
    """Card L90, X19b's find 3: a request refused while a rebuilt controller's review is owed names aw control
    reviewed, which the scenario's road, printing no NEXT STEPS of the rebuild's, never said: a verb's refusal
    (remote.refusal, the deploy's), code's road and control's later words alike (review 734's L3); another, as said."""
    from claude_vm.control.client import code as client_code
    from claude_vm.control.client import remote

    answered = transport.Answered(api.REVIEW, api.ERRORS[api.REVIEW].message, {})
    said = remote.refusal(answered, Line("deploy", {"names": ["alpha"]}, host_flag=""), CONTROLLER, None)
    assert said == f"error: the controller refused aw deploy alpha: {REVIEW_OWED}"
    assert f"gives no road to alpha: {REVIEW_OWED}." in client_code.unroaded(answered, "alpha", "ctl")
    err = io.StringIO()
    assert later._refused(answered, {"controller": "ctl"}, err) == later.EXITS["refused"]
    assert err.getvalue() == f"error: the controller ctl refused it: {REVIEW_OWED}\n"
    other = transport.Answered(api.HELD, "held", {})
    assert transport.told(other) == "held"


def test_a_rebuild_stopped_before_its_tailnet_step_says_this_computer_reaches_the_controller_after_it(
    tmp_path: Path,
) -> None:
    """Card L90, X19b's find 2 and review 734's M1: where the record here names a rebuild whose tailnet step was not
    answered, any loss of the controller (an old name that resolves no more, the old pin a new VM fails, no answer)
    says that this computer reaches it once that step has given the old name and pinned its key, and the rebuild to
    run again; with no record, no rebuild, or the tailnet step answered, the loss alone."""
    from claude_vm.control import bootstrap
    from claude_vm.control.client import status as client_status

    folder = tmp_path / "controller"
    folder.mkdir()
    client = state.Controller(OWN_ID, CONTROLLER.address, "laptop", folder)
    unresolved = f"ssh: Could not resolve hostname {client.address}: Name or service not known"
    unpinned, timed = "Host key verification failed.", "no answer within 30 s"
    named = {"controller": OWN_ID, "address": client.address}
    hint = transport.REBUILDING.format(again="aw control --rebuild <file>")
    kept = {"format": bootstrap.FORMAT, "vmid": 9001, "tpm": False, "mark": "0a1b", "rebuild": "f" * 64}
    kept |= {field: "x" for field in ("host", "node", "name", "address", "gateway", "nameserver")}
    joined = {**kept, bootstrap.TAILNET: {"node": "n1", "name": "aw-control"}}
    for kept_record, why, hinted in (
        (None, unresolved, False),
        (kept, unresolved, True),
        (kept, unpinned, True),
        (kept, timed, True),
        ({**kept, "rebuild": ""}, unpinned, False),
        (joined, unpinned, False),
    ):
        (folder / bootstrap.RECORD).unlink(missing_ok=True)
        if kept_record is not None:
            (folder / bootstrap.RECORD).write_text(json.dumps(kept_record))
        said = transport.UNREACHABLE.format(**named, why=why) + (hint if hinted else "")
        assert transport.unreachable(client, why) == said, (kept_record, why)
    (folder / bootstrap.RECORD).write_text(json.dumps(kept))

    def refused(_controller: object, _folder: Path) -> object:
        raise transport.Lost(unpinned)

    err = io.StringIO()
    given = client_status.asked(client, tmp_path, {}, connect=refused, err=err)
    stopped = transport.UNREACHABLE.format(**named, why=unpinned) + hint
    assert (given, err.getvalue()) == (client_status.STATUS_EXITS["failed"], f"{stopped}\n")


def test_a_hand_over_request_past_the_step_s_bound_is_not_sent_and_says_its_size(monkeypatch) -> None:
    """Review 734's L1: a restore's request whose line is past handover.REQUEST_MOST (its hosts' keys, some 460 VMs'
    of ed25519) is refused at the computer, naming its size, the bound and the VMs, never sent; one within it is."""
    from types import SimpleNamespace

    from claude_vm.control import bootstrap

    sent: list[bytes] = []

    async def kept(_job: object, _words: object, given: bytes, _most: object, _lost: object) -> dict:
        sent.append(given)
        return {"ok": True}

    monkeypatch.setattr(bootstrap, "_sent", kept)
    monkeypatch.setattr(bootstrap, "argv", lambda *_given: ["ssh"])
    plan = SimpleNamespace(ip="192.0.2.9", port=22)
    many = {f"agent-warehouse-{each:08x}-0123-4567-89ab-0123456789ab": _host_key(each % 250) for each in range(470)}
    request = {"hosts": many, "document": 1, "store": 1, "fleet": 1}
    size = len(json.dumps(request)) + 1
    with pytest.raises(bootstrap.Refused) as refused:
        asyncio.run(bootstrap.handed(None, Path("/nowhere"), plan, handover.RESTORE, request, tail=b"abc"))
    assert str(refused.value) == bootstrap.OVERSIZED.format(
        step=handover.RESTORE, size=size, most=handover.REQUEST_MOST, hosts=", 470 VMs' host keys among them"
    )
    assert sent == []
    fewer = {**request, "hosts": dict(list(many.items())[:400])}
    assert asyncio.run(bootstrap.handed(None, Path("/nowhere"), plan, handover.RESTORE, fewer, tail=b"abc"))["ok"]
    assert len(sent) == 1


def test_the_restore_s_request_is_its_line_then_exactly_the_sizes_it_names(monkeypatch, capsys) -> None:
    sizes = {"document": 3, "store": 2, "fleet": 1}
    line = json.dumps(sizes).encode() + b"\n"
    assert handover._framed(io.BytesIO(line + b"abcdef")) == (sizes, b"abc", b"de", b"f")
    none = json.dumps({**sizes, "fleet": 0}).encode() + b"\nabcde"
    unsized = json.dumps({"document": 3, "store": 2}).encode() + b"\nabcde"
    past = json.dumps({**sizes, "fleet": export.MOST_TOTAL + 1}).encode() + b"\nabcde" + bytes(export.MOST_TOTAL + 1)
    for given in (line + b"abcdefg", line + b"abcde", none, unsized, past):
        assert handover._framed(io.BytesIO(given))[0] is None
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(line + b"abcdefg")))
    assert handover.main(["restore"]) == 1
    assert json.loads(capsys.readouterr().out) == {"ok": False, "said": handover.UNRESTORED}


def test_the_tailnet_must_give_the_old_name_back_else_the_node_is_logged_out_again() -> None:
    """A node joined under another name is logged out and refused with the service left stopped; under the old name,
    the service the restore stopped is started."""
    request = {"key": KEY, "hostname": "aw-control", "https": True, handover.FREED: "aw-control-1.tailnet-unit.ts.net"}
    tailscale = Tailscale()
    with pytest.raises(handover.Unhanded) as refused:
        handover.joined(request, run=tailscale)
    assert "aw-control-1.tailnet-unit.ts.net" in str(refused.value) and "admin console" in str(refused.value)
    assert [words[1] for words, _ in tailscale.calls][-1] == "logout"
    assert ["systemctl", "start", names.SERVICE_UNIT] not in [words for words, _ in tailscale.calls]
    named = Tailscale()
    assert handover.joined({**request, handover.FREED: NAME}, run=named)["name"] == NAME
    assert ["systemctl", "start", names.SERVICE_UNIT] in [words for words, _ in named.calls]


class Greeted:
    ended = False

    def end(self) -> None:
        self.ended = True


CONTROLLER = state.Controller("c0123456789abcdef", "aw-control.tailnet-unit.ts.net", "laptop", Path("/nowhere"))


def test_the_old_controller_answers_where_it_greets_refuses_or_is_of_another_schema() -> None:
    """A greeting, a refusal at hello and another schema are answers; only ssh's word that it never reached the
    controller is none; any other loss refuses the rebuild with what was said."""
    greeted = Greeted()

    def raising(error: Exception):
        def connect(_controller: object, _folder: Path) -> object:
            raise error

        return connect

    for why in (
        "ssh: connect to host aw-control port 22: Connection timed out",
        "ssh: connect to host aw-control port 22: No route to host",
        "ssh: Could not resolve hostname aw-control: Name or service not known",
    ):
        assert rebuilt.answering(CONTROLLER, Path("/nowhere"), raising(transport.Lost(why))) is False
    for error in (transport.Lost("refused", "device.revoked"), transport.Skewed("schema 2")):
        assert rebuilt.answering(CONTROLLER, Path("/nowhere"), raising(error)) is True
    assert rebuilt.answering(CONTROLLER, Path("/nowhere"), lambda _c, _f: greeted) is True  # type: ignore[arg-type]
    assert greeted.ended
    for why in ("the control directory may be written in by its group or others", "hello was not answered as"):
        with pytest.raises(rebuilt.Refused, match=why):
            rebuilt.answering(CONTROLLER, Path("/nowhere"), raising(transport.Lost(why)))


def test_the_review_admits_no_change_but_its_own_and_each_of_its_methods_is_a_device_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The review's methods (admission.REVIEWING) are the devices', a revoke, a passkey's removal and the approvals,
    devices.reviewed and status: none is a job's kind or a verb that changes something, the only acts a person approves
    among them are the review's own two, and each is a method a device's seat, the bridge's or the page's, is admitted
    to, over the service's own registry (main.parts)."""

    async def registry() -> tuple[dict[tuple[Role, object], frozenset[str]], set[str]]:
        made = SimpleNamespace(made=_Starting, work=job.WORK)
        with tempfile.TemporaryDirectory(prefix="review-", dir="/tmp") as short:
            async with _wired(tmp_path, Path(short), made, Fleet(), monkeypatch) as parts:  # type: ignore[arg-type]
                return admission.table(parts.api.operations), set(parts.approvals.acts)

    seats, acts = asyncio.run(registry())
    devices = set().union(*(methods for (role, _), methods in seats.items() if role in (Role.BRIDGE, Role.SERVICE)))
    assert not admission.REVIEWING & {*names.JOB_KINDS, jobs.CANCEL}
    assert admission.REVIEWING & acts == {"device.revoke", "passkey.remove"}
    assert [method for method in admission.REVIEWING if method in VERBS and VERBS[method].changes] == []
    assert admission.REVIEWING <= devices


def _owed(device: str):
    def owed(connection: sqlite3.Connection) -> None:
        connection.execute("INSERT INTO settings VALUES (?, ?, 1)", (restore.REVIEW, device))

    return owed


@pytest.mark.anyio
@pytest.mark.parametrize("device", ["laptop1", "agent1", "editor1"])
async def test_while_a_review_is_owed_every_device_is_answered_for_the_review_alone(tmp_path: Path, device) -> None:
    """A computer, an agent and an editor attached while the review is owed are each narrowed to the review's methods:
    every other method of theirs is refused devices.review and given to audit; once it is ended, the same device is
    answered; the attention list reads the review owed from the store."""
    async with _service(tmp_path, {}) as service:
        await service.store.write(_owed("laptop1"))
        caller = await service.admission.attach(_attach(device), _Connection(), ME)
        assert caller is not None and caller.review == admission.REVIEWING
        others = sorted((caller.methods & service.api.operations.keys()) - admission.REVIEWING)
        codes = {
            method: json.loads(await service.api.answer(_request(method, 2), caller) or b"{}")["error"]["data"]["code"]
            for method in others
        }
        listed = [item.kind for item in await attention.Attention(service.store, _Read(), _unsealed).items()]
        await service.store.write(lambda connection: connection.execute("DELETE FROM settings"))
        after = await service.admission.attach(_attach(device), _Connection(), ME)
        answered = json.loads(await service.api.answer(_request("hello", 3), after) or b"{}")
    assert len(others) >= (0 if device == "editor1" else 5) and set(codes.values()) <= {api.REVIEW}
    assert [(each[1], each[2]) for each in service.audits] == [(method, api.REVIEW) for method in others]
    assert attention.REVIEW in listed
    assert after is not None and after.review is None and "result" in answered


@pytest.mark.anyio
async def test_the_review_is_ended_by_the_computer_that_rebuilt_it_and_never_at_the_page(tmp_path: Path) -> None:
    """While the review is owed the page lists the devices with the note and is refused the rest, devices.reviewed
    above all, which no restored passkey reaches; at the bridge, another computer is refused it, and the one the
    review is owed to ends it, audited."""
    async with _control(tmp_path) as (page, more):
        phone = Soft()
        await page.enrol(phone)
        await page.store.write(_owed("laptop1"))
        listed = (await page.post(f"/call/{controls.DEVICES}", {})).json()["result"]
        trail = (await page.post(f"/call/{controls.TRAIL}", {})).json()
        waiting = (await page.post(f"/call/{approvals.WAITING}", {})).json()
        refusals = "SELECT count(*) FROM audit WHERE outcome = ?"
        before = await page.rows(refusals, api.REVIEW)
        drawn = " ".join((await page.get("/control")).text.split())
        drawn_again = await page.rows(refusals, api.REVIEW)
        at_page = (await page.post(f"/call/{controls.REVIEWED}", {})).json()

        def bridged(device: str) -> api.Caller:
            return api.Caller(frozenset({controls.REVIEWED}), ME, Role.BRIDGE, device, review=admission.REVIEWING)

        elsewhere = await page.api.dispatch(api.Request(controls.REVIEWED, {}), bridged("phone1"))
        ended = await page.api.dispatch(api.Request(controls.REVIEWED, {}), bridged("laptop1"))
        again = await page.api.dispatch(api.Request(controls.REVIEWED, {}), bridged("laptop1"))
        left = await page.rows("SELECT name FROM settings WHERE name = ?", restore.REVIEW)
        said = await page.rows("SELECT outcome FROM audit WHERE operation = ?", controls.REVIEWED)
    assert listed["review"] is True and _code(trail) == api.REVIEW and before == drawn_again == [(1,)]
    assert waiting == {"result": {"approvals": []}}
    note = printer.said(page_control.REVIEW_NOTE, {"reviewed": page_control.REVIEWED}).replace("'", "&#39;")
    assert note in drawn and "devices.reviewed" not in drawn
    assert _code(at_page) == api.NOT_ADMITTED
    assert _code(elsewhere) == controls.ELSEWHERE and ended == {"result": {"reviewed": True}}
    assert _code(again) == controls.NONE_OWED
    assert left == [] and said == [(api.NOT_ADMITTED,), (audit.ADMITTED,)]


class Bridged:
    """A session of the bridge's stand-in: each call kept, answered or refused as told."""

    def __init__(self, refused: str = "") -> None:
        self.refused, self.calls, self.closed = refused, list[str](), False

    def call(self, method: str, params: Mapping[str, object]) -> object:
        self.calls.append(method)
        if self.refused:
            raise transport.Answered(self.refused, "the review is ended only by the computer that rebuilt it", {})
        return {"reviewed": True}

    def close(self) -> None:
        self.closed = True

    end = close

    def connect(self, _controller: object, _folder: Path) -> Bridged:
        return self


def test_control_reviewed_asks_devices_reviewed_by_this_computer_s_own_key(capsys) -> None:
    """control reviewed asks devices.reviewed once on the bridge and says the review is ended, or what refused it."""
    for refused, status in (("", 0), (controls.ELSEWHERE, later.EXITS["refused"])):
        session = Bridged(refused)
        given = later.asked(CONTROLLER, Path("/nowhere"), {"word": later.REVIEWED}, connect=session.connect)
        said = capsys.readouterr()
        assert (given, session.calls, session.closed) == (status, [controls.REVIEWED], True)
        assert (later.REVIEW_ENDED.format(controller=CONTROLLER.controller) in said.out) is (status == 0), said


def test_each_refusal_of_the_rebuild_is_said_before_anything_is_asked(tmp_path: Path, exported, monkeypatch, capsys):
    """--rebuild beside another word or option (app's --replace among them: review 639's L3), a record that hands the
    fleet over or names no controller, no key to the saves, an export that is no plain file or is not there, or whose
    fleet's folder holds no record of this controller's (card L78), a computer the export holds none of, an unfinished
    rebuild from another export, and a record that names no control VM: each refused, the old controller never asked.
    An old VM on none of the fleet's hosts goes on, never looked at, said in the plan."""
    from types import SimpleNamespace

    from claude_vm.control import bootstrap
    from claude_vm.control.client import saves
    from claude_vm.fleet import record as records

    for other in ({"update": "v3.0.0"}, {"replace": True}):
        assert bootstrap.control(None, rebuild="~/controller.age", **other) == later.EXITS["refused"]
        assert capsys.readouterr().err.strip() == rebuilt.ALONE, other
    monkeypatch.setattr(records, "path", lambda _where: Path("/fleet.json"))
    handing = SimpleNamespace(handing_over=SimpleNamespace(controller="c1"), controller="c0")
    with pytest.raises(rebuilt.Refused, match="hands the fleet over to the controller c1"):
        rebuilt.controller_of(None, handing)  # type: ignore[arg-type]
    with pytest.raises(rebuilt.Refused, match="names no controller"):
        rebuilt.controller_of(None, SimpleNamespace(handing_over=None, controller=records.NONE))  # type: ignore[arg-type]
    client = state.Controller("c0", "aw-control.tailnet-unit.ts.net", "laptop", tmp_path / "controller")
    with pytest.raises(rebuilt.Refused, match="holds no key to the controller's saves"):
        rebuilt.read(tmp_path / "controller.age", client)
    data, key, _, _ = exported
    monkeypatch.setattr(saves, "identity", lambda _controller: key)
    os.mkfifo(tmp_path / "fifo")
    for path, why in ((tmp_path / "fifo", "no plain file"), (tmp_path / "none.age", "No such file")):
        with pytest.raises(rebuilt.Refused, match=why):
            rebuilt.read(path, client)
    (tmp_path / "theirs.age").write_bytes(data)
    with pytest.raises(rebuilt.Refused) as unfleeted:
        rebuilt.read(tmp_path / "theirs.age", client)
    assert str(unfleeted.value) == restore.UNFLEETED.format(controller="c0")
    own = state.Controller(OWN_ID, client.address, client.device, client.folder)
    assert rebuilt.read(tmp_path / "theirs.age", own)[0].folder == FOLDER
    found = restore.opened(data, [Secret(str(key))])
    monkeypatch.setattr(rebuilt, "controller_of", lambda _home, _record: client)
    monkeypatch.setattr(rebuilt, "read", lambda _path, _client: (found, str(key.to_public())))

    def never(_client: object, _dir: object) -> bool:
        raise AssertionError("the old controller was asked")

    monkeypatch.setattr(rebuilt, "answering", never)
    folder = tmp_path / "state"
    folder.mkdir()
    with pytest.raises(rebuilt.Refused, match="names no control VM"):
        bootstrap._rebuilding(None, None, folder, "x")
    kept = {"format": bootstrap.FORMAT, "vmid": 9001, "tpm": False, "mark": "0a1b", "rebuild": "f" * 64}
    kept |= {field: "x" for field in ("host", "node", "name", "address", "gateway", "nameserver")}
    (folder / bootstrap.RECORD).write_text(json.dumps(kept))
    (folder / bootstrap.KEY).write_text("a bootstrap key")
    with pytest.raises(rebuilt.Refused, match="rebuilds the controller from another export"):
        bootstrap._rebuilding(None, None, folder, "x")
    (folder / bootstrap.RECORD).write_text(json.dumps({**kept, "rebuild": ""}))
    monkeypatch.setattr(rebuilt, "answering", lambda _client, _dir: False)
    elsewhere = bootstrap._rebuilding(None, None, folder, "x").old
    unlooked = Host("", "running")
    assert rebuilt.standing({"pve2": unlooked}, elsewhere) is None  # type: ignore[dict-item]
    assert unlooked.states == ["running", "stopped"]
    assert rebuilt.old_said(elsewhere, None, {"pve2"}) == rebuilt.OLD_HOST.format(vmid=9001, host="x")
    monkeypatch.setattr(rebuilt, "answering", never)
    monkeypatch.setattr(rebuilt, "controller_of", lambda _home, _record: state.Controller("c0", "a", "other", folder))
    with pytest.raises(rebuilt.Refused, match="no computer other not revoked"):
        bootstrap._rebuilding(None, None, folder, "x")


@pytest.mark.anyio
async def test_the_computer_that_rebuilt_the_controller_is_not_revoked_while_its_review_is_owed(tmp_path: Path) -> None:
    """A restored passkey at the page asks the revoke of the computer the review is owed to, which alone ends it, and
    approves it: refused device.reviewer, and that computer still attaches for the review (review 620's P1)."""
    from test_control_controller_page import _acted

    from claude_vm.control.service import passkeys

    async with _control(tmp_path) as (page, more):
        phone = Soft()
        await page.enrol(phone)
        await page.store.write(_owed("laptop1"))
        revoked = await _acted(page, more, phone, passkeys.REVOKE, {"device": "laptop1"}, "v9")
        after = await page.admission.attach(_attach("laptop1"), _Connection(), ME)
        left = await page.rows("SELECT value FROM settings WHERE name = ?", restore.REVIEW)
    assert _code(revoked) == passkeys.REVIEWER and left == [("laptop1",)]
    assert after is not None and after.review == admission.REVIEWING


class Host:
    """A stand-in administrator with one VM at VMID 9001: its notes, its state, and a state the second look reads."""

    def __init__(self, notes: str, status: str, later: str = "stopped") -> None:
        self.notes, self.states, self.configured = notes, [status, later], list[Mapping[str, object]]()

    def resources(self, _kind: str) -> list[object]:
        from types import SimpleNamespace

        return [SimpleNamespace(vmid=9001, type="qemu", node="pve")]

    def config(self, _node: str, _vmid: int) -> object:
        from types import SimpleNamespace

        return SimpleNamespace(description=self.notes, values={"onboot": 1}, digest="d" * 40)

    def current(self, _node: str, _vmid: int) -> object:
        from types import SimpleNamespace

        return SimpleNamespace(status=self.states.pop(0))


class Unasked:
    """Another host's administrator, which the old control VM's reads never reach (card L24d)."""

    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"another host's administrator was asked {name}")


def test_the_old_vm_is_left_where_its_vmid_holds_another_and_looked_at_again_after_the_yes(monkeypatch) -> None:
    """A VM at the old VMID whose notes lack the mark, even running, is said as another's and never changed; the old
    VM, stopped at the plan and started before the yes, is refused with nothing written; a write refused is said as
    unwritten (review 620's L3, L4, L5); each read and write by the old VM's own host's administrator alone, another
    host's never asked (card L24d)."""
    from claude_vm.pve import outside
    from claude_vm.pve.answers import ProxmoxError

    old = rebuilt.Old(9001, "abcdef0123456789", "x")
    other = Host("notes edited by hand", "running")
    found = rebuilt.standing({"y": Unasked(), "x": other}, old)  # type: ignore[dict-item]
    rebuilt.unbooted({"y": Unasked(), "x": other}, old, found)  # type: ignore[dict-item]
    assert rebuilt.old_said(old, found, {"x"}) == rebuilt.OLD_OTHER.format(vmid=9001, host="x")
    assert other.states == ["running", "stopped"]
    written: list[Mapping[str, object]] = []
    monkeypatch.setattr(outside, "configure", lambda _a, _n, _v, changes, _d: written.append(changes))
    started = Host(f"made {outside.MARK}{old.mark}", "stopped", "running")
    found = rebuilt.standing({"y": Unasked(), "x": started}, old)  # type: ignore[dict-item]
    with pytest.raises(rebuilt.Refused) as refused:
        rebuilt.unbooted({"y": Unasked(), "x": started}, old, found)  # type: ignore[dict-item]
    assert str(refused.value) == rebuilt.OLD_RUNS.format(vmid=9001, node="pve", host="x") and written == []

    def stale(*_given: object) -> None:
        raise ProxmoxError("the config changed")

    monkeypatch.setattr(outside, "configure", stale)
    with pytest.raises(rebuilt.Refused, match="was not set not to start at boot .the config changed."):
        rebuilt.unbooted({"x": Host("", "stopped")}, old, found)  # type: ignore[dict-item]
