"""aw code at a client (card L21g, docs/architecture/engine/11-control.md §16.11): the controller's road for one machine
the editor device holds (control/service/road.py), the base's window over it through the jump
(control/client/code.py), and the aliases a client's writer made for a departed machine taken out, never another
controller's, while the standalone prune leaves them alone. Every file is under the test's own home: never the
developer's ~/.ssh or ~/.claude."""

from __future__ import annotations

import asyncio
import base64
import sqlite3
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import ssh_stand_in
from harness import REPO

from claude_vm import proxmox
from claude_vm.control.client import code as client_code
from claude_vm.control.client import jump, remote, state, transport
from claude_vm.control.service import api, keyfiles, road, store
from claude_vm.engine import aliases, code
from claude_vm.fleet import overrides, paths
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.schema.words import EXITS

CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
OLD = "0a1b2c3d-4e5f-4a6b-8c7d-8e9f0a1b2c3d"
IDENTITY = "agent-warehouse-4f1c0000-0000-4000-8000-000000000001"
JUMP = f"aw-jump-{CONTROLLER}"


def _key(seed: int) -> str:
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", 32) + bytes([seed]) * 32
    return f"ssh-ed25519 {base64.b64encode(blob).decode()}"


HELD, REVOKED, EMPTY, OTHERS = _key(1), _key(2), _key(3), _key(4)
FOUND = {"name": "alpha", "identity": IDENTITY, "address": "192.0.2.51", "state": "running", "user": "dev"}


def _devices(connection: sqlite3.Connection) -> None:
    """Editors enrolled by laptop1, ed4 by laptop2 (card L21n)."""
    for computer in ("laptop1", "laptop2"):
        row = (computer, f"n{computer}")
        connection.execute("INSERT INTO devices (name, kind, node, added_at) VALUES (?, 'computer', ?, 0)", row)
    rows = [("ed1", HELD, None, 1), ("ed2", REVOKED, 10, 1), ("ed3", EMPTY, None, 1), ("ed4", OTHERS, None, 2)]
    for name, key, revoked, by in rows:
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at, revoked_at, enrolled_by) "
            "VALUES (?, 'editor', ?, ?, NULL, 0, ?, ?)",
            (name, key, keyfiles.fingerprint(key), revoked, by),
        )
    held = (("ed1", "alpha"), ("ed2", "alpha"), ("ed3", "omega"), ("ed3", "sigma"), ("ed4", "alpha"))
    for device, machine in held:
        connection.execute(
            "INSERT INTO editor_machines (device, machine) SELECT id, ? FROM devices WHERE name = ?", (machine, device)
        )


def test_the_road_answers_only_a_machine_the_editor_key_holds_and_reads_nothing_before_that_hold(tmp_path) -> None:
    """Q1 to Q4 of the coordinator's rulings: held first, then the fleet's machine, then its host key alone; a machine
    not held, one held by a revoked device, one held that the controller has not read, each road.unknown alike."""
    found: list[str] = []
    keyed: list[str] = []

    def machine(name: str) -> dict[str, object] | None:
        found.append(name)
        if name == "omega":
            return None
        if name == "sigma":
            return {**FOUND, "name": name, "address": "", "state": "stopped"}
        return dict(FOUND) if name == "alpha" else {**FOUND, "name": name, "identity": IDENTITY[:-1] + "9"}

    async def host_key(identity: str) -> str:
        keyed.append(identity)
        return _key(9)

    async def ask() -> list[object]:
        said: list[object] = []
        async with await store.Store.open(tmp_path / "store.sqlite") as opened:
            await opened.write(_devices)
            made = road.operation(opened, machine, host_key)
            asked = (("alpha", HELD), ("beta", HELD), ("alpha", REVOKED), ("alpha", EMPTY), ("omega", EMPTY))
            more = (("sigma", EMPTY), ("alpha", "ssh-ed25519 AAA"), ("alpha", OTHERS))
            for name, key, by in [*((*each, "laptop1") for each in (*asked, *more)), ("alpha", OTHERS, "laptop2")]:
                try:
                    caller = api.Caller(frozenset(), device=by)
                    said.append(await made.handler({"name": name, "key": key}, caller))
                except api.Refused as refused:
                    said.append((refused.code, refused.facts) if refused.facts else refused.code)
        return said

    said = asyncio.run(ask())
    assert said[0] == {**FOUND, "host_key": _key(9), "held": ["alpha"]}
    assert said[1:5] == [road.UNKNOWN] * 4
    # test: review 650's L3 and L2, a held machine stopped is refused with its state, and a key that is no key unknown
    assert said[5:7] == [(road.STOPPED, {"state": "stopped"}), road.UNKNOWN]
    assert said[7:] == [road.UNKNOWN, said[0]]
    assert (found, keyed) == (["alpha", "omega", "sigma", "alpha"], [IDENTITY] * 2)
    assert road.REFUSALS[road.UNKNOWN].message.endswith("or has not read it yet")


@pytest.fixture
def job(home):
    made = jobs.create(paths.jobs_dir(paths.home(REPO)), "code", "code alpha", "pve", [], {"kind": "terminal"}, True)
    rundir.make(made)
    yield made
    rundir.remove(made)
    jobs.drop(made)


@pytest.fixture
def controller(tmp_path) -> state.Controller:
    folder = tmp_path / "state" / state.FOLDER
    folder.mkdir(mode=0o700, parents=True)
    for name in (state.KEY, state.EDITOR_KEY, state.KNOWN_HOSTS):
        (folder / name).write_text(name)
        (folder / name).chmod(0o600)
    return state.Controller(CONTROLLER, "ctl.example", "laptop1", folder)


def _block(name: str, origin: str, *lines: str) -> str:
    body = "".join(f"    {line}\n" for line in lines)
    return f"# BEGIN agent-warehouse: {name}\n# origin: {origin}\nHost {name}\n{body}# END agent-warehouse: {name}\n"


MANAGED = (
    _block(JUMP, CONTROLLER, "HostName ctl.example")
    + _block("alpha", CONTROLLER, "HostName 192.0.2.51", f"ProxyJump {JUMP}")
    + _block("beta", CONTROLLER, "HostName 192.0.2.52", f"ProxyJump {JUMP}")
    + _block(f"aw-jump-{OLD}", OLD, "HostName old.example")
    + _block("gamma", OLD, "HostName 192.0.2.53", f"ProxyJump aw-jump-{OLD}")
    + _block("delta", "pve", "HostName 192.0.2.54")
    + _block("epsilon", CONTROLLER, "HostName 192.0.2.55")
    + "Host beta\n    HostName 192.0.2.99\n"
)


class _Ctx:
    def __init__(self, made: jobs.Job) -> None:
        self.events: list[tuple[str, str | None, str, dict]] = []
        self.job, self.cancelled = made, asyncio.Event()

    def emit(self, kind: str, machine: str | None, text: str, **data: object) -> None:
        self.events.append((kind, machine, text, data))


def _opening(
    job, home: Path, tmp_path: Path, controller: state.Controller, held=("alpha",), road=None, **more: object
) -> client_code.Opening:
    ssh = str(ssh_stand_in(tmp_path, []) / "ssh")
    control = tmp_path / "masters"
    control.mkdir(mode=0o700)
    environ = {"HOME": str(home), "XDG_RUNTIME_DIR": str(control)}
    values = {
        "editor": "zed", "vm_projects_dir": "/home/dev/projects", "claude_ssh_config": True, "ssh_executable": ssh,
        "claude_ssh_config_include": False, "machine_claims": "warn", "github_auth": False, **more,
    }  # fmt: skip
    host = SimpleNamespace(
        name="adopted", host_flag="", environ=environ, home=paths.home(REPO), hosts_named=(), reached_by=("localhost",),
        values={name: overrides.Value(name, value, overrides.LAYERS[1]) for name, value in values.items()},
        fleet=SimpleNamespace(controller=CONTROLLER, fleet="f" * 32),
    )  # fmt: skip
    machine = jump.Machine("alpha", "192.0.2.51", "dev", IDENTITY, _key(7))
    files = aliases.Files.of(environ, paths.state(paths.home(REPO)))
    files.config.parent.mkdir(parents=True, exist_ok=True)
    made = client_code.Opening(
        _Ctx(job), host, code.Asked("alpha"), "zed", None,  # type: ignore[arg-type]
        road=road or client_code.Road(machine, tuple(held)), controller=controller, files=files,
    )  # fmt: skip
    return made


def test_a_client_takes_out_the_blocks_its_writer_made_for_a_departed_machine_and_the_standalone_prune_leaves_them(
    job, home, tmp_path, controller
) -> None:
    """Q3, as review 650's M1 narrows it: beta, which the editor holds no longer, goes; the jump, alpha, the old
    controller's jump and alias, a standalone alias, a block recording the controller with no jump, and beta's block
    written by hand stay. A standalone fleet's prune reads the client's blocks as recorded elsewhere, removing none."""
    opening = _opening(job, home, tmp_path, controller)
    opening.files.config.write_text(MANAGED)
    target = asyncio.run(opening.find())
    kept = opening.files.config.read_text()
    left = [block["name"] for block in aliases.kept_blocks(kept)]
    assert left == [JUMP, "alpha", f"aw-jump-{OLD}", "gamma", "delta", "epsilon"]
    assert kept.endswith("Host beta\n    HostName 192.0.2.99\n")
    said = [event[2] for event in opening.ctx.events if event[0] == "report" or "Removed" in event[2]]
    assert any("beta" in each for each in said) and not any(f"aw-jump-{OLD}" in each for each in said), said
    assert (target.identity, target.address, target.user) == (IDENTITY, "192.0.2.51", "dev")
    blocks = [block for block in aliases.kept_blocks(MANAGED) if block["origin"] != "pve"]
    plan = proxmox.ssh_config_prune(blocks, [], aliases.OWNED_PATTERN, ["localhost"], "pve", [])
    assert plan["prune"] == [] and plan["refused"] == []
    assert {each["name"] for each in plan["elsewhere"]} == {JUMP, "alpha", "beta", f"aw-jump-{OLD}", "gamma", "epsilon"}


def test_code_at_a_client_applies_what_the_road_says_the_machine_keeps_switched_off(
    job, home, tmp_path, controller
) -> None:
    """Review L6-1's H3: the road answers what the machine's record keeps switched off, as status's row says it
    (opened.Fleet.road), and the client's find applies it as the base's find does, so the session copy and the carry do
    no more at a client than at a computer; a name off the switch-off list is never taken."""
    kept = ["claude_sessions_sync", ["repo_sync"], "repo_sync", "vm_cores"]
    session = _Session({**FOUND, "host_key": _key(7), "held": ["alpha"], "switched_off": kept})
    given = client_code.asked(session, "alpha", "ssh-ed25519 AAA")  # type: ignore[arg-type]
    assert given.switched_off == ("claude_sessions_sync", "repo_sync")
    opening = _opening(job, home, tmp_path, controller, road=given, claude_sessions_sync=True, repo_sync=True)
    assert opening.handoff.sync is True and opening.settings["repo_sync"] is True
    asyncio.run(opening.find())
    assert opening.handoff.sync is False and opening.settings["repo_sync"] is False
    assert opening.settings["claude_sessions_sync"] is False and opening.settings["editor"] == "zed"


def test_code_at_a_client_writes_the_jump_s_alias_and_opens_a_stand_in_editor_through_it(
    job, home, tmp_path, controller
) -> None:
    """The alias through the jump with the editor's key, the machine's key filed as the controller holds it, the reach
    made over the same road (ProxyJump to the jump, the editor key, the product's known-hosts file), and the window's
    launch, a stand-in editor of the test's own, started with the alias; the VM's reads and writes stood in."""
    opening = _opening(job, home, tmp_path, controller)
    log, editor = tmp_path / "started.log", tmp_path / "zed-stand-in"
    editor.write_text(f'#!/bin/sh\necho "$@" >> "{log}"\n')
    editor.chmod(0o755)
    reads: list[str] = []

    async def read(name, words, reach):
        reads.append(name)
        return code.runner.Done(0, ("dev:x:1000:1000::/home/dev:/bin/bash",), "")

    async def settled(*given):
        return {"root": "/home/dev/projects", "files_dir": "/home/dev/projects/.agent-warehouse", "terminal": False}

    async def nothing(*given):
        return None

    async def planned(target, folder, where, route):
        return {"vm_writes": [], "helpers": [], "launch": [str(editor), "ssh://alpha"], "report": [], "report_end": []}

    opening.read = read  # type: ignore[method-assign]
    opening.folder = settled  # type: ignore[method-assign]
    for step in ("read_sessions", "read_repo", "directory", "copy_sessions", "carry_repo", "notes"):
        setattr(opening, step, nothing)
    opening.editor_here = planned  # type: ignore[method-assign]
    opening.settings["vm_projects_dir"] = ""
    asyncio.run(opening.run())
    text = opening.files.config.read_text()
    assert f"# BEGIN agent-warehouse: {JUMP}\n" in text and f"    ProxyJump {JUMP}\n" in text
    assert f"# origin: {CONTROLLER}\nHost alpha\n" in text and str(controller.editor_key) in text
    assert opening.files.known_hosts.read_text() == f"{IDENTITY} {_key(7)}\n"
    reached = opening.reached
    assert reached is not None and reached.identity_file == controller.editor_key
    # test: review 650's M3, the reach is the road's machine: its identity, address and account
    assert (reached.identity, reached.address, reached.account) == (IDENTITY, "192.0.2.51", "dev")
    # test: review 650's L5, the write is said as the base's: the connect line, and the Include line, which is off
    texts = " ".join(" ".join(str(each[2]).split()) for each in opening.ctx.events)
    assert f"Put this line at its top: Include {opening.files.config}" in texts and "ssh alpha" in texts, texts
    assert dict(reached.given) == {"ProxyJump": JUMP} and reached.known_hosts == opening.files.known_hosts
    assert reads == ["home"] and log.read_text() == "ssh://alpha\n"


class _Session:
    def __init__(self, answer: object) -> None:
        self.answer, self.calls, self.closed = answer, [], False

    def call(self, method: str, params: dict) -> object:
        self.calls.append((method, params))
        if isinstance(self.answer, transport.Answered):
            raise self.answer
        return self.answer

    def close(self) -> None:
        self.closed = True


def test_the_road_is_asked_with_the_editor_key_s_public_line_and_a_refusal_runs_nothing(
    home, tmp_path, controller, monkeypatch, capsys
) -> None:
    """word: the editor key's public half sent, never its private key; the road's answer given to the window's run;
    road.unknown said with the line that shows the machines, and no run made; no editor key said with its add line."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    made = ed25519.Ed25519PrivateKey.generate()
    pem = made.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()
    )
    controller.editor_key.write_bytes(pem)
    line = made.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
    runs: list[tuple] = []
    monkeypatch.setattr(client_code, "_run", lambda *given: runs.append(given) or 0)
    from claude_vm.fleet import record

    where = paths.home(REPO)
    record.write(where, record.FleetRecord(record.CONTROLLED, record.new_id(), dict(record.KNOWN), CONTROLLER))
    session = _Session({**FOUND, "host_key": _key(7), "held": ["alpha", "beta"]})
    got = client_code.word(where, controller, tmp_path, None, {"name": "alpha"}, {"HOME": str(home)},
                           connect=lambda *given: session)  # fmt: skip
    assert got == 0 and session.calls == [(road.ROAD, {"name": "alpha", "key": line})] and session.closed
    opened = runs[0][6].keywords["road"]
    assert opened == client_code.Road(jump.Machine("alpha", "192.0.2.51", "dev", IDENTITY, _key(7)), ("alpha", "beta"))
    unknown = _Session(transport.Answered(road.UNKNOWN, road.REFUSALS[road.UNKNOWN].message, {}))
    got = client_code.word(where, controller, tmp_path, None, {"name": "alpha"}, {"HOME": str(home)},
                           connect=lambda *given: unknown)  # fmt: skip
    err = capsys.readouterr().err
    assert got == EXITS["refused"] and len(runs) == 1 and "aw status" in err and "has not read it yet" in err
    controller.editor_key.unlink()
    got = client_code.word(where, controller, tmp_path, None, {"name": "alpha"}, {"HOME": str(home)},
                           connect=lambda *given: session)  # fmt: skip
    assert got == EXITS["refused"] and "aw control --add-device editor" in capsys.readouterr().err


def test_the_holder_gives_no_key_for_a_machine_with_none_filed_and_passes_any_other_refusal_on() -> None:
    from claude_vm.control.service import holder

    asked: list[tuple[str, dict]] = []

    async def answered(method: str, params: dict) -> dict:
        asked.append((method, params))
        raise api.Refused(params["host"])

    made = holder.Holder(None)  # type: ignore[arg-type]
    made._ask = answered  # type: ignore[method-assign]
    assert asyncio.run(made.host_key(holder.UNFILED)) == ""
    with pytest.raises(api.Refused):
        asyncio.run(made.host_key("grant.refused"))
    assert asked == [("host.key", {"host": holder.UNFILED}), ("host.key", {"host": "grant.refused"})]


def test_code_at_a_client_is_the_client_s_own_run_never_a_request_of_the_service_s(
    tmp_path, controller, monkeypatch, capsys
) -> None:
    worded: list[tuple] = []
    monkeypatch.setattr(state, "switch", lambda *given: controller)
    monkeypatch.setattr(client_code, "word", lambda *given: worded.append(given) or 0)
    monkeypatch.setattr(remote, "asked", lambda *given, **more: pytest.fail("code was asked of the service"))
    verb, kept = SimpleNamespace(name=remote.CODE, words=None), SimpleNamespace(controller=CONTROLLER)
    where = paths.home(REPO)
    assert remote.client(where, kept, verb, None, {"name": "alpha"}, environ={}) == 0  # type: ignore[arg-type]
    assert [(given[0], given[1], given[4]) for given in worded] == [(where, controller, {"name": "alpha"})]
    # test: review 650's L6, an agents' server is refused code in its own words, and nothing is run
    monkeypatch.setattr(remote, "agents_device", lambda *given: True)
    refused = remote.client(where, kept, verb, None, {"name": "alpha"}, environ={})  # type: ignore[arg-type]
    assert refused == EXITS["refused"]
    assert len(worded) == 1 and "agents' server" in capsys.readouterr().err


def test_two_fleets_under_one_home_each_take_out_only_their_own_controller_s_departed_aliases(
    job, home, tmp_path, controller
) -> None:
    """Review 650's M1: one managed file, two fleets of this HOME, each a client of its own controller; each code takes
    out its own controller's aliases for a machine its editor holds no longer, and never the other's jump or aliases."""
    other_folder = tmp_path / "other" / state.FOLDER
    other_folder.mkdir(mode=0o700, parents=True)
    other = state.Controller(OLD, "old.example", "laptop1", other_folder)
    (tmp_path / "two").mkdir()
    mine, theirs = _opening(job, home, tmp_path, controller), _opening(job, home, tmp_path / "two", other)
    assert mine.files.config == theirs.files.config
    mine.files.config.write_text(MANAGED)
    asyncio.run(theirs.find())
    left = [block["name"] for block in aliases.kept_blocks(mine.files.config.read_text())]
    assert left == [JUMP, "alpha", "beta", f"aw-jump-{OLD}", "delta", "epsilon"]
    asyncio.run(mine.find())
    left = [block["name"] for block in aliases.kept_blocks(mine.files.config.read_text())]
    assert left == [JUMP, "alpha", f"aw-jump-{OLD}", "delta", "epsilon"]


def test_the_notes_a_client_writes_say_the_controller_s_vm_and_its_own_lines(job, home, tmp_path, controller) -> None:
    """Review 650's M2: the notes rendered for the road's machine name the controller's VM, the address it gives, the
    alias aw code writes again and the key the controller holds, never machines.yml or the ssh-config deploy."""
    opening = _opening(job, home, tmp_path, controller)
    target = asyncio.run(opening.find())
    settled = {"root": "/home/dev/projects", "target": "/home/dev/projects", "notes_dir": "/home/dev/.aw-notes"}
    text = " ".join(code.notes_text(opening.notes_values(target, settled, {}, True, "")).split())
    assert f"A VM of the fleet of the controller **{CONTROLLER}**, reached through its jump" in text
    assert "(as the controller gives it)" in text and "`aw code alpha` on your machine writes it again" in text
    assert "files the key the controller holds for it" in text
    assert "A machine machines.yml lists" not in text and "as machines.yml lists it" not in text
    assert "--only ssh-config` on your machine refreshes it" not in text and "adopts it again" not in text, text


def test_a_road_naming_another_machine_a_stopped_one_and_a_take_over_each_run_nothing(
    home, tmp_path, controller, monkeypatch, capsys
) -> None:
    """Review 650's M3, L3 and L8: an answer that names another machine refused; a held machine stopped, or running with
    no address, said as the base's code says it; --take-over refused before anything is asked."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    pem = ed25519.Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()
    )
    controller.editor_key.write_bytes(pem)
    runs: list[tuple] = []
    monkeypatch.setattr(client_code, "_run", lambda *given: runs.append(given) or 0)
    from claude_vm.fleet import record

    where = paths.home(REPO)
    record.write(where, record.FleetRecord(record.CONTROLLED, record.new_id(), dict(record.KNOWN), CONTROLLER))
    stopped = road.REFUSALS[road.STOPPED].message
    sessions = [
        _Session({**FOUND, "name": "beta", "host_key": _key(7), "held": ["alpha", "beta"]}),
        _Session(transport.Answered(road.STOPPED, stopped, {"state": "stopped"})),
        _Session(transport.Answered(road.STOPPED, stopped, {"state": "running"})),
    ]
    errs = []
    for session in sessions:
        got = client_code.word(where, controller, tmp_path, None, {"name": "alpha"}, {"HOME": str(home)},
                               connect=lambda *given, session=session: session)  # fmt: skip
        errs.append((got, " ".join(capsys.readouterr().err.split())))
    assert [got for got, _ in errs] == [EXITS["refused"]] * 3 and runs == []
    assert "its answer named another machine" in errs[0][1]
    assert "alpha is stopped, so there is nothing to connect to: aw deploy alpha --start starts it" in errs[1][1]
    assert "alpha is running and reported no address" in errs[2][1]
    asked = _Session({**FOUND, "host_key": _key(7), "held": ["alpha"]})
    values = {"name": "alpha", "take_over": True}
    got = client_code.word(where, controller, tmp_path, None, values, {"HOME": str(home)}, connect=lambda *given: asked)
    assert got == EXITS["refused"] and asked.calls == [] and "--take-over is refused" in capsys.readouterr().err


def test_github_s_device_flow_at_a_client_is_left_signed_in_too_old_or_counted_at_the_controller(
    job, home, tmp_path, controller, monkeypatch
) -> None:
    """Review 650's L7: gh signed in leaves nothing held; a gh too old is said as the base says it; gh not there is held
    with login's line, since the count reads the fleet's hosts."""
    from claude_vm.guest.signin import github as device

    opening = _opening(job, home, tmp_path, controller)
    opening.editor = {**opening.editor, "claude_terminal": "started"}
    opening.github_web = lambda: True  # type: ignore[method-assign]
    opening.reached = SimpleNamespace()  # type: ignore[assignment]
    held: list[object] = []
    for state_found in (device.SIGNED_IN, device.TOO_OLD, None):

        async def found(*given, answer=state_found):
            return answer

        monkeypatch.setattr(device, "held", found)
        target = SimpleNamespace(name="alpha")
        asyncio.run(opening.github_decided(target, {"terminal": True}, "alpha", None))  # type: ignore[arg-type]
        held.append((opening.github_held, opening.github_go))
    too_old = code.GITHUB_TOO_OLD.format(old=code.github_too_old_said(True))
    assert held[:2] == [("", None), (too_old, False)]
    assert held[2][1] is False and held[2][0].startswith("GitHub left as it is: the count"), held
