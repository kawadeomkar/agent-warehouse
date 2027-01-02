"""The retire's controller acts at the held controller and their adapter at the computer (card L68b;
docs/architecture/engine/12-handover.md §16.12), in this process:
- retire.keyed's work (job/keyed.py): the VM read by a changing read, its cloud-init keys the person's with the fleet
  key's line out by its key; where it runs each of the person's keys put on its fleet key's account, where it is stopped
  none, said so; a VM of no listed key, read elsewhere, a write or a put that fails each refused;
- at the computer (client/bridged.py): the saves collected before the record, or the retire stopped; the controller
  told it is retired, or why not; Bridged, retire.Held over the bridge: the hand-back asked, approved, followed and
  fetched unopened, each VM's key job followed to what it said, the hold asked in a thread."""

from __future__ import annotations

import base64
import io
import struct
import urllib.parse
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import pytest
from test_control_saves import JOB, SAVE, _channel, _header

from claude_vm.control import names, retire
from claude_vm.control.client import bridged, control, follow, hold, remote, saves, state, transport
from claude_vm.control.job import keyed, take
from claude_vm.control.job import main as job_main
from claude_vm.control.service import api, retiring, signins
from claude_vm.control.service.signins import PLACE
from claude_vm.engine import fleet
from claude_vm.fleet import export
from claude_vm.guest import keylines
from claude_vm.guest import keys as ssh_keys
from claude_vm.pve.answers import ProxmoxError
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, PLACEHOLDER, Line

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
FLEET_AS_MINE = _line(1, "me@laptop2")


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
    """Step 6 at the held controller (§16.12, review 656: the fleet's line out by its key, never its text): sshkeys
    keep another's key, lose the fleet's whatever its comment, gain each listed key once; a running VM takes each line
    on the account its fleet key is on, said; a stopped one takes none and is said as such, its sshkeys written all
    the same; a VM the read finds as already keyed is written nothing. The fleet key listed under a person's comment
    (review 697's M2, its probe P1) is no person's: not kept, not written back into sshkeys, never put."""
    assert FLEET_KEY is not None
    assert keyed.persons({keyed.KEYS: [FLEET_AS_MINE, MINE]}, FLEET_KEY) == (MINE,)
    assert keyed.cloud_keys(FLEET_LINE, [FLEET_AS_MINE, MINE], FLEET_KEY) == MINE
    targets = [_target(True)]
    monkeypatch.setattr(fleet, "requested", lambda host, names, **_: SimpleNamespace(targets=targets))
    put: list[tuple[str, str]] = []

    async def add_person(job: object, target: Any, line: str, **_: object) -> keylines.Added:
        put.append((target.account, line))
        return keylines.Added(".ssh/authorized_keys", "added", keylines.SSHD)

    monkeypatch.setattr(keylines, "add_person", add_person)
    held = "\n".join([_line(1, "renamed by hand"), ROTATED, MINE])
    client, reached = _Client(held), []
    ctx = _Ctx([MINE, FLEET_AS_MINE, LAPTOP, MINE, "not a key", FLEET_LINE])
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
    line the account did not take each refuse the job, saying why, the host closed whatever ends it. No key but the
    fleet's under any comment is no key listed, and its refusal names the line that lists them (review 697's M1); a VM
    the read finds of no owner's is read elsewhere (L3)."""
    targets = [_target(True)]
    monkeypatch.setattr(fleet, "requested", lambda host, names, **_: SimpleNamespace(targets=targets))
    answers: list[object] = []

    async def add_person(job: object, target: Any, line: str, **_: object) -> object:
        return answers.pop(0)

    monkeypatch.setattr(keylines, "add_person", add_person)
    cases: list[tuple[list[object], Any, SimpleNamespace, str]] = [
        ([FLEET_LINE, "x", FLEET_AS_MINE], _Client(""), _step(), UNKEYED),
        ([MINE], _Client("", failing=True), _step(), "alpha's cloud-init keys in Proxmox were not written"),
        ([MINE], _Client(""), _step(OTHER_VM), keyed.ELSEWHERE),
    ]
    for listed, client, step, sentence in cases:
        opened = _opened(client)
        with pytest.raises(job_main.Refused) as refused:
            await _work(opened, step, [])(_Ctx(listed))  # type: ignore[arg-type]
        assert sentence in str(refused.value)
        assert opened.host.closed or listed[0] == FLEET_LINE
    unowned = _target(True)
    unowned.owned = None
    for target in (_target(True, OTHER_VM), unowned):
        targets[:] = [target]
        client = _Client("")
        with pytest.raises(job_main.Refused) as refused:
            await _work(_opened(client), _step(), [])(_Ctx([MINE]))  # type: ignore[arg-type]
        assert str(refused.value) == keyed.ELSEWHERE and client.written == []
    targets[:] = [_target(True)]
    answers.extend([keylines.NotReached("timeout"), keylines.File(".ssh/authorized_keys", "declined")])
    for why in ("timeout", "commented out"):
        with pytest.raises(job_main.Refused) as refused:
            await _work(_opened(_Client("")), _step(), [])(_Ctx([MINE]))  # type: ignore[arg-type]
        assert str(refused.value).startswith("alpha: your keys were not put on aw (") and why in str(refused.value)


UNKEYED = printer.said(
    keyed.UNKEYED,
    {"name": "alpha", "line": Line("settings", {"name": keyed.KEYS, "value": PLACEHOLDER}, host_flag="")},
)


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


DIGEST = "ab" * 32
HELD = {"holder": "laptop1", "held_at": 500, "jobs": [], "digest": DIGEST, "cancelled": []}


class _Bridge:
    """The controller over the bridge, stood in: each session's answers by method, each session opened and closed."""

    def __init__(self, answers: Mapping[str, object], reached: bool = True) -> None:
        self.answers, self.reached, self.opened, self.closed = dict(answers), reached, 0, 0
        self.asked: list[str] = []

    def connect(self, controller: object, control_dir: object) -> Any:
        if not self.reached:
            raise transport.Lost("ssh: connect to host ctl: Connection refused")
        self.opened += 1
        bridge = self

        class Session:
            def call(self, method: str, params: Mapping[str, object]) -> object:
                bridge.asked.append(method)
                answer = bridge.answers[method]
                if isinstance(answer, Exception):
                    raise answer
                return answer

            def close(self) -> None:
                bridge.closed += 1

            end = close

        return Session()


def _bridged(
    tmp_path, bridge: _Bridge, err: io.StringIO | None = None, said: list[str] | None = None
) -> bridged.Bridged:
    controller = state.Controller("ctl", "127.0.0.1", "laptop1", tmp_path / "controller")
    kept = said if said is not None else []
    out = err or io.StringIO()
    return bridged.Bridged(controller, tmp_path, err=out, say=kept.append, connect=bridge.connect, sleep=lambda _: None)


def _followed(monkeypatch, *events: Mapping[str, object], ended: str = "succeeded") -> list[str]:
    followed: list[str] = []

    def follow_(job: str, draw: Any, reopen: Any, session: object = None, **_: object) -> follow.Followed:
        followed.append(job)
        for each in events:
            draw(each)
        return follow.Followed(ended, len(events))

    monkeypatch.setattr(follow, "follow", follow_)
    return followed


@pytest.mark.anyio
async def test_bridged_holds_and_reads_the_hold_on_sessions_of_its_own_closed_each_time(tmp_path, monkeypatch) -> None:
    """The hold asked as hold.py asks it, in a thread, its Hold the controller's digest, its poll on Bridged's own sleep
    and clock (review 697's L5); still reads retire.drained once; every session closed; a controller not reached stops
    the retire, saying so, nothing asked."""
    bridge = _Bridge({retiring.HOLD: HELD, retiring.DRAINED: HELD})
    held: retire.Held = _bridged(tmp_path, bridge)
    found = await held.hold()
    await held.still()
    assert found == retire.Hold(hold.HELD.format(controller="ctl"), DIGEST)
    assert bridge.asked == [retiring.HOLD, retiring.DRAINED] and bridge.opened == bridge.closed == 2
    unreached = _Bridge({}, reached=False)
    for act in (_bridged(tmp_path, unreached).hold, _bridged(tmp_path, unreached).still):
        with pytest.raises(retire.Refused) as refused:
            await act()
        assert refused.value.sentence.startswith("error: the controller ctl could not be reached (ssh: connect")
        assert "aw init --take-over --import <file> with the last export aw control sync" in refused.value.sentence
    with pytest.raises(retire.Refused) as untold:
        await _bridged(tmp_path, unreached).told()
    assert untold.value.sentence == "ssh: connect to host ctl: Connection refused"
    given: dict[str, object] = {}

    def held_(session: object, controller: str, **on: object) -> retire.Hold:
        given.update(on)
        return retire.Hold("held", DIGEST)

    def sleep(seconds: float) -> None:
        raise AssertionError(seconds)

    def clock() -> float:
        return 0.0

    monkeypatch.setattr(hold, "held", held_)
    timed = bridged.Bridged(
        state.Controller("ctl", "127.0.0.1", "laptop1", tmp_path / "controller"), tmp_path, err=io.StringIO(),
        say=lambda _: None, connect=_Bridge({}).connect, sleep=sleep, clock=clock,
    )  # fmt: skip
    assert await timed.hold() == retire.Hold("held", DIGEST)
    assert given["sleep"] is sleep and given["clock"] is clock


@pytest.mark.anyio
async def test_bridged_hands_back_once_approved_and_fetches_the_hand_back_save_of_its_job_unopened(
    tmp_path, monkeypatch
) -> None:
    """retire.handed asked through its approval (control.acted), its job followed to its end, then the saves listed
    and the one of HANDBACK's kind its job wrote fetched (saves.handed_back), never an export's or another job's: its
    path. A job that ends otherwise, none of its hand-back waiting, a fetch that fails or an approval not given each
    stop the retire, saying why."""
    asked: list[tuple[str, Mapping[str, object]]] = []
    ending: list[object] = []

    def acted(acting: object, method: str, params: Mapping[str, object]) -> object:
        asked.append((method, params))
        if ending:
            raise ending.pop()
        return {"id": JOB}

    fetched: list[str] = []

    def handed_back(controller: object, control_dir: object, save: str, bulk: object = None) -> Any:
        fetched.append(save)
        if save != SAVE:
            raise saves.Failed("what the controller sent is not what its header's digest says")
        return tmp_path / "handback.age"

    monkeypatch.setattr(control, "acted", acted)
    monkeypatch.setattr(saves, "handed_back", handed_back)
    followed = _followed(monkeypatch)
    listed = [
        {"save": f"{'0' * 16}-1", saves.KIND: saves.HANDBACK},
        {"save": f"{JOB}-2", saves.KIND: saves.EXPORT},
        {"save": SAVE, saves.KIND: saves.HANDBACK},
    ]
    bridge = _Bridge({saves.LIST: {"saves": listed}})
    assert await _bridged(tmp_path, bridge).handed_back() == tmp_path / "handback.age"
    assert [method for method, _ in asked] == [names.RETIRE_HANDED] and set(asked[0][1]) == {control.REQUEST_ID}
    assert followed == [JOB] and fetched == [SAVE] and bridge.asked == [saves.LIST]
    stops = [
        (f"its hand-back job {JOB} ended with no hand-back of it waiting", {"saves": listed[:2]}),
        ("what the controller sent", {"saves": [{"save": f"{JOB}-3", saves.KIND: saves.HANDBACK}]}),
    ]
    for why, answer in stops:
        with pytest.raises(retire.Refused) as refused:
            await _bridged(tmp_path, _Bridge({saves.LIST: answer})).handed_back()
        assert refused.value.sentence.startswith(f"error: the controller ctl did not hand its store back ({why}")
        assert "aw init --take-over --import <file> with the last export aw control sync" in refused.value.sentence
    end = {"kind": "end", "machine": None, "text": "Failed: the key holder did not wrap the store"}
    _followed(monkeypatch, end, ended="failed")
    with pytest.raises(retire.Refused) as refused:
        await _bridged(tmp_path, bridge).handed_back()
    assert f"its hand-back job {JOB} ended failed: the key holder did not wrap the store" in refused.value.sentence
    ending.append(control.Ended(EXITS["cancelled"]))
    with pytest.raises(retire.Refused) as refused:
        await _bridged(tmp_path, bridge).handed_back()
    assert refused.value.status == EXITS["cancelled"] and fetched == [SAVE, f"{JOB}-3"]
    # test: Formal #3's finding 3, a hand-back refused for an owed re-key names control rekey, not a run again
    ending.append(control.Ended(EXITS["refused"], api.REKEYING))
    with pytest.raises(retire.Refused) as refused:
        await _bridged(tmp_path, bridge).handed_back()
    assert refused.value.sentence.startswith("error: the controller ctl is held for the re-key"), refused.value.sentence
    assert printer.said("{c}", {"c": retire.REKEY_LINE}) in refused.value.sentence


@pytest.mark.anyio
async def test_bridged_keys_each_vm_by_its_job_and_says_what_it_said_reached_or_not(tmp_path, monkeypatch) -> None:
    """retire.keyed asked by the VM's name and followed: its keys.put said as reached, its keys.unreached as not; a
    VM the fleet holds no more (signin.no_machine) said for the proof to leave out; a job that ends otherwise, or says
    neither, stops the retire with the job's last word."""
    started: list[Mapping[str, object]] = []
    refusing: list[Exception] = []

    def start(method: str, params: Mapping[str, object], session: object, reopen: Any) -> tuple[str, object, bool]:
        assert method == names.RETIRE_KEYED
        started.append(params)
        if refusing:
            raise refusing.pop()
        return JOB, session, False

    monkeypatch.setattr(remote, "_start", start)
    bridge = _Bridge({})
    put = {"kind": keyed.KEYED, "machine": VM, "text": "alpha holds your keys"}
    _followed(monkeypatch, {"kind": "line", "text": "reading"}, put)
    assert await _bridged(tmp_path, bridge).keyed("alpha") == retire.Keyed("alpha holds your keys")
    assert started[0]["machine"] == "alpha" and set(started[0]) == {"machine", remote.REQUEST_ID}
    assert bridge.opened == bridge.closed == 1
    _followed(monkeypatch, {"kind": keyed.UNREACHED, "machine": VM, "text": "alpha is stopped"})
    assert await _bridged(tmp_path, bridge).keyed("alpha") == retire.Keyed("alpha is stopped", reached=False)
    refusing.append(transport.Answered(signins.NO_MACHINE, "no machine of that name", {}))
    assert await _bridged(tmp_path, bridge).keyed("alpha") == retire.Keyed(bridged.GONE.format(vm="alpha"))
    for events, ended, why in (
        ([{"kind": "end", "machine": None, "text": "Refused: " + keyed.ELSEWHERE}], "failed", keyed.ELSEWHERE),
        ([], "succeeded", f"its key job {JOB} ended succeeded without saying the keys put"),
    ):
        _followed(monkeypatch, *events, ended=ended)
        with pytest.raises(retire.Refused) as refused:
            await _bridged(tmp_path, bridge).keyed("alpha")
        assert refused.value.sentence.startswith("error: alpha: the controller did not put your keys on it (")
        assert why in refused.value.sentence


def test_the_hand_back_is_fetched_whole_to_its_header_into_the_client_folder_and_never_opened(
    tmp_path, monkeypatch
) -> None:
    """saves.handed_back: the bytes the header says, of its digest, kept under a name of its own in the controller's
    client folder, the part removed; one short of its header's, or another's digest, is Failed with nothing left; a
    name of no save's form is Failed before anything is fetched, and a header over the export's bound before any of
    its bytes are kept (review 697's L2)."""
    controller = state.Controller("ctl", "127.0.0.1", "laptop1", tmp_path / "controller")
    sealed = b"age-encryption.org/v1 not opened here"
    kept = saves.handed_back(controller, tmp_path, SAVE, _channel(_header(sealed), tmp_path))
    assert kept.parent == controller.folder and kept.name.startswith("handback-") and kept.read_bytes() == sealed
    assert sorted(each.name for each in controller.folder.iterdir()) == [kept.name]
    for sent in (_header(sealed)[:-3], _header(sealed, digest="00" * 32)):
        with pytest.raises(saves.Failed):
            saves.handed_back(controller, tmp_path / "again", SAVE, _channel(sent, tmp_path))
        assert sorted(each.name for each in controller.folder.iterdir()) == [kept.name]
    with pytest.raises(saves.Failed):
        saves.handed_back(controller, tmp_path, "not-a-save", _channel(_header(sealed), tmp_path))
    opened: list[str] = []

    def channel(save: str) -> Any:
        opened.append(save)
        return _channel(_header(sealed, save=save), tmp_path)(save)

    with pytest.raises(saves.Failed) as unnamed:
        saves.handed_back(controller, tmp_path, f"../{SAVE}", channel)
    assert "no save of a save's form" in str(unnamed.value) and opened == []
    monkeypatch.setattr(export, "MOST_SOURCE", len(sealed) - 1)
    with pytest.raises(saves.Failed, match=f"its header says {len(sealed)} bytes, more than"):
        saves.handed_back(controller, tmp_path, SAVE, _channel(_header(sealed), tmp_path))
    assert sorted(each.name for each in controller.folder.iterdir()) == [kept.name]
