"""The re-key a retire's hand-back owes (card L74, docs/architecture/engine/12-handover.md §16.12's rule 5): at the key
holder, lib/claude_vm/control/keys/service.py's store.wrap line naming the identity released, its status saying the
re-key owed, and a computer's rekey at a person's approval; at the service, retiring.py's retire.given_up, store.rekey
and the lift, revoke and rebuild that hold the controller until it is re-keyed; at the computer, retire.py's given_up
and client/bridged.py's acts."""

from __future__ import annotations

import dataclasses
import functools
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from test_control_jobs import DEPLOY, _audit, _service
from test_control_jobs import _code as _refusal
from test_control_keys import (
    AUDIT,
    BRIDGE,
    OTHER_PASSPHRASE,
    PASSPHRASE,
    ROOT,
    SERVICE,
    _call,
    _code,
    _holder,
    _kept,
    _log,
    _ok,
    quick,
)
from test_control_retire import CONTROLLER, _client, _controlled, _home, _retiring
from test_control_retire_acts import _Bridge, _bridged
from test_control_retire_hold import EXPORT, LAPTOP, METHODS, _machines, _second
from test_control_retire_wrap import ENTRY, _handing, _pair
from test_control_schedule import Read

from claude_vm.control import names, restore, retire
from claude_vm.control.client import bridged, control, state, transport
from claude_vm.control.keys import service, store
from claude_vm.control.service import admission, api, approvals, attention, jobs, retiring, saves, schedule
from claude_vm.control.service.audit import ADMITTED
from claude_vm.control.service.holder import Owed
from claude_vm.fleet import sealed
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret

__all__ = ["quick"]
RELEASED = "ab" * 32
NEW = "cd" * 32
ASKS = frozenset({*METHODS, retiring.GIVEN_UP, retiring.REKEY, retiring.LIFT})
COMPUTER = dataclasses.replace(LAPTOP, methods=ASKS)
OTHER = dataclasses.replace(COMPUTER, device="laptop2")
APPROVING = "UPDATE approvals SET state = 'approved' WHERE id = ?"
_HELD = (jobs.HOLD, jobs.REKEY, jobs.RELEASED)


@pytest.mark.anyio
async def test_a_wrap_owes_a_re_key_a_computer_makes_once_at_its_approval_and_the_old_wrap_opens_nothing_after(
    tmp_path: Path, quick: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The store.wrap line names the identity released, so status says the re-key owed, read again from the release
    log by a key holder started afresh (a refused line, or one of another form, releases nothing); the computer's rekey
    is refused until the service says a person approved it, the approval spent by one try whatever its passphrase; the
    re-key seals to a new identity, the wrap's opens none of it, and status owes nothing more."""
    monkeypatch.setattr(service, "delay", lambda _failures: 0)
    age = sealed.age()
    folder = tmp_path / "keys"
    holder = _holder(folder)
    await _ok(holder, ROOT, "slot.add", slot=store.PASSPHRASE, secret=PASSPHRASE)
    _kept(holder, {ENTRY: AUDIT})
    laptop, _ = _pair()
    await _ok(holder, ROOT, "computer.keep", device="laptop", recipient=str(laptop.to_public()))
    before = await _ok(holder, SERVICE, "status")
    wrap = (await _ok(holder, await _handing(holder), "store.export"))["wrap"]
    old = age.x25519.Identity.from_str(age.decrypt(str(wrap).encode(), [laptop]).decode())
    refused = {"verb": service.WRAP, "refused": "wrap.device", "identity": NEW}
    with (folder / service.LOG).open("a") as log:
        log.write(f"{json.dumps([service.WRAP])}\n{json.dumps(refused)}\n")
    started = _holder(folder)
    owed = [await _ok(each, SERVICE, "status") for each in (holder, started)]
    unapproved = await _call(holder, BRIDGE, "rekey", secret=PASSPHRASE)
    await _ok(holder, SERVICE, "rekey.approved", device="laptop")
    wrong = await _call(holder, BRIDGE, "rekey", secret=OTHER_PASSPHRASE)
    spent = await _call(holder, BRIDGE, "rekey", secret=PASSPHRASE)
    await _ok(holder, SERVICE, "rekey.approved", device="laptop")
    assert await _ok(holder, BRIDGE, "rekey", secret=PASSPHRASE) == {}
    after = await _ok(_holder(folder), SERVICE, "status")
    assert (before["rekey"], [each["rekey"] for each in owed], after["rekey"]) == (False, [True, True], False)
    assert before["identity"] == owed[1]["identity"] != after["identity"]
    refusals = ["rekey.unapproved", "unlock.refused", "rekey.unapproved"]
    assert [_code(each) for each in (unapproved, wrong, spent)] == refusals
    assert holder.store is not None and holder.store.get(ENTRY)[0].reveal() == AUDIT
    _, secrets = store.exported_document(holder.store.exported().encode())
    with pytest.raises(store.Unreadable):
        store._opened(old, ENTRY, secrets[ENTRY])
    verbs = (service.WRAP, service.REKEY)
    lines = [line for line in _log(folder) if isinstance(line, dict) and line["verb"] in verbs]
    said = [(line["verb"], line.get("refused"), line.get("identity")) for line in lines]
    assert said == [
        (service.WRAP, None, before["identity"]),
        (service.WRAP, "wrap.device", NEW),
        (service.REKEY, "rekey.unapproved", None),
        (service.REKEY, "unlock.refused", None),
        (service.REKEY, "rekey.unapproved", None),
        (service.REKEY, None, after["identity"]),
    ], said


@pytest.mark.anyio
async def test_a_computer_s_re_key_keeps_the_machine_slot_by_its_credential_and_root_s_is_refused_while_it_stands(
    tmp_path: Path, quick: None
) -> None:
    """Root's rekey is refused slot.machine while the machine slot stands; a computer's keeps it, wrapped again by
    the credential systemd hands the key holder, and is refused slot.machine where none is handed."""
    folder, credentials = tmp_path / "keys", tmp_path / "credentials"
    credentials.mkdir()
    holder = _holder(folder, credentials=credentials)
    await _ok(holder, ROOT, "slot.add", slot=store.PASSPHRASE, secret=PASSPHRASE)
    await _ok(holder, ROOT, "slot.add", slot=store.MACHINE, secret=OTHER_PASSPHRASE)
    rooted = await _call(holder, ROOT, "rekey", secret=PASSPHRASE)
    await _ok(holder, SERVICE, "rekey.approved", device="laptop")
    unhanded = await _call(holder, BRIDGE, "rekey", secret=PASSPHRASE)
    (credentials / names.SLOT_CREDENTIAL_NAME).write_text(OTHER_PASSPHRASE)
    recipient = holder.store.recipient if holder.store is not None else None
    await _ok(holder, SERVICE, "rekey.approved", device="laptop")
    assert await _ok(holder, BRIDGE, "rekey", secret=PASSPHRASE) == {}
    assert [_code(rooted), _code(unhanded)] == ["slot.machine", "slot.machine"]
    held = store.Store.load(folder)
    assert held is not None and held.recipient != recipient and sorted(held.slots) == [store.MACHINE, store.PASSPHRASE]
    for slot, secret in ((store.MACHINE, OTHER_PASSPHRASE), (store.PASSPHRASE, PASSPHRASE)):
        assert held.opened(slot, Secret(secret)) is not None, slot


@pytest.mark.anyio
async def test_a_wrong_re_key_counts_against_the_passphrase_s_slot_and_waits_with_it(
    tmp_path: Path, quick: None
) -> None:
    """Review 704's M2: a computer's re-key with a wrong passphrase counts as a wrong unlock does, so while the slot
    waits both the re-key, its approval kept, and an unlock are refused unlock.wait; the right one after it re-keys and
    clears the count."""
    now = [1000.0]
    holder = _holder(tmp_path / "keys", clock=lambda: now[0])
    await _ok(holder, ROOT, "slot.add", slot=store.PASSPHRASE, secret=PASSPHRASE)
    await _ok(holder, SERVICE, "rekey.approved", device="laptop")
    wrong = await _call(holder, BRIDGE, "rekey", secret=OTHER_PASSPHRASE)
    await _ok(holder, SERVICE, "rekey.approved", device="laptop")
    waiting = [
        await _call(holder, BRIDGE, "rekey", secret=PASSPHRASE),
        await _call(holder, BRIDGE, "unlock", slot=store.PASSPHRASE, secret=PASSPHRASE),
    ]
    now[0] += service.delay(1)
    assert await _ok(holder, BRIDGE, "rekey", secret=PASSPHRASE) == {}
    assert [_code(each) for each in (wrong, *waiting)] == ["unlock.refused", "unlock.wait", "unlock.wait"]
    assert holder._attempts(now[0]).get(store.PASSPHRASE) is None


@pytest.mark.anyio
async def test_a_re_key_s_approval_is_its_own_computer_s_in_its_time_and_its_machine_slot_s_credential_must_open_it(
    tmp_path: Path, quick: None
) -> None:
    """Review 704's M3: an approval told for one computer lets no other computer's bridge re-key (F1), one past its
    two minutes lets none (F2), and a credential that does not open the machine slot is refused slot.machine (F3)."""
    now = [1000.0]
    credentials = tmp_path / "credentials"
    credentials.mkdir()
    holder = _holder(tmp_path / "keys", clock=lambda: now[0], credentials=credentials)
    holder.devices["desk"] = holder.devices["laptop"]
    await _ok(holder, ROOT, "slot.add", slot=store.PASSPHRASE, secret=PASSPHRASE)
    await _ok(holder, ROOT, "slot.add", slot=store.MACHINE, secret=OTHER_PASSPHRASE)
    (credentials / names.SLOT_CREDENTIAL_NAME).write_text("a credential that opens no slot")
    await _ok(holder, SERVICE, "rekey.approved", device="laptop")
    other = await _call(holder, dataclasses.replace(BRIDGE, device="desk"), "rekey", secret=PASSPHRASE)
    now[0] += service.APPROVED_LIFE + 1
    late = await _call(holder, BRIDGE, "rekey", secret=PASSPHRASE)
    await _ok(holder, SERVICE, "rekey.approved", device="laptop")
    unopened = await _call(holder, BRIDGE, "rekey", secret=PASSPHRASE)
    assert [_code(each) for each in (other, late, unopened)] == ["rekey.unapproved", "rekey.unapproved", "slot.machine"]


@pytest.mark.anyio
async def test_the_re_key_is_owed_where_the_release_log_cannot_be_read_or_a_wrap_came_after_its_read(
    tmp_path: Path, quick: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 704's M3 and L2: a key holder whose release log is no file it can read owes the re-key (F4), and a wrap
    made once the log was read is owed though the read did not see it."""
    folder = tmp_path / "keys"
    holder = _holder(folder)
    await _ok(holder, ROOT, "slot.add", slot=store.PASSPHRASE, secret=PASSPHRASE)
    laptop, _ = _pair()
    await _ok(holder, ROOT, "computer.keep", device="laptop", recipient=str(laptop.to_public()))
    with monkeypatch.context() as patched:
        patched.setattr(service, "_released", lambda path: set())
        await _ok(holder, await _handing(holder), "store.export")
        wrapped = await _ok(holder, SERVICE, "status")
    (folder / service.LOG).unlink()
    (folder / service.LOG).mkdir()
    unreadable = await _ok(_holder(folder), SERVICE, "status")
    assert (wrapped["rekey"], unreadable["rekey"]) == (True, True)


@dataclasses.dataclass
class Keys:
    """The key holder as the service reads it, stood in: the identity it holds, whether its release log names it, and
    each computer it was told may re-key; failing where it does not answer."""

    identity: str | None = RELEASED
    rekey: bool = False
    told: list[str] = dataclasses.field(default_factory=list)
    failing: bool = False

    async def digest(self) -> str:
        return "ef" * 32

    async def owed(self) -> Owed:
        if self.failing:
            raise OSError("the key holder did not answer")
        return Owed(self.identity, self.rekey)

    async def approved(self, device: str) -> None:
        self.told.append(device)


class Waiting:
    """The saves waiting, stood in: each save's record, and each one removed."""

    def __init__(self, *kinds: str) -> None:
        self.left = [{"save": f"{number:016x}", saves.KIND: kind} for number, kind in enumerate(kinds, 1)]

    async def waiting(self) -> list[dict[str, object]]:
        return [dict(each) for each in self.left]

    def removed(self, save: str) -> None:
        self.left = [each for each in self.left if each["save"] != save]


def _served(service, keys: Keys, acts: list[tuple[str, str, str | None]], waiting: Any = None) -> api.Api:
    async def act(caller: api.Caller, operation: str, outcome: str, subject: str | None) -> None:
        acts.append((operation, outcome, subject))

    listing = approvals.Approvals(service.store, _audit, _machines, "https://ctl.example", lambda: 500)
    return api.Api(
        "3.1.0",
        (
            service.jobs.operation("deploy", "deploy", DEPLOY),
            service.jobs.operation(names.EXPORT_BACKUP, None, EXPORT),
            service.jobs.operation(names.RETIRE_HANDED, None, EXPORT),
            *retiring.operations(service.store, act, keys.digest, lambda: 500, owed=keys.owed, saves=waiting),
            retiring.lift(listing, service.store, keys.owed, lambda: 500),
            retiring.rekey(listing, service.store, keys.owed, keys.approved, lambda: 500),
        ),
    )


async def _ask(served: api.Api, method: str, caller: api.Caller = COMPUTER, **params: object) -> dict[str, object]:
    return await served.dispatch(api.Request(method, params), caller)


async def _approved(service, served: api.Api, method: str, caller: api.Caller, **params: object) -> dict[str, object]:
    asked = await _ask(served, method, caller, **params)
    approval = asked["error"]["data"]["approval"]  # type: ignore[index]
    await service.store.write(lambda connection: connection.execute(APPROVING, (approval,)))
    return await _ask(served, method, caller, **params)


def _settings(connection: sqlite3.Connection) -> tuple[str | None, str | None, tuple[str, str | None] | None]:
    return jobs.holder(connection), jobs.rekeying(connection), jobs.release(connection)


@pytest.mark.anyio
async def test_a_retire_given_up_after_its_hand_back_holds_the_controller_until_its_store_is_re_keyed(tmp_path) -> None:
    """The hand-back's admission records the release, the hold names its identity, and giving the retire up then
    holds the controller for the re-key: only an export starts, hold, told and lift are refused controller.rekey,
    another computer's giving up retire.elsewhere; store.rekey, at its approval, tells the key holder this computer may
    re-key, and once the key holder holds another identity, giving up again lifts the hold and the records."""
    acts: list[tuple[str, str, str | None]] = []
    keys = Keys()
    async with _service(tmp_path) as service:
        await service.store.write(_second)
        served = _served(service, keys, acts)
        handed = (await _ask(served, names.RETIRE_HANDED, request_id="h1"))["result"]
        recorded = await service.store.read(jobs.release)
        held = await _ask(served, retiring.HOLD)
        given = await _ask(served, retiring.GIVEN_UP, rekey=False)
        refused = [
            await _ask(served, "deploy", request_id="d1", names=["alpha"]),
            await _ask(served, retiring.HOLD),
            await _ask(served, retiring.TOLD),
            await _approved(service, served, retiring.LIFT, OTHER, request_id="l1", holder="laptop1"),
        ]
        elsewhere = await _ask(served, retiring.GIVEN_UP, OTHER, rekey=False)
        exported = await _ask(served, names.EXPORT_BACKUP, request_id="e1")
        standing = await service.store.read(_settings)
        rekeyed = await _approved(service, served, retiring.REKEY, COMPUTER, request_id="r1")
        keys.identity = NEW
        again = await _ask(served, retiring.GIVEN_UP, rekey=False)
        admitted = await _ask(served, "deploy", request_id="d2", names=["alpha"])
        left = await service.store.read(_settings)
    assert isinstance(handed, dict) and recorded == ("laptop1", None) and "result" in held
    assert given == {"result": {"rekey": True}}
    assert [_refusal(each) for each in refused] == [api.REKEYING] * 4
    assert _refusal(elsewhere) == retiring.ELSEWHERE and "result" in exported
    assert standing == ("laptop1", "laptop1", ("laptop1", RELEASED))
    assert rekeyed["result"]["rekey"] is True and keys.told == ["laptop1"]  # type: ignore[index]
    assert again == {"result": {"rekey": False}} and "result" in admitted and left == (None, None, None)
    assert acts.count((retiring.GIVEN_UP, ADMITTED, "controller")) == 2


@pytest.mark.anyio
async def test_the_re_key_owed_is_read_from_the_key_holder_s_line_and_the_computer_s_word_and_none_lifts_the_hold(
    tmp_path,
) -> None:
    """Review 690's M1: with no release the service recorded, the key holder's word holds the controller for the
    re-key, and so does the computer's word from retire.json, which is then recorded with the identity held, so that a
    later giving up without it still holds; nothing owed lifts the hold, and a key holder that does not answer, or
    names no identity, holds wherever a release is recorded (review 704's L1); once told, a retire is not given up."""
    acts: list[tuple[str, str, str | None]] = []
    keys = Keys(rekey=True)
    async with _service(tmp_path) as service:
        served = _served(service, keys, acts)
        await _ask(served, retiring.HOLD)
        lined = await _ask(served, retiring.GIVEN_UP, rekey=False)
        named = await service.store.read(_settings)
        keys.identity, keys.rekey = NEW, False
        await _ask(served, retiring.GIVEN_UP, rekey=False)
        worded = await _ask(served, retiring.GIVEN_UP, rekey=True)
        recorded = await service.store.read(jobs.release)
        kept = await _ask(served, retiring.GIVEN_UP, rekey=False)
        keys.failing = True
        unread = await _ask(served, retiring.GIVEN_UP, rekey=False)
        keys.failing, keys.identity = False, "ef" * 32
        unowed = await _ask(served, retiring.GIVEN_UP, rekey=False)
        cleared = await service.store.read(_settings)
        await _ask(served, retiring.HOLD)
        await _ask(served, retiring.TOLD)
        finished = await _ask(served, retiring.GIVEN_UP, rekey=True)
    assert lined == {"result": {"rekey": True}} and named == ("laptop1", "laptop1", ("laptop1", RELEASED))
    said = [each["result"]["rekey"] for each in (worded, kept, unread, unowed)]  # type: ignore[index]
    assert said == [True, True, True, False] and recorded == ("laptop1", NEW)
    assert cleared == (None, None, None) and _refusal(finished) == retiring.FINISHED
    assert retiring.owing(Owed(NEW, True), ("laptop1", RELEASED)) and retiring.owing(None, ("laptop1", None))
    assert retiring.owing(Owed(NEW, False), ("laptop1", None))
    assert not retiring.owing(Owed(NEW, False), ("laptop1", RELEASED)) and not retiring.owing(None, None)
    assert retiring.owing(Owed(None, False), ("laptop1", RELEASED)) and not retiring.owing(Owed(None, False), None)


@pytest.mark.anyio
async def test_a_revoke_or_a_rebuild_after_a_release_holds_the_controller_for_the_re_key_it_owes(tmp_path) -> None:
    """Where a hand-back's release is recorded, revoking the computer it went to keeps the hold and holds the
    controller for the re-key, with a row of the trail, and a controller rebuilt from an export then lifts that hold
    and comes back held for it by the rebuilding computer's word, the hold its own (review 704's M1)."""
    keys = Keys()
    trail: list[jobs.Act] = []

    def audited(connection: sqlite3.Connection, act: jobs.Act) -> None:
        trail.append(act)

    async with _service(tmp_path) as service:
        await service.store.write(_second)
        served = _served(service, keys, [])
        await _ask(served, names.RETIRE_HANDED, request_id="h1")
        await _ask(served, retiring.HOLD)
        await service.store.write(functools.partial(admission._revoke, "laptop1", 600, False, audited))
        revoked = await service.store.read(_settings)
        whole = await service.store.read(lambda connection: connection.serialize())
    rebuilt = sqlite3.connect(":memory:")
    rebuilt.deserialize(restore.cleared(whole, "ab" * 32, 700, "laptop2"))
    assert revoked == ("laptop1", "laptop1", ("laptop1", RELEASED))
    kept = jobs.Act(None, None, retiring.GIVEN_UP, None, ADMITTED, subject="laptop1", detail=admission.REVOKE_LIFTS)
    assert trail == [kept], trail
    assert _settings(rebuilt) == ("laptop2", "laptop2", ("laptop1", RELEASED))
    query = "SELECT operation, subject, detail FROM audit WHERE operation = ? ORDER BY seq DESC LIMIT 1"
    assert rebuilt.execute(query, (retiring.GIVEN_UP,)).fetchone() == (retiring.GIVEN_UP, "laptop2", restore.RELEASED)


@pytest.mark.anyio
async def test_an_export_taken_between_a_hand_back_and_the_re_key_rebuilds_a_controller_that_owes_it(tmp_path) -> None:
    """Review 698 on L73: an export taken once a hand-back was admitted carries the service's record of the release,
    though its key holder's release log stays behind; the rebuild names it by the identity it re-keyed away (review
    704's M1), and the controller rebuilt is held for the re-key, starting no job but an export, its rebuilding
    computer's giving up holding it while its key holder holds that identity, lifting it once it holds another."""
    for each in ("original", "rebuilt"):
        (tmp_path / each).mkdir()
    async with _service(tmp_path / "original") as service:
        await service.store.write(_second)
        await _ask(_served(service, Keys(), []), names.RETIRE_HANDED, request_id="h1")
        whole = await service.store.read(lambda connection: connection.serialize())
    taken = sqlite3.connect(":memory:")
    taken.deserialize(restore.cleared(whole, "ab" * 32, 700, "laptop2", released=RELEASED))
    kept = taken.execute("SELECT name, value, changed_at FROM settings WHERE name IN (?, ?, ?)", _HELD).fetchall()
    keys = Keys()
    async with _service(tmp_path / "rebuilt") as service:
        await service.store.write(_second)
        rows = "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)"
        await service.store.write(lambda connection: connection.executemany(rows, kept))
        served = _served(service, keys, [])
        refused = await _ask(served, "deploy", OTHER, request_id="d1", names=["alpha"])
        exported = await _ask(served, names.EXPORT_BACKUP, OTHER, request_id="e1")
        held = await _ask(served, retiring.GIVEN_UP, OTHER, rekey=False)
        named = await service.store.read(_settings)
        keys.identity = NEW
        lifted = await _ask(served, retiring.GIVEN_UP, OTHER, rekey=False)
        admitted = await _ask(served, "deploy", OTHER, request_id="d2", names=["alpha"])
    assert _settings(taken) == ("laptop2", "laptop2", ("laptop1", RELEASED))
    assert _refusal(refused) == api.REKEYING and "result" in exported and held == {"result": {"rekey": True}}
    assert named == ("laptop2", "laptop2", ("laptop1", RELEASED))
    assert lifted == {"result": {"rekey": False}} and "result" in admitted


@pytest.mark.anyio
async def test_from_the_hand_back_s_admission_the_controller_is_held_for_its_retire_alone_and_says_so(
    tmp_path,
) -> None:
    """Review 704's H1, probe P4: a retire stopped between its hand-back and its hold leaves the controller held by the
    release's record, admitting only that retire's own jobs and an export, no other computer's, and its attention list
    says so; a scheduled run refused controller.rekey stays due (L3); the giving up then removes the hand-back's save,
    no other (L4)."""
    keys, acts, waiting = Keys(), list[tuple[str, str, str | None]](), Waiting(saves.EXPORT, saves.HANDBACK)

    async def unsealed() -> bool:
        return False

    async with _service(tmp_path) as service:
        await service.store.write(_second)
        served = _served(service, keys, acts, waiting)
        await _ask(served, names.RETIRE_HANDED, request_id="h1")
        held = await service.store.read(_settings)
        refused = [
            await _ask(served, "deploy", request_id="d1", names=["alpha"]),
            await _ask(served, names.RETIRE_HANDED, OTHER, request_id="h2"),
        ]
        again = await _ask(served, names.RETIRE_HANDED, request_id="h1")
        exported = await _ask(served, names.EXPORT_BACKUP, request_id="e1")
        listed = await attention.Attention(service.store, Read(), unsealed).items()
        row = schedule.Due("export", names.EXPORT_BACKUP, {}, 400, 86400)
        reply = {"error": {"data": {"code": api.REKEYING}}}
        due = await service.store.write(functools.partial(schedule._started, row, reply, 500))
        given = await _ask(served, retiring.GIVEN_UP, rekey=True)
    assert held == ("laptop1", None, ("laptop1", None))
    assert [_refusal(each) for each in refused] == [api.HELD, api.HELD] and "result" in again and "result" in exported
    said = [item.line for item in listed if item.kind == attention.RELEASED]
    assert len(said) == 1 and "laptop1" in json.dumps(said) and due is False
    assert given == {"result": {"rekey": True}} and [each[saves.KIND] for each in waiting.left] == [saves.EXPORT]
    assert (retiring.GIVEN_UP, ADMITTED, "0000000000000002") in acts


@pytest.mark.anyio
async def test_a_revoke_of_the_computer_released_to_holds_though_it_held_nothing(tmp_path) -> None:
    """Review 704's M3 (F5): a release recorded to a computer that holds nothing, revoked, holds the controller for
    the re-key all the same."""
    async with _service(tmp_path) as service:
        await service.store.write(_second)
        await service.store.write(lambda connection: jobs.released(connection, "laptop1", 400))
        await service.store.write(functools.partial(admission._revoke, "laptop1", 600, False, lambda *_: None))
        revoked = await service.store.read(_settings)
    assert revoked == ("laptop1", "laptop1", ("laptop1", None))


@pytest.mark.anyio
async def test_store_rekey_names_the_release_before_it_tells_the_key_holder(tmp_path) -> None:
    """Review 704's M3 (F7): store.rekey's run names an unnamed release by the identity the key holder holds, so once
    it holds another, giving up lifts the hold and the records."""
    keys = Keys()
    async with _service(tmp_path) as service:
        await service.store.write(_second)
        served = _served(service, keys, [])
        await _ask(served, names.RETIRE_HANDED, request_id="h1")
        await _approved(service, served, retiring.REKEY, COMPUTER, request_id="r1")
        named = await service.store.read(jobs.release)
        keys.identity = NEW
        lifted = await _ask(served, retiring.GIVEN_UP, rekey=False)
        left = await service.store.read(_settings)
    assert named == ("laptop1", RELEASED) and lifted == {"result": {"rekey": False}} and left == (None, None, None)


@pytest.mark.anyio
async def test_store_rekey_is_untold_where_the_key_holder_does_not_answer(tmp_path) -> None:
    """store.rekey's run reads the key holder before it tells it: one that does not answer is refused rekey.untold,
    no computer told."""
    keys = Keys(failing=True)
    async with _service(tmp_path) as service:
        served = _served(service, keys, [])
        untold = await _approved(service, served, retiring.REKEY, COMPUTER, request_id="r1")
    assert _refusal(untold) == retiring.UNTOLD and keys.told == []


class Given:
    """retire.Held's giving up, stood in: each word it was given, and its answer or its refusal."""

    def __init__(self, owed: bool | retire.Refused) -> None:
        self.owed, self.asked = owed, list[bool]()

    async def given_up(self, rekey: bool) -> bool:
        self.asked.append(rekey)
        if isinstance(self.owed, retire.Refused):
            raise self.owed
        return self.owed


@pytest.mark.anyio
async def test_a_retire_is_given_up_with_retire_json_s_word_which_it_then_takes_out(tmp_path) -> None:
    """retire.py's given_up tells the controller the re-key retire.json keeps, says whether it stays held, and takes
    retire.json out once answered; a refusal leaves it, and a retire past its record is finished, not given up."""
    home = _home(tmp_path / "fresh", _controlled())
    _client(home)
    retire._keep(home, CONTROLLER, **{retire.REKEY: True})
    refused = Given(retire.Refused("error: the controller did not take it", EXITS["failed"]))
    stopped = await retire.given_up(home, refused, say=print)  # type: ignore[arg-type]
    kept = retire._kept(home, CONTROLLER).get(retire.REKEY)
    said: list[str] = []
    held = Given(True)
    ended = await retire.given_up(home, held, say=said.append)  # type: ignore[arg-type]
    past = _home(tmp_path / "past", _retiring())
    _client(past)
    finished = await retire.given_up(past, Given(False), say=said.append)  # type: ignore[arg-type]
    assert (stopped.status, refused.asked, kept) == (EXITS["failed"], [True], True)
    assert (ended.status, held.asked) == (EXITS["done"], [True]) and said == list(ended.said)
    assert ended.said == (printer.said(retire.GIVEN_UP_OWED, {"controller": CONTROLLER, "rekey": retire.REKEY_LINE}),)
    assert not (state.folder(home) / retire.FILE).exists()
    assert finished.status == EXITS["refused"] and "finished, not given up" in finished.said[0]


class Rekeying:
    """retire.Rekeying, stood in: whether the retire was given up once re-keyed."""

    def __init__(self, given_up: bool) -> None:
        self.given_up = given_up

    async def rekeyed(self, secret: Secret) -> retire.Rekeyed:
        return retire.Rekeyed("re-keyed", self.given_up)


@pytest.mark.anyio
async def test_a_re_key_takes_out_retire_json_once_given_up_else_its_word_that_one_is_owed(tmp_path) -> None:
    """Review 704's L5: retire.py's rekeyed takes retire.json out where the retire was given up once re-keyed, and
    where another computer's hold kept it, sets its word that a re-key is owed false, so no later giving up holds."""
    home = _home(tmp_path / "fresh", _controlled())
    _client(home)
    retire._keep(home, CONTROLLER, **{retire.REKEY: True})
    kept = await retire.rekeyed(home, Rekeying(False), Secret(PASSPHRASE), say=print)
    word = retire._kept(home, CONTROLLER).get(retire.REKEY)
    ended = await retire.rekeyed(home, Rekeying(True), Secret(PASSPHRASE), say=print)
    assert (kept.status, word, ended.status) == (EXITS["done"], False, EXITS["done"])
    assert not (state.folder(home) / retire.FILE).exists()


@pytest.mark.anyio
async def test_bridged_gives_up_and_re_keys_through_the_approval_then_the_input_channel(tmp_path, monkeypatch) -> None:
    """Bridged.given_up asks retire.given_up with the computer's word, a refusal its own sentence; rekeyed asks
    store.rekey through its approval, then sends rekey with the passphrase once over the input channel, then gives up
    again to lift the hold: REKEYED, REKEYED_OWED where still owed, REKEYED_ELSEWHERE where another holds, which only
    that one's giving up or retire.lift lifts (review 704's L5); a refused re-key is said refused."""
    asked: list[str] = []

    def acted(acting: object, method: str, params: object) -> object:
        asked.append(method)
        return {"rekey": True}

    monkeypatch.setattr(control, "acted", acted)
    inputs = _Bridge({"rekey": {}})
    bridge = _Bridge({retiring.GIVEN_UP: {"rekey": False}})
    elsewhere = _Bridge({retiring.GIVEN_UP: transport.Answered(retiring.ELSEWHERE, "another computer holds it", {})})
    said = []
    for each in (bridge, _Bridge({retiring.GIVEN_UP: {"rekey": True}}), elsewhere):
        made = _bridged(tmp_path, each)
        made.opened = inputs.connect
        said.append(await made.rekeyed(Secret(PASSPHRASE)))
    refusing = _bridged(tmp_path, bridge)
    untaken = transport.Answered("unlock.refused", "the passphrase opens no slot", {})
    refusing.opened = _Bridge({"rekey": untaken}).connect
    with pytest.raises(retire.Refused) as unkeyed:
        await refusing.rekeyed(Secret(PASSPHRASE))
    with pytest.raises(retire.Refused) as ungiven:
        await _bridged(tmp_path, elsewhere).given_up(True)
    assert await _bridged(tmp_path, bridge).given_up(True) is False
    assert asked == [retiring.REKEY] * 4 and inputs.asked == ["rekey"] * 3
    owed = bridged.REKEYED_OWED.format(controller="ctl")
    assert [each.said for each in said[:2]] == [bridged.REKEYED.format(controller="ctl"), owed]
    assert [each.given_up for each in said] == [True, True, False] and "another computer's retire" in said[2].said
    assert "unlock.refused" in unkeyed.value.sentence and "retire.elsewhere" in ungiven.value.sentence
    assert unkeyed.value.status == ungiven.value.status == EXITS["refused"]
    assert json.dumps(bridge.asked).count(retiring.GIVEN_UP) == 2
