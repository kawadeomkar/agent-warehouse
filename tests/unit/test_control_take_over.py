"""init --import --take-over at the person's computer (lib/claude_vm/control/take_over.py, card L25d; §16.11).

In this process, the handler as tools/aw starts it, its parties stood in (test_control_retire.py's World): the take-over
of a dead controller, the hosts and the plan said and the control VM's ID typed before any act, then the import, the
listing, the record, the marks, the tokens and the rekey in that order, finished by control --retire run again; refused
with nothing asked while the controller answers, where whether it does is unknown, and for each of the handler's other
refusals; a stop after each step finished by the take-over run again, no kept step done twice. The export opened by the
store's passphrase into the vault (control/client/handback.py), a wrong one refused before a byte is written. The route
from init's words (cli/dispatch.py's BY_FLAG, rule init.5). Through tools/aw: the refusal with no terminal.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path

import pytest
from aw_kit import run_aw
from pyrage import x25519
from test_control_bootstrap import _reports
from test_control_retire import (
    CONTROLLER,
    FLEET,
    PERSON,
    Admin,
    Ctl,
    Killed,
    Over,
    World,
    _client,
    _controlled,
    _home,
    _retiring,
)
from test_control_retire_admin import ALPHA, ALPHA_KEY, AUDIT, TOKEN, _saves_key, _vault

from claude_vm.cli import dispatch
from claude_vm.control import rebuilt, retire, take_over
from claude_vm.control.client import handback, state, transport
from claude_vm.control.job import backup as exporting
from claude_vm.control.keys import store
from claude_vm.fleet import export, mark, paths, registry
from claude_vm.fleet import record as records
from claude_vm.runs import ask, locks
from claude_vm.schema import rules
from claude_vm.schema.words import EXITS, VERBS, Line
from claude_vm.secret import Secret

PASSPHRASE = "correct horse battery staple"
GIVEN = (Path("/nonexistent/last.age"), Secret(PASSPHRASE), Line("init", {"import_": "last.age", "take_over": True}))


class Dead(Ctl):
    """The controller that does not answer: every act of the retire's refused as a lost connection."""

    async def told(self) -> str:
        self.world.step("told")
        raise retire.Refused(f"error: the controller {CONTROLLER} did not answer (ssh: Connection timed out)")


class Taking:
    """take_over.Taken over world, the export imported and the pools' VMs listed, and Made's rekeyed: this computer's
    key put on each VM."""

    def __init__(self, world: World) -> None:
        self.world = world

    async def taken_in(self, export: Path, passphrase: Secret, again: Line) -> retire.Imported:
        assert passphrase.reveal() == PASSPHRASE and again.values["take_over"] is True
        self.world.step("import")
        return retire.Imported(f"Imported the export {export.name}.", self.world.digest)

    async def planned(self) -> tuple[str, ...]:
        self.world.step("planned")
        return tuple(self.world.vms)

    async def rekeyed(self, vms, key: str) -> int:
        assert key == PERSON
        for vm in vms:
            self.world.vms[vm].add(PERSON)
        self.world.step(f"rekey {' '.join(vms)}")
        return EXITS["done"]


def _ended() -> None:
    for key in list(locks._TAKEN):
        locks._let_go(key)


def _stood(monkeypatch, world: World, typed: list[str], answers: object = False) -> list[str]:
    """The handler's world stood in: home world's, this computer's key PERSON, the controller answering as answers
    (an exception raised), the passphrase typed and each question answered the next of typed: the questions asked."""
    asked: list[str] = []

    def answering(*_: object) -> bool:
        if isinstance(answers, Exception):
            raise answers
        return bool(answers)

    async def answer(_ctx, question: str, _default: str, *_: object, **__: object) -> str:
        asked.append(question)
        return typed.pop(0)

    def made(_ctx, _home, _plan, _environ, _say) -> take_over.Made:
        taking = Taking(world)
        return take_over.Made(Admin(world), taking, taking.rekeyed, lambda: None)  # type: ignore[arg-type]

    monkeypatch.setattr(paths, "home", lambda *_, **__: world.home)
    monkeypatch.setattr(registry, "this_computers_key", lambda **_: [PERSON])
    monkeypatch.setattr(rebuilt, "answering", answering)
    monkeypatch.setattr(take_over, "_passphrase", lambda: PASSPHRASE)
    monkeypatch.setattr(take_over, "PARTS", made)
    monkeypatch.setattr(ask, "terminal", lambda: 0)
    monkeypatch.setattr(ask, "ask", answer)
    return asked


def test_a_dead_controller_s_fleet_is_taken_back_in_order_and_control_retire_then_finishes(
    tmp_path, monkeypatch
) -> None:
    """The plan names the hosts and what is lost before anything is asked of a host; anything but the control VM's ID
    declines, exit 1, nothing done. Typed: the import, the listing, the record (no controller, the dead one retired,
    both VMs listed), the marks, the tokens, then your key on each VM, exit 0. control --retire run again then takes the
    dead key out, says the tell failed, deletes the control VM and is done, the marks and tokens not asked again."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    asked = _stood(monkeypatch, world, ["no", CONTROLLER])
    said = _reports(monkeypatch)
    assert take_over.take_over(None, import_=str(GIVEN[0]), take_over=True) == EXITS["refused"]
    assert world.calls == [] and records.read(world.home) == _controlled() and len(said) == 1, said
    for part in (FLEET, CONTROLLER, "does not answer", "never start it", "Lost:", "token"):
        assert part in said[0], part
    _ended()
    assert take_over.take_over(None, import_=str(GIVEN[0]), take_over=True) == EXITS["done"], said
    assert world.calls == ["import", "planned", "mark", "tokens", "rekey a b"], world.calls
    assert asked == [take_over.ASKED.format(controller=CONTROLLER)] * 2
    assert records.read(world.home) == _retiring("a", "b") and mark.parse(world.comment) == mark.Mark(FLEET, "none")
    assert "control --retire takes the dead control VM's key" in said[-1], said
    plan = retire.planned(world.home, tuple)
    assert plan.stage == retire.LISTED and plan.vms == ("a", "b")
    ended = asyncio.run(retire.retired(world.home, plan, Dead(world), Admin(world), Over(world), say=lambda _: None))
    assert ended.status == EXITS["done"] and "was not told it is retired" in " ".join(ended.said), ended.said
    assert world.calls[5:] == ["unkeyed a", "unkeyed b", "told", "removed", "standalone"], world.calls
    assert all(lines == {PERSON} for lines in world.vms.values()), world.vms
    found = records.read(world.home)
    assert found is not None and found.retiring is None and found.controller == records.NONE


def test_the_take_over_is_refused_with_nothing_asked_of_any_machine(tmp_path, monkeypatch, capfd) -> None:
    """A controller that answers, one whether it answers is unknown, --confirm beside it, an agent device, no terminal
    and a record with nothing to take over: each refused, exit 1, on standard error, no passphrase read; a passphrase
    not read ends it with its reader's status (client/control.py's passphrase). Nothing is done."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    lost = rebuilt.Refused("unasked")
    lost.__cause__ = transport.Lost("ssh: kex_exchange_identification: read: Connection reset by peer")
    address = "control.example.ts.net"
    cases = (
        (True, {}, "", take_over.ANSWERS.split(" at ")[0].format(controller=CONTROLLER)),
        (lost, {}, "", f"answers at {address} is not known (ssh: kex_exchange_identification"),
        (False, {"confirm": FLEET}, "", take_over.ALONE),
        (False, {}, "agent1", take_over.AGENT),
    )
    for answers, values, device, words in cases:
        _stood(monkeypatch, world, [], answers)
        monkeypatch.setattr(take_over, "_passphrase", lambda: pytest.fail("the passphrase was read"))
        if device:
            monkeypatch.setenv(state.AGENT_DEVICE, device)
        assert take_over.take_over(None, import_="x.age", take_over=True, **values) == EXITS["refused"], words
        err = capfd.readouterr().err
        assert words in err and "nothing was asked" in err, (words, err)
    monkeypatch.delenv(state.AGENT_DEVICE)
    monkeypatch.setattr(ask, "terminal", lambda: None)
    assert take_over.take_over(None, import_="x.age", take_over=True) == EXITS["refused"]
    assert capfd.readouterr().err.strip() == take_over.NO_TERMINAL
    monkeypatch.setattr(ask, "terminal", lambda: 0)
    monkeypatch.setattr(take_over, "_passphrase", lambda: EXITS["cancelled"])
    assert take_over.take_over(None, import_="x.age", take_over=True) == EXITS["cancelled"]
    records.write(world.home, _retiring())
    assert take_over.take_over(None, import_="x.age", take_over=True) == EXITS["refused"]
    assert capfd.readouterr().err.strip() == take_over.NOTHING.format(file=records.path(world.home))
    assert world.calls == [] and not (state.folder(world.home) / retire.FILE).exists()


STEPS = ("import", "planned", "mark", "tokens", "rekey a b")


@pytest.mark.parametrize("stop", STEPS)
def test_a_stop_after_each_step_is_finished_by_the_take_over_run_again(tmp_path, stop: str) -> None:
    """Stopped in a step, the take-over run again from the stage its record reads (take_over.planned) does that step
    again and what is left, never a step kept as done: the record once written is past (LISTED)."""
    world = World(_home(tmp_path, _controlled()), stop=stop)
    _client(world.home)
    taking = Taking(world)
    made = take_over.Made(Admin(world), taking, taking.rekeyed, lambda: None)  # type: ignore[arg-type]

    def run() -> int:
        plan = take_over.planned(world.home)
        return asyncio.run(take_over.taken(world.home, plan, made, GIVEN, PERSON, say=lambda _: None))

    with pytest.raises(Killed):
        run()
    world.stop = ""
    past = STEPS.index(stop) > STEPS.index("planned")
    assert take_over.planned(world.home).stage == (retire.LISTED if past else retire.FRESH)
    assert run() == EXITS["done"], world.calls
    for step in STEPS:
        assert world.calls.count(step) == (2 if step == stop else 1), (step, world.calls)
    assert records.read(world.home) == _retiring("a", "b") and mark.parse(world.comment) == mark.Mark(FLEET, "none")
    assert all(PERSON in lines for lines in world.vms.values()), world.vms


def _scheduled(target: Path, to: x25519.Identity, hosts: dict[str, str]) -> Path:
    """A scheduled export at target as the controller's export job writes it (job/backup.py's archive with no wrap):
    its store holding the fleet's token and the audit token, its identity behind the passphrase's slot, sealed to to."""
    folder = target.parent / f"{target.name}.store"
    folder.mkdir()
    kept = store.Store.create(folder, {store.PASSPHRASE: Secret(PASSPHRASE)})
    kept.put("token@pve", Secret(TOKEN))
    kept.put(f"{store.AUDIT_TOKEN}@pve", Secret(AUDIT))
    plain = exporting.archive(export.packed(b"s"), kept.exported(), {}, 0.0, hosts)
    target.write_bytes(exporting.sealed(plain, (str(to.to_public()),)))
    return target


def test_the_export_is_imported_by_the_store_s_passphrase_and_a_wrong_one_writes_nothing(
    tmp_path: Path, aw_home: Path, engine_guard, monkeypatch
) -> None:
    """The last export, sealed to this computer's saves key and carrying no wrap, opens by the store's passphrase (its
    slot wrapped by a stand-in for age's scrypt, test_control_restore.py's): its fleet token into a vault made here,
    ALPHA's host key filed. A wrong passphrase is refused naming the take-over's line, with nothing written."""

    def wrapped(identity: object, secret: Secret) -> str:
        return json.dumps([str(identity), hashlib.sha256(secret.reveal().encode()).hexdigest()])

    def unwrapped(wrapped: str, secret: Secret) -> object:
        identity, digest = json.loads(wrapped)
        if digest != hashlib.sha256(secret.reveal().encode()).hexdigest():
            return None
        return x25519.Identity.from_str(identity)

    monkeypatch.setattr(store, "_wrapped", wrapped)
    monkeypatch.setattr(store, "_unwrapped", unwrapped)
    aw_home.mkdir()
    home = _home(tmp_path, _controlled())
    key = _saves_key(home)
    last = _scheduled(tmp_path / "last.age", key, {ALPHA: ALPHA_KEY})
    again = Line("init", {"import_": str(last), "take_over": True})
    with pytest.raises(retire.Refused) as refused:
        handback.imported(home, CONTROLLER, last, os.environ, passphrase=Secret("wrong"), again=again)
    assert "the passphrase given does not open its store" in refused.value.sentence
    assert "aw init --import" in refused.value.sentence and not paths.key_file(home).exists()
    imported = handback.imported(home, CONTROLLER, last, os.environ, passphrase=Secret(PASSPHRASE), again=again)
    assert imported.said.startswith(f"Imported the export {last}: 1 of the fleet's secrets"), imported.said
    assert _vault(home) == ({"token@pve": TOKEN}, {ALPHA: (ALPHA_KEY,)})


def test_init_s_words_route_the_take_over_and_hold_it_to_import() -> None:
    """--take-over beside --import runs control/take_over.py, without it init --import's; alone it is refused by
    init.5, which names --import."""
    init = VERBS["init"]
    assert dispatch.by_option(init, {"import_": "x", "take_over": True}) == "control.take_over:take_over"
    assert dispatch.by_option(init, {"import_": "x", "take_over": False}) == "engine.init_import:init_import"
    alone = rules.RULES["init.5"].check({"take_over": True})
    assert alone is not None and "--take-over" in alone and "aw init --import" in alone, alone
    assert rules.RULES["init.6"].check({"import_": "x", "take_over": True}) is None


def test_the_take_over_refused_through_tools_aw_with_no_terminal(home) -> None:
    ran = run_aw("init", "--import", "last.age", "--take-over", home=home)
    assert ran.returncode == EXITS["refused"] and ran.stderr.strip().endswith(take_over.NO_TERMINAL), ran
