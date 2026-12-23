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
The run end to end through remote.client is test_aw_controller_lines.py's.
"""

from __future__ import annotations

import asyncio
import dataclasses
from pathlib import Path
from types import SimpleNamespace

import pytest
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
from claude_vm.control.client import adopting, remote
from claude_vm.engine import adoption, deploy
from claude_vm.engine import fleet as fleets
from claude_vm.fleet import record as records
from claude_vm.guest import marker
from claude_vm.schema.words import EXITS
from claude_vm.ssh import hostkeys, runner

CLIENT = dataclasses.replace(
    records.first(FLEET),
    format=records.CONTROLLED,
    controller=CONTROLLER,
    controllers=(records.Controller(CONTROLLER, f"{KEY.type} {KEY.data}"),),
)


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
    found = SimpleNamespace(name=box.name, identity=runner.listed_identity(box.name), automation=None)
    return found  # type: ignore[return-value]


def _handed(at_client: adopting.AtClient, ctx: SimpleNamespace, box: Box, at: runner.Target) -> int:
    read = box.read()
    host = SimpleNamespace(password=None, environ={})
    return asyncio.run(at_client.handed(ctx, host, _target(box), at, read, _decided(read)))  # type: ignore[arg-type]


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


def test_run_sends_machines_yml_first_adopts_the_listed_alone_and_asks_the_controller_the_rest(
    tmp_path, monkeypatch, capsys
) -> None:
    """review 700's H4 (a cancel asks nothing, said UNASKED), H5 (the run's own words reach deploy) and M4 (--check
    sends nothing)."""
    from claude_vm.cli.before import RunWords

    home = _home(tmp_path, CLIENT)
    acts: list[object] = []
    monkeypatch.setattr(fleets, "listed_names", lambda where, names: tuple(each for each in names if each == "pi"))
    monkeypatch.setattr(remote, "agents_device", lambda controller: controller == "agent")
    monkeypatch.setattr(bootstrap, "_relisted", lambda *_: acts.append("sent") or bootstrap.LISTED_SENT)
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
    status, rest = adopting.run(home, CLIENT, "c", words, values, {})  # type: ignore[arg-type,misc]
    assert status == EXITS["done"] and rest == {"names": ["box", "pi"], "adopt": None}
    assert acts == ["sent", ("deploy", words, ["pi"], True)] and acts[1][1] is words
    acts.clear()
    status, rest = adopting.run(home, CLIENT, "c", words, {**values, "check": True}, {})  # type: ignore[arg-type,misc]
    assert acts == [("deploy", words, ["pi"], True)] and rest == {"names": ["box", "pi"], "adopt": None, "check": True}
    acts.clear()
    capsys.readouterr()
    ending[0] = EXITS["cancelled"]
    assert adopting.run(home, CLIENT, "c", words, values, {}) == (EXITS["cancelled"], None)  # type: ignore[arg-type]
    err = capsys.readouterr().err
    assert "Stopped before aw deploy box pi was asked of the controller: nothing was asked of it" in err, err

    def unsent(*_):
        raise bootstrap.Refused(bootstrap.LISTED_UNSENT.format(why="it did not answer"))

    acts.clear()
    monkeypatch.setattr(bootstrap, "_relisted", unsent)
    assert adopting.run(home, CLIENT, "c", words, values, {}) == (EXITS["failed"], None)  # type: ignore[arg-type]
    assert acts == []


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


def test_a_deploy_at_a_client_adopts_here_then_asks_the_controller_and_exits_the_worse() -> None:
    assert remote._worse(EXITS["done"], EXITS["refused"]) == EXITS["refused"]
    assert remote._worse(EXITS["failed"], EXITS["done"]) == EXITS["failed"]
    assert remote._worse(EXITS["done"], EXITS["done"]) == EXITS["done"]
