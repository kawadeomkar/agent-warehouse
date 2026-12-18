"""A controller rebuilt from its export (card L24b, docs/architecture/engine/11-control.md §16.11), in this process: the
export opened by the base's reader with the computer's key, its store checked against the trail's head it carries and
taken back with its page sessions, enrolments, pending approvals and push subscriptions cleared and a review of every
device owed; the key holder's document, which carries no recipient, loaded and opened by the passphrase before
anything of the service's store is read (review 609's M2), its recipient made afresh at that first unlock; the restore
step stopped after each of its steps and run again; the old controller asked whether it answers; and the review that
holds every device's request until a person ends it at the page.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import sqlite3
import subprocess
from collections.abc import Mapping
from pathlib import Path

import pytest
from test_control_admission import ME, _attach, _Connection, _request, _service
from test_control_approvals import Soft
from test_control_controller_page import _acted, _control
from test_control_handover import KEY, NAME, Tailscale, _asking
from test_control_passkeys import _code

from claude_vm.control import handover, names, rebuilt, restore
from claude_vm.control.client import transport
from claude_vm.control.job import backup as exporting
from claude_vm.control.keys import service as keys_service
from claude_vm.control.keys import store as keys_store
from claude_vm.control.keys.service import Holder
from claude_vm.control.service import api, attention, audit, controls
from claude_vm.control.service import store as service_store
from claude_vm.control.service.page import control as page_control
from claude_vm.fleet import export, sealed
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
        " ('laptop', 'computer', 'ssh-ed25519 laptop', 'SHA256:laptop', 'nLAPTOP', 1)"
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
    for approval, state in ((PENDING, "pending"), (APPROVED, "approved"), (CONSUMED, "consumed"), (SPENT, "approved")):
        connection.execute(
            "INSERT INTO approvals (id, device, role, request_id, operation, digest, nonce, state, expires_at)"
            " VALUES (?, 1, 'service', ?, 'deploy', x'05', x'06', ?, 99)",
            (approval, approval[:8], state),
        )
    connection.execute(
        "INSERT INTO jobs (id, kind, state, device, request_id, arguments, approval, created_at)"
        " VALUES ('j1', 'deploy', 'succeeded', 1, 'r1', '{}', ?, 1)",
        (SPENT,),
    )
    for each in range(2):
        audit.append(audit.Entry(1, "laptop", "test.act", audit.ADMITTED, f"row {each}"), 1 + each, connection)


async def _store(folder: Path) -> bytes:
    folder.mkdir(parents=True)
    async with await service_store.Store.open(folder / "store.sqlite") as opened:
        await opened.write(_rows)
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


def _sealed(store: bytes, document: str, to: object, head: Mapping[str, object] | None = None) -> bytes:
    plain = exporting.archive(export.packed(store), document, dict(head or exporting.head(store)), 1_800_000_000.0)
    return exporting.sealed(plain, (str(to.to_public()),))  # type: ignore[attr-defined]


@pytest.fixture
def exported(tmp_path: Path) -> tuple[bytes, object, str, bytes]:
    """A control VM's export sealed to a computer's key: the export, the key, the old recipient and its store."""
    store = asyncio.run(_store(tmp_path / "service-old"))
    document, recipient = _document(tmp_path / "keys-old")
    key = sealed.age().x25519.Identity.generate()
    return _sealed(store, document, key), key, recipient, store


def test_an_export_is_read_with_the_computer_s_key_and_its_store_checked_against_its_trail_s_head(
    tmp_path: Path, exported
) -> None:
    """The export opens with the computer's key alone; its store is the controller's, whole and of a schema this program
    reads, and its trail's last row and hash are the head it carries; a head of another row, a fleet's export and a
    key holder's document of no form are each refused."""
    data, key, _, store = exported
    found = restore.opened(data, [Secret(str(key))])
    assert (found.store, found.seq, found.broken, found.breaks) == (store, 2, None, 0)
    assert found.made == "2027-01-15T08:00:00Z" and len(found.digest) == 64
    assert keys_store.exported_document(found.document)[0].keys() == {keys_store.PASSPHRASE}
    with pytest.raises(restore.Refused):
        restore.opened(data, [Secret(str(sealed.age().x25519.Identity.generate()))])
    head = {**exporting.head(store), "seq": 1}
    with pytest.raises(restore.Refused, match="trail head is row 1"):
        empty = json.dumps({"format": 1, "slots": {}, "secrets": {}})
        restore.opened(_sealed(store, empty, key, head), [Secret(str(key))])
    with pytest.raises(restore.Refused, match="key holder's document"):
        restore.opened(_sealed(store, '{"format": 1}', key), [Secret(str(key))])
    with pytest.raises(restore.Refused, match="no controller's store"):
        restore.checked(b"no store" * 100, (0, "0" * 64))
    fleet = {export.MANIFEST: export.manifest("0123456789abcdef", 0.0), "fleet/x": b""}
    with pytest.raises(restore.Refused):
        fleets = exporting.sealed(export.archive(fleet, 0.0), (str(key.to_public()),))  # type: ignore[attr-defined]
        restore.opened(fleets, [Secret(str(key))])


def test_the_store_taken_back_clears_sessions_enrolments_pending_approvals_and_push_subscriptions(exported) -> None:
    """Each of the four is gone, an approval a job spent kept with its job; the devices and passkeys stay, a review of
    every device is owed, the export's digest kept, and the trail says the import in a row chained to the last."""
    _, _, _, store = exported
    taken = restore.cleared(store, "e" * 64, 7)
    connection = sqlite3.connect(":memory:")
    connection.deserialize(taken)
    count = {
        table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in ("sessions", "enrolments", "push_subscriptions", "devices", "passkeys", "jobs")
    }
    approvals = connection.execute("SELECT id FROM approvals ORDER BY id").fetchall()
    last = connection.execute("SELECT seq, operation, subject FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
    assert count == {"sessions": 0, "enrolments": 0, "push_subscriptions": 0, "devices": 1, "passkeys": 1, "jobs": 1}
    assert approvals == [(CONSUMED,), (SPENT,)]
    assert restore.reviewing(connection) and audit.breaks(connection) == []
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

    def __init__(self, folder: Path, failing: str = "") -> None:
        self.folder, self.failing, self.calls = folder, failing, list[tuple[str, str]]()
        self.holder = Holder({}, folder)

    def __call__(self, words: list[str], **given: object) -> subprocess.CompletedProcess[bytes]:
        verb, unit = words[1], words[2]
        self.calls.append((verb, unit))
        if verb == self.failing:
            self.failing = ""
            return subprocess.CompletedProcess(words, 1, b"", b"refused here\n")
        if (verb, unit) == ("restart", names.KEYS_UNIT):
            self.holder = Holder({}, self.folder)
        return subprocess.CompletedProcess(words, 0, b"", b"")


async def _restored(units: Units, request: dict, document: bytes, packed: bytes, folder: Path) -> dict:
    loop = asyncio.get_running_loop()

    def ask(method: str, params: Mapping[str, str]) -> object:
        return _asking(units.holder, loop)[0](method, params)

    return await asyncio.to_thread(
        handover.restored,
        request,
        document,
        packed,
        ask,
        lambda: "never",
        str(folder / "slot-key"),
        units,
        units.folder,
        folder / "service",
    )


def _framed(found: restore.Restored, passphrase: str = PASSPHRASE) -> tuple[dict, bytes, bytes]:
    request = {"passphrase": passphrase, "machine": False, "secrets": {"audit_token@lab": NEW_AUDIT}}
    sized, tail = rebuilt.framed(request, found)
    return sized, tail[: sized["document"]], tail[sized["document"] :]


def _folders(tmp_path: Path) -> Path:
    for each in ("keys", "service"):
        (tmp_path / each).mkdir()
    (tmp_path / "service" / handover.STORE_FILE).write_bytes(b"the new control VM's own empty store")
    return tmp_path / "keys"


@pytest.mark.anyio
async def test_the_key_holder_s_store_opens_by_the_passphrase_before_the_service_s_store_is_read_or_replaced(
    tmp_path: Path, exported, monkeypatch
) -> None:
    """A passphrase that does not open the export's document stops the step with the service's store as it was and the
    service never stopped; the right one opens it, puts the new token, and only then replaces the service's store,
    stopped, by the export's cleared one; a run again changes nothing, and another export's is refused."""
    data, key, recipient, _ = exported
    found = restore.opened(data, [Secret(str(key))])
    units = Units(_folders(tmp_path))
    monkeypatch.setattr(keys_service, "delay", lambda _failures: 0)
    with pytest.raises(handover.Unhanded) as refused:
        await _restored(units, *_framed(found, OTHER), tmp_path)
    assert str(refused.value) == handover.UNOPENED and units.calls == [("restart", names.KEYS_UNIT)]
    assert (tmp_path / "service" / handover.STORE_FILE).read_bytes() == b"the new control VM's own empty store"
    answer = await _restored(units, *_framed(found), tmp_path)
    assert answer["ok"] and answer["imported"] and answer["made"] is False
    assert units.calls[1:] == [("stop", names.SERVICE_UNIT), ("start", names.SERVICE_UNIT)]
    held = units.holder.store
    assert held is not None and held.recipient == recipient
    token, version = held.get("audit_token@lab")
    assert (token.reveal(), version) == (NEW_AUDIT, 2) and keys_store.GITHUB_LOGIN not in held.kept
    taken = (tmp_path / "service" / handover.STORE_FILE).read_bytes()
    assert restore.setting(taken, restore.IMPORTED) == found.digest
    assert restore.setting(taken, restore.REVIEW) == restore.PENDING
    again = await _restored(units, *_framed(found), tmp_path)
    assert again["imported"] is False and units.calls[3:] == [("start", names.SERVICE_UNIT)]
    other = restore.Restored(**{**found.__dict__, "digest": "f" * 64})
    with pytest.raises(handover.Unhanded) as refused:
        await _restored(units, *_framed(other), tmp_path)
    assert str(refused.value) == handover.OTHER_STORE


@pytest.mark.anyio
@pytest.mark.parametrize("failing", ["restart", "stop", "start"])
async def test_a_restore_stopped_at_each_unit_s_call_is_finished_by_running_it_again(
    tmp_path: Path, exported, failing: str
) -> None:
    """The key holder's restart, the service's stop or its start refused ends the step; the same request again goes on
    from what was done, leaves the export's store in place, its key holder opened, and starts the service."""
    data, key, _, _ = exported
    found = restore.opened(data, [Secret(str(key))])
    units = Units(_folders(tmp_path), failing)
    with pytest.raises(handover.Unhanded, match=f"systemctl {failing} ended with exit 1"):
        await _restored(units, *_framed(found), tmp_path)
    answer = await _restored(units, *_framed(found), tmp_path)
    taken = (tmp_path / "service" / handover.STORE_FILE).read_bytes()
    assert answer["ok"] and restore.setting(taken, restore.IMPORTED) == found.digest
    assert units.calls.count(("stop", names.SERVICE_UNIT)) == (2 if failing == "stop" else 1)
    assert units.calls[-1] == ("start", names.SERVICE_UNIT)


@pytest.mark.anyio
async def test_a_store_whose_trail_is_not_its_head_s_is_refused_with_the_service_never_stopped(
    tmp_path: Path, exported
) -> None:
    data, key, _, _ = exported
    found = restore.opened(data, [Secret(str(key))])
    units = Units(_folders(tmp_path))
    sized, document, packed = _framed(found)
    with pytest.raises(handover.Unhanded, match="trail head is row 1"):
        await _restored(units, {**sized, "seq": 1}, document, packed, tmp_path)
    assert ("stop", names.SERVICE_UNIT) not in units.calls


def test_the_restore_s_request_is_its_line_then_exactly_the_sizes_it_names(monkeypatch, capsys) -> None:
    line = json.dumps({"document": 3, "store": 2}).encode() + b"\n"
    assert handover._framed(io.BytesIO(line + b"abcde")) == ({"document": 3, "store": 2}, b"abc", b"de")
    for given in (line + b"abcdef", line + b"abcd", json.dumps({"document": 0, "store": 2}).encode() + b"\nab"):
        assert handover._framed(io.BytesIO(given))[0] is None
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(line + b"abcdef")))
    assert handover.main(["restore"]) == 1
    assert json.loads(capsys.readouterr().out) == {"ok": False, "said": handover.UNRESTORED}


def test_the_tailnet_must_give_the_old_name_back_else_the_node_is_logged_out_again() -> None:
    request = {"key": KEY, "hostname": "aw-control", "https": True, handover.FREED: "aw-control-1.tailnet-unit.ts.net"}
    tailscale = Tailscale()
    with pytest.raises(handover.Unhanded) as refused:
        handover.joined(request, run=tailscale)
    assert "aw-control-1.tailnet-unit.ts.net" in str(refused.value) and "admin console" in str(refused.value)
    assert [words[1] for words, _ in tailscale.calls][-1] == "logout"
    assert handover.joined({**request, handover.FREED: NAME}, run=Tailscale())["name"] == NAME


class Greeted:
    ended = False

    def end(self) -> None:
        self.ended = True


def test_the_old_controller_answers_where_it_greets_refuses_or_is_of_another_schema() -> None:
    greeted = Greeted()

    def raising(error: Exception):
        def connect(_controller: object, _folder: Path) -> object:
            raise error

        return connect

    unanswered = transport.Lost("ssh: connect to host: timed out")
    assert rebuilt.answering(None, Path("/nowhere"), raising(unanswered)) is False  # type: ignore[arg-type]
    for error in (transport.Lost("refused", "device.revoked"), transport.Skewed("schema 2")):
        assert rebuilt.answering(None, Path("/nowhere"), raising(error)) is True  # type: ignore[arg-type]
    assert rebuilt.answering(None, Path("/nowhere"), lambda _c, _f: greeted) is True  # type: ignore[arg-type]
    assert greeted.ended


def _owed(connection: sqlite3.Connection) -> None:
    connection.execute("INSERT INTO settings VALUES (?, ?, 1)", (restore.REVIEW, restore.PENDING))


@pytest.mark.anyio
async def test_while_a_review_is_owed_a_device_s_request_is_refused_and_the_list_names_it(tmp_path: Path) -> None:
    async with _service(tmp_path, {}) as service:
        await service.store.write(_owed)
        caller = await service.admission.attach(_attach("laptop1"), _Connection(), ME)
        refused = json.loads(await service.api.answer(_request("host", 2), caller) or b"{}")
        await service.store.write(lambda connection: connection.execute("DELETE FROM settings"))
        after = await service.admission.attach(_attach("laptop1"), _Connection(), ME)
        answered = json.loads(await service.api.answer(_request("host", 3), after) or b"{}")
    assert caller is not None and caller.reviewing and refused["error"]["data"]["code"] == api.REVIEW
    assert after is not None and not after.reviewing and "result" in answered
    assert [item.kind for item in attention.stored(False, (), review=True)] == [attention.REVIEW]


@pytest.mark.anyio
async def test_the_review_is_ended_by_a_person_at_the_page_behind_a_passkey_s_approval(tmp_path: Path) -> None:
    async with _control(tmp_path) as (page, more):
        phone = Soft()
        await page.enrol(phone)
        await page.store.write(_owed)
        listed = (await page.post(f"/call/{controls.DEVICES}", {})).json()["result"]
        drawn = " ".join((await page.get("/control")).text.split())
        reviewed = await _acted(page, more, phone, controls.REVIEWED, {}, "v1")
        again = await _acted(page, more, phone, controls.REVIEWED, {}, "v2")
        left = await page.rows("SELECT name FROM settings WHERE name = ?", restore.REVIEW)
        said = await page.rows("SELECT outcome FROM audit WHERE operation = ?", controls.REVIEWED)
    assert listed["review"] is True and 'data-method="devices.reviewed"' in drawn
    assert page_control.REVIEW_NOTE.replace("'", "&#39;") in drawn
    assert reviewed["result"]["reviewed"] is True and _code(again) == "review.none"
    assert left == [] and (audit.ADMITTED,) in said
