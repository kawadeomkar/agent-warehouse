"""The retire's controller acts at the held controller and their adapter at the computer (card L68b;
docs/architecture/engine/11-control.md §16.11), in this process:
- retire.keyed's work (job/keyed.py): the VM read by a changing read, its cloud-init keys the person's with the fleet
  key's line out by its key; where it runs each of the person's keys put on its fleet key's account, where it is stopped
  none, said so; a VM of no listed key, read elsewhere, a write or a put that fails each refused;
- at the computer (client/bridged.py): the saves collected before the record, or the retire stopped; the controller
  told it is retired, or why not."""

from __future__ import annotations

import base64
import io
import struct
import urllib.parse
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import pytest

from claude_vm.control import retire
from claude_vm.control.client import bridged, hold, saves, state, transport
from claude_vm.control.job import keyed, take
from claude_vm.control.job import main as job_main
from claude_vm.control.service import retiring
from claude_vm.control.service.signins import PLACE
from claude_vm.engine import fleet
from claude_vm.guest import keylines
from claude_vm.guest import keys as ssh_keys
from claude_vm.pve.answers import ProxmoxError
from claude_vm.schema.words import EXITS

VM = "agent-warehouse-0123abcd-0123-4567-89ab-0123456789ab"
OTHER_VM = "agent-warehouse-4567abcd-0123-4567-89ab-0123456789ab"
FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
WHERE = {
    "host": "lab", "name": "alpha", "address": "127.0.0.1", "vmid": 100,
    "hop_address": "127.0.0.1", "hop_account": "aw-hop", "hop_port": 22,
    "vm_ssh_route": "host", "vm_ssh_options": {}, "network_proxy": "none", "tls_ca_file": "", "hop_keys": [],
    "automation": "aw",
}  # fmt: skip


def _line(seed: int, comment: str = "") -> str:
    blob = b"".join(struct.pack(">I", len(part)) + part for part in (b"ssh-ed25519", bytes(range(seed, seed + 32))))
    return f"ssh-ed25519 {base64.b64encode(blob).decode()}" + (f" {comment}" if comment else "")


FLEET_LINE = _line(1, f"agent-warehouse:fleet={FLEET}:controller={CONTROLLER}")
MINE, LAPTOP, ROTATED = _line(2, "me@desk"), _line(3, "me@laptop"), _line(4, "someone-else")
FLEET_KEY = ssh_keys.parsed(FLEET_LINE)


class _Ctx:
    def __init__(self, listed: object) -> None:
        self.arguments = {take.MACHINE: VM, PLACE: dict(WHERE)}
        self.listed = listed
        self.events: list[tuple[str, str | None, str]] = []

    def values(self, host: str, machine: str) -> Mapping[str, object]:
        assert (host, machine) == ("lab", "alpha")
        return {keyed.KEYS: SimpleNamespace(value=self.listed)}

    def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        self.events.append((kind, machine, text))
        return len(self.events)


class _Client:
    """Proxmox's configuration of the one VM, stood in: its sshkeys as Proxmox gives them, each write kept."""

    def __init__(self, sshkeys: str, failing: bool = False) -> None:
        self.sshkeys, self.failing, self.written = urllib.parse.quote(sshkeys, safe=""), failing, []

    def edit_config(self, vm: object, edit: Any) -> Mapping[str, object]:
        if self.failing:
            raise ProxmoxError("the VM is locked")
        changes = edit(SimpleNamespace(values={"sshkeys": self.sshkeys})) or {}
        self.written.append(dict(changes))
        return changes


def _opened(client: _Client) -> Any:
    host = SimpleNamespace(client=client, closed=False)
    host.close = lambda: setattr(host, "closed", True)
    return SimpleNamespace(host=host)


def _target(running: bool, identity: str = VM) -> SimpleNamespace:
    record = SimpleNamespace(automation="aw")
    return SimpleNamespace(identity=identity, running=running, owned=object(), record=record, user="dev", name="alpha")


def _step(identity: str = VM) -> SimpleNamespace:
    target = SimpleNamespace(identity=identity, account="aw")
    return SimpleNamespace(job=None, target=target, machine="alpha", settings={}, env={}, password=None, become_exe="s")


def _work(opened: Any, step: SimpleNamespace, reached: list[str]) -> keyed.Keyed:
    async def machine(ctx: object, identity: str) -> Any:
        reached.append(identity)
        return step

    async def opener(ctx: object, host: str, words: object) -> Any:
        assert host == "lab"
        return opened

    async def kept(ctx: object) -> ssh_keys.Key:
        assert FLEET_KEY is not None
        return FLEET_KEY

    return keyed.Keyed(machine=machine, opened=opener, key=kept)


@pytest.mark.anyio
async def test_the_key_job_makes_the_cloud_init_keys_the_person_s_and_puts_each_on_a_running_vm_s_fleet_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Step 6 at the held controller (§16.11, review 656: the fleet's line out by its key, never its text): sshkeys
    keep another's key, lose the fleet's whatever its comment, gain each listed key once; a running VM takes each line
    on the account its fleet key is on, said; a stopped one takes none and is said as such, its sshkeys written all
    the same; a VM the read finds as already keyed is written nothing."""
    targets = [_target(True)]
    monkeypatch.setattr(fleet, "requested", lambda host, names, **_: SimpleNamespace(targets=targets))
    put: list[tuple[str, str]] = []

    async def add_person(job: object, target: Any, line: str, **_: object) -> keylines.Added:
        put.append((target.account, line))
        return keylines.Added(".ssh/authorized_keys", "added", keylines.SSHD)

    monkeypatch.setattr(keylines, "add_person", add_person)
    held = "\n".join([_line(1, "renamed by hand"), ROTATED, MINE])
    client, reached = _Client(held), []
    ctx = _Ctx([MINE, LAPTOP, MINE, "not a key", FLEET_LINE])
    assert await _work(_opened(client), _step(), reached)(ctx) == "succeeded"  # type: ignore[arg-type]
    assert client.written == [{"sshkeys": "\n".join([ROTATED, MINE, LAPTOP])}] and reached == [VM]
    assert put == [("aw", MINE), ("aw", LAPTOP)]
    said = keyed.SAID.format(name="alpha", account="aw", file=".ssh/authorized_keys")
    assert ctx.events == [(keyed.KEYED, VM, said)]
    targets[:] = [_target(False)]
    stopped, reached = _Client(FLEET_LINE), []
    ctx = _Ctx([MINE])
    assert await _work(_opened(stopped), _step(), reached)(ctx) == "succeeded"  # type: ignore[arg-type]
    assert stopped.written == [{"sshkeys": MINE}] and reached == [] and len(put) == 2
    assert ctx.events == [(keyed.UNREACHED, VM, keyed.STOPPED.format(name="alpha", account="aw"))]
    again = _Client(MINE)
    assert await _work(_opened(again), _step(), [])(_Ctx([MINE])) == "succeeded"  # type: ignore[arg-type]
    assert again.written == [{}]


@pytest.mark.anyio
async def test_the_key_job_refuses_a_vm_of_no_listed_key_read_elsewhere_a_write_or_a_put_that_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No key listed refuses before Proxmox is asked; a read or a reach of another VM, a write Proxmox refuses, and a
    line the account did not take each refuse the job, saying why, the host closed whatever ends it."""
    targets = [_target(True)]
    monkeypatch.setattr(fleet, "requested", lambda host, names, **_: SimpleNamespace(targets=targets))
    answers: list[object] = []

    async def add_person(job: object, target: Any, line: str, **_: object) -> object:
        return answers.pop(0)

    monkeypatch.setattr(keylines, "add_person", add_person)
    cases: list[tuple[list[object], Any, SimpleNamespace, str]] = [
        ([FLEET_LINE, "x"], _Client(""), _step(), keyed.UNKEYED.format(name="alpha")),
        ([MINE], _Client("", failing=True), _step(), "alpha's cloud-init keys in Proxmox were not written"),
        ([MINE], _Client(""), _step(OTHER_VM), keyed.ELSEWHERE),
    ]
    for listed, client, step, sentence in cases:
        opened = _opened(client)
        with pytest.raises(job_main.Refused) as refused:
            await _work(opened, step, [])(_Ctx(listed))  # type: ignore[arg-type]
        assert sentence in str(refused.value)
        assert opened.host.closed or listed[0] == FLEET_LINE
    targets[:] = [_target(True, OTHER_VM)]
    with pytest.raises(job_main.Refused) as refused:
        await _work(_opened(_Client("")), _step(), [])(_Ctx([MINE]))  # type: ignore[arg-type]
    assert str(refused.value) == keyed.ELSEWHERE
    targets[:] = [_target(True)]
    answers.extend([keylines.NotReached("timeout"), keylines.File(".ssh/authorized_keys", "declined")])
    for why in ("timeout", "commented out"):
        with pytest.raises(job_main.Refused) as refused:
            await _work(_opened(_Client("")), _step(), [])(_Ctx([MINE]))  # type: ignore[arg-type]
        assert str(refused.value).startswith("alpha: your keys were not put on aw (") and why in str(refused.value)


def test_the_key_job_is_granted_for_the_machine_it_names_and_locks_its_place() -> None:
    """Its grant names the machine (starter.Grants), none for another kind; its plan locks the place the service found
    and opens its grant with the host of that place (Allowed.hosted)."""
    asked = {take.MACHINE: VM, PLACE: dict(WHERE)}
    assert keyed.grant(keyed.names.RETIRE_KEYED, asked) == (keyed.names.RETIRE_KEYED, VM)
    assert keyed.grant(keyed.names.TAKE_MACHINE, asked) is None
    assert keyed.PLAN.reached is not None and keyed.PLAN.reached({"arguments": asked}) == ("lab",)


class _Session:
    def __init__(self, answer: object) -> None:
        self.answer, self.asked = answer, []

    def call(self, method: str, params: Mapping[str, object]) -> object:
        self.asked.append((method, dict(params)))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_told_says_the_controller_retired_where_it_answers_so_and_else_why_alone() -> None:
    """retire.told asked once over the session: TOLD where the controller answers it keeps itself retired; a
    refusal, a lost session or an answer of another form is retire.Refused with why alone, which the retire words
    (retire.UNTOLD)."""
    session = _Session({"retired": True})
    assert bridged.told(session, "ctl") == bridged.TOLD.format(controller="ctl")
    assert session.asked == [(retiring.TOLD, {})]
    for answer, why in (
        (transport.Answered(retiring.ELSEWHERE, "another computer's retire holds it", {}), "retire.elsewhere"),
        (transport.Lost("ssh: connection closed"), "ssh: connection closed"),
        ({"retired": False}, hold.UNREAD),
        ([], hold.UNREAD),
    ):
        with pytest.raises(retire.Refused) as refused:
            bridged.told(_Session(answer), "ctl")
        assert refused.value.sentence.startswith(why) and refused.value.status == EXITS["failed"], refused.value


def test_synced_collects_every_save_as_sync_does_or_stops_the_retire_with_its_status(tmp_path, monkeypatch) -> None:
    """The saves collected into this computer's folder for them (saves.root) by saves.sync, its lines on err: SYNCED
    where it ends done; a status of another end stops the retire with it, and a folder that cannot be named stops it
    refused, nothing collected."""
    controller = state.Controller("ctl", "127.0.0.1", "laptop1", tmp_path)
    statuses, asked = [EXITS["done"], EXITS["failed"], EXITS["refused"]], []

    def sync(found: state.Controller, control_dir: object, root: object, *, err: io.StringIO, **_: object) -> int:
        asked.append((found, control_dir, root))
        print("a line of sync's", file=err)
        return statuses.pop(0)

    monkeypatch.setattr(saves, "root", lambda environ=None: tmp_path / "saves")
    monkeypatch.setattr(saves, "sync", sync)
    err = io.StringIO()
    said = bridged.synced(controller, tmp_path / "control", err=err)
    assert said == bridged.SYNCED.format(controller="ctl", root=tmp_path / "saves") and asked[0][0] is controller
    for status in (EXITS["failed"], EXITS["refused"]):
        with pytest.raises(retire.Refused) as refused:
            bridged.synced(controller, tmp_path / "control", err=err)
        assert refused.value.status == status and "were not all collected" in refused.value.sentence
    assert err.getvalue() == "a line of sync's\n" * 3

    def unnamed(environ: object = None) -> object:
        raise ValueError("destroy_sessions_dir is relative")

    monkeypatch.setattr(saves, "root", unnamed)
    with pytest.raises(retire.Refused) as refused:
        bridged.synced(controller, tmp_path / "control", err=err)
    assert refused.value.status == EXITS["refused"] and "destroy_sessions_dir is relative" in refused.value.sentence
    assert len(asked) == 3
