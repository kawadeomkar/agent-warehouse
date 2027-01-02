"""The retire's hand-back's wrap (card L68, docs/architecture/engine/12-handover.md §16.12, its reading as an attacker
would): lib/claude_vm/control/keys/service.py's computer.keep, root's word at the hand-over's saves step, and its
store.export on a hand-back's grant answering the store's identity sealed to that computer alone, released only once
logged, and only to the computer that asked it; lib/claude_vm/control/job/backup.py's hand-back sealed to that computer
alone, a save of its own kind that sync and the daily pruning leave; the service listing it for a person's approval,
its page naming the release; the re-key it owes kept before it is asked."""

from __future__ import annotations

import io
import json
import os
import threading
import time
from pathlib import Path

import pytest
from test_control_backup import DOCUMENT, FOLDER, HOSTS, Ctx, _acted, _exports
from test_control_jobs import _service
from test_control_keys import (
    AUDIT,
    BRIDGE,
    ROOT,
    SERVICE,
    _call,
    _code,
    _group,
    _job,
    _kept,
    _log,
    _ok,
    _redeemed,
    _unit,
    _unsealed,
)
from test_control_retire_hold import LAPTOP
from test_control_saves import _waiting

from claude_vm.control import layer, names, retire
from claude_vm.control.client import saves as collecting
from claude_vm.control.client import state
from claude_vm.control.job import backup as exporting
from claude_vm.control.keys import service, store
from claude_vm.control.service import api, approvals, jobs, saves
from claude_vm.control.service import backup as backups
from claude_vm.control.service import store as kept_store
from claude_vm.control.service.page import deleting
from claude_vm.engine.rekey import TAKING
from claude_vm.fleet import export, paths, sealed
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret

ENTRY = "audit_token@lab"


async def _handing(holder: service.Holder, target: str = "laptop", job_id: str = "job-1") -> service.Peer:
    opened = await _ok(
        holder, SERVICE, "grant.open", job_id=job_id, kind=names.RETIRE_HANDED, target=target, unit=_unit(job_id)
    )
    peer = _job(_group(job_id))
    await _ok(holder, peer, "grant.redeem", grant=opened["grant"])
    return peer


def _unsummed(recipient: str) -> str:
    return recipient[:-1] + ("p" if recipient[-1] == "q" else "q")


def _pair() -> tuple[sealed.Identity, sealed.Identity]:
    age = sealed.age()
    return age.x25519.Identity.generate(), age.x25519.Identity.generate()


@pytest.mark.anyio
async def test_a_hand_back_s_grant_is_given_the_identity_sealed_to_the_kept_computer_alone_and_never_writes_it(
    tmp_path: Path,
) -> None:
    """Rules 1 to 3: root alone keeps the computer (its device and the recipient its saves are sealed to); a hand-back's
    grant is answered the store's document and the identity sealed to that recipient, which opens every secret the
    document holds and no other key opens; an export's grant gets no wrap; the identity is in no file of the key
    holder's folder; the log names the keep and the wrap by device and the recipient's fingerprint."""
    age = sealed.age()
    laptop, other = _pair()
    folder = tmp_path / "keys"
    holder = _unsealed(folder)
    _kept(holder, {ENTRY: AUDIT})
    recipient = str(laptop.to_public())
    for peer in (SERVICE, BRIDGE):
        refused = await _call(holder, peer, "computer.keep", device="laptop", recipient=recipient)
        assert _code(refused) == "method.not_admitted"
    assert await _ok(holder, ROOT, "computer.keep", device="laptop", recipient=recipient) == {"kept": True}
    said = await _ok(holder, await _handing(holder), "store.export")
    assert said["store"] == holder.store.exported() and said["recipient"] == recipient  # type: ignore[union-attr]
    opened = age.decrypt(str(said["wrap"]).encode(), [laptop]).decode()
    identity = age.x25519.Identity.from_str(opened)
    _, secrets = store.exported_document(str(said["store"]).encode())
    assert store._opened(identity, ENTRY, secrets[ENTRY]).reveal() == AUDIT
    with pytest.raises(age.DecryptError):
        age.decrypt(str(said["wrap"]).encode(), [other])
    plain = await _ok(holder, await _redeemed(holder, "job-2", names.EXPORT_BACKUP), "store.export")
    assert set(plain) == {"store", "hosts"}
    written = [path.read_bytes() for path in folder.rglob("*") if path.is_file()]
    assert written and not any(opened.encode() in data or b"AGE-SECRET-KEY" in data for data in written)
    lines = [line for line in _log(folder) if line["verb"] in (service.COMPUTER_KEEP, service.WRAP)]
    seen = saves.fingerprint(recipient)
    assert [(line["verb"], line.get("refused"), line.get("recipient")) for line in lines] == [
        (service.COMPUTER_KEEP, "method.not_admitted", None),
        (service.COMPUTER_KEEP, "method.not_admitted", None),
        (service.COMPUTER_KEEP, None, seen),
        (service.WRAP, None, seen),
    ]
    assert [line["device"] for line in lines[2:]] == ["laptop", "laptop"]
    kept = json.loads((folder / service.COMPUTER).read_text())
    assert kept == {"format": service.COMPUTER_FORMAT, "device": "laptop", "recipient": recipient}


@pytest.mark.anyio
async def test_no_wrap_is_given_for_no_computer_kept_another_device_a_revoked_one_an_agent_or_a_sealed_store(
    tmp_path: Path,
) -> None:
    """Rule 1: the wrap is sealed only to the computer root kept, asked by that computer (the grant's target) while the
    service's device table holds it as a computer not revoked; with none kept, a file of another form (a link, past
    its bound, a FIFO empty or fed, a folder, a format not the number, a recipient whose checksum fails), another
    device asking, one unknown, revoked or an agent's, or the store sealed, the grant is refused at once, logged,
    nothing answered, no descriptor left open; computer.keep refuses a device or a recipient of no form, logged."""
    laptop, _ = _pair()
    recipient = str(laptop.to_public())
    whole = json.dumps({"format": 1, "device": "laptop", "recipient": recipient})

    def written(text: str):
        return lambda path: path.write_text(text)

    def linked(path: Path) -> None:
        path.with_name("elsewhere.json").write_text(whole)
        path.symlink_to(path.with_name("elsewhere.json"))

    fed: list[int] = []

    def fifo_fed(path: Path) -> None:
        os.mkfifo(path)
        fed.append(os.open(path, os.O_RDWR | os.O_NONBLOCK))
        os.write(fed[-1], whole.encode())

    cases = {
        "unkept": (None, "laptop", "wrap.unkept"),
        "unformed": (written("{}\n"), "laptop", "wrap.unkept"),
        "format-true": (written(whole.replace('"format": 1', '"format": true')), "laptop", "wrap.unkept"),
        "linked": (linked, "laptop", "wrap.unkept"),
        "past-bound": (written(whole + " " * service.COMPUTER_MOST), "laptop", "wrap.unkept"),
        "fifo": (os.mkfifo, "laptop", "wrap.unkept"),
        "fifo-fed": (fifo_fed, "laptop", "wrap.unkept"),
        "folder": (Path.mkdir, "laptop", "wrap.unkept"),
        "unsummed": (written(whole.replace(recipient, _unsummed(recipient))), "laptop", "wrap.unkept"),
        "elsewhere": ("laptop", "phone", "wrap.device"),
        "desk": ("desk", "desk", "wrap.device"),
        "gone": ("gone", "gone", "wrap.device"),
        "phone": ("phone", "phone", "wrap.device"),
        "sealed": ("laptop", "laptop", "store.sealed"),
    }
    found: dict[str, object] = {}
    for case, (kept, target, _) in cases.items():
        folder = tmp_path / case
        holder = _unsealed(folder)
        if isinstance(kept, str):
            await _ok(holder, ROOT, "computer.keep", device=kept, recipient=recipient)
        elif kept is not None:
            kept(folder / service.COMPUTER)
        if case == "sealed":
            holder.store.lock()  # type: ignore[union-attr]
        peer = await _handing(holder, target)
        opened = len(os.listdir("/proc/self/fd")) if os.path.isdir("/proc/self/fd") else 0
        writer = threading.Timer(1.0, _unblocked, (folder / service.COMPUTER,))
        writer.start()
        began = time.monotonic()
        reply = await _call(holder, peer, "store.export")
        took = time.monotonic() - began
        writer.cancel()
        left = (len(os.listdir("/proc/self/fd")) if opened else 0) - opened
        refusals = [line.get("refused") for line in _log(folder) if line["verb"] == service.WRAP]
        found[case] = (_code(reply), "result" in reply, refusals, took < 0.5, left <= 0)
    for each in fed:
        os.close(each)
    assert found == {case: (code, False, [code], True, True) for case, (_, _, code) in cases.items()}
    holder = _unsealed(tmp_path / "form")
    unformed = [
        await _call(holder, ROOT, "computer.keep", device="Laptop!", recipient=recipient),
        await _call(holder, ROOT, "computer.keep", device="laptop", recipient="age1short"),
        await _call(holder, ROOT, "computer.keep", device="laptop", recipient=_unsummed(recipient)),
    ]
    assert [_code(each) for each in unformed] == ["arguments"] * 3
    assert not (tmp_path / "form" / service.COMPUTER).exists()
    logged = [line.get("refused") for line in _log(tmp_path / "form") if line["verb"] == service.COMPUTER_KEEP]
    assert logged == ["arguments"] * 3


def _unblocked(path: Path) -> None:
    try:
        os.close(os.open(path, os.O_WRONLY | os.O_NONBLOCK))
    except OSError:
        pass


class Handed(Ctx):
    """A hand-back job's Context: the service gave it recipients of the saves, which it must not seal to."""

    def __init__(self, folder: Path, sealed_to: str, wrap: str, recipient: str) -> None:
        super().__init__(folder, sealed_to)
        self.wrap, self.recipient = wrap, recipient

    async def wrapped(self) -> tuple[str, dict[str, str], str, str]:
        return DOCUMENT, dict(HOSTS), self.wrap, self.recipient


@pytest.mark.anyio
async def test_the_hand_back_is_sealed_to_the_wrapped_computer_alone_and_carries_the_wrap(tmp_path: Path) -> None:
    """Rule 2: the job writes the hand-back as an export with the wrap as its KEYS_IDENTITY, sealed to the recipient the
    key holder wrapped for alone, never to the saves' recipients the service gave, listed as a hand-back (HANDBACK);
    the base's reader opens it with that computer's key, refuses it with another, and an export of the
    backup's kind carries no wrap. It carries the fleet's folder where handed, and is written without it where the
    service said why it handed none (review 714's L3)."""
    laptop, recovery = _pair()
    folder = tmp_path / "jobs" / "5e1d0c2b3a4f6e7d"
    folder.mkdir(parents=True)
    wrap = "-----BEGIN AGE ENCRYPTED FILE-----\nstood in\n-----END AGE ENCRYPTED FILE-----\n"
    ctx = Handed(folder, str(recovery.to_public()), wrap, str(laptop.to_public()))
    async with await kept_store.Store.open(tmp_path / "store.sqlite") as opened:
        trail = await _acted(opened, 1, tmp_path / "no-journal")
        await backups.Backups(opened, lambda: None, None, trail.act).handed(folder)  # type: ignore[arg-type]
        assert await exporting.handed_back(ctx) == "succeeded"  # type: ignore[arg-type]
        bare_folder = tmp_path / "unfolded" / "6f2e1d0c3b4a5f6e"
        bare_folder.mkdir(parents=True)
        bare = Handed(bare_folder, str(recovery.to_public()), wrap, str(laptop.to_public()))
        bare._job.inputs = {layer.UNFOLDED: "the fleet's folder holds a file that is no UTF-8 text"}
        await backups.Backups(opened, lambda: None, None, trail.act).handed(bare_folder)  # type: ignore[arg-type]
        assert await exporting.handed_back(bare) == "succeeded"  # type: ignore[arg-type]
        await opened.write(_exports([folder.name], kind=names.RETIRE_HANDED))
        listed = await saves.Saves(opened, trail.act, tmp_path / "jobs").waiting()
        await trail.aclose()
    assert [(each["save"], each.get(saves.KIND)) for each in listed] == [(f"{folder.name}-1", saves.HANDBACK)]
    data = (folder / exporting.SEALED).read_bytes()
    members = export.read(data, [Secret(str(laptop))], lambda: None)
    assert members[export.KEYS_IDENTITY] == wrap.encode() and export.vm_host_keys(members) == HOSTS
    assert {name: data.decode() for name, data in members.items() if export.folder_member(name)} == FOLDER
    unfolded = export.read((bare_folder / exporting.SEALED).read_bytes(), [Secret(str(laptop))], lambda: None)
    assert unfolded[export.KEYS_IDENTITY] == wrap.encode() and not any(map(export.folder_member, unfolded))
    with pytest.raises(export.Refused, match="none of the keys here opens it"):
        export.read(data, [Secret(str(recovery))], lambda: None)
    assert [kind for kind, _ in ctx.events] == [exporting.EXPORTED] and "hand-back" in ctx.events[0][1]
    plain = exporting.archive(b"", DOCUMENT, {}, 0.0, HOSTS)
    assert export.KEYS_IDENTITY not in export._members(plain)


def test_a_hand_back_waits_for_a_person_s_approval_as_a_release_of_every_secret() -> None:
    """Rule 3: the hand-back's job is on the approvals' list whatever it is asked with, as a secret's release, so a
    bridge's key alone never starts it."""
    verb = approvals.OWN[names.RETIRE_HANDED]
    assert approvals.listed(verb, {}, approvals.UNREAD) is approvals.Reason.SECRET


class Handing:
    def __init__(self, stops: bool) -> None:
        self.stops = stops

    async def handed_back(self) -> Path:
        if self.stops:
            raise retire.Refused("error: the hand-back's job was released, and the run stopped before it was collected")
        return Path("/nonexistent/export.age")


class Unimported:
    async def imported(self, path: Path) -> retire.Imported:
        raise retire.Refused(f"error: {path} was not imported")


@pytest.mark.anyio
@pytest.mark.parametrize("stops", [True, False], ids=["at-the-ask", "at-the-import"])
async def test_a_hand_back_keeps_the_re_key_it_owes_before_it_is_asked(tmp_path: Path, stops: bool) -> None:
    """Rule 5 (review 690's M1): from the hand-back's release on a re-key of the store is owed, so retire.json keeps it
    before the hand-back is asked, a retire stopped after the release and before the collection or the import
    included, and the export's digest only once imported. A take-over's word is voided with it (review 744's M1)."""
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    plan = retire.Plan("f" * 32, "control", "ssh-ed25519 AAAA", ("a",), retire.FRESH)
    state.folder(home).mkdir(parents=True, mode=0o700)
    with pytest.raises(retire.Refused):
        await retire._imported(home, plan, Handing(stops), Unimported(), lambda _: None)  # type: ignore[arg-type]
    kept = json.loads((state.folder(home) / retire.FILE).read_text())
    assert kept == {"controller": "control", retire.REKEY: True, TAKING: False}


@pytest.mark.anyio
async def test_the_hand_back_s_grant_is_for_the_device_that_asked_it_whatever_it_sends(tmp_path: Path) -> None:
    """Review 690's M3: the service names the asking device in the hand-back's arguments (jobs.ASKER), over any the
    caller sent, and opens its grant for that device, so the key holder wraps only where the kept computer asked."""
    async with _service(tmp_path) as running:
        made = backups.Backups(running.store, _none, saves.Saves(running.store, _act, running.folder), _act)
        served = api.Api("3.1.0", (made.handback(running.jobs),))
        await served.dispatch(api.Request(names.RETIRE_HANDED, {jobs.REQUEST_ID: "h1"}), LAPTOP)
        rows = await running.rows("SELECT kind, arguments FROM jobs")
    assert [(kind, json.loads(arguments)) for kind, arguments in rows] == [
        (names.RETIRE_HANDED, {jobs.ASKER: "laptop1"})
    ]
    assert backups.grant(names.RETIRE_HANDED, {jobs.ASKER: "laptop1"}) == (names.RETIRE_HANDED, "laptop1")
    assert backups.grant(names.RETIRE_HANDED, {}) == (names.RETIRE_HANDED, "")


async def _none() -> str | None:
    return None


async def _act(caller: api.Caller, operation: str, outcome: str, subject: str | None) -> None:
    pass


@pytest.mark.anyio
async def test_a_waiting_hand_back_is_left_by_the_daily_pruning_and_by_sync(tmp_path: Path) -> None:
    """Review 690's M2: the daily pruning counts the backup's exports alone, and control sync collects, says and
    removes no hand-back, which the retire alone collects."""
    folder = tmp_path / "jobs"
    exports = [f"{n:016x}" for n in range(1, 9)]
    handback = f"{0xF:016x}"
    async with await kept_store.Store.open(tmp_path / "store.sqlite") as opened:
        trail = await _acted(opened, 1, tmp_path / "no-journal")
        await opened.write(_exports(exports))
        await opened.write(_exports([handback], kind=names.RETIRE_HANDED))
        for at, job in enumerate([handback, *exports]):
            _waiting(folder, b"x", b"x", save=f"{job}-1", at=float(at), kind=saves.EXPORT)
        waiting = saves.Saves(opened, trail.act, folder)
        gone = await backups.Backups(opened, _none, waiting, trail.act).pruned()
        left = await waiting.waiting()
        await trail.aclose()
    assert gone == [f"{job}-1" for job in exports[:2]]
    assert [(each["save"], each.get(saves.KIND)) for each in left][:2] == [
        (f"{handback}-1", saves.HANDBACK),
        (f"{exports[2]}-1", saves.EXPORT),
    ]
    told: list[str] = []

    class Session:
        def call(self, method: str, params: dict[str, object]) -> object:
            told.append(method)
            return {"saves": [{"save": f"{handback}-1", saves.KIND: saves.HANDBACK}]}

        def close(self) -> None:
            pass

    laptop, _ = _pair()
    keyed = tmp_path / "controller"
    keyed.mkdir(mode=0o700)
    (keyed / collecting.KEY).write_text(f"{laptop}\n")
    (keyed / collecting.KEY).chmod(0o600)
    enrolled = state.Controller("ctl", "control.example.ts.net", "laptop1", keyed)
    err = io.StringIO()
    status = collecting.sync(enrolled, tmp_path, tmp_path / "sessions", err=err, connect=lambda *_: Session())
    assert (status, told, err.getvalue()) == (EXITS["done"], [collecting.LIST], "")


def test_the_approval_page_names_the_release_of_every_secret_and_the_computer_it_goes_to() -> None:
    """Review 690's L4: a person approving the hand-back reads that every secret is released, and to which computer
    (the asker, the only one the key holder wraps for)."""
    operation = {"method": names.RETIRE_HANDED, "verb": approvals.HANDBACK, "arguments": {jobs.ASKER: "laptop1"}}
    page = deleting.asked({"approval": "a1", "operation": operation, "device": "laptop1"}, "computer", 0.0)
    assert page.title == deleting.ACTED[names.RETIRE_HANDED].format(device="laptop1")
    assert "every secret" in page.title and "laptop1" in page.title
