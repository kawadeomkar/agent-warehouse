"""The controller's two acts on an adopted machine in its hand-over (card L20f; docs/architecture/engine/11-control.md
§16.11), in this process:

- The scan's work (job/prove.py's scan): ssh-keyscan of the address and port the controller's machines.yml gives, the
  keys said in one event; none answered refused, saying where.
- The proof's work (Prove): the host key this computer holds filed for the fleet key under the machine's identity,
  then a login as the account listed, J5's read of the marker and sudo -n true, then the read job's line (lined);
  another key filed, a login refused and sudo refused each fail the job, saying why.
- The read job's line (lined, card L84): the probe key's, put on the person's account through the proof's login,
  its folder vm_projects_dir else ~/projects of the person's home, naming the record's fleet and the controller; one
  commented out said as the owner's no; one not put on fails the proof, saying why.
- The kinds' arguments, grants and locks: a listed machine's identity alone, a proof's host key; one exclusive lock.
- The service's place of a listed machine from the controller's own machines.yml (opened.Opened.listed).
- The computer's side (client/handing.py's Relayed): the scan's keys kept, and the proof of a key held that the scan
  showed; a job refused or none held is a proof that failed, with its why."""

from __future__ import annotations

import asyncio
import dataclasses
import io
import re
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from claude_vm.control import adopted, layer, names
from claude_vm.control.client import handing, state
from claude_vm.control.job import main as job_main
from claude_vm.control.job import prove
from claude_vm.control.keys import store
from claude_vm.control.service import jobs, opened
from claude_vm.control.service.api import Refused as Answered
from claude_vm.fleet import machines, overrides, paths, record
from claude_vm.guest import keylines, marker
from claude_vm.guest import keys as ssh_keys
from claude_vm.ssh import runner

PI = runner.listed_identity("pi")
VM = "agent-warehouse-0123abcd-0123-4567-89ab-0123456789ab"
HOST = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDiN4f9MRQK2rmbAW1oyWLUf6tfX5oTqwuPykg0QlybF"
OTHER = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAbd2Y0g5vZGxm0EdR8n2T2p8mGb3iT2q0g2y3Rj8Xq1"
PLACE = {"name": "pi", "address": "192.0.2.30", "user": "dev", "port": 2222, "person": "dev"}
PROBE = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGZha2UtcmVhZGVyLWtleS1mb3ItdGhlLXRlc3Rz"
FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"


class _Process:
    def __init__(self, out: bytes, status: int = 0) -> None:
        self.out, self.returncode = out, status

    async def communicate(self, given: bytes) -> tuple[bytes, bytes]:
        return self.out, b""


class _Ctx:
    """A job's context of the test's own: its arguments, what it started, the keys it filed and its events."""

    def __init__(
        self,
        arguments: Mapping[str, object],
        out: bytes = b"",
        filed: str = "",
        now: bool = True,
        unfiling: BaseException | None = None,
    ) -> None:
        self.arguments = dict(arguments)
        self.out, self.refused, self.now, self.unfiling = out, filed, now, unfiling
        self.files = {layer.SELF: CONTROLLER, layer.RECORD: record.text(record.first(FLEET))}
        self.publics: list[str] = []
        self.started: list[list[str]] = []
        self.filed: list[tuple[str, str]] = []
        self.unfiled: list[str] = []
        self.events: list[tuple[str, str | None, str, dict[str, object]]] = []

    async def start(self, argv: list[str], **_: object) -> _Process:
        self.started.append(list(argv))
        return _Process(self.out)

    async def file(self, host: str, key: str) -> bool:
        if self.refused:
            raise Answered(self.refused)
        self.filed.append((host, key))
        return self.now

    async def unfile(self, host: str) -> bool:
        self.unfiled.append(host)
        if self.unfiling is not None:
            raise self.unfiling
        return True

    def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        self.events.append((kind, machine, text, data))
        return len(self.events)

    async def public(self, name: str = "") -> str:
        self.publics.append(name)
        if name != store.PROBE_KEY:
            raise Answered("grant.refused")
        return PROBE


@pytest.mark.anyio
async def test_the_scan_says_the_keys_at_the_listed_address_and_port_and_none_answered_is_refused() -> None:
    out = f"# 192.0.2.30:2222 SSH-2.0-OpenSSH_9.6\n192.0.2.30 {HOST}\n[192.0.2.30]:2222 {HOST}\nbad line\n".encode()
    ctx = _Ctx({prove.MACHINE: PI, prove.PLACE: PLACE}, out)
    assert await prove.scan(ctx) == "succeeded"  # type: ignore[arg-type]
    assert ctx.started == [[prove.SSH_KEYSCAN, "-T", str(prove.SCAN_WAIT), "-p", "2222", "--", "192.0.2.30"]]
    said = prove.SCAN_SAID.format(name="pi", address="192.0.2.30", port=2222, count=1)
    assert ctx.events == [(prove.SCANNED, PI, said, {prove.KEYS: [HOST]})]
    with pytest.raises(job_main.Refused) as refused:
        await prove.scan(_Ctx({prove.MACHINE: PI, prove.PLACE: PLACE}, b"# nothing\n"))  # type: ignore[arg-type]
    assert str(refused.value) == prove.UNSCANNED.format(name="pi", address="192.0.2.30", port=2222)


@pytest.mark.anyio
async def test_the_proof_files_the_key_held_logs_in_reads_the_marker_and_runs_sudo_and_each_other_end_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reads: list[object] = []
    sudo: list[object] = []
    ran: list[list[str]] = []

    async def read(job: object, target: object, **_: object) -> object:
        return reads.pop(0)

    async def run(job: object, target: object, words: list[str], *_: object) -> object:
        ran.append(list(words))
        return sudo.pop(0)

    reached: list[tuple[str, str, str]] = []

    async def reach(ctx: object, identity: str, place: prove.Listed, key: str) -> tuple[object, object, dict[str, str]]:
        reached.append((identity, place.user, key))
        return None, SimpleNamespace(identity=identity), {}  # type: ignore[return-value]

    async def line(ctx: object, run: object, target: object, env: object, place: prove.Listed) -> str:
        return f"; {place.person}"

    monkeypatch.setattr(marker, "read", read)
    monkeypatch.setattr(runner, "run", run)
    work = prove.Prove(reach=reach, line=line)
    asked = {prove.MACHINE: PI, prove.KEY: f"{HOST} root@pi", prove.PLACE: PLACE}
    reads.extend([marker.Absent(), marker.NotReached("Permission denied (publickey)."), marker.Absent()])
    sudo.extend([runner.Done(0, (), ""), runner.Done(1, (), "sudo: a password is required")])
    ctx = _Ctx(asked)
    assert await work(ctx) == "succeeded"  # type: ignore[arg-type]
    assert ctx.filed == [(PI, HOST)] and reached == [(PI, "dev", HOST)] and ran[0][1:] == ["-n", "true"]
    assert ctx.events == [(prove.PROVED, PI, prove.SAID.format(name="pi", user="dev") + "; dev", {})]
    ends = [
        prove.UNREACHED.format(name="pi", user="dev", why="Permission denied (publickey)."),
        prove.UNSUDO.format(name="pi", user="dev", why="sudo: a password is required"),
    ]
    for end in ends:
        failed = _Ctx(asked)
        with pytest.raises(job_main.Refused) as refused:
            await work(failed)  # type: ignore[arg-type]
        assert str(refused.value) == end
        # test: review 663's M3, a failed proof takes out the key it filed, so a machine re-keyed is proved afresh
        assert failed.unfiled == [PI]
    reads.append(marker.NotReached("Connection refused"))
    before = _Ctx(asked, now=False)
    with pytest.raises(job_main.Refused):
        await work(before)  # type: ignore[arg-type]
    assert before.unfiled == []
    for code, said in (
        ("host.differs", "release pi gives the machine up, the key filed with it, and aw deploy pi at the person's"),
        ("host.elsewhere", "a host key of its own"),
    ):
        refusing = _Ctx(asked, filed=code)
        with pytest.raises(job_main.Refused) as refused:
            await work(refusing)  # type: ignore[arg-type]
        assert str(refused.value) == prove.filed_said("pi", code) and said in str(refused.value)
        assert refusing.unfiled == []
    assert prove.filed_said("pi", "store.sealed") == prove.UNFILED.format(name="pi", code="store.sealed")
    assert len(reached) == 4


@pytest.mark.anyio
async def test_the_proof_puts_the_read_job_s_line_on_the_person_s_account_and_one_not_put_on_fails_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Card L84: lined asks the key holder for the probe key's line, reads the person's home by getent through the
    proof's login, and puts the read job's line on the person's account (through aw-auto's sudo where the proof logged
    in as it), its folder ~/projects or vm_projects_dir, naming the record's fleet and the controller's own ID; a copy
    commented out is said, and a file left as it was, a machine with no answer or no home fails the proof."""
    added: list[dict[str, object]] = []
    answers: list[object] = []
    homes = [runner.Done(0, ("dev:x:1000:1000::/home/dev:/bin/bash",), "")] * 4 + [runner.Done(2, (), "")]

    async def add_reader(job: object, target: Any, key: ssh_keys.Key, **given: object) -> object:
        named = {name: given[name] for name in ("fleet", "controller", "folder", "person")}
        added.append({"key": f"{key.type} {key.data}", **named, "account": target.account})
        return answers.pop(0)

    async def run(job: object, target: object, words: list[str], *_: object) -> object:
        assert words == ["getent", "passwd", "dev"]
        return homes.pop(0)

    monkeypatch.setattr(keylines, "add_reader", add_reader)
    monkeypatch.setattr(runner, "run", run)
    opted = prove.Listed("pi", "192.0.2.30", machines.AUTOMATION, 22, "dev", "")
    alone = dataclasses.replace(opted, user="dev", projects="/srv/work")
    file = ".ssh/authorized_keys"
    answers += [keylines.Added(file, "added", keylines.SSHD), keylines.File(file, "declined")]
    ctx = _Ctx({})
    said = await prove.lined(ctx, None, SimpleNamespace(account=opted.user), {}, opted)  # type: ignore[arg-type]
    assert said == prove.LINED.format(state="added", file=file, person="dev") and ctx.publics == [store.PROBE_KEY]
    said = await prove.lined(ctx, None, SimpleNamespace(account="dev"), {}, alone)  # type: ignore[arg-type]
    assert said == prove.DECLINED.format(file=file, person="dev")
    line = {"key": PROBE, "fleet": FLEET, "controller": CONTROLLER}
    assert added == [{**line, "folder": "/home/dev/projects", "person": "dev", "account": machines.AUTOMATION},
                     {**line, "folder": "/srv/work", "person": "", "account": "dev"}], added  # fmt: skip
    answers += [keylines.File(file, "refused", "hard-links"), keylines.NotReached("Connection closed")]
    for why in (f"{file} was not changed (hard-links)", "Connection closed", prove.NO_HOME.format(person="dev")):
        with pytest.raises(job_main.Refused) as refused:
            await prove.lined(ctx, None, SimpleNamespace(account="dev"), {}, alone)  # type: ignore[arg-type]
        assert str(refused.value) == prove.UNLINED.format(person="dev", name="pi", why=why)
    ctx.files = {layer.SELF: CONTROLLER}
    with pytest.raises(job_main.Refused, match=prove.UNHANDED):
        await prove.lined(ctx, None, SimpleNamespace(account="dev"), {}, alone)  # type: ignore[arg-type]


@pytest.mark.anyio
async def test_a_person_or_folder_the_gate_cannot_take_is_handed_over_unread_and_an_owner_s_change_said(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 718's H2, L2, L3: a person the reader's words refuse (root, a dot, a capital) or a folder they refuse
    puts no line on and is handed over unread, said (UNREAD), never a failed proof; a line put on where the owner had
    changed one of its key says so (NARROWED); a place with no person is refused UNPLACED, never read as the login."""
    added: list[str] = []

    async def add_reader(job: object, target: object, key: ssh_keys.Key, **given: object) -> object:
        added.append(str(given["person"]))
        return keylines.Added(".ssh/authorized_keys", "added", keylines.SSHD, narrowed=2)

    async def run(job: object, target: object, words: list[str], *_: object) -> object:
        home = "/root" if words[2] == "root" else f"/home/{words[2]}"
        return runner.Done(0, (f"{words[2]}:x:1000:1000::{home}:/bin/bash",), "")

    monkeypatch.setattr(keylines, "add_reader", add_reader)
    monkeypatch.setattr(runner, "run", run)
    ctx, place = _Ctx({}), prove.Listed("pi", "192.0.2.30", machines.AUTOMATION, 22, "dev", "")
    account, folder = "a reader's account is one plain word, never root", "a reader's projects folder is an absolute"
    for person, projects, why in (("root", "", account), ("john.doe", "", account), ("Pi", "", account),
                                  ("dev", "/srv/my work", folder)):  # fmt: skip
        given = dataclasses.replace(place, person=person, projects=projects)
        said = await prove.lined(ctx, None, SimpleNamespace(account=place.user), {}, given)  # type: ignore[arg-type]
        assert said.startswith(prove.UNREAD.format(person=person, name="pi", why=why)), said
    assert added == []
    own, nobody = dataclasses.replace(place, user="dev"), dataclasses.replace(place, person="")
    said = await prove.lined(ctx, None, SimpleNamespace(account="dev"), {}, own)  # type: ignore[arg-type]
    narrowed = prove.LINED.format(state="added", file=".ssh/authorized_keys", person="dev")
    assert said == narrowed + prove.NARROWED.format(count=2) and added == [""]
    with pytest.raises(job_main.Refused, match=prove.UNPLACED):
        await prove.lined(ctx, None, SimpleNamespace(account="dev"), {}, nobody)  # type: ignore[arg-type]


@pytest.mark.anyio
async def test_a_proof_cancelled_takes_its_key_out_and_an_unfile_that_fails_leaves_the_proof_s_own_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 682's L1 and L2: a proof cancelled (the job's stop) still unfiles the key it filed, and an unfile whose
    socket fails is passed by, so the proof's own failure is what the job says."""
    asked = {prove.MACHINE: PI, prove.KEY: f"{HOST} root@pi", prove.PLACE: PLACE}

    async def cancelled(*_: object) -> tuple[object, object, dict[str, str]]:
        raise asyncio.CancelledError

    stopped = _Ctx(asked)
    with pytest.raises(asyncio.CancelledError):
        await prove.Prove(reach=cancelled)(stopped)  # type: ignore[arg-type]
    assert stopped.unfiled == [PI]

    async def read(job: object, target: object, **_: object) -> object:
        return marker.NotReached("Connection refused")

    async def reach(*_: object) -> tuple[object, object, dict[str, str]]:
        return None, SimpleNamespace(identity=PI), {}

    monkeypatch.setattr(marker, "read", read)
    gone = _Ctx(asked, unfiling=OSError("the key holder's socket is gone"))
    with pytest.raises(job_main.Refused) as refused:
        await prove.Prove(reach=reach)(gone)  # type: ignore[arg-type]
    assert str(refused.value) == prove.UNREACHED.format(name="pi", user="dev", why="Connection refused")
    assert gone.unfiled == [PI]


def test_a_scan_and_a_proof_name_a_listed_machine_alone_a_proof_its_host_key_and_each_locks_that_machine() -> None:
    assert prove.grant(names.SCAN_MACHINE, {prove.MACHINE: PI}) == (names.SCAN_MACHINE, PI)
    assert prove.grant(names.PROVE_MACHINE, {prove.MACHINE: PI, prove.KEY: HOST}) == (names.PROVE_MACHINE, PI)
    assert prove.grant(names.TAKE_MACHINE, {prove.MACHINE: PI}) is None
    refused = [
        (names.SCAN_MACHINE, {prove.MACHINE: VM}),
        (names.SCAN_MACHINE, {prove.MACHINE: PI, prove.KEY: HOST}),
        (names.PROVE_MACHINE, {prove.MACHINE: PI}),
        (names.PROVE_MACHINE, {prove.MACHINE: PI, prove.KEY: HOST, "other": 1}),
        (names.SCAN_MACHINE, {prove.MACHINE: "pi"}),
    ]
    for kind, arguments in refused:
        with pytest.raises(job_main.Refused):
            prove.grant(kind, arguments)
    for key in ("ssh-ed25519 AAAA", f"{PI} {HOST}", 7):
        with pytest.raises(job_main.Refused):
            prove.keyed({prove.KEY: key})
    for plan in (prove.SCAN_PLAN, prove.PROVE_PLAN):
        assert plan.locks({prove.MACHINE: PI}) == {jobs.machine(PI): jobs.Mode.EXCLUSIVE}
    no_person = {key: value for key, value in PLACE.items() if key != "person"}
    for place in ({**PLACE, "port": "22"}, {**PLACE, "user": ""}, None, no_person, {**PLACE, "unresolved": 1}):
        with pytest.raises(job_main.Refused, match=prove.UNPLACED):
            prove.placed(place)


def test_the_service_places_a_listed_machine_by_the_controller_s_own_machines_yml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    folder = paths.fleet_dir(home)
    folder.mkdir(parents=True)
    (folder / "machines.yml").write_text(
        "pi:\n  address: 192.0.2.30\n  user: dev\n  port: 2222\nbox:\n  address: box.example\n  user: owner\n"
        "cat:\n  address: 192.0.2.31\n  user: owner\n  automation: true\n"
    )
    fleet = SimpleNamespace(home=home, held={}, environ={})
    listed = opened.Opened.listed
    # the person's account and vm_projects_dir beside, the read job's line's words (card L84)
    assert listed(fleet, PI) == {**PLACE, "projects": ""}  # type: ignore[arg-type]
    box = {"name": "box", "address": "box.example", "user": "owner", "port": 22, "person": "owner", "projects": ""}
    assert listed(fleet, runner.listed_identity("box")) == box  # type: ignore[arg-type]
    assert listed(fleet, runner.listed_identity("gone")) is None  # type: ignore[arg-type]
    # one that opts in is proved as its automation account (card L20d; review 663)
    cat = {**box, "name": "cat", "address": "192.0.2.31", "user": machines.AUTOMATION}
    assert listed(fleet, runner.listed_identity("cat")) == cat  # type: ignore[arg-type]

    # settings that cannot be resolved are said as such, never as no place (review 718's L4)
    def unread(*_: object, **__: object) -> object:
        raise overrides.Refused("the fleet's settings.yml is not YAML")

    monkeypatch.setattr(overrides, "resolve", unread)
    unresolved = listed(fleet, PI)  # type: ignore[arg-type]
    assert unresolved == {**PLACE, "unresolved": "the fleet's settings.yml is not YAML"}
    assert prove.placed(unresolved).unresolved == "the fleet's settings.yml is not YAML"
    (folder / "machines.yml").write_text("pi: [\n")
    assert listed(fleet, PI) is None  # type: ignore[arg-type]


@pytest.mark.anyio
async def test_the_proof_reaches_the_listed_machine_strictly_through_the_relay_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 663's L1: prove.reached's machine, its key the one given and checked strictly, signed through the relay;
    refused where the unit names no relay."""
    from claude_vm.control.job import reach
    from claude_vm.engine import routes

    made: list[dict[str, object]] = []

    async def target(job: object, identity: str, address: str, account: str, control: str, **given: object) -> str:
        made.append({"at": (identity, address, account), **given})
        return "target"

    monkeypatch.setattr(routes, "controller_target", target)
    ctx = SimpleNamespace(
        home=str(tmp_path), method=names.PROVE_MACHINE, register=lambda _: None, control=lambda *_: str(tmp_path / "s")
    )
    place = prove.Listed("pi", "192.0.2.30", "dev", 2222)
    monkeypatch.delenv(reach.RELAY, raising=False)
    with pytest.raises(job_main.Refused, match="names no relay"):
        await prove.reached(ctx, PI, place, HOST)  # type: ignore[arg-type]
    monkeypatch.setenv(reach.RELAY, str(tmp_path / "relay.sock"))
    _, found, _ = await prove.reached(ctx, PI, place, HOST)  # type: ignore[arg-type]
    [asked] = made
    assert found == "target" and asked["at"] == (PI, "192.0.2.30", "dev") and asked["port"] == 2222
    assert Path(str(asked["known_hosts"])).read_text() == f"{PI} {HOST}\n"
    assert asked["settled"] == {"route": "direct", "hop": {}, "policy": "yes"}
    assert asked["given"] == {reach.AGENT_OPTION: str(tmp_path / "relay.sock")}


@pytest.mark.anyio
async def test_the_computer_reaches_each_machine_listed_with_the_vault_s_sudo_password_or_as_its_automation_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 663's L1: handing.reaches' Overs, a machine reached as its user with the vault's sudo password, one that
    opts in as aw-auto with none; Unreached where the fleet cannot be opened."""
    from claude_vm.engine import fleet as fleets
    from claude_vm.engine import routes as roads
    from claude_vm.guest import keys
    from claude_vm.secret import Secret

    pi = fleets.Target(fleets.MACHINE, "pi", PI, fleets.LISTED, "", 0, "dev")
    cat = fleets.Target(fleets.MACHINE, "cat", runner.listed_identity("cat"), fleets.LISTED, "", 0, "owner")
    cat = dataclasses.replace(cat, automation=machines.AUTOMATION)
    asked: list[list[str]] = []

    class Host(SimpleNamespace):
        def __enter__(self) -> Host:
            return self

        def __exit__(self, *_: object) -> None:
            return None

    class Route:
        async def targets(self, given: list[fleets.Target]) -> list[str]:
            asked.append([each.user for each in given])
            return [f"at-{each.name}" for each in given]

    async def settle(*_: object, **__: object) -> Route:
        return Route()

    host = Host(environ={"A": "1"}, password=Secret("pw"))
    monkeypatch.setattr(fleets, "open_machines", lambda *_, **__: host)
    monkeypatch.setattr(fleets, "requested", lambda *_, **__: SimpleNamespace(targets=[pi, cat]))
    monkeypatch.setattr(roads, "settle", settle)
    run = SimpleNamespace(job="job")
    key = keys.parsed(HOST)
    assert key is not None
    given = {"key": key, "fleet": "f", "controller": "c", "vault_key": Secret("v"), "environ": {}}
    async with handing.reaches(run, Path("/nonexistent"), ["pi", "cat"], **given) as overs:  # type: ignore[arg-type]
        assert asked == [["dev", machines.AUTOMATION]] and [each.target for each in overs] == ["at-pi", "at-cat"]
        [password, none] = [each.password for each in overs]
        held = password._source() if password is not None else None
        assert none is None and held is not None and held.reveal() == "pw"

    def unopened(*_: object, **__: object) -> None:
        raise fleets.Refused("no vault")

    monkeypatch.setattr(fleets, "open_machines", unopened)
    with pytest.raises(handing.Unreached, match="no vault"):
        async with handing.reaches(run, Path("/nonexistent"), ["pi"], **given):  # type: ignore[arg-type]
            pass


def _scanned(tmp_path: Path, keys: list[str]) -> tuple[Mapping[str, object], ...]:
    """The scan's event as the job's own writer (job_main.Events) puts it in its file and the computer follows it: its
    keys in its data (card L20i's run in containers)."""
    import json
    import os

    folder = os.open(tmp_path, os.O_RDONLY)
    try:
        events = job_main.Events.opened(folder)
        events.add(prove.SCANNED, PI, "scanned", **{prove.KEYS: keys})
        os.close(events.handle)
    finally:
        os.close(folder)
    lines = (tmp_path / job_main.EVENTS).read_text().splitlines()
    (tmp_path / job_main.EVENTS).unlink()
    return tuple(json.loads(line) for line in lines)


def test_the_computer_proves_a_key_it_holds_that_the_scan_showed_and_a_refusal_is_a_failed_proof(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    answers: list[object] = []
    asked: list[tuple[str, dict[str, object]]] = []

    def ran(kind: str, params: Mapping[str, object], *_: object) -> object:
        asked.append((kind, dict(params)))
        return answers.pop(0)

    monkeypatch.setattr(handing, "ran", ran)
    client = state.Controller("c", "aw-control", "computer1", Path("/nonexistent"))
    held = {"pi": (OTHER, HOST), "box": (OTHER,)}
    relayed = handing.Relayed("c", client, Path("/nonexistent"), held, err=io.StringIO())
    answers.extend([_scanned(tmp_path, [HOST]), (), "the controller refused machine.scan: no"])
    assert asyncio.run(relayed.scanned("pi")) == (HOST,)
    assert asyncio.run(relayed.proved("pi")) == adopted.Proof(True)
    assert asked[-1] == (names.PROVE_MACHINE, {prove.MACHINE: PI, prove.KEY: HOST})
    assert asyncio.run(relayed.scanned("box")) == adopted.Unseen("the controller refused machine.scan: no")
    relayed.seen["box"] = (HOST,)
    assert asyncio.run(relayed.proved("box")) == adopted.Proof(False, handing.UNHELD)
    answers.append("Permission denied (publickey).")
    assert asyncio.run(relayed.proved("pi")) == adopted.Proof(False, "Permission denied (publickey).")
    assert len(asked) == 4
    # Review 663's M1: a machine never scanned (adopted.one's) is scanned first, and its proof refused where that fails.
    fresh = handing.Relayed("c", client, Path("/nonexistent"), held, err=io.StringIO())
    answers.extend([_scanned(tmp_path, [OTHER]), (), "ssh-keyscan answered no host key"])
    assert asyncio.run(fresh.proved("pi")) == adopted.Proof(True)
    assert asked[-2:] == [
        (names.SCAN_MACHINE, {prove.MACHINE: PI}),
        (names.PROVE_MACHINE, {prove.MACHINE: PI, prove.KEY: OTHER}),
    ]
    assert asyncio.run(fresh.proved("box")) == adopted.Proof(False, "ssh-keyscan answered no host key")
    assert asked[-1][0] == names.SCAN_MACHINE and len(asked) == 7


def test_a_job_s_end_is_its_events_where_it_succeeded_and_else_its_own_last_word(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from claude_vm.control.client import follow, remote, transport
    from claude_vm.control.service import api

    class _Session:
        def close(self) -> None:
            pass

    starts: list[object] = [transport.Answered("job.refused", "refused", {}), ("j1", _Session(), None)]
    starts.append(("j2", _Session(), None))

    def start(*given: object) -> object:
        answer = starts.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def followed(job: str, draw: Any, *given: object, **named: object) -> object:
        draw({"kind": prove.SCANNED, "machine": PI})
        if job == "j2":
            draw({"kind": "end", "text": "Refused: no host key answered"})
            return SimpleNamespace(stopped=False, state="failed", skewed="", lost="")
        return SimpleNamespace(stopped=False, state="succeeded", skewed="", lost="")

    monkeypatch.setattr(remote, "_start", start)
    monkeypatch.setattr(follow, "follow", followed)
    client = state.Controller("c", "aw-control", "computer1", Path("/nonexistent"))
    err = io.StringIO()
    ends = [handing.ran(names.SCAN_MACHINE, {}, client, Path("/n"), lambda *_: _Session(), err) for _ in "abc"]
    assert ends == [
        handing.REFUSED.format(kind=names.SCAN_MACHINE, why="refused"),
        ({"kind": prove.SCANNED, "machine": PI},),
        "no host key answered",
    ]
    review = transport.Answered(api.REVIEW, "a device is answered only for that review", {})
    told = f"{review.message}; that computer ends it with aw control reviewed"
    starts.append(review)
    with pytest.raises(handing.Reviewing, match="^" + re.escape(told) + "$"):
        handing.ran(names.SCAN_MACHINE, {}, client, Path("/n"), lambda *_: _Session(), err)
    relayed = handing.Relayed("c", client, Path("/n"), {"pi": ("k",)}, connect=lambda *_: _Session(), err=err)
    starts.append(review)
    assert asyncio.run(relayed.proved("pi")) == adopted.Proof(False, told), "card L99a: a review owed, said so"
