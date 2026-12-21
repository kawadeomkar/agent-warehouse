"""aw code at a client (card L21g, docs/architecture/engine/11-control.md §16.11): the controller's road for one machine
the editor device holds (control/service/road.py), the base's window over it through the jump
(control/client/code.py), and the blocks a client's writer made for a departed machine or another controller taken out
while the standalone prune leaves them alone. Every file is under the test's own home: never the developer's ~/.ssh or
~/.claude."""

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
from claude_vm.fleet import paths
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


HELD, REVOKED, EMPTY = _key(1), _key(2), _key(3)
FOUND = {"name": "alpha", "identity": IDENTITY, "address": "192.0.2.51", "state": "running", "user": "dev"}


def _devices(connection: sqlite3.Connection) -> None:
    rows = [("ed1", HELD, None), ("ed2", REVOKED, 10), ("ed3", EMPTY, None)]
    for name, key, revoked in rows:
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at, revoked_at) "
            "VALUES (?, 'editor', ?, ?, NULL, 0, ?)",
            (name, key, keyfiles.fingerprint(key), revoked),
        )
    for device, machine in (("ed1", "alpha"), ("ed2", "alpha"), ("ed3", "omega")):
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
            for name, key in asked:
                try:
                    said.append(await made.handler({"name": name, "key": key}, api.Caller(frozenset())))
                except api.Refused as refused:
                    said.append(refused.code)
        return said

    said = asyncio.run(ask())
    assert said[0] == {**FOUND, "host_key": _key(9), "held": ["alpha"]}
    assert said[1:] == [road.UNKNOWN] * 4
    assert (found, keyed) == (["alpha", "omega"], [IDENTITY])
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


def _opening(job, home: Path, tmp_path: Path, controller: state.Controller, held=("alpha",)) -> client_code.Opening:
    ssh = str(ssh_stand_in(tmp_path, []) / "ssh")
    control = tmp_path / "masters"
    control.mkdir(mode=0o700)
    environ = {"HOME": str(home), "XDG_RUNTIME_DIR": str(control)}
    values = {
        "editor": "zed", "vm_projects_dir": "/home/dev/projects", "claude_ssh_config": True, "ssh_executable": ssh,
        "claude_ssh_config_include": False, "machine_claims": "warn", "github_auth": False,
    }  # fmt: skip
    host = SimpleNamespace(
        name="adopted", host_flag="", environ=environ, home=paths.home(REPO), hosts_named=(), reached_by=("localhost",),
        values={name: SimpleNamespace(value=value) for name, value in values.items()},
        fleet=SimpleNamespace(controller=CONTROLLER, fleet="f" * 32),
    )  # fmt: skip
    machine = jump.Machine("alpha", "192.0.2.51", "dev", IDENTITY, _key(7))
    files = aliases.Files.of(environ, paths.state(paths.home(REPO)))
    files.config.parent.mkdir(parents=True, exist_ok=True)
    made = client_code.Opening(
        _Ctx(job), host, code.Asked("alpha"), "zed", None,  # type: ignore[arg-type]
        road=client_code.Road(machine, tuple(held)), controller=controller, files=files,
    )  # fmt: skip
    return made


def test_a_client_takes_out_the_blocks_its_writer_made_for_a_departed_machine_and_the_standalone_prune_leaves_them(
    job, home, tmp_path, controller
) -> None:
    """Q3: beta, which the editor holds no longer, and the old controller's jump and alias go; the jump, alpha, a
    standalone alias, a block recording the controller with no jump, and beta's block written by hand stay. A
    standalone fleet's prune reads each block the client's writer made as one recorded elsewhere, and removes none."""
    opening = _opening(job, home, tmp_path, controller)
    opening.files.config.write_text(MANAGED)
    target = asyncio.run(opening.find())
    kept = opening.files.config.read_text()
    left = [block["name"] for block in aliases.kept_blocks(kept)]
    assert left == [JUMP, "alpha", "delta", "epsilon"] and kept.endswith("Host beta\n    HostName 192.0.2.99\n")
    said = [event[2] for event in opening.ctx.events if event[0] == "report" or "Removed" in event[2]]
    assert any("beta" in each for each in said) and any(f"aw-jump-{OLD}" in each for each in said), said
    assert (target.identity, target.address, target.user) == (IDENTITY, "192.0.2.51", "dev")
    blocks = [block for block in aliases.kept_blocks(MANAGED) if block["origin"] != "pve"]
    plan = proxmox.ssh_config_prune(blocks, [], aliases.OWNED_PATTERN, ["localhost"], "pve", [])
    assert plan["prune"] == [] and plan["refused"] == []
    assert {each["name"] for each in plan["elsewhere"]} == {JUMP, "alpha", "beta", f"aw-jump-{OLD}", "gamma", "epsilon"}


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


def test_no_verb_but_init_install_control_and_login_answers_not_built_yet_at_a_client() -> None:
    """The Done when: every verb of the table is asked by a road of its own (remote.ROADS), sent as a job (JOBS), or run
    at the computer (cli/dispatch.py's AT_THE_COMPUTER, NO_FLEET), so NOT_YET is said for none; code is the client's."""
    from claude_vm.cli import dispatch
    from claude_vm.schema.words import VERBS

    asked = remote.ROADS | remote.JOBS | set(dispatch.AT_THE_COMPUTER) | set(dispatch.NO_FLEET)
    assert set(VERBS) - asked == set() and remote.CODE in remote.ROADS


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
    tmp_path, controller, monkeypatch
) -> None:
    worded: list[tuple] = []
    monkeypatch.setattr(state, "switch", lambda *given: controller)
    monkeypatch.setattr(client_code, "word", lambda *given: worded.append(given) or 0)
    monkeypatch.setattr(remote, "asked", lambda *given, **more: pytest.fail("code was asked of the service"))
    verb, kept = SimpleNamespace(name=remote.CODE), SimpleNamespace(controller=CONTROLLER)
    where = paths.home(REPO)
    assert remote.client(where, kept, verb, None, {"name": "alpha"}, environ={}) == 0  # type: ignore[arg-type]
    assert [(given[0], given[1], given[4]) for given in worded] == [(where, controller, {"name": "alpha"})]
