"""The hand-over's end (card L19c; docs/architecture/engine/11-control.md §16.11), in this process:

- The controller's import (handover.py's import): asked for the passphrase where it has none; then the export opened
  by the base's reader, its vault's secrets put into the key holder's store and its VMs' host keys filed for the fleet
  key, its other files the service's fleet, and never the vault; a run again is answered from its digest, a stop part
  way is run again whole, and another fleet's folder is refused before anything is put.
- The take's work (job/take.py): the machine the reach gives, left with the fleet key alone through keylines' only; a
  machine reached elsewhere, refused by the reach, holding no line of the fleet key or a file left as it was keeps every
  key, and the job fails saying why.
- The computer's take (client/taken.py): one machine at a time, each kept as taken; a stop after each and a run again
  goes on from the first not taken, a machine whose proof fails keeps the person's key, and the vault stays until the
  last is taken, its key going only where the export kept is sealed with a passphrase and no setting names the key.
- One mode for a fleet at a time, by the mark: a computer's change is refused once the mark names a controller."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from claude_vm.control import handover, names, retire
from claude_vm.control.client import state, taken
from claude_vm.control.job import main as job_main
from claude_vm.control.job import take
from claude_vm.control.keys import service, store
from claude_vm.control.keys.service import Holder, Peer
from claude_vm.control.names import Role
from claude_vm.control.service.api import Refused
from claude_vm.fleet import export, files, hopkeys, hosts, machines, mark, overrides, paths, record, sealed, vaultkey
from claude_vm.guest import keylines
from claude_vm.guest import keys as ssh_keys
from claude_vm.schema import printer
from claude_vm.secret import Secret

ROOT = Peer(0, Role.ROOT)
FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
OTHER_FLEET = "7a1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
PASSPHRASE = "made up passphrase l19c"
STORE_PASSPHRASE = "made up store passphrase l19c"
API_KEY = "sk-ant-api03-" + "a" * 93 + "AA"
TOKEN = "00000000-0000-4000-8000-0000000000c9"
VM = "agent-warehouse-0123abcd-0123-4567-89ab-0123456789ab"
OTHER_VM = "agent-warehouse-4567abcd-0123-4567-89ab-0123456789ab"


class _Agent:
    """The key holder's agent, stood in: its known-hosts file, and each key it was given."""

    def __init__(self, known_hosts: Path) -> None:
        self.known_hosts = known_hosts
        self.loaded: list[object] = []

    def load(self, key: object) -> None:
        self.loaded.append(key)


def _asking(holder: Holder, loop: asyncio.AbstractEventLoop):
    """slots.asked's stand-in: one request to holder as root's peer, answered on loop, a refusal raised as asked
    raises it (test_control_handover.py's)."""
    calls: list[str] = []

    def ask(method: str, params: Mapping[str, str]) -> object:
        calls.append(method)
        line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": dict(params)}).encode()
        reply = json.loads(asyncio.run_coroutine_threadsafe(holder.answer(line, ROOT), loop).result(10))
        if "error" in reply:
            data = reply["error"]["data"]
            raise Refused(str(data["code"]), **{key: value for key, value in data.items() if key != "code"})
        return reply["result"]

    return ask, calls


def _host_key() -> str:
    return " ".join(store.public(Secret(service._ed25519())).split()[:2])


def _exported(tmp_path: Path, fleet: str = FLEET, managed: str = "") -> tuple[bytes, str]:
    """A fleet of one host, two secrets and a VM's host key in its vault, and managed its settings.yml's text, exported
    sealed with PASSPHRASE: its bytes and the host key."""
    where = paths.held(tmp_path / "computer")
    record.write(where, record.first(fleet))
    key = vaultkey.make_key(paths.key_file(where))
    sealed.create(where, key)
    sealed.put(where, key, "anthropic_api_key", Secret(API_KEY))
    sealed.put(where, key, "token", Secret(TOKEN), host="pve")
    host_key = _host_key()
    sealed.keep_host_keys(where, key, VM, [host_key])
    folder = paths.fleet_dir(where)
    host = "address: 192.0.2.10\napi_port: 8006\ntoken_user: aw@pve\ntoken_id: aw\n"
    files.write(folder / "hosts" / "pve" / hosts.HOST_FILE, host)
    settings = "proxmox_node: pve\nproxmox_storage: local-lvm\nproxmox_bridge: vmbr0\n"
    files.write(folder / "hosts" / "pve" / overrides.SETTINGS, settings)
    if managed:
        files.write(folder / overrides.SETTINGS, managed)
    person = tmp_path / "person"
    (person / ".ssh").mkdir(parents=True, exist_ok=True)
    (person / ".ssh" / "known_hosts").write_text(f"192.0.2.10 {HOP_KEY}\n")
    target = tmp_path / "fleet.age"
    assert export.write(where, key, target, passphrase=Secret(PASSPHRASE), environ={"HOME": str(person)}) == ()
    return target.read_bytes(), host_key


HOP_KEY = " ".join(store.public(Secret(service._ed25519())).split()[:2])
MANAGED = "claude_code_settings:\n  theme: dark\n  env:\n    KEEP: '1'\n"


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("", {}),
        (MANAGED, {store.MANAGED: '{"env":{"KEEP":"1"},"theme":"dark"}'}),
        (f"claude_code_settings:\n  big: {'x' * store.MANAGED_MOST}\n", None),
    ],
)
def test_an_import_puts_the_fleet_s_claude_code_settings_where_the_key_holder_keeps_them_or_refuses_them(
    tmp_path: Path, text: str, kept: dict[str, str] | None
) -> None:
    """Card L59c (review 630's M2): what the key holder keeps for a deploy's grant is the export's settings.yml's
    claude_code_settings, as JSON's compact text; one its rule refuses (past MANAGED_MOST) refuses the import."""
    where = paths.held(tmp_path / "export")
    if text:
        files.write(paths.fleet_dir(where) / overrides.SETTINGS, text)
    if kept is None:
        with pytest.raises(ValueError, match="claude_code_settings in the export's settings.yml is not"):
            handover._managed(where)
    else:
        assert handover._managed(where) == kept


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("", None),
        (MANAGED, None),
        (MANAGED + "vm_user: dev\n", {"vm_user": "dev"}),
        ("vm_user: dev\n", {"vm_user": "dev"}),
    ],
)
def test_the_import_s_staged_settings_keep_none_of_the_claude_code_settings_the_key_holder_keeps(
    tmp_path: Path, text: str, left: dict[str, str] | None
) -> None:
    """Review 685's H2 (.claude/rules/control.md: the service keeps no secret but its push signing key): the staged
    settings.yml, renamed into the service's fleet folder, is written again without claude_code_settings, its other
    settings kept, and removed where it holds nothing else."""
    where = paths.held(tmp_path / "export")
    file = paths.fleet_dir(where) / overrides.SETTINGS
    if text:
        files.write(file, text)
    handover._unmanaged(where)
    assert (overrides.read(where, None, environ={}).fleet.settings if file.exists() else None) == left


def _request(data: bytes, passphrase: str | None) -> dict[str, Any]:
    return {
        "digest": hashlib.sha256(data).hexdigest(),
        "export": len(data),
        "passphrase": passphrase,
        "controller": CONTROLLER,
    }


@pytest.mark.anyio
async def test_the_controller_imports_the_export_into_its_key_holder_and_its_fleet_folder_and_never_the_vault(
    tmp_path: Path,
) -> None:
    data, host_key = _exported(tmp_path, managed=MANAGED)
    agent = _Agent(tmp_path / "keys" / "known_hosts")
    holder = Holder({}, tmp_path / "keys", agent=agent)  # type: ignore[arg-type]
    ask, calls = _asking(holder, asyncio.get_running_loop())
    stored = {"passphrase": STORE_PASSPHRASE, "machine": False, "secrets": {}}
    await asyncio.to_thread(handover.stored, stored, ask, lambda: "", str(tmp_path / "slot-key"))
    root, marks = tmp_path / "service", tmp_path / "marks"
    root.mkdir()
    marks.mkdir()

    def imported(passphrase: str | None) -> dict[str, object]:
        return handover.imported(_request(data, passphrase), data, ask, root, marks, None)

    calls.clear()
    asked = await asyncio.to_thread(imported, None)
    assert asked == {"ok": True, "asked": True, "said": handover.UNSEALED} and calls == []
    assert not (root / "fleet").exists() and not (marks / handover.FLEET_IMPORTED).exists()
    answer = await asyncio.to_thread(imported, PASSPHRASE)
    assert answer["ok"] is True and answer["imported"] is True, answer
    held = holder.store
    assert held is not None and held.get("anthropic_api_key")[0].reveal() == API_KEY
    assert held.get("token@pve")[0].reveal() == TOKEN
    assert held.get(store.MANAGED)[0].reveal() == '{"env":{"KEEP":"1"},"theme":"dark"}'
    assert f"{VM} {host_key}" in agent.known_hosts.read_text()
    fleet = paths.fleet_dir(paths.held(root))
    assert (fleet / record.FILE).is_file() and (fleet / "hosts" / "pve" / hosts.HOST_FILE).is_file()
    # test: card L66, the control VM's own record names it, with no hand-over under way (X25a's F8)
    named = record.read(paths.held(root))
    assert named is not None and (named.fleet, named.controller, named.handing_over) == (FLEET, CONTROLLER, None)
    # test: review 684's D1, the controller's own ID kept beside the fleet's folder, never in it, which jobs are handed
    assert record.own_id(paths.held(root)) == CONTROLLER and (root / record.SELF_FILE).stat().st_mode & 0o777 == 0o600
    assert not (fleet / sealed.FILE).exists() and not (root / handover.STAGING).exists()
    # test: review 685's H2, the key holder keeps claude_code_settings and the service's fleet folder none of it
    assert sorted(p.name for p in fleet.iterdir()) == sorted(["fleet.json", hopkeys.FILE, "hosts"])
    # test: review 649's M1, the export's hop key of pve is kept under pve's name, 0600, in the service's fleet folder
    assert hopkeys.read(paths.held(root), "pve") == (HOP_KEY,) and "1 host's hop keys kept." in str(answer["said"])
    assert hopkeys.path(paths.held(root)).stat().st_mode & 0o777 == 0o600
    assert (marks / handover.FLEET_IMPORTED).read_text().strip() == _request(data, None)["digest"]
    versions = held.names()
    calls.clear()
    again = await asyncio.to_thread(imported, None)
    assert again["imported"] is False and calls == [] and held.names() == versions


@pytest.mark.anyio
async def test_the_controller_imports_a_fleet_of_machines_alone_its_machines_placed(tmp_path: Path) -> None:
    """Card L71 (review 687's C1): a fleet with no host's folder, exported, is imported as one with hosts: its secret in
    the key holder's store, its machines.yml the service's, no host's folder and no hop's key."""
    where = paths.held(tmp_path / "computer")
    record.write(where, record.first(FLEET))
    key = vaultkey.make_key(paths.key_file(where))
    sealed.create(where, key)
    sealed.put(where, key, "anthropic_api_key", Secret(API_KEY))
    files.write(paths.fleet_dir(where) / machines.FILE, "pi:\n  address: 192.0.2.40\n  user: pi\n")
    target = tmp_path / "fleet.age"
    assert export.write(where, key, target, passphrase=Secret(PASSPHRASE), environ={"HOME": str(tmp_path)}) == ()
    data = target.read_bytes()
    holder = Holder({}, tmp_path / "keys", agent=_Agent(tmp_path / "keys" / "known_hosts"))  # type: ignore[arg-type]
    ask, _ = _asking(holder, asyncio.get_running_loop())
    stored = {"passphrase": STORE_PASSPHRASE, "machine": False, "secrets": {}}
    await asyncio.to_thread(handover.stored, stored, ask, lambda: "", str(tmp_path / "slot-key"))
    root, marks = tmp_path / "service", tmp_path / "marks"
    root.mkdir()
    marks.mkdir()
    answer = await asyncio.to_thread(handover.imported, _request(data, PASSPHRASE), data, ask, root, marks, None)
    assert answer["ok"] is True and answer["imported"] is True, answer
    assert holder.store is not None and holder.store.get("anthropic_api_key")[0].reveal() == API_KEY
    fleet = paths.fleet_dir(paths.held(root))
    assert sorted(p.name for p in fleet.iterdir()) == ["fleet.json", machines.FILE]
    assert [each.name for each in machines.load(paths.held(root), vms=())] == ["pi"]
    # test: card L86, a fleet with no host is said with no count of VMs or hosts, which it has none of
    assert answer["said"] == handover.imported_said(FLEET, 1, 0, 0), answer
    assert answer["said"].endswith(": its files in the service's state folder and 1 secret in the key holder's store.")


@pytest.mark.parametrize(
    ("counts", "listed"),
    [
        ((0, 0, 0), "its files in the service's state folder"),
        (
            (1, 1, 1),
            "its files in the service's state folder, 1 secret in the key holder's store, 1 VM's host keys"
            " filed for the fleet key and 1 host's hop keys kept",
        ),
        (
            (3, 2, 2),
            "its files in the service's state folder, 3 secrets in the key holder's store, 2 VMs' host keys"
            " filed for the fleet key and 2 hosts' hop keys kept",
        ),
        (
            (2, 0, 1),
            "its files in the service's state folder, 2 secrets in the key holder's store and 1 host's hop keys kept",
        ),
    ],
)
def test_the_import_s_words_leave_out_each_count_of_nought_and_say_one_singular(counts, listed) -> None:
    """Card L86: the import step's sentence names the fleet's files, then each of its secrets, VMs' host keys and
    hosts' hop keys it holds one of, by its count, singular for one; a part with nothing in it is left out."""
    assert handover.imported_said(FLEET, *counts) == f"The controller imported the fleet {FLEET}: {listed}."


@pytest.mark.anyio
async def test_an_import_stopped_part_way_is_run_again_whole_and_another_fleet_s_folder_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, _ = _exported(tmp_path, managed=MANAGED)
    holder = Holder({}, tmp_path / "keys", agent=_Agent(tmp_path / "keys" / "known_hosts"))  # type: ignore[arg-type]
    ask, calls = _asking(holder, asyncio.get_running_loop())
    stored = {"passphrase": STORE_PASSPHRASE, "machine": False, "secrets": {}}
    await asyncio.to_thread(handover.stored, stored, ask, lambda: "", str(tmp_path / "slot-key"))
    root, marks = tmp_path / "service", tmp_path / "marks"
    root.mkdir()
    marks.mkdir()

    def refusing(method: str, params: Mapping[str, str]) -> object:
        if method == "secret.put" and params["name"] == store.MANAGED:
            raise Refused("store.refused")
        return ask(method, params)

    # test: review 688's L4, an import its put of claude_code_settings ends leaves none in the staged fleet folder
    with pytest.raises(handover.Unhanded):
        await asyncio.to_thread(handover.imported, _request(data, PASSPHRASE), data, refusing, root, marks, None)
    staged = paths.fleet_dir(paths.held(root / handover.STAGING))
    assert (staged / record.FILE).is_file() and not (staged / overrides.SETTINGS).exists()
    real = handover._owned

    def stopped(folder: Path, account: str | None) -> None:
        raise OSError("stopped part way")

    monkeypatch.setattr(handover, "_owned", stopped)
    with pytest.raises(handover.Unhanded):
        await asyncio.to_thread(handover.imported, _request(data, PASSPHRASE), data, ask, root, marks, None)
    assert not (marks / handover.FLEET_IMPORTED).exists() and not (root / "fleet").exists()
    monkeypatch.setattr(handover, "_owned", real)
    answer = await asyncio.to_thread(handover.imported, _request(data, PASSPHRASE), data, ask, root, marks, None)
    assert answer["imported"] is True and (marks / handover.FLEET_IMPORTED).exists()
    other, _ = _exported(tmp_path / "other", OTHER_FLEET)
    calls.clear()
    with pytest.raises(handover.Unhanded) as refused:
        await asyncio.to_thread(handover.imported, _request(other, PASSPHRASE), other, ask, root, marks, None)
    assert str(refused.value) == handover.OTHER_FLEET.format(here=FLEET, there=OTHER_FLEET) and calls == []
    wrong = _request(data, "not the passphrase")
    (marks / handover.FLEET_IMPORTED).unlink()
    with pytest.raises(handover.Unhanded):
        await asyncio.to_thread(handover.imported, wrong, data, ask, root, marks, None)
    assert calls == []
    # test: card L66, a request naming no controller's ID is refused, nothing asked or marked
    for nameless in ({**_request(data, PASSPHRASE), "controller": "none"}, _request(data, PASSPHRASE) | {"x": 1}):
        with pytest.raises(handover.Unhanded) as refused:
            await asyncio.to_thread(handover.imported, nameless, data, ask, root, marks, None)
        assert str(refused.value) == handover.UNIMPORTED and calls == []
    # test: review 645's L3, a digest not of the bytes sent is refused, nothing asked or marked
    unlike = {**_request(data, PASSPHRASE), "digest": hashlib.sha256(other).hexdigest()}
    with pytest.raises(handover.Unhanded) as refused:
        await asyncio.to_thread(handover.imported, unlike, data, ask, root, marks, None)
    assert str(refused.value) == handover.UNIMPORTED and calls == []
    assert not (marks / handover.FLEET_IMPORTED).exists()
    # test: review 685's L2, an export whose claude_code_settings its rule refuses is refused whole, nothing put
    big, _ = _exported(tmp_path / "big", managed=f"claude_code_settings:\n  big: {'x' * store.MANAGED_MOST}\n")
    with pytest.raises(handover.Unhanded) as refused:
        await asyncio.to_thread(handover.imported, _request(big, PASSPHRASE), big, ask, root, marks, None)
    assert str(refused.value).startswith(f"{store.MANAGED} in the export's settings.yml is not") and calls == []
    assert not (marks / handover.FLEET_IMPORTED).exists()


class _Ctx:
    def __init__(self, arguments: Mapping[str, object]) -> None:
        self.arguments = dict(arguments)
        self.events: list[tuple[str, str | None, str]] = []

    def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        self.events.append((kind, machine, text))
        return len(self.events)


def _step(identity: str = VM, account: str = "aw", settings: Mapping[str, object] | None = None) -> SimpleNamespace:
    target = SimpleNamespace(identity=identity, account=account)
    given = {"vm_user": "dev"} if settings is None else settings
    return SimpleNamespace(
        job=None, target=target, machine="alpha", settings=given, env={}, password=None, become_exe="sudo"
    )


@pytest.mark.anyio
async def test_the_take_leaves_the_fleet_key_alone_on_the_machine_and_any_other_end_keeps_every_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fleet_key = ssh_keys.parsed(_host_key())
    assert fleet_key is not None
    answers: list[object] = []
    asked: list[tuple[object, str]] = []

    async def only(job: object, target: object, key: object, *, person: str, **_: object) -> object:
        asked.append((key, person))
        return answers.pop(0)

    monkeypatch.setattr(keylines, "only", only)

    async def kept(ctx: object) -> ssh_keys.Key:
        return fleet_key

    async def reached(ctx: object, identity: str) -> Any:
        return _step()

    work = take.Take(machine=reached, key=kept)
    removed = keylines.Removed((keylines.File("~/.ssh/authorized_keys", "removed", count=1),), keylines.SSHD)
    failed = keylines.Removed((keylines.File("/etc/ssh/keys/aw", "refused", why="link", count=1),), keylines.SSHD)
    ends = [removed, keylines.Unkept(), keylines.NotReached("timeout"), failed]
    answers.extend(ends)
    ctx = _Ctx({take.MACHINE: VM})
    assert await work(ctx) == "succeeded"  # type: ignore[arg-type]
    assert ctx.events == [(take.TAKEN, VM, take.SAID.format(machine="alpha", account="aw"))]
    for sentence in (take.UNKEPT.format(machine="alpha", account="aw"), "timeout", "/etc/ssh/keys/aw on alpha"):
        with pytest.raises(job_main.Refused) as refused:
            await work(_Ctx({take.MACHINE: VM}))  # type: ignore[arg-type]
        assert sentence in str(refused.value)
    assert asked == [(fleet_key, "dev")] * len(ends)

    async def elsewhere(ctx: object, identity: str) -> Any:
        return _step(OTHER_VM)

    async def unsettled(ctx: object, identity: str) -> Any:
        raise job_main.Refused("unsettled")

    for machine, sentence in ((elsewhere, take.ELSEWHERE), (unsettled, "unsettled")):
        with pytest.raises(job_main.Refused) as refused:
            await take.Take(machine=machine, key=kept)(_Ctx({take.MACHINE: VM}))  # type: ignore[arg-type]
        assert str(refused.value) == sentence
    assert len(asked) == len(ends)


@pytest.mark.anyio
async def test_a_take_where_sshd_s_word_is_not_shown_or_no_person_or_automation_account_is_named_takes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 645: a take whose files sshd did not say, or whose sshd names an AuthorizedKeysCommand, is refused (M2,
    probe P2), as is one whose settings name no vm_user (L1, P3); one the fleet reaches as vm_user's own account
    ends settled as kept, saying so (take.UNACCOUNTED, M1), nothing asked of the machine's lines."""
    fleet_key = ssh_keys.parsed(_host_key())
    assert fleet_key is not None
    file = (keylines.File("~/.ssh/authorized_keys", "removed", count=1),)
    answers: list[object] = [
        keylines.Removed(file, keylines.DEFAULTED),
        keylines.Removed(file, keylines.SSHD, True),
        keylines.Unproven(keylines.DEFAULTED),
    ]
    asked: list[object] = []

    async def only(job: object, target: object, key: object, *, person: str, **_: object) -> object:
        asked.append(person)
        return answers.pop(0)

    async def kept(ctx: object) -> ssh_keys.Key:
        return fleet_key

    monkeypatch.setattr(keylines, "only", only)
    for said in ("did not say which files", "AuthorizedKeysCommand", "did not say which files"):
        ctx = _Ctx({take.MACHINE: VM})
        with pytest.raises(job_main.Refused, match=said) as refused:
            await take.Take(machine=lambda ctx, identity: _reached(_step()), key=kept)(ctx)  # type: ignore[arg-type]
        assert "the person's key stays" in str(refused.value) and ctx.events == []
    assert asked == ["dev"] * 3
    nameless = take.Take(machine=lambda ctx, identity: _reached(_step(settings={})), key=kept)
    with pytest.raises(job_main.Refused, match="no vm_user"):
        await nameless(_Ctx({take.MACHINE: VM}))  # type: ignore[arg-type]
    ctx = _Ctx({take.MACHINE: VM})
    own = take.Take(machine=lambda ctx, identity: _reached(_step(account="dev")), key=kept)
    assert await own(ctx) == "succeeded"  # type: ignore[arg-type]
    assert ctx.events == [(take.UNACCOUNTED, VM, take.UNACCOUNTED_SAID.format(machine="alpha", account="dev"))]
    assert len(asked) == 3


async def _reached(step: SimpleNamespace) -> SimpleNamespace:
    return step


def test_a_take_names_one_vm_s_identity_and_its_place_and_locks_that_vm() -> None:
    place = {"host": "lab", "name": "alpha"}
    assert take.grant(names.TAKE_MACHINE, {take.MACHINE: VM, take.PLACE: place}) == (names.TAKE_MACHINE, VM)
    assert take.grant(names.MINT_GITHUB, {"machine": VM}) is None
    # test: review 685's L3, held as a deploy naming it holds it, its name taken as a run takes it
    locks = dict(take.PLAN.locks({take.MACHINE: VM, take.PLACE: {"host": "lab", "name": "Al_pha"}}))
    assert locks == {"vms:lab": take.jobs.Mode.SHARED, "vm:lab/al-pha": take.jobs.Mode.EXCLUSIVE}
    for wrong in ({}, {take.MACHINE: "f" * 40}, {take.MACHINE: VM, "other": 1}):
        with pytest.raises(job_main.Refused):
            take.asked(wrong)


def _computer(tmp_path: Path, export_head: bytes | None = b"age-encryption.org/v1\n-> scrypt salt 18\n") -> Any:
    """A computer's fleet with a vault and its key, its client folder's bootstrap record handing VM and OTHER_VM,
    and the export it kept, whose head is export_head (none where None)."""
    where = paths.held(tmp_path / "computer")
    record.write(where, record.first(FLEET))
    key = vaultkey.make_key(paths.key_file(where))
    sealed.create(where, key)
    folder = state.folder(where)
    folder.mkdir(parents=True)
    kept: dict[str, object] = {"format": 1, "vmid": 100, "tpm": False, "mark": "m1", "handed": [VM, OTHER_VM, "pi"]}
    kept["imported"], kept["imported_vault"] = "0" * 64, sealed.digest(where)
    kept["handed_names"] = {VM: "alpha", OTHER_VM: "two\nlines"}
    kept |= dict.fromkeys(("host", "node", "name", "address", "gateway", "nameserver"), "x")
    if export_head is not None:
        (tmp_path / "fleet.age").write_bytes(export_head + b"rest")
        kept["export"] = str(tmp_path / "fleet.age")
    (folder / "bootstrap.json").write_text(json.dumps(kept))
    return where, state.Controller(CONTROLLER, "aw-control", "computer1", folder)


def test_each_vm_is_taken_in_turn_a_failed_one_keeps_the_person_s_key_and_the_vault_stays_until_the_last(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    where, controller = _computer(tmp_path)
    took = [taken.TOOK_END] * 2
    proofs: dict[str, list[str | taken.Settled]] = {VM: [*took, taken.TOOK_END], OTHER_VM: ["UNSETTLED", *took]}
    started: list[str] = []

    def one(controller: object, control_dir: object, machine: str, connect: object, err: object) -> object:
        started.append(machine)
        return proofs[machine].pop(0)

    monkeypatch.setattr(taken, "_one", one)
    err = io.StringIO()
    every, lines = taken.take(controller, tmp_path, where, {}, err=err)
    assert not every and started == [VM, OTHER_VM]
    # test: card L67 (X25a's F5), each VM named beside its identity where its name was kept of one line
    assert lines[:2] == [
        taken.TOOK.format(machine=f"alpha ({VM})"),
        taken.UNTAKEN.format(machine=OTHER_VM, why="UNSETTLED"),
    ]
    assert err.getvalue().splitlines()[0] == taken.TAKING.format(machine=f"alpha ({VM})")
    assert "control take" in lines[-1] and sealed.path(where).exists() and paths.key_file(where).exists()
    assert json.loads((controller.folder / "bootstrap.json").read_text())["taken"] == [VM]
    every, lines = taken.take(controller, tmp_path, where, {}, err=err)
    assert every and started == [VM, OTHER_VM, VM, OTHER_VM]
    assert lines[0] == taken.STILL.format(machine=f"alpha ({VM})")
    assert lines[-1] == taken.UNVAULTED.format(vault=sealed.path(where)) + taken.KEY_GONE.format(
        key=paths.key_file(where)
    )
    # test: L43's prep (L19c), the key's clause has its own verb
    tail = f"and its vault key {paths.key_file(where)} is gone too, since it opens nothing kept here."
    assert lines[-1].endswith(tail), lines[-1]
    assert not sealed.path(where).exists() and not paths.key_file(where).exists()
    every, lines = taken.take(controller, tmp_path, where, {}, err=err)
    assert every and started == [VM, OTHER_VM, VM, OTHER_VM, VM, OTHER_VM]


@pytest.mark.parametrize("ending", ["let_in", "unreached"])
def test_a_vm_recorded_taken_whose_automation_account_lets_the_person_s_key_in_again_is_taken_again_and_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    """Card L19c, found live at L43's sitting: the take said every VM answers to the fleet key alone while one
    recorded taken let the person's key in again (an older configure put it back): the take trusted its own record.
    Each VM recorded taken is taken again first; one whose run took a line out is named, never said clean, and one
    whose proof fails is said unproven, the vault kept and the exit failed."""
    from claude_vm.control.client import follow, remote

    where, controller = _computer(tmp_path)
    kept = json.loads((controller.folder / "bootstrap.json").read_text())
    (controller.folder / "bootstrap.json").write_text(json.dumps({**kept, "taken": [VM, OTHER_VM]}))
    let_in = {VM: 1, OTHER_VM: 0}
    asked: list[str] = []

    class Session(_Session):
        def call(self, method: str, params: Mapping[str, object]) -> object:
            return {"taken": True}

    def start(method: str, params: Mapping[str, str], *given: object) -> tuple[str, Session, None]:
        asked.append(params["machine"])
        return params["machine"], Session(), None

    def followed(job: str, draw: Any, *given: object, **named: object) -> object:
        if ending == "unreached" and job == VM:
            draw({"kind": "end", "text": "Refused: alpha's key lines were not read or changed (timeout)"})
            return SimpleNamespace(stopped=False, state="failed", skewed="", lost="")
        draw({"kind": take.TAKEN, "machine": job, "data": {"account": "aw", take.REMOVED: let_in[job]}})
        return SimpleNamespace(stopped=False, state="succeeded")

    monkeypatch.setattr(remote, "_start", start)
    monkeypatch.setattr(follow, "follow", followed)
    err = io.StringIO()
    every, lines = taken.take(controller, tmp_path, where, {}, connect=lambda *given: Session(), err=err)
    assert asked == [VM, OTHER_VM] and taken.PROVING.format(machine=f"alpha ({VM})") in err.getvalue()
    assert lines[1] == taken.STILL.format(machine=OTHER_VM), lines
    if ending == "let_in":
        assert every and lines[0] == taken.RETAKEN.format(machine=f"alpha ({VM})"), lines
        assert lines[-1].startswith("Every VM the hand-over handed answers to the fleet key alone")
        return
    why = "alpha's key lines were not read or changed (timeout)"
    assert not every and lines[0] == taken.UNPROVEN.format(machine=f"alpha ({VM})", why=why), lines
    assert "control take" in lines[-1] and sealed.path(where).exists()


@pytest.mark.anyio
async def test_a_take_says_how_many_key_lines_it_took_out_beside_the_fleet_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Card L19c: the take's event names the lines it took out, so a VM taken again that had let a key in again is
    told from one that had not (client/taken.py's RETOOK)."""
    fleet_key, File = ssh_keys.parsed(_host_key()), keylines.File
    assert fleet_key is not None
    files = [
        (File("~/.ssh/authorized_keys", "removed", count=2), File("/etc/ssh/keys/aw", "removed", count=1)),
        (File("~/.ssh/authorized_keys", "unchanged"), File("/etc/ssh/keys/aw", "absent")),
    ]
    answers = [keylines.Removed(each, keylines.SSHD) for each in files]

    async def only(job: object, target: object, key: object, **_: object) -> object:
        return answers.pop(0)

    async def kept(ctx: object) -> ssh_keys.Key:
        return fleet_key

    async def reached(ctx: object, identity: str) -> Any:
        return _step()

    class Ctx(_Ctx):
        def __init__(self, arguments: Mapping[str, object]) -> None:
            super().__init__(arguments)
            self.data: list[tuple[str, dict[str, object]]] = []

        def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
            self.data.append((kind, dict(data)))
            return super().emit(kind, machine, text)

    monkeypatch.setattr(keylines, "only", only)
    told = []
    for _ in files:
        ctx = Ctx({take.MACHINE: VM})
        assert await take.Take(machine=reached, key=kept)(ctx) == "succeeded"  # type: ignore[arg-type]
        told.append(ctx.data)
    assert told == [[(take.TAKEN, {"account": "aw", take.REMOVED: count})] for count in (3, 0)]


def test_the_vault_key_stays_where_the_export_kept_may_be_opened_by_it_or_none_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(taken, "_one", lambda *given: taken.TOOK_END)
    for name, head, why in (
        ("keyed", b"age-encryption.org/v1\n-> X25519 abc\n", taken.EXPORT_KEYED),
        ("unkept", None, taken.UNEXPORTED),
    ):
        where, controller = _computer(tmp_path / name, head)
        every, lines = taken.take(controller, tmp_path, where, {}, err=io.StringIO())
        assert every and not sealed.path(where).exists() and paths.key_file(where).exists()
        assert why.split("{")[0] in lines[-1]


def test_one_mode_for_a_fleet_at_a_time_by_the_mark() -> None:
    computer = record.first(FLEET)
    assert mark.may_change(mark.Mark(FLEET, mark.NONE), computer) is None
    refused = mark.may_change(mark.Mark(FLEET, CONTROLLER), computer)
    assert refused is not None and CONTROLLER in refused


def test_nothing_is_taken_before_the_controller_imported_the_export_and_take_is_the_handing_computer_s_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from claude_vm.control.client import control
    from claude_vm.control.client.taken import UNIMPORTED

    where, controller = _computer(tmp_path)
    record_file = controller.folder / "bootstrap.json"
    kept = json.loads(record_file.read_text())
    record_file.write_text(json.dumps({key: value for key, value in kept.items() if key != "imported"}))
    monkeypatch.setattr(taken, "_one", lambda *given: pytest.fail("a VM was taken before the import"))
    every, lines = taken.take(controller, tmp_path, where, {}, err=io.StringIO())
    assert not every and len(lines) == 1 and lines[0].startswith(UNIMPORTED.split("{")[0])
    assert "control run again imports it" not in lines[0]
    assert sealed.path(where).exists() and paths.key_file(where).exists()
    err = io.StringIO()
    said = control.asked(controller, tmp_path, {control.WORD: control.TAKE}, out=io.StringIO(), err=err)
    assert said == control.EXITS["refused"]
    assert err.getvalue().strip() == control.TAKE_HERE.format(controller=CONTROLLER)


def test_the_vault_key_goes_only_from_the_home_s_own_place_and_control_take_runs_at_the_computer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from claude_vm.control.client import remote

    where, controller = _computer(tmp_path)
    elsewhere = tmp_path / "keys" / "vault-key-apart"
    elsewhere.parent.mkdir()
    elsewhere.write_text(paths.key_file(where).read_text())
    elsewhere.chmod(0o600)
    assert vaultkey.taken_out(where, None, ["cat", str(elsewhere)], environ={}) is False
    assert vaultkey.taken_out(where, str(elsewhere), [], environ={}) is False
    assert vaultkey.taken_out(where, str(paths.key_file(where)), [], environ={}) is False
    # test: review 645's L4, a vault_key_file naming the home's own place keeps the key at the take's end too
    paths.client_file(where).write_text(f"vault_key_file: {paths.key_file(where)}\n")
    monkeypatch.setattr(taken, "_one", lambda *given: taken.TOOK_END)
    every, lines = taken.take(controller, tmp_path, where, {}, err=io.StringIO())
    assert every and lines[-1].endswith(taken.KEY_KEPT.format(key=paths.key_file(where), why=taken.KEY_SET))
    assert not sealed.path(where).exists() and paths.key_file(where).exists()
    paths.client_file(where).unlink()
    assert paths.key_file(where).exists() and elsewhere.exists()
    for _ in range(2):  # gone already, it is as good as taken out
        assert vaultkey.taken_out(where, None, [], environ={}) is True and not paths.key_file(where).exists()
    words: list[tuple[object, ...]] = []
    monkeypatch.setattr(state, "switch", lambda *given: controller)
    monkeypatch.setattr(taken, "word", lambda *given: words.append(given) or 0)
    verb, kept = (
        SimpleNamespace(name=remote.CONTROL, words=None),
        SimpleNamespace(controller=CONTROLLER, handing_over=None),
    )
    assert remote.client(where, kept, verb, None, {"word": "take"}, environ={}) == 0  # type: ignore[arg-type]
    assert [given[0] for given in words] == [controller] and words[0][2] is where


class _Jobs:
    """The service's jobs, stood in: each job's events and state, followed whole."""

    def __init__(self, said: Mapping[str, tuple[list[Mapping[str, object]], str]]) -> None:
        self.said = said

    async def follow(self, job: str) -> Any:
        for event in self.said[job][0]:
            yield SimpleNamespace(event=event)

    async def state(self, job: str) -> str:
        return self.said[job][1]


@pytest.mark.anyio
async def test_the_service_keeps_each_take_in_the_fleet_s_folder_and_refuses_one_the_fleet_holds_no_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 645's M3 and M5: a take that said so and succeeded is kept in the controller's fleet folder by the service
    (fleet/taken.py), never one that failed or settled unaccounted; a machine every landed read lists no more is
    refused take.GONE, nothing started, and one a read has not landed is started. Card L43's finding 32: a take run
    again with no other operation, refused UNPLACED, makes the status read due itself (once a machine each
    UNPLACED_READ_EVERY by the scheduler's clock), its read lands and every VM is taken."""
    from claude_vm.control.service import api, opened
    from claude_vm.control.service import main as service_main
    from claude_vm.fleet import taken as fleet_taken

    where = paths.held(tmp_path / "controller")
    paths.fleet_dir(where).mkdir(parents=True)
    fleet = opened.Opened(where, None, None)  # type: ignore[arg-type]
    fleet.held = {"lab": (opened.Found("lab", "alpha", VM, 100, "running", "192.0.2.5"),)}
    hosts = ["lab"]
    fleet._hosts = lambda: tuple(hosts)  # type: ignore[method-assign]
    third = VM.replace("0123abcd", "89abcdef")
    took, settled = {"kind": take.TAKEN, "machine": third}, {"kind": take.UNACCOUNTED, "machine": third}
    said = {"j1": ([took], "failed"), "j2": ([settled], "succeeded"), "j3": ([{**took, "machine": VM}], "succeeded")}
    started: list[str] = []

    async def start(given: Mapping[str, object], caller: object) -> object:
        started.append(str(given["machine"]))
        return {"id": f"j{len(started)}"}

    watching: set[asyncio.Task[None]] = set()
    operation = api.Operation(names.TAKE_MACHINE, None, start)  # type: ignore[arg-type]
    clocked = _Clocked(lambda: None)
    taking = service_main._taking(operation, _Jobs(said), fleet, watching, clocked)  # type: ignore[arg-type]
    with pytest.raises(api.Refused) as refused:
        await taking.handler({"machine": OTHER_VM}, None)  # type: ignore[arg-type]
    assert refused.value.code == take.GONE and take.GONE in taking.refusals and started == []
    hosts.append("far")
    for machine in (third, third, VM):
        await taking.handler({"machine": machine}, None)  # type: ignore[arg-type]
        await asyncio.gather(*watching)
    assert started == [third, third, VM] and fleet.holds(OTHER_VM) is None and fleet.holds(VM) is True
    assert fleet_taken.read(where) == {VM} and fleet_taken.path(where).stat().st_mode & 0o777 == 0o600
    # test: review 649's L3, the computer reads each take back before it records it
    read = service_main._taken_read(fleet)  # type: ignore[arg-type]
    answers = [await read.handler({"machine": machine}, None) for machine in (VM, third)]  # type: ignore[arg-type]
    assert answers == [{"taken": True}, {"taken": False}] and read.method == api.TAKEN
    await _taken_once_read(tmp_path, monkeypatch, fleet, watching)


class _Clocked:
    """The service's scheduler, stood in: its clock, and each row made due, which lands the read (lands)."""

    def __init__(self, lands: Callable[[], None]) -> None:
        self.now, self.made, self.lands = 1000, list[tuple[str, int]](), lands

    def clock(self) -> int:
        return self.now

    async def due(self, name: str, at: int) -> bool:
        self.made.append((name, at))
        self.lands()
        return True


async def _taken_once_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fleet: Any, watching: set[Any]) -> None:
    from claude_vm.control.client import follow, remote, transport
    from claude_vm.control.job import status_read
    from claude_vm.control.service import api
    from claude_vm.control.service import main as service_main

    placed: dict[str, dict[str, object]] = {}
    clocked = _Clocked(lambda: placed.update(dict.fromkeys((VM, OTHER_VM), {"address": "192.0.2.5"})))
    said = {f"u{at}": ([{"kind": take.TAKEN, "machine": each}], "succeeded") for at, each in ((1, VM), (2, OTHER_VM))}
    started: list[str] = []

    async def start(given: Mapping[str, object], caller: object) -> object:
        started.append(str(given["machine"]))
        return {"id": f"u{len(started)}"}

    started_by = api.Operation(names.TAKE_MACHINE, None, start)  # type: ignore[arg-type]
    operation = service_main._placing(started_by, placed.get)
    taking = service_main._taking(operation, _Jobs(said), fleet, watching, clocked)  # type: ignore[arg-type]
    loop = asyncio.get_running_loop()

    class Session(_Session):
        def call(self, method: str, params: Mapping[str, object]) -> object:
            return {"taken": True}

    def bridged(method: str, params: Mapping[str, object], *given: object) -> object:
        try:
            asked = taking.handler(dict(params), None)  # type: ignore[arg-type]
            answer = asyncio.run_coroutine_threadsafe(asked, loop).result(5)
        except api.Refused as refused:
            raise transport.Answered(
                refused.code, "no status read that landed gave this machine an address", {}
            ) from None
        return answer["id"], Session(), None

    monkeypatch.setattr(remote, "_start", bridged)
    monkeypatch.setattr(follow, "follow", lambda *given, **named: SimpleNamespace(stopped=False, state="succeeded"))
    monkeypatch.setattr(taken, "PLACED_EVERY", 0.0)
    monkeypatch.setattr(taken, "PLACED_MOST", 1.0)
    where, controller = _computer(tmp_path / "again")
    every, _ = await asyncio.to_thread(
        taken.take, controller, tmp_path, where, {}, err=io.StringIO(), connect=lambda *given: Session()
    )
    await asyncio.gather(*watching)
    assert every and started == [VM, OTHER_VM] and clocked.made == [(status_read.ROW, 1000)]
    placed.clear()
    for now, made in ((1000 + service_main.UNPLACED_READ_EVERY - 1, 1), (1000 + service_main.UNPLACED_READ_EVERY, 2)):
        clocked.now, clocked.lands = now, lambda: None
        with pytest.raises(api.Refused):
            await taking.handler({"machine": VM}, None)  # type: ignore[arg-type]
        assert len(clocked.made) == made


def test_with_no_vm_handed_the_take_names_none_and_the_machines_left_by_their_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L86: a hand-over that handed no VM (a fleet with no Proxmox host) says the vault kept or gone naming no VM,
    and the adopted machines the record still hands over singular for one, plural for two."""
    from claude_vm.control import bootstrap
    from claude_vm.schema import printer

    monkeypatch.setattr(taken, "_one", lambda *given: taken.TOOK_END)

    def computer(at: Path, left: tuple[str, ...]) -> tuple[Any, Any]:
        where, controller = _computer(at)
        kept = json.loads((controller.folder / "bootstrap.json").read_text())
        (controller.folder / "bootstrap.json").write_text(json.dumps({**kept, "handed": []}))
        bootstrap._marked(where, CONTROLLER, True, left)
        return where, controller

    for left, sentence in ((("on-b",), taken.LEFT_TO_HAND_ONE), (("on-b", "on-c"), taken.LEFT_TO_HAND)):
        where, controller = computer(tmp_path / str(len(left)), left)
        every, lines = taken.take(controller, tmp_path, where, {}, err=io.StringIO())
        filled = {"names": ", ".join(left), "vault": sealed.path(where), "control": taken.Line("control", {})}
        assert every and lines == [printer.said(sentence, filled)], lines
    where, controller = computer(tmp_path / "gone", ())
    every, lines = taken.take(controller, tmp_path, where, {}, err=io.StringIO())
    assert every and lines[-1].startswith(taken.UNVAULTED_ALONE.format(vault=sealed.path(where))), lines
    where, controller = computer(tmp_path / "changed", ())
    key = vaultkey.open(where, key_file=None, key_command=[], environ={}, terminal=False)
    sealed.put(where, key, "token", Secret(TOKEN), host="pve")
    every, lines = taken.take(controller, tmp_path, where, {}, err=io.StringIO())
    assert every and lines == [taken.VAULT_CHANGED_ALONE.format(vault=sealed.path(where))], lines


def test_a_vault_changed_since_the_export_the_controller_imported_stays_and_so_does_a_key_an_export_is_sealed_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 645's H1 (probe P1): a secret set after the export the controller imported keeps the vault and its key
    whatever every VM's take said; M6: a key an export was sealed to (fleet/export.py's keyed) stays, the line saying
    why."""
    monkeypatch.setattr(taken, "_one", lambda *given: taken.TOOK_END)
    where, controller = _computer(tmp_path / "changed")
    key = vaultkey.open(where, key_file=None, key_command=[], environ={}, terminal=False)
    sealed.put(where, key, "token", Secret(TOKEN), host="pve")
    every, lines = taken.take(controller, tmp_path, where, {}, err=io.StringIO())
    assert every and lines[-1] == taken.VAULT_CHANGED.format(vault=sealed.path(where))
    assert sealed.path(where).exists() and paths.key_file(where).exists()
    where, controller = _computer(tmp_path / "keyed")
    export.keyed(where)
    every, lines = taken.take(controller, tmp_path, where, {}, err=io.StringIO())
    assert every and not sealed.path(where).exists() and paths.key_file(where).exists()
    assert lines[-1].endswith(taken.KEY_KEPT.format(key=paths.key_file(where), why=taken.KEYED_EXPORT))


def test_a_vm_gone_from_the_fleet_drops_out_and_one_reached_as_vm_user_s_account_is_settled_as_kept_for_good(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 645's M5: a VM the controller's fleet holds no more is left out, kept so, and the vault goes once every
    other is taken; M1: one reached as vm_user's own account ends settled as kept, never asked again, the vault and the
    person's key staying and every run saying the same, naming vm_automation_user."""
    ends = {VM: taken.TOOK_END, OTHER_VM: taken.GONE}

    def one(controller: object, folder: object, machine: str, *given: object) -> taken.Settled:
        return ends[machine]

    def again(controller: object, folder: object, machine: str, *given: object) -> taken.Settled:
        return ends[machine] if machine == VM else pytest.fail("a settled VM was asked again")

    monkeypatch.setattr(taken, "_one", one)
    where, controller = _computer(tmp_path / "gone")
    every, lines = taken.take(controller, tmp_path, where, {}, err=io.StringIO())
    assert every and lines[1] == taken.GONE_SAID.format(machine=OTHER_VM) and not sealed.path(where).exists()
    assert json.loads((controller.folder / "bootstrap.json").read_text())["gone"] == [OTHER_VM]
    # test: card L19c (L43's fourth round), the VM taken is taken again, the VM gone never asked again
    monkeypatch.setattr(taken, "_one", again)
    assert taken.take(controller, tmp_path, where, {}, err=io.StringIO())[0]
    ends[OTHER_VM] = taken.UNACCOUNTED
    monkeypatch.setattr(taken, "_one", one)
    where, controller = _computer(tmp_path / "unaccounted")
    said = []
    for _ in range(2):
        said.append(taken.take(controller, tmp_path, where, {}, err=io.StringIO()))
        monkeypatch.setattr(taken, "_one", again)
    kept = taken.UNACCOUNTED_KEPT.format(count=1)
    assert said[0][0] and said[0][1][1:] == [taken.UNACCOUNTED_SAID.format(machine=OTHER_VM), kept]
    still = taken.STILL.format(machine=f"alpha ({VM})")
    assert said[1] == (True, [still, taken.UNACCOUNTED_SAID.format(machine=OTHER_VM), kept])
    assert "vm_automation_user" in kept
    assert sealed.path(where).exists() and paths.key_file(where).exists()


class _Session:
    def close(self) -> None:
        pass


def test_a_hand_over_whose_first_status_read_lands_after_its_takes_are_asked_still_takes_every_vm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L43's third round (the sitting's step 6, L19c): the controller refuses a take while no status read that
    landed gave the VM an address (signins.UNPLACED), as its first read, started at the import, may land after the
    hand-over's last step asks the takes; the take waits for it (said once, PLACED_MOST at most) and every VM is taken.
    Past PLACED_MOST the refusal is the VM's line, as before, and any other refusal is never waited on."""
    from claude_vm.control.client import follow, remote, transport
    from claude_vm.control.service.signins import UNPLACED

    starts: list[object] = []

    class Session(_Session):
        def call(self, method: str, params: Mapping[str, object]) -> object:
            return {"taken": True}

    def start(*given: object) -> object:
        answer = starts.pop(0) if starts else ("j", Session(), None)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def followed(job: str, draw: Any, *given: object, **named: object) -> object:
        return SimpleNamespace(stopped=False, state="succeeded")

    unplaced = transport.Answered(UNPLACED, "no status read that landed gave this machine an address", {})
    monkeypatch.setattr(remote, "_start", start)
    monkeypatch.setattr(follow, "follow", followed)
    monkeypatch.setattr(taken, "PLACED_EVERY", 0.0)
    monkeypatch.setattr(taken, "KEPT_EVERY", 0.0)
    where, controller = _computer(tmp_path / "late")
    starts[:] = [unplaced, unplaced, unplaced]
    err = io.StringIO()
    every, lines = taken.take(controller, tmp_path, where, {}, err=err, connect=lambda *given: Session())
    assert every and lines[:2] == [taken.TOOK.format(machine=f"alpha ({VM})"), taken.TOOK.format(machine=OTHER_VM)]
    assert err.getvalue().count(taken.PLACED_WAIT.format(most=round(taken.PLACED_MOST))) == 1, err.getvalue()
    for refused, most in ((transport.Answered("job.unknown", "no such job", {}), taken.PLACED_MOST), (unplaced, 0.0)):
        monkeypatch.setattr(taken, "PLACED_MOST", most)
        starts[:] = [refused]
        ended = taken._one(controller, tmp_path, VM, lambda *given: Session(), io.StringIO())
        assert ended == f"the controller refused {names.TAKE_MACHINE}: {refused.message}" and not starts


def test_a_take_refused_skewed_or_gone_is_said_as_a_line_never_a_traceback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review 645's M4: a release skew at the start, and a refusal at the start or in the follow, end the VM's take
    with a line; the controller's take.GONE settles it as gone (M5); a job that said take.UNACCOUNTED, unaccounted.
    Formal #3's finding 3: one refused under a retire's hold names the command that lifts it."""
    from claude_vm.control.client import follow, remote, transport
    from claude_vm.control.service import api

    starts: list[object] = [
        transport.Skewed("error: the controller runs another schema"),
        transport.Answered(take.GONE, "gone", {}),
        ("j1", _Session(), None),
        ("j2", _Session(), None),
        transport.Answered(api.HELD, "held", {}),
    ]

    def start(*given: object) -> object:
        answer = starts.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def followed(job: str, draw: Any, *given: object, **named: object) -> object:
        if job == "j1":
            raise transport.Answered("job.unknown", "no such job", {})
        draw({"kind": take.UNACCOUNTED, "machine": VM})
        return SimpleNamespace(stopped=False, state="succeeded")

    monkeypatch.setattr(remote, "_start", start)
    monkeypatch.setattr(follow, "follow", followed)
    controller = state.Controller(CONTROLLER, "aw-control", "computer1", Path("/nonexistent"))
    nowhere = Path("/nonexistent")
    ends = [taken._one(controller, nowhere, VM, lambda *given: _Session(), io.StringIO()) for _ in range(5)]
    refused = f"the controller refused {names.TAKE_MACHINE}: no such job"
    assert ends[:4] == ["the controller runs another schema", taken.GONE, refused, taken.UNACCOUNTED]
    lines = (retire.GIVE_UP_LINE, retire.LIFT_LINE, retire.REKEY_LINE, taken.TAKE_LINE)
    assert all(printer.said("{c}", {"c": line}) in str(ends[4]) for line in lines), ends[4]


def test_a_take_is_recorded_only_once_the_controller_s_list_of_the_vms_taken_holds_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 649's L3: a take that succeeded settles TOOK_END only once the controller's taken holds the VM, read
    back (api.TAKEN), so a service restarted before it kept the VM leaves the take to be asked again."""
    from claude_vm.control.client import follow, remote
    from claude_vm.control.service import api

    answers: list[object] = [{"taken": False}, {"taken": True}]
    asked: list[tuple[str, object]] = []

    class Session(_Session):
        def call(self, method: str, params: Mapping[str, object]) -> object:
            asked.append((method, dict(params)))
            return answers.pop(0) if answers else {"taken": False}

    def followed(job: str, draw: Any, *given: object, **named: object) -> object:
        draw({"kind": take.TAKEN, "machine": VM})
        return SimpleNamespace(stopped=False, state="succeeded")

    monkeypatch.setattr(remote, "_start", lambda *given: ("j1", Session(), None))
    monkeypatch.setattr(follow, "follow", followed)
    monkeypatch.setattr(taken, "KEPT_EVERY", 0.0)
    controller = state.Controller(CONTROLLER, "aw-control", "computer1", Path("/nonexistent"))
    assert taken._one(controller, Path("/nonexistent"), VM, lambda *given: Session(), io.StringIO()) == taken.TOOK_END
    assert asked == [(api.TAKEN, {"machine": VM})] * 2
    assert taken._one(controller, Path("/nonexistent"), VM, lambda *given: Session(), io.StringIO()) == taken.UNKEPT
    assert len(asked) == 2 + taken.KEPT_TRIES


def test_the_export_kept_is_written_again_where_it_is_missing_or_of_another_vault_or_hosts_and_a_keyed_one_kept(
    tmp_path: Path,
) -> None:
    """Review 645's H1 and L2: the last step writes the export again where the one kept is not there, or is of a
    vault or hosts other than the fleet's now (bootstrap._export_stale), never where it holds no vault; M6: init
    --export --recipient keeps that an export was sealed to the vault key (fleet/export.py's keyed) in the bootstrap's
    record, the same file control reads, in a record of that alone where none is yet, which a record made later
    carries."""
    from claude_vm.control import bootstrap

    where, controller = _computer(tmp_path)
    folder = controller.folder
    hosts = [{"name": "pve", "at": "x"}]
    said = {**json.loads((folder / "bootstrap.json").read_text()), "hosts": hosts}
    (folder / "bootstrap.json").write_text(json.dumps(said))
    assert bootstrap._export_stale(where, said) == bootstrap.EXPORT_VAULT_CHANGED
    said = bootstrap._export_kept(folder, sealed.digest(where)) or {}
    assert said["export_hosts"] == hosts and bootstrap._export_stale(where, said) == ""
    assert bootstrap._export_stale(where, {**said, "hosts": [*hosts, {"name": "two", "at": "y"}]}) == (
        bootstrap.EXPORT_HOSTS_CHANGED
    )
    # test: review 663's M7, an export of machines.yml before it changed is written again, the controller's copy with it
    listed = paths.fleet_dir(where) / machines.FILE
    listed.write_text("pi:\n  address: 192.0.2.40\n  user: me\n")
    assert bootstrap._export_stale(where, said) == bootstrap.EXPORT_MACHINES_CHANGED
    said = bootstrap._export_kept(folder, sealed.digest(where), bootstrap._listed_digest(where)) or {}
    assert bootstrap._export_stale(where, said) == ""
    listed.unlink()
    (tmp_path / "fleet.age").unlink()
    assert bootstrap._export_stale(where, said) == bootstrap.EXPORT_MISSING
    vault = sealed.path(where).read_bytes()
    sealed.path(where).unlink()
    assert bootstrap._export_stale(where, said) == ""
    sealed.path(where).write_bytes(vault)
    assert paths.bootstrap_record(where) == folder / bootstrap.RECORD and export.KEYED == bootstrap.KEYED
    export.keyed(where)
    assert (bootstrap.recorded(folder) or {})[bootstrap.KEYED] is True
    unrecorded = paths.held(tmp_path / "unrecorded")
    export.keyed(unrecorded)
    folder = state.folder(unrecorded)
    assert bootstrap.recorded(folder) is None and bootstrap._keyed_alone(folder)
    named = ("aw-control", "192.0.2.20/24", "192.0.2.1", "192.0.2.1")
    plan = bootstrap.Plan("pve", "pve", 9000, "pool", "local-lvm", "scsi0", *named, True)
    assert bootstrap._record(folder, plan, 100)[bootstrap.KEYED] is True
    assert (bootstrap.recorded(folder) or {})[bootstrap.KEYED] is True
    # test: review 649's L2, a record given up keeps its mark alone, and one with no mark goes whole
    assert str(bootstrap._given_up(folder, "given up")) == "given up" and bootstrap._keyed_alone(folder)
    assert bootstrap._record(folder, plan, 100)[bootstrap.KEYED] is True
    (folder / bootstrap.RECORD).write_text(json.dumps({"vmid": 100}))
    bootstrap._given_up(folder, "given up")
    assert not (folder / bootstrap.RECORD).exists()


def test_an_import_done_of_the_vault_and_hosts_as_they_are_is_not_written_or_imported_again(tmp_path: Path) -> None:
    """Review 649's L4: where the controller imported an export of this vault as it is now (or the take's end removed
    it), of the hosts the record holds and of machines.yml as it is (review 663's M7), the last step answers at once
    (bootstrap._imported_now)."""
    from claude_vm.control import bootstrap

    where, _controller = _computer(tmp_path)
    hosts = [{"name": "pve", "at": "x"}]
    vault = sealed.digest(where)
    said = {"imported": "d" * 64, "imported_vault": vault, "hosts": hosts, "export_hosts": hosts}
    assert bootstrap._imported_now(where, said)
    assert not bootstrap._imported_now(where, {**said, "imported_vault": "e" * 64})
    assert not bootstrap._imported_now(where, {**said, "hosts": [*hosts, {"name": "two", "at": "y"}]})
    assert not bootstrap._imported_now(where, {key: value for key, value in said.items() if key != "imported"})
    assert not bootstrap._imported_now(where, {**said, "imported_vault": ""})
    listed = paths.fleet_dir(where) / machines.FILE
    listed.write_text("pi:\n  address: 192.0.2.40\n  user: me\n")
    assert not bootstrap._imported_now(where, said)
    assert bootstrap._imported_now(where, {**said, "imported_machines": bootstrap._listed_digest(where)})
    listed.unlink()
    sealed.path(where).unlink()
    assert bootstrap._imported_now(where, said)
