"""A deploy at a client naming a listed machine (card L44b): control/client/adopting.py's AtClient and run, and
control/client/remote.py's route to them (docs/architecture/engine/11-control.md §16.11).
The machines stand in this process as test_control_adopted.py's `Box`es, its controller its `Ctl`, so the real
`adopted.one` and `Over` run with no process.
- Seen before the question: the controller's scan of a machine compared with the host key this computer sees, a first
  use's or the one it holds, which is the key kept for the proof; one the controller does not reach, one showing
  another key (said by fingerprint) and one with no key held each stop it, nothing changed on it.
- Handed: a new machine's key line, the controller's proof and its marker written once, naming the controller; a proof
  that fails takes the line out again and writes no marker, said with the deploy as its way out; a stop after each step,
  finished by a run again with the line once and the marker written once.
- run: machines.yml sent first (never under --check), then the adopting of the listed machines alone with the run's own
  words, and the controller's job asked of the rest with the names the walk did not stop on and no --adopt, never after
  a cancel (UNASKED); nothing of it where no listed machine is named or for an agents' device; a send that fails stops
  before any machine. --only ssh-config of listed machines runs here.
- End to end (review 700's M1): remote.client from a home with no vault and no vault key, its record naming the
  controller, against F30's stand-in machines for the walk (test_aw_adopt.py's; their markers and key lines the boxes)
  and a fake controller (the send, the scan and proof, the job): machines.yml sent first, each new machine asked and
  handed over, the names the walk did not stop on and the rest asked of the controller's job with the run's own words,
  and the exit the worse of the two; no vault made.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from aw_machine import SSH_FOLDER
from conftest import _let_go, _locks_now
from fleet_fixture import Template
from harness import REPO
from test_aw_adopt import _fleet_id, made, pki
from test_aw_adopt import _listed as _adopt_listed
from test_aw_adopt import _stood as _adopt_stood
from test_control_adopted import (
    CONTROLLER,
    ELSE,
    FLEET,
    HOST,
    KEY,
    PERSON,
    Box,
    Ctl,
    Killed,
    _boxes,
    _home,
    _line,
    _overs,
    _stand_in,
)

from claude_vm.control import adopted, bootstrap
from claude_vm.control.client import adopting, handing, remote
from claude_vm.control.client import repair as client_repair
from claude_vm.engine import adoption, deploy
from claude_vm.engine import fleet as fleets
from claude_vm.fleet import record as records
from claude_vm.guest import marker
from claude_vm.schema.words import EXITS, Line
from claude_vm.ssh import hostkeys, runner

__all__ = ["made", "pki"]
EACH_WORKER = {"worker_fleet"}
CLIENT = dataclasses.replace(
    records.first(FLEET),
    format=records.CONTROLLED,
    controller=CONTROLLER,
    controllers=(records.Controller(CONTROLLER, f"{KEY.type} {KEY.data}"),),
)


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    return Template(tmp_path_factory.mktemp("worker-fleet"))


def _new(name: str, **given) -> Box:
    return Box(name, given.pop("lines", [PERSON]), given.pop("data", None), **given)


def _client(tmp_path: Path, boxes: dict[str, Box]) -> tuple[adopting.AtClient, list, SimpleNamespace]:
    home = _home(tmp_path, CLIENT)
    held: dict[str, tuple[str, ...]] = {}
    at_client = adopting.AtClient(home, CLIENT, Ctl(boxes), KEY, held)  # type: ignore[arg-type]
    heard: list = []
    ctx = SimpleNamespace(job=None, heard=heard, emit=lambda kind, machine, text, **_: heard.append((kind, text)))
    return at_client, _overs(tmp_path, boxes), ctx


def _target(box: Box) -> fleets.Target:
    found = SimpleNamespace(name=box.name, identity=runner.listed_identity(box.name), automation=None, user="dev")
    return found  # type: ignore[return-value]


def _handed(at_client: adopting.AtClient, ctx: SimpleNamespace, box: Box, at: runner.Target) -> int:
    read = box.read()
    host = SimpleNamespace(password=None, environ={})
    return asyncio.run(at_client.handed(ctx, host, _target(box), at, read, _decided(read)))  # type: ignore[arg-type]


def test_a_detached_run_s_finished_asks_nothing_after_a_cancel_and_hands_its_ask_the_run_s_stopping(
    tmp_path, capsys
) -> None:
    """Review 720's L2 and L1 (card L44d): a detached walk that ended cancelled asks the controller's job nothing and
    says the line that asks it; one that did not asks it of the rest, handing the run's stopping on, which ends its
    approval's wait at the cancel (remote.asked's stopping)."""
    import threading

    at_client, _, _ = _client(tmp_path, _boxes(_new("pi")))
    asked: list[tuple[object, ...]] = []
    at_client.ask = lambda rest, stopping: asked.append((rest, stopping)) or EXITS["done"]
    at_client.others = ["vm1"]
    ctx = SimpleNamespace(stopping=threading.Event(), job=None)
    assert asyncio.run(at_client.finished(ctx, EXITS["cancelled"])) == EXITS["cancelled"]  # type: ignore[arg-type]
    assert asked == [] and "aw deploy vm1 was not asked of the controller" in capsys.readouterr().err
    assert asyncio.run(at_client.finished(ctx, EXITS["done"])) == EXITS["done"]  # type: ignore[arg-type]
    assert asked == [(["vm1"], ctx.stopping)], asked


def _decided(read: marker.Absent | marker.Fields | marker.Unreadable) -> adoption.PartyDecision:
    return adoption.decide_party(adoption.party_of(CLIENT), read, adoption.Asked.YES, machine="pi")


def test_the_controller_s_scan_is_compared_before_the_question_and_each_way_it_differs_stops_the_machine(
    tmp_path, monkeypatch
) -> None:
    seen, off, other, unheld = _new("pi"), _new("off", seen=False), _new("moved", host=_line(9)), _new("bare")
    unheld.filed = False
    boxes = _boxes(seen, off, other, unheld)
    _stand_in(monkeypatch, boxes)
    at_client, overs, _ = _client(tmp_path, boxes)

    class Two(Ctl):
        async def scanned(self, name: str):
            found = await super().scanned(name)
            return found if isinstance(found, adopted.Unseen) else (*found, ELSE)

    at_client.relayed = Two(boxes)  # type: ignore[assignment]
    pairs = zip(boxes.values(), overs, strict=True)
    said = {box.name: asyncio.run(at_client.seen(_target(box), over.target, None)) for box, over in pairs}
    assert said["pi"] == "" and at_client.held["pi"] == (HOST,)
    assert said["off"].startswith(f"off: the controller {CONTROLLER} cannot reach it at the address its copy"), said
    assert "Temporary failure in name resolution" in said["off"] and "aw deploy off run again adopts it" in said["off"]
    assert said["moved"].startswith("moved: the controller") and "another host key" in said["moved"], said
    moved, other_key = hostkeys.parse(_line(9)), hostkeys.parse(ELSE)
    assert f"({moved.fingerprint}, {other_key.fingerprint})" in said["moved"] and moved.body not in said["moved"]
    assert said["bare"].startswith("bare: this computer holds no host key under its name"), said
    fresh = hostkeys.parse(HOST)
    assert asyncio.run(at_client.seen(_target(unheld), overs[3].target, fresh)) == ""
    assert all(box.acts == [] and box.writes == 0 for box in boxes.values())

    class Owed(Ctl):
        async def scanned(self, name: str):
            raise handing.Reviewing("error: the review is owed; aw control reviewed ends it.")

    # test: review 745's M1, a deploy at a client while a rebuild's review is owed says the review's sentence
    at_client.relayed = Owed(boxes)  # type: ignore[assignment]
    said_owed = asyncio.run(at_client.seen(_target(seen), overs[0].target, None))
    assert said_owed == "error: the review is owed; aw control reviewed ends it.", said_owed


def test_a_new_machine_is_handed_over_its_marker_written_once_and_a_failed_proof_takes_its_line_out(
    tmp_path, monkeypatch
) -> None:
    pi, shut = _new("pi"), _new("shut", shut="Permission denied (publickey).")
    boxes = _boxes(pi, shut)
    _stand_in(monkeypatch, boxes)
    at_client, overs, ctx = _client(tmp_path, boxes)
    ended = {box.name: _handed(at_client, ctx, box, over.target) for box, over in zip((pi, shut), overs, strict=True)}
    assert ended == {"pi": EXITS["done"], "shut": EXITS["failed"]}
    assert pi.acts == ["add", "prove", "swap"] and pi.writes == 1 and pi.read() == marker.Fields(FLEET, CONTROLLER)
    assert shut.acts == ["add", "undo"] and shut.writes == 0 and shut.data is None and shut.lines == [PERSON]
    told = [text for _, text in ctx.heard if text.startswith("shut: the controller's login was not proved")]
    assert len(told) == 1 and told[0].endswith("aw deploy shut run again hands it over."), ctx.heard
    assert "hand-over's list" not in told[0]


def test_at_a_client_a_failed_proof_leaves_the_machine_unproved_on_the_controller_s_copy_a_sudo_asking_one_among_them(
    tmp_path, monkeypatch
) -> None:
    """Card L44d: a machine whose proof failed - shut, its login refused; asks, whose sudo asks a password, refused by
    the controller's own proof (prove.Prove's sudo -n true, review 663's M6) - is not handed over (its line out, no
    marker), said as staying unproved on the controller's copy of machines.yml, which nothing sends to narrow (review
    716's H1); pi is handed over."""
    from test_control_prove import _Ctx

    from claude_vm.control.job import main as job_main
    from claude_vm.control.job import prove

    pi, shut, asks = _new("pi"), _new("shut", shut="Permission denied (publickey)."), _new("asks")
    boxes = _boxes(pi, shut, asks)
    _stand_in(monkeypatch, boxes)

    async def sudo(job, target, words, *_):
        assert words[-2:] == ["-n", "true"], words
        return runner.Done(1, (), "sudo: a password is required")

    monkeypatch.setattr(runner, "run", sudo)

    class Proving(Ctl):
        async def proved(self, name: str) -> adopted.Proof:
            if name != "asks":
                return await super().proved(name)

            async def reach(ctx, identity, place, key):
                return None, SimpleNamespace(identity=identity), {}

            place = {"name": name, "address": "192.0.2.30", "user": "dev", "port": 22, "person": "dev"}
            job = _Ctx({prove.MACHINE: runner.listed_identity(name), prove.KEY: HOST, prove.PLACE: place})
            try:
                await prove.Prove(reach=reach)(job)  # type: ignore[arg-type]
            except job_main.Refused as refused:
                assert job.unfiled == [runner.listed_identity(name)]
                return adopted.Proof(False, str(refused))
            return adopted.Proof(True)

    monkeypatch.setattr(bootstrap, "_relisted", lambda *_: pytest.fail("machines.yml sent after a proof"))
    at_client, overs, ctx = _client(tmp_path, boxes)
    at_client.relayed = Proving(boxes)  # type: ignore[assignment]
    trio = zip((pi, shut, asks), overs, strict=True)
    ended = {box.name: _handed(at_client, ctx, box, over.target) for box, over in trio}
    assert ended == {"pi": EXITS["done"], "shut": EXITS["failed"], "asks": EXITS["failed"]}
    assert asks.acts == ["add", "undo"] and asks.data is None and asks.lines == [PERSON]
    said = [text for _, text in ctx.heard]
    sudo_said = prove.UNSUDO.format(user="dev", name="asks", why="sudo: a password is required")
    assert any(text.startswith("asks: ") and sudo_said in text for text in said), said
    stays = "stays on the controller's copy of machines.yml, unproved, and aw deploy {} run again hands it over."
    for name in ("shut", "asks"):
        assert any(text.startswith(f"{name}: ") and text.endswith(stays.format(name)) for text in said), said


@pytest.mark.parametrize("step", ["add", "prove", "swap"])
def test_a_stop_after_each_step_is_finished_by_a_run_again_the_line_once_and_the_marker_once(
    tmp_path, monkeypatch, step
) -> None:
    pi = _new("pi", stop=step)
    boxes = _boxes(pi)
    _stand_in(monkeypatch, boxes)
    at_client, overs, ctx = _client(tmp_path, boxes)
    with pytest.raises(Killed):
        _handed(at_client, ctx, pi, overs[0].target)
    read = pi.read()
    if step == "swap":
        assert read == marker.Fields(FLEET, CONTROLLER)
        assert _decided(read).outcome is adoption.Outcome.CHANGE
    else:
        assert isinstance(read, marker.Absent)
        assert _handed(at_client, ctx, pi, overs[0].target) == EXITS["done"]
    assert pi.writes == 1 and len(pi.holding()) == 1 and pi.read() == marker.Fields(FLEET, CONTROLLER)


def test_run_adopts_the_listed_alone_and_asks_the_controller_the_rest(tmp_path, monkeypatch, capsys) -> None:
    """review 700's H4 (a cancel asks nothing, said UNASKED), H5 (the run's own words reach deploy) and M4 (--check
    reaches the controller's ask as given); machines.yml is sent before it by remote.client alone (review 703's M1)."""
    from claude_vm.cli.before import RunWords

    home = _home(tmp_path, CLIENT)
    acts: list[object] = []
    monkeypatch.setattr(fleets, "listed_names", lambda where, names: tuple(each for each in names if each == "pi"))
    monkeypatch.setattr(remote, "agents_device", lambda controller: controller == "agent")
    ending = [EXITS["done"]]

    def deployed(run, *, handing, **values):
        acts.append(("deploy", run, values["names"], values.get("adopt")))
        handing.going(("pi",))
        return ending[0]

    monkeypatch.setattr(deploy, "deploy", deployed)
    words = RunWords(verbosity=2, set=("vm_user=bob",), log_dir="")
    values = {"names": ["box", "pi"], "adopt": True}
    assert adopting.run(home, CLIENT, "agent", words, values, {}) is None  # type: ignore[arg-type]
    assert adopting.run(home, CLIENT, "c", words, {"names": ["box"]}, {}) is None  # type: ignore[arg-type]
    assert acts == []
    status, rest, _ = adopting.run(home, CLIENT, "c", words, values, {})  # type: ignore[arg-type,misc]
    assert status == EXITS["done"] and rest == {"names": ["box", "pi"], "adopt": None}
    assert acts == [("deploy", words, ["pi"], True)] and acts[0][1] is words
    acts.clear()
    checked = {**values, "check": True}
    status, rest, _ = adopting.run(home, CLIENT, "c", words, checked, {})  # type: ignore[arg-type,misc]
    assert acts == [("deploy", words, ["pi"], True)] and rest == {"names": ["box", "pi"], "adopt": None, "check": True}
    acts.clear()
    capsys.readouterr()
    ending[0] = EXITS["cancelled"]
    assert adopting.run(home, CLIENT, "c", words, values, {})[:2] == (EXITS["cancelled"], None)  # type: ignore[index]
    err = capsys.readouterr().err
    # test: review 706's L2, the sentence says what was asked (the send, the scans) and the line that asks the rest
    assert adopting.UNASKED_REST.split("{command}")[0] in err and "aw deploy box pi was not asked" in err, err


def test_only_ssh_config_of_listed_machines_at_a_client_runs_here(monkeypatch) -> None:
    """review 700's H2: with a Handing, --only ssh-config refreshes this computer's aliases and adopts nothing."""
    import threading

    refreshed: list[object] = []

    async def refresh(ctx, host, chosen):
        refreshed.append(tuple(chosen))
        return True

    async def adopting_none(*_):
        raise AssertionError("an ssh-config run adopts nothing")

    monkeypatch.setattr(deploy.aliases, "refresh", refresh)
    monkeypatch.setattr(deploy, "adopting", adopting_none)
    plan = deploy.Asked(
        deploy.ALIASES,
        ("pi",),
        None,
        None,
        machines=("pi",),
        handing=object(),  # type: ignore[arg-type]
    )
    ctx = SimpleNamespace(cancelled=asyncio.Event(), stopping=threading.Event())
    assert asyncio.run(deploy._walked(ctx, None, plan, [])) == EXITS["done"]  # type: ignore[arg-type]
    assert refreshed == [("pi",)]


def test_remote_client_sends_machines_yml_once_before_a_verb_naming_a_machine_and_never_for_a_read_or_an_agent(
    tmp_path, monkeypatch, capsys
) -> None:
    """Card L44c (review 703's H2, M1, M3, L7), through remote.client: a verb whose words name a machine (vm_name)
    sends the file first, once on a deploy's road too, whatever the file lists now; a send that fails asks the
    controller nothing (exit 2); --check, status, a word that names no machine and an agents' device send nothing. A
    computer's deploy is handed the repair's offer (client/repair.py's), an agents' device's none (card L82)."""
    from claude_vm.cli.before import RunWords
    from claude_vm.control.client import state
    from claude_vm.schema.words import VERBS

    home, events, device = _home(tmp_path, CLIENT), [], ["c"]
    monkeypatch.setattr(state, "switch", lambda *given: device[0])
    monkeypatch.setattr(remote, "agents_device", lambda controller: controller == "agent")
    monkeypatch.setattr(bootstrap, "_relisted", lambda *given: events.append("sent") or bootstrap.LISTED_SENT)
    offers: list[object] = []

    def asked(controller: object, at: object, verb: Any, *rest: object, repair: Any = None, **more: object) -> int:
        events.append(verb.name)
        offers.extend([getattr(repair, "func", repair)] if verb.name == "deploy" else [])
        return 0

    monkeypatch.setattr(remote, "asked", asked)
    monkeypatch.setattr(adopting, "run", lambda *given: None)

    def client(verb: str, **values: object) -> int:
        return remote.client(home, CLIENT, VERBS[verb], RunWords(), values, environ={})

    assert client("login", names=["pi"]) == 0 and client("deploy", names=["gone"], only="configure") == 0
    assert events == ["sent", "login", "sent", "deploy"] and capsys.readouterr().err.count("controller's copy") == 2
    events.clear()
    assert client("deploy", names=["pi"], check=True) == client("status", names=["pi"]) == client("login") == 0
    assert client("settings", name="pi") == 0
    device[0] = "agent"
    assert client("login", names=["pi"]) == 0 and client("deploy", names=["gone"], only="configure") == 0
    assert events == ["deploy", "status", "login", "settings", "login", "deploy"], events
    assert offers == [client_repair.offer, client_repair.offer, None], offers
    device[0] = "c"
    events.clear()

    def unsent(*_):
        raise bootstrap.Refused(bootstrap.LISTED_UNSENT.format(why="it did not answer"))

    monkeypatch.setattr(bootstrap, "_relisted", unsent)
    assert client("login", names=["pi"]) == EXITS["failed"] and events == []
    assert "was not sent: it did not answer" in capsys.readouterr().err


def test_a_client_s_deploy_detach_that_adopts_here_runs_detached_and_asks_the_controller_s_job_detached(
    tmp_path, monkeypatch
) -> None:
    """Review 700's L7 (card L44d): at a client, deploy --detach naming a listed machine starts the same command
    detached (detached.start), machines.yml sent first and nothing adopted in the command's own process; that detached
    run adopts and asks the controller's job of the rest detached; one naming no listed machine, or an agents'
    device's (review 716's L1), starts nothing here and asks the controller's job detached. dispatch begins a detached
    run at a client before its verb (detached.begin)."""
    from claude_vm.cli import dispatch
    from claude_vm.cli.before import RunWords
    from claude_vm.control.client import state
    from claude_vm.runs import detached
    from claude_vm.schema.words import VERBS

    home, events = _home(tmp_path, CLIENT), []
    monkeypatch.setattr(state, "switch", lambda *given: "c")
    monkeypatch.setattr(remote, "agents_device", lambda controller: False)
    monkeypatch.setattr(adopting, "refused", lambda *given: None)
    monkeypatch.setattr(bootstrap, "_relisted", lambda *given: events.append("sent") or "")
    monkeypatch.setattr(fleets, "listed_names", lambda where, names: tuple(each for each in names if each == "pi"))

    def start(program, verb, run, values, env):
        events.append(("start", verb, values["names"]))
        return 0

    def adopted_here(where, record, controller, run, values, environ):
        events.append(("adopt", run.detached_run))
        return (0, {**values, "names": ["box"]}, None) if "pi" in values["names"] else None

    def asked(controller, at, verb, run, values, **_):
        events.append(("asked", values["names"], run.detach or run.detached_run))
        return 0

    monkeypatch.setattr(detached, "start", start)
    monkeypatch.setattr(adopting, "run", adopted_here)
    monkeypatch.setattr(remote, "asked", asked)

    def client(run: RunWords, *names: str) -> int:
        return remote.client(home, CLIENT, VERBS["deploy"], run, {"names": list(names)}, environ={})

    assert client(RunWords(detach=True), "box", "pi") == 0
    assert events == ["sent", ("start", "deploy", ["box", "pi"])], events
    events.clear()
    assert client(RunWords(detached_run=True), "box", "pi") == 0
    assert events == ["sent", ("adopt", True), ("asked", ["box"], True)], events
    events.clear()
    assert client(RunWords(detach=True), "box") == 0
    assert events == ["sent", ("adopt", False), ("asked", ["box"], True)], events
    events.clear()
    monkeypatch.setattr(remote, "agents_device", lambda controller: True)
    assert client(RunWords(detach=True), "box", "pi") == 0
    assert events == [("adopt", False), ("asked", ["box"], True)], events
    begun: list[bool] = []
    monkeypatch.setattr(detached, "begin", lambda: begun.append(True))
    monkeypatch.setattr(dispatch, "_home", lambda *given: home)
    monkeypatch.setattr(dispatch, "_fleet", lambda *given, **more: None)
    monkeypatch.setattr(dispatch, "_held", lambda *given: CLIENT)
    monkeypatch.setattr(dispatch, "_load", lambda handler: lambda *given, **more: begun.append(False) or 0)
    assert dispatch.dispatch(REPO, VERBS["deploy"], RunWords(detached_run=True), {"names": ["pi"]}) == 0
    assert begun == [True, False]


def test_a_client_s_deploy_ends_with_the_worse_of_its_two_halves_exits() -> None:
    assert remote._worse(EXITS["done"], EXITS["refused"]) == EXITS["refused"]
    assert remote._worse(EXITS["failed"], EXITS["done"]) == EXITS["failed"]
    assert remote._worse(EXITS["done"], EXITS["done"]) == EXITS["done"]


def test_end_to_end_at_a_client_with_no_vault_a_deploy_sends_adopts_hands_over_and_asks_the_controller_the_rest(
    made, engine_guard, monkeypatch
) -> None:
    """Review 700's M1 (H1, H2, its F3 and F4): remote.client's deploy at a client home with neither vault nor vault
    key, naming vm1 (no listed machine), new, shut (whose proof fails) and ours (its marker naming the controller):
    a refused option refuses it whole first (review 706's M1); then machines.yml sent first; new and shut seen and
    asked, new handed over (its line, the proof, its marker naming the
    controller), shut's line taken out again; the controller's job asked of vm1, new and ours, never --adopt, with the
    run's own words; the exit the adoption's failed, the worse; no vault or key made."""
    from claude_vm.cli.before import RunWords
    from claude_vm.control.client import handing, state
    from claude_vm.fleet import paths, sealed
    from claude_vm.runs import ask
    from claude_vm.schema.words import VERBS

    machines = _adopt_listed(made, "new", "shut", "ours")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    fleet_id, where = _fleet_id(), paths.home(REPO)
    found = records.read(where)
    assert found is not None
    named = {"controller": CONTROLLER, "controllers": CLIENT.controllers}
    client = dataclasses.replace(found, format=records.CONTROLLED, **named)
    records.write(where, client)
    where.key_file.unlink(missing_ok=True)
    sealed.path(where).unlink(missing_ok=True)
    ours = f"adopted as ours on 2026-12-01\nfleet={fleet_id}\ncontroller={CONTROLLER}\n".encode()
    boxes = {
        runner.listed_identity(name): Box(name, [PERSON], ours if name == "ours" else None, host=one.key,
                                          shut="Permission denied (publickey)." if name == "shut" else "")
        for name, one in machines.items()
    }  # fmt: skip
    _stand_in(monkeypatch, boxes)
    acts: list[tuple[object, ...]] = []
    questions: list[str] = []
    names = {runner.listed_identity(name): name for name in machines}

    async def answered(ctx, question, default, *_, machine=None, **__):
        questions.append(names[machine])
        return "y"

    class Controller(Ctl):
        async def scanned(self, name: str):
            acts.append(("scan", name))
            return await super().scanned(name)

    def asked(controller, control_dir, verb, run, values, *, browse=None, repair=None) -> int:
        assert repair is not None and repair.func is client_repair.offer
        acts.append(("asked", verb.name, tuple(values["names"]), values.get("adopt"), run))
        return EXITS["done"]

    monkeypatch.setattr(ask, "ask", answered)
    monkeypatch.setattr(deploy, "asks", lambda stage: True)
    monkeypatch.setattr(state, "switch", lambda *_: "the fake controller")
    monkeypatch.setattr(remote, "agents_device", lambda controller: False)
    monkeypatch.setattr(remote, "asked", asked)
    monkeypatch.setattr(bootstrap, "_relisted", lambda *_: acts.append(("sent",)) or bootstrap.LISTED_SENT)
    monkeypatch.setattr(handing, "Relayed", lambda name, *_, **__: Controller(boxes, name))
    run, before = RunWords(verbosity=1), _locks_now()
    # test: review 706's M1 (probe P3), an option a listed machine refuses refuses the whole command before the send
    sized = {"names": ["vm1", "new"], "cores": 4}
    assert remote.client(where, client, VERBS["deploy"], run, sized, environ=dict(os.environ)) == EXITS["refused"]
    assert acts == [] and not questions, acts
    values = {"names": ["vm1", "new", "shut", "ours"]}
    status = remote.client(where, client, VERBS["deploy"], run, values, environ=dict(os.environ))
    assert acts[0] == ("sent",), acts
    assert ("scan", "new") in acts and ("scan", "shut") in acts and ("scan", "ours") not in acts, acts
    assert acts[-1] == ("asked", "deploy", ("vm1", "new", "ours"), None, run), acts
    assert sorted(questions) == ["new", "shut"], questions
    new, shut = boxes[runner.listed_identity("new")], boxes[runner.listed_identity("shut")]
    assert new.acts == ["add", "prove", "swap"] and new.read() == marker.Fields(fleet_id, CONTROLLER), new
    assert shut.acts == ["add", "undo"] and shut.data is None and shut.lines == [PERSON], shut
    assert status == EXITS["failed"]
    assert not where.key_file.exists() and not sealed.path(where).exists()
    assert _let_go(before) == []
    # test: reviews 716's M2 and 720's H1, a detached run (begin's flag) with no vault key adopts shut as its own job
    # and asks the controller's job of the rest inside it, no page; one refused before its walk asks nothing (720's M1)
    from claude_vm.engine import fleet as fleets
    from claude_vm.runs import detached
    from claude_vm.runs import job as jobs

    inside: list[tuple[object, ...]] = []

    def asked_inside(controller, control_dir, verb, run, values, *, browse=None, stopping=None) -> int:
        running = [jobs.state(each) for each in jobs.listed(paths.jobs_dir(where))][:1]
        inside.append((tuple(values["names"]), browse, running, stopping is not None))
        return EXITS["failed"]

    monkeypatch.setattr(detached, "_RUNNING", True)
    monkeypatch.setattr(detached, "under_way", lambda job: None)
    monkeypatch.setattr(remote, "asked", asked_inside)
    shut.shut = ""
    away = RunWords(verbosity=1, detached_run=True)
    values = {"names": ["vm1", "new", "shut"]}
    assert remote.client(where, client, VERBS["deploy"], away, values, environ=dict(os.environ)) == EXITS["failed"]
    assert [(names[0], sorted(names), *rest) for names, *rest in inside] == [
        ("vm1", ["new", "shut", "vm1"], None, ["running"], True)
    ], inside
    assert shut.acts[2:] == ["add", "prove", "swap"] and shut.read() == marker.Fields(fleet_id, CONTROLLER), shut
    newest = jobs.listed(paths.jobs_dir(where))[0]
    assert newest.read().get("exit") == EXITS["failed"] and jobs.state(newest) == "failed", newest.read()
    assert _let_go(before) == []

    def unopened(*_, **__):
        raise fleets.Refused("error: the fleet could not be opened")

    monkeypatch.setattr(fleets, "open_machines", unopened)
    assert remote.client(where, client, VERBS["deploy"], away, values, environ=dict(os.environ)) == EXITS["refused"]
    assert len(inside) == 1, inside


def test_end_to_end_at_a_client_auto_not_let_in_s_deploy_and_other_filed_s_release_then_deploy_each_work(
    made, engine_guard, monkeypatch
) -> None:
    """Review 703's M4 and 716's H1 (card L44d), at a client home with the real sends, to a controller whose copy holds
    a widening for approval: AUTO_NOT_LET_IN's way out, aw deploy ours (handed over already), sends machines.yml and
    asks the controller's job; OTHER_FILED's, back's proof failing on another filed key: its deploy fails, line out,
    no marker, the copy left whole; then aw deploy box (a VM), aw release back (released.tell) and aw deploy back
    each go through, exit 0, no send held."""
    from claude_vm.cli.before import RunWords
    from claude_vm.control.client import control, handing, released, state, transport
    from claude_vm.control.job import prove
    from claude_vm.control.service import controls
    from claude_vm.engine import login
    from claude_vm.fleet import paths, sealed
    from claude_vm.runs import ask
    from claude_vm.schema.printer import said
    from claude_vm.schema.words import VERBS

    machines = _adopt_listed(made, "back", "ours")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    fleet_id, where = _fleet_id(), paths.home(REPO)
    found = records.read(where)
    assert found is not None
    named = {"controller": CONTROLLER, "controllers": CLIENT.controllers}
    client = dataclasses.replace(found, format=records.CONTROLLED, **named)
    records.write(where, client)
    where.key_file.unlink(missing_ok=True)
    sealed.path(where).unlink(missing_ok=True)
    ours = f"adopted as ours on 2026-12-01\nfleet={fleet_id}\ncontroller={CONTROLLER}\n".encode()
    boxes = {
        runner.listed_identity(name): Box(name, [PERSON], ours if name == "ours" else None, host=one.key)
        for name, one in machines.items()
    }
    _stand_in(monkeypatch, boxes)
    acts: list[tuple[object, ...]] = []
    filed = {"back": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOtherKeyTheControllerFiledBeforeItWasReImaged0"}

    class Filing(Ctl):
        async def scanned(self, name: str):
            acts.append(("scan", name))
            return await super().scanned(name)

        async def proved(self, name: str) -> adopted.Proof:
            if filed.get(name, self._box(name).host) != self._box(name).host:
                return adopted.Proof(False, prove.filed_said(name, "host.differs"))
            return await super().proved(name)

    answering = [EXITS["done"]]

    def asked(controller, control_dir, verb, run, values, *, browse=None, repair=None) -> int:
        acts.append(("asked", verb.name, tuple(values["names"]), values.get("adopt")))
        return answering[0]

    async def answered(ctx, question, default, *_, machine=None, **__):
        acts.append(("question",))
        return "y"

    copy: list[str] = []

    class Session:
        def call(self, method: str, params: dict[str, object]) -> object:
            if method == controls.LISTED:
                text = str(params["text"])
                held = copy and {*yaml.safe_load(text)} - {*yaml.safe_load(copy[-1])}
                acts.append((method, "held" if held else "taken"))
                if held:
                    raise transport.Answered(control.REQUIRED, "it waits", {control.APPROVAL: "a" * 32})
                copy.append(text)
                return {"digest": hashlib.sha256(text.encode()).hexdigest(), "listed": True}
            acts.append((method, params["machine"]))
            filed.pop(str(params["machine"]), None)
            return {**params, "released": True}

        def close(self) -> None:
            pass

        def end(self) -> None:
            pass

    monkeypatch.setattr(ask, "ask", answered)
    monkeypatch.setattr(deploy, "asks", lambda stage: True)
    monkeypatch.setattr(state, "switch", lambda *_: "the fake controller")
    monkeypatch.setattr(remote, "agents_device", lambda controller: False)
    monkeypatch.setattr(remote, "asked", asked)
    monkeypatch.setattr(state, "read", lambda *_: "the fake controller")
    state.folder(where).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(transport, "connect", lambda *_: Session())
    monkeypatch.setattr(handing, "Relayed", lambda name, *_, **__: Filing(boxes, name))
    run, environ, before = RunWords(verbosity=1), dict(os.environ), _locks_now()
    way = said(login.AUTO_NOT_LET_IN, {"name": "ours", "user": "aw-auto", "person": "me", "line": "aw login ours",
                                       "deploy": Line("deploy", {"names": ["ours"]}, host_flag="")})  # fmt: skip
    assert "aw deploy ours makes aw-auto" in way
    assert remote.client(where, client, VERBS["deploy"], run, {"names": ["ours"]}, environ=environ) == EXITS["done"]
    assert acts == [(controls.LISTED, "taken"), ("asked", "deploy", ("ours",), None)], acts
    assert _let_go(before) == []
    acts.clear()
    # test: L43's second round (item 5), the controller's refusal of the rest is the run's record's and log's end too
    from claude_vm.runs import job as jobs

    answering[0] = EXITS["refused"]
    logged = RunWords(verbosity=1, log_dir=str(where.root / "logs"))
    assert remote.client(where, client, VERBS["deploy"], logged, {"names": ["ours"]}, environ=environ) == 1
    newest = jobs.listed(paths.jobs_dir(where))[0].read()
    assert (newest.get("outcome"), newest.get("exit")) == ("failed", EXITS["refused"]), newest
    log = Path(str(newest.get("log"))).read_text().splitlines()
    assert log[-1].endswith("ended with exit 1, so this command's exit is 1 · outcome=failed · exit=1"), log
    answering[0] = EXITS["done"]
    assert _let_go(before) == []
    acts.clear()
    back = boxes[runner.listed_identity("back")]
    assert remote.client(where, client, VERBS["deploy"], run, {"names": ["back"]}, environ=environ) == EXITS["failed"]
    assert acts == [("scan", "back"), ("question",)], acts
    assert back.acts == ["add", "undo"] and back.data is None and back.lines == [PERSON], back
    assert _let_go(before) == []
    acts.clear()
    assert remote.client(where, client, VERBS["deploy"], run, {"names": ["box"]}, environ=environ) == EXITS["done"]
    assert acts == [("asked", "deploy", ("box",), None)], acts
    acts.clear()
    again = Line("release", {"name": "back", "tell": True}, host_flag="")
    told = released.tell(where, client, "back", environ, again, connect=lambda *_: Session())
    assert told[0] and acts == [(controls.RELEASED, "back")], told
    acts.clear()
    assert remote.client(where, client, VERBS["deploy"], run, {"names": ["back"]}, environ=environ) == EXITS["done"]
    assert acts == [("scan", "back"), ("question",), ("asked", "deploy", ("back",), None)], acts
    assert back.acts[2:] == ["add", "prove", "swap"] and back.read() == marker.Fields(fleet_id, CONTROLLER), back
    assert len(copy) == 1 and {*yaml.safe_load(copy[0])} == {"back", "ours"}, copy
