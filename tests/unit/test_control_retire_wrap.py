"""The retire's hand-back's wrap (card L68, docs/architecture/engine/11-control.md §16.11, its reading as an attacker
would): lib/claude_vm/control/keys/service.py's computer.keep, root's word at the hand-over's saves step, and its
store.export on a hand-back's grant answering the store's identity sealed to that computer alone, released only once
logged; lib/claude_vm/control/job/backup.py's hand-back sealed to that computer alone; the service listing the hand-back
for a person's approval."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_control_backup import DOCUMENT, HOSTS, Ctx, _acted, _exports
from test_control_keys import AUDIT, BRIDGE, ROOT, SERVICE, _call, _code, _kept, _log, _ok, _redeemed, _unsealed

from claude_vm.control import names, retire
from claude_vm.control.client import state
from claude_vm.control.job import backup as exporting
from claude_vm.control.keys import service, store
from claude_vm.control.service import approvals, saves
from claude_vm.control.service import backup as backups
from claude_vm.control.service import store as kept_store
from claude_vm.fleet import export, paths, sealed
from claude_vm.secret import Secret

ENTRY = "audit_token@lab"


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
    said = await _ok(holder, await _redeemed(holder, kind=names.RETIRE_HANDED), "store.export")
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
    assert [(line["verb"], line["device"], line["recipient"]) for line in lines] == [
        (service.COMPUTER_KEEP, "laptop", seen),
        (service.WRAP, "laptop", seen),
    ]
    kept = json.loads((folder / service.COMPUTER).read_text())
    assert kept == {"format": service.COMPUTER_FORMAT, "device": "laptop", "recipient": recipient}


@pytest.mark.anyio
async def test_no_wrap_is_given_for_no_computer_kept_another_device_a_revoked_one_an_agent_or_a_sealed_store(
    tmp_path: Path,
) -> None:
    """Rule 1: the wrap is sealed only to the computer root kept while the service's device table holds it as a
    computer not revoked; with none kept, one of no form, a device unknown, revoked or an agent's, or the store sealed,
    the grant is refused, the refusal logged and nothing answered; computer.keep refuses a device or a recipient of no
    form."""
    laptop, _ = _pair()
    recipient = str(laptop.to_public())
    cases = {
        "unkept": (None, "wrap.unkept"),
        "unformed": ("{}", "wrap.unkept"),
        "desk": ("desk", "wrap.device"),
        "gone": ("gone", "wrap.device"),
        "phone": ("phone", "wrap.device"),
        "sealed": ("laptop", "store.sealed"),
    }
    found: dict[str, object] = {}
    for case, (device, _) in cases.items():
        folder = tmp_path / case
        holder = _unsealed(folder)
        if device == "{}":
            (folder / service.COMPUTER).write_text("{}\n")
        elif device is not None:
            await _ok(holder, ROOT, "computer.keep", device=device, recipient=recipient)
        if case == "sealed":
            holder.store.lock()  # type: ignore[union-attr]
        reply = await _call(holder, await _redeemed(holder, kind=names.RETIRE_HANDED), "store.export")
        refusals = [line.get("refused") for line in _log(folder) if line["verb"] == service.WRAP]
        found[case] = (_code(reply), "result" in reply, refusals)
    assert found == {case: (code, False, [code]) for case, (_, code) in cases.items()}
    holder = _unsealed(tmp_path / "form")
    unformed = [
        await _call(holder, ROOT, "computer.keep", device="Laptop!", recipient=recipient),
        await _call(holder, ROOT, "computer.keep", device="laptop", recipient="age1short"),
    ]
    assert [_code(each) for each in unformed] == ["arguments", "arguments"]
    assert not (tmp_path / "form" / service.COMPUTER).exists()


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
    key holder wrapped for alone, never to the saves' recipients the service gave, listed as an export the computer
    collects; the base's reader opens it with that computer's key, refuses it with another, and an export of the
    backup's kind carries no wrap."""
    laptop, recovery = _pair()
    folder = tmp_path / "jobs" / "5e1d0c2b3a4f6e7d"
    folder.mkdir(parents=True)
    wrap = "-----BEGIN AGE ENCRYPTED FILE-----\nstood in\n-----END AGE ENCRYPTED FILE-----\n"
    ctx = Handed(folder, str(recovery.to_public()), wrap, str(laptop.to_public()))
    async with await kept_store.Store.open(tmp_path / "store.sqlite") as opened:
        trail = await _acted(opened, 1, tmp_path / "no-journal")
        await backups.Backups(opened, lambda: None, None, trail.act).handed(folder)  # type: ignore[arg-type]
        assert await exporting.handed_back(ctx) == "succeeded"  # type: ignore[arg-type]
        await opened.write(_exports([folder.name], kind=names.RETIRE_HANDED))
        listed = await saves.Saves(opened, trail.act, tmp_path / "jobs").waiting()
        await trail.aclose()
    assert [(each["save"], each.get(saves.KIND)) for each in listed] == [(f"{folder.name}-1", saves.EXPORT)]
    data = (folder / exporting.SEALED).read_bytes()
    members = export.read(data, [Secret(str(laptop))], lambda: None)
    assert members[export.KEYS_IDENTITY] == wrap.encode() and export.vm_host_keys(members) == HOSTS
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
    async def handed_back(self) -> retire.Export:
        return retire.Export(Path("/nonexistent/export.age"), "a" * 64)


class Unimported:
    async def imported(self, path: Path) -> str:
        raise retire.Refused(f"error: {path} was not imported")


@pytest.mark.anyio
async def test_a_hand_back_keeps_the_re_key_it_owes_before_its_import(tmp_path: Path) -> None:
    """Rule 5: from the hand-back on a re-key of the store is owed, so retire.json keeps it before the import, a retire
    stopped there included, and the export's digest only once imported."""
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    plan = retire.Plan("f" * 32, "control", "ssh-ed25519 AAAA", ("a",), retire.FRESH)
    state.folder(home).mkdir(parents=True, mode=0o700)
    with pytest.raises(retire.Refused):
        await retire._imported(home, plan, Handing(), Unimported(), lambda _: None)  # type: ignore[arg-type]
    kept = json.loads((state.folder(home) / retire.FILE).read_text())
    assert kept == {"controller": "control", retire.REKEY: True}
