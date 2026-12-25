"""init --import --take-over at the person's computer (lib/claude_vm/control/take_over.py, card L25d; §16.11).

In this process, the handler as tools/aw starts it, its parties stood in (test_control_retire.py's World): the take-over
of a dead controller, the hosts and the plan said and the controller's ID typed before any act, then the import, the
listing, the record, the marks, the tokens and the rekey in that order, finished by control --retire run again; refused
with nothing asked while the controller answers, where whether it does is unknown, and for each of the handler's other
refusals; a stop after each step finished by the take-over run again, no kept step done twice. The export opened by the
store's passphrase into the vault (control/client/handback.py), a wrong one, or one whose fleet.json names another
controller, refused before a byte is written. The route from init's words (cli/dispatch.py's BY_FLAG, rule init.5).
Through tools/aw: the refusal with no terminal. Review 726's round, at the fake Proxmox with only the hello, the
terminal and the administrator's sign-in stood in: a stop at the listing, the mark and the tokens naming the take-over's
line, its run again making the tokens again (M1); a whole take-over over two hosts, a running control VM refused and a
stopped one set not to start at boot, a VM off the list left unkeyed, each host's rekey line (M2, M4, L4); a host that
does not answer left behind on its name typed (M3). A fleet of machines alone (card L95a): the take-over through its
real parties in the fleet's words, the machines handed and finished by control --retire, the dead controller's tell
settled by the ID typed, its device deleted; a stop at each step finished by the take-over run again.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import os
import re
import threading
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import run_aw
from fleet_fixture import Template, mark_pool, recorded, refusing_ssh, whole_fleet
from harness import ENGINE_POOL, REPO, _pve, _pve_vm, fake_fleet
from pki import proxmox_pki
from pyrage import x25519
from test_control_bootstrap import _reports
from test_control_retire import (
    CONTROLLER,
    FLEET,
    PERSON,
    SECOND,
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
from claude_vm.control import bootstrap, rebuilt, retire, retire_hosts, retire_run, take_over
from claude_vm.control.client import handback, state, transport
from claude_vm.control.job import backup as exporting
from claude_vm.control.keys import store
from claude_vm.engine import fleet as engine_fleet
from claude_vm.engine import init as engine_init
from claude_vm.engine import init_api
from claude_vm.fleet import export, hosts, mark, paths, registry
from claude_vm.fleet import record as records
from claude_vm.pve import access, outside, pin
from claude_vm.pve.answers import ProxmoxError
from claude_vm.runs import ask, attached, locks
from claude_vm.schema import printer, rules
from claude_vm.schema.words import EXITS, VERBS, Line
from claude_vm.secret import Secret

EACH_WORKER = {"worker_fleet"}
PASSPHRASE = "correct horse battery staple"
GIVEN = (Path("/nonexistent/last.age"), Secret(PASSPHRASE), Line("init", {"import_": "last.age", "take_over": True}))
UNANSWERED = f"the controller {CONTROLLER} did not answer (ssh: Connection timed out)"


class Dead(Ctl):
    """The controller that does not answer: every act of the retire's refused as a lost connection."""

    async def told(self) -> str:
        self.world.step("told")
        raise retire.Refused(f"error: {UNANSWERED}")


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

    async def reached(self) -> list[str]:
        return []

    async def adopted(self, taking: bool = False) -> tuple:
        return ()

    async def joined(self, taking: bool = False, vms: object = None) -> retire.Joined:
        return retire.Joined()

    async def kept_down(self) -> str:
        return "The control VM is down."

    async def rekeyed(self, vms, key: str) -> tuple[int, tuple[Line, ...]]:
        assert key == PERSON
        for vm in vms:
            self.world.vms[vm].add(PERSON)
        self.world.step(f"rekey {' '.join(vms)}")
        return EXITS["done"], ()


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

    def made(_ctx, _home, _plan, _environ, _say, _again) -> take_over.Made:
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
    tmp_path, monkeypatch, capfd
) -> None:
    """The plan names the hosts and what is lost before anything is asked of a host; anything but the controller's ID
    declines, exit 1, nothing done. Typed: the import, the listing, the record (no controller, the dead one retired,
    both VMs listed), the marks, the tokens, then your key on each VM, exit 0. control --retire run again then takes the
    dead key out, says the tell failed as settled by the ID typed at the take-over, never that the controller is
    removed next where no bootstrap.json is kept (card L95a), deletes the control VM and is done, the marks and tokens
    not asked again. The end deletes the controller only where it is a control VM (review 744's L1). L43's sitting: the
    plan is printed at the terminal above the question, and the last report at the end."""
    world = World(_home(tmp_path, _controlled()))
    _client(world.home)
    asked = _stood(monkeypatch, world, ["no", CONTROLLER])
    said = _reports(monkeypatch)
    assert take_over.take_over(None, import_=str(GIVEN[0]), take_over=True) == EXITS["refused"]
    assert world.calls == [] and records.read(world.home) == _controlled() and len(said) == 1, said
    for part in (FLEET, f"the controller {CONTROLLER}, which does not answer", "never start it", "Lost:", "token"):
        assert part in said[0], part
    assert said[0] in capfd.readouterr().out
    _ended()
    assert take_over.take_over(None, import_=str(GIVEN[0]), take_over=True) == EXITS["done"], said
    assert capfd.readouterr().out.rstrip().endswith(said[-1].rstrip())
    assert world.calls == ["import", "planned", "mark", "tokens", "rekey a b"], world.calls
    assert asked == [take_over.ASKED.format(controller=CONTROLLER)] * 2
    assert records.read(world.home) == _retiring("a", "b") and mark.parse(world.comment) == mark.Mark(FLEET, "none")
    assert "control --retire takes the dead controller's key" in said[-1], said
    recorded = f"names no controller now, and keeps {CONTROLLER} as retired and not told"
    assert any(recorded in each for each in said), said
    assert "where it is a control VM, the VM (where it runs on a machine, it says what is left there)" in said[-1]
    plan = retire.planned(world.home, tuple)
    assert plan.stage == retire.LISTED and plan.vms == ("a", "b")
    ended = asyncio.run(retire.retired(world.home, plan, Dead(world), Admin(world), Over(world), say=lambda _: None))
    assert ended.status == EXITS["done"] and "was not told it is retired" in " ".join(ended.said), ended.said
    untold = {"controller": CONTROLLER, "why": UNANSWERED}
    assert retire.UNTOLD_TAKEN_OVER.format(**untold) in ended.said, ended.said
    assert not any("removed next" in each for each in ended.said), ended.said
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
    records.write(world.home, _retiring("a"))
    retire._keep(world.home, CONTROLLER, **{take_over.TAKING: True})
    _stood(monkeypatch, world, [], True)
    assert take_over.take_over(None, import_="x.age", take_over=True) == EXITS["refused"]
    err = " ".join(capfd.readouterr().err.split())
    assert "answers at control.example.ts.net again" in err and "aw init --import x.age --take-over run again" in err
    plan = take_over.planned(world.home)
    for error in (hosts.Refused("error: the hosts' files are not read"), ValueError("no host")):
        monkeypatch.setattr(bootstrap, "places", lambda _environ, error=error, **_: (_ for _ in ()).throw(error))
        with pytest.raises(retire.Refused) as refused:
            take_over._made(SimpleNamespace(stopping=None), world.home, plan, {}, print, GIVEN[2])  # type: ignore[arg-type]
        assert refused.value.status == EXITS["refused"] and str(error) in refused.value.sentence
    assert world.calls == []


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


def _scheduled(
    target: Path, to: x25519.Identity, hosts: dict[str, str], fleet: bytes, tokens: dict[str, str] | None = None
) -> Path:
    """A scheduled export at target as the controller's export job writes it (job/backup.py's archive with no wrap):
    its store holding each host's fleet token (tokens, by host) and audit token, its identity behind the passphrase's
    slot, and the fleet's folder's fleet.json, fleet; sealed to to."""
    folder = target.parent / f"{target.name}.store"
    folder.mkdir()
    kept = store.Store.create(folder, {store.PASSPHRASE: Secret(PASSPHRASE)})
    for host, token in (tokens or {"pve": TOKEN}).items():
        kept.put(f"token@{host}", Secret(token))
        kept.put(f"{store.AUDIT_TOKEN}@{host}", Secret(AUDIT))
    plain = exporting.archive(export.packed(b"s"), kept.exported(), {}, 0.0, hosts, folder={records.FILE: fleet})
    target.write_bytes(exporting.sealed(plain, (str(to.to_public()),)))
    return target


def _scrypt(monkeypatch) -> None:
    """The passphrase's slot wrapped by a stand-in for age's scrypt (test_control_restore.py's)."""

    def wrapped(identity: object, secret: Secret) -> str:
        return json.dumps([str(identity), hashlib.sha256(secret.reveal().encode()).hexdigest()])

    def unwrapped(wrapped: str, secret: Secret) -> object:
        identity, digest = json.loads(wrapped)
        if digest != hashlib.sha256(secret.reveal().encode()).hexdigest():
            return None
        return x25519.Identity.from_str(identity)

    monkeypatch.setattr(store, "_wrapped", wrapped)
    monkeypatch.setattr(store, "_unwrapped", unwrapped)


def test_the_export_is_imported_by_the_store_s_passphrase_and_a_wrong_one_writes_nothing(
    tmp_path: Path, aw_home: Path, engine_guard, monkeypatch
) -> None:
    """The last export, sealed to this computer's saves key and carrying no wrap, opens by the store's passphrase
    (_scrypt): its fleet token into a vault made here, ALPHA's host key filed. A wrong passphrase, or an export whose
    fleet.json names another controller (restore.fleet_of, review 726's L5), is refused naming the take-over's line,
    with nothing written."""
    _scrypt(monkeypatch)
    aw_home.mkdir()
    home = _home(tmp_path, _controlled())
    key = _saves_key(home)
    other = records.path(home).read_bytes().replace(CONTROLLER.encode(), SECOND.encode())
    elsewhere = _scheduled(tmp_path / "other.age", key, {}, other)
    with pytest.raises(retire.Refused) as refused:
        handback.imported(home, CONTROLLER, elsewhere, os.environ, passphrase=Secret(PASSPHRASE), again=GIVEN[2])
    assert f"no fleet's record (fleet.json) naming the controller {CONTROLLER}" in refused.value.sentence
    last = _scheduled(tmp_path / "last.age", key, {ALPHA: ALPHA_KEY}, records.path(home).read_bytes())
    again = Line("init", {"import_": str(last), "take_over": True})
    with pytest.raises(retire.Refused) as refused:
        handback.imported(home, CONTROLLER, last, os.environ, passphrase=Secret("wrong"), again=again)
    assert "the passphrase given does not open its store" in refused.value.sentence
    assert "aw init --import" in refused.value.sentence and not paths.key_file(home).exists()
    imported = handback.imported(home, CONTROLLER, last, os.environ, passphrase=Secret(PASSPHRASE), again=again)
    assert imported.said.startswith(f"Imported the export {last}: 1 of the fleet's secrets"), imported.said
    assert _vault(home) == ({"token@pve": TOKEN}, {ALPHA: (ALPHA_KEY,)})
    first = tmp_path / "aw-fleet.age"
    first.write_bytes(export.AGE + export.PASSPHRASE + b"c2FsdA 10\n" + bytes(64))
    with pytest.raises(retire.Refused) as refused:
        handback.imported(home, CONTROLLER, first, os.environ, passphrase=Secret(PASSPHRASE), again=again)
    assert "none was given" not in refused.value.sentence, "L43's sitting: a passphrase was typed"
    assert "sealed with a passphrase, as the fleet's own export aw control writes" in refused.value.sentence
    assert "aw control sync collects the controller's last one" in refused.value.sentence, refused.value.sentence


def test_init_s_words_route_the_take_over_and_hold_it_to_import() -> None:
    """--take-over beside --import runs control/take_over.py, without it init --import's; beside an empty --import it
    is refused before anything is asked (review 726's L1); alone it is refused by init.5, which names --import."""
    init = VERBS["init"]
    assert dispatch.by_option(init, {"import_": "x", "take_over": True}) == "control.take_over:take_over"
    assert dispatch.by_option(init, {"import_": "x", "take_over": False}) == "engine.init_import:init_import"
    where = paths.Home(Path("/x"), Path("/x/state"), Path("/x/key"), "variable")
    assert paths.retire_record(where) == state.folder(where) / retire.FILE
    with pytest.raises(dispatch.Refused, match="aw init --import <"):
        dispatch.by_option(init, {"import_": "", "take_over": True})
    alone = rules.RULES["init.5"].check({"take_over": True})
    assert alone is not None and "--take-over" in alone and "aw init --import" in alone, alone
    assert rules.RULES["init.6"].check({"import_": "x", "take_over": True}) is None


def test_the_take_over_refused_through_tools_aw_with_no_terminal(home) -> None:
    ran = run_aw("init", "--import", "last.age", "--take-over", home=home)
    assert ran.returncode == EXITS["refused"] and ran.stderr.strip().endswith(take_over.NO_TERMINAL), ran


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def two(home, tmp_path, pki, engine_guard, worker_fleet):
    """A whole fleet of the hosts pve and nuc, each a fake of its own whose administrator signs in."""
    first, second = tmp_path / "fake-pve", tmp_path / "fake-nuc"
    first.mkdir()
    second.mkdir()
    for first_base in fake_fleet(first, engine=True, certificate=(pki["cert"], pki["key"])):
        pve = whole_fleet(home, first_base, first, pki, template=worker_fleet)
        for second_base in fake_fleet(second, engine=True, certificate=(pki["cert"], pki["key"])):
            nuc = whole_fleet(home, second_base, second, pki, host="nuc", fleet=pve.fleet)
            engine_guard.first_on_path(refusing_ssh(home))
            yield {"pve": pve, "nuc": nuc}


def _taking(monkeypatch, tmp_path: Path, fleets: dict, pki, unanswered: set[str]) -> tuple[Path, list[str]]:
    """The fleets' controller dead, with only its hello, the terminal and each administrator's sign-in stood in: the
    record and every pool's mark naming CONTROLLER, the client folder with its saves key, the last export holding each
    host's fleet token and this fleet.json (_scheduled), this computer's key PERSON; a host of unanswered gives no
    connection. The export and the hosts signed in to."""
    from test_control_machines import ADMIN, PASSWORD

    where = paths.home(REPO)
    fleet = next(iter(fleets.values())).fleet
    records.write(where, dataclasses.replace(_controlled(), fleet=fleet))
    for each in fleets.values():
        _pve(each.base, "PUT", "fake/administrator", userid=ADMIN, password=PASSWORD)
        mark_pool(each.base, fleet, controller=CONTROLLER)
    _scrypt(monkeypatch)
    tokens = {name: each.secret for name, each in fleets.items()}
    export = _scheduled(tmp_path / "last.age", _saves_key(where), {}, records.path(where).read_bytes(), tokens)
    logins: list[str] = []

    async def sign_in(place) -> init_api.Login:
        logins.append(place.host)
        if place.host in unanswered:
            raise engine_init.Unanswered(f"the host {place.host} gave no connection in time")
        admin = access.login(fleets[place.host].base, pin.kept(pki["ca"]), ADMIN, Secret(PASSWORD), None)
        return init_api.Login(admin, ADMIN, None)

    monkeypatch.setattr(retire_hosts, "signing_in", lambda _ctx: sign_in)
    monkeypatch.setattr(registry, "this_computers_key", lambda **_: [PERSON])
    monkeypatch.setattr(rebuilt, "answering", lambda *_: False)
    monkeypatch.setattr(take_over, "_passphrase", lambda: PASSPHRASE)
    monkeypatch.setattr(ask, "terminal", lambda: 0)
    return export, logins


def _asking(monkeypatch, typed: dict[str, str]) -> list[str]:
    """Each question answered as a person at the terminal would: the controller's ID, typed["leave"] at a host that
    does not answer, and each rekey's names, but "no" at the host typed["decline"] names. The questions asked."""
    asked: list[str] = []

    async def answer(_ctx, question: str, *_: object, **__: object) -> str:
        asked.append(question)
        if question.startswith("Type the controller's ID"):
            return CONTROLLER
        if question.endswith(bootstrap.LEAVE):
            return typed.get("leave", "")
        named = re.search(r", on (.+?)(?: on (\S+))?, through the cloud-init keys", question)
        assert named is not None, question
        return "no" if typed.get("decline") and named[2] == typed["decline"] else named[1]

    monkeypatch.setattr(ask, "ask", answer)
    return asked


def _take(export: Path) -> int:
    status = take_over.take_over(None, import_=str(export), take_over=True)
    _ended()
    return status


def _again(export: Path) -> str:
    return printer.said("{line}", {"line": Line("init", {"import_": str(export), "take_over": True})})


def _keys(base: str, vmid: int) -> str:
    return urllib.parse.unquote(str(_pve(base, "GET", f"nodes/pve/qemu/{vmid}/config")["data"].get("sshkeys", "")))


def _comment(base: str, pki) -> str:
    from test_control_machines import ADMIN, PASSWORD

    with access.login(base, pin.kept(pki["ca"]), ADMIN, Secret(PASSWORD), None) as reading:
        return reading.pool(ENGINE_POOL).comment


def _once(monkeypatch, module: object, name: str, error: Exception) -> None:
    real, raised = getattr(module, name), []

    def stopping(*args: object, **kwargs: object) -> object:
        if not raised:
            raised.append(error)
            raise error
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, stopping)


@pytest.mark.parametrize("stop", ["listing", "mark", "tokens"])
def test_a_take_over_stopped_at_the_listing_the_mark_or_the_tokens_names_its_own_run_which_makes_the_tokens_again(
    home, tmp_path: Path, pki, worker_fleet, engine_guard, monkeypatch, stop: str
) -> None:
    """Review 726's M1: at a whole fleet at the fake Proxmox, a pool that is not read at the listing (RELISTED's), a
    mark Proxmox refuses (MARK_LEFT) or a token not made again (UNTOKENED) stops the take-over, naming its own line,
    never control --retire's; run again it finishes, each host's token made again and the mark naming none."""
    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"])):
        made = whole_fleet(home, base, directory, pki, template=worker_fleet)
        export, _ = _taking(monkeypatch, tmp_path, {"pve": made}, pki, set())
        _asking(monkeypatch, {})
        said = _reports(monkeypatch)
        stopped = {
            "listing": (engine_fleet, "members", engine_fleet.Refused("the pool could not be read")),
            "mark": (outside, "pool_marked", ProxmoxError("the pool is locked")),
            "tokens": (outside, "token_again", ProxmoxError("the token is locked")),
        }[stop]
        _once(monkeypatch, *stopped)
        first = _take(export)
        refusal = next(text for text in said if text.startswith("error:"))
        status = _take(export)
        comment = _comment(base, pki)
    where = paths.home(REPO)
    flat = " ".join(refusal.split())
    assert first != EXITS["done"] and f"{_again(export)} run again" in flat and "control --retire" not in flat, flat
    assert status == EXITS["done"], said
    assert _vault(where)[0]["token@pve"] != made.secret and mark.parse(comment) == mark.Mark(made.fleet, mark.NONE)
    found = records.read(where)
    assert found is not None and found.controller == records.NONE


def test_a_take_over_runs_over_two_hosts_at_the_fake_proxmox_and_keeps_the_control_vm_down(
    two, tmp_path: Path, pki, monkeypatch
) -> None:
    """Review 726's M2, M4 and L4, the real parties (_made, Here) over two fakes: a host that does not answer is left
    behind only on its name typed (KEPT_BACK); the control VM bootstrap.json keeps is refused while it runs, then set
    not to start at boot; the export opened by its passphrase; both pools listed, the record, both marks, both tokens;
    the key put on a running and a stopped VM, but declined on nuc, said as nuc's own init --rekey line; a run again
    keys nuc's VM, never delta, which joined the pool after the record. Exit 0."""
    pve, nuc = two["pve"], two["nuc"]
    recorded(pve.base, (9010, 9012))
    recorded(nuc.base, (9011,))
    unanswered = {"nuc"}
    export, logins = _taking(monkeypatch, tmp_path, two, pki, unanswered)
    where = paths.home(REPO)
    plan = bootstrap.Plan(
        "pve", "pve", 9000, ENGINE_POOL, "local-lvm", "scsi0", "control-dead", "192.0.2.20/24", "192.0.2.1",
        "192.0.2.1", True,
    )  # fmt: skip
    kept = bootstrap._record(state.folder(where), plan, 9020)
    _pve_vm(pve.base, 9020, "control-dead", running=True, onboot="1", description=f"{outside.MARK}{kept['mark']}")
    # test: finding 30 of card L43: Proxmox gives onboot back as the number 1, which the take-over reads as on
    assert _pve(pve.base, "GET", "nodes/pve/qemu/9020/config")["data"]["onboot"] == 1
    real = retire._recorded

    def joined(home: paths.Home, plan: retire.Plan) -> None:
        real(home, plan)
        _pve_vm(nuc.base, 9013, "delta", tags="agent-warehouse")
        recorded(nuc.base, (9013,))

    monkeypatch.setattr(retire, "_recorded", joined)
    user = pve.token.partition("!")[0]
    audit = f"{user}!{outside.AUDIT}"
    _pve(pve.base, "POST", f"access/users/{user}/token/{outside.AUDIT}")
    _pve(pve.base, "PUT", "access/acl", path="/", roles=outside.AUDITOR, tokens=audit)
    typed = {"decline": "nuc"}
    asked = _asking(monkeypatch, typed)
    said = _reports(monkeypatch)
    statuses = [_take(export)]
    unanswered.clear()
    statuses.append(_take(export))
    runs = next(text for text in reversed(said) if text.startswith("error:"))
    _pve(pve.base, "POST", "nodes/pve/qemu/9020/status/stop")
    statuses.append(_take(export))
    unkeyed = next(text for text in reversed(said) if text.startswith("Your key is not on every VM"))
    typed["decline"] = ""
    statuses.append(_take(export))
    text = " ".join(" ".join(said).split())
    assert statuses == [EXITS["refused"], EXITS["refused"], EXITS["refused"], EXITS["done"]], text
    finished = " ".join(printer.said(take_over.FINISHED, {"retire": retire.RETIRE}).split())
    assert "of machines alone" not in text and finished in text, text
    assert "the host nuc does not answer" in text and f"{_again(export)} run again goes on once it answers" in text
    assert sum(question.endswith(bootstrap.LEAVE) for question in asked) == 1 and logins.count("nuc") >= 2
    assert take_over.OLD_CHECKED.format(name="control-dead", vmid=9020, host="pve") in " ".join(said)
    assert retire_hosts.SIGNING_IN.format(host="pve", run=take_over.RUN, step=retire_run.LIST_STEP) in said
    assert "(VMID 9020) runs on pve of the host pve" in runs and f"{_again(export)} run again" in " ".join(runs.split())
    config = _pve(pve.base, "GET", "nodes/pve/qemu/9020/config")["data"]
    assert str(config["onboot"]) == "0" and "is stopped and set not to start at boot" in text
    rekeyed = printer.said("{line}", {"line": Line("init", {"rekey": "beta", "host": "nuc"})})
    assert rekeyed in " ".join(unkeyed.split()) and "rekey alpha" not in unkeyed, unkeyed
    line = PERSON.split()[1]
    assert all(line in _keys(base, vmid) for base, vmid in ((pve.base, 9010), (pve.base, 9012), (nuc.base, 9011)))
    assert line not in _keys(nuc.base, 9013)
    vault = _vault(where)[0]
    assert (vault["token@pve"], vault["token@nuc"]) != (pve.secret, nuc.secret) and pve.secret not in vault.values()
    assert nuc.secret not in vault.values()
    for each in (pve, nuc):
        assert mark.parse(_comment(each.base, pki)) == mark.Mark(pve.fleet, mark.NONE)
    # test: finding 34 of card L43: the audit token's grants go before it, as Proxmox's token delete leaves them
    users = _pve(pve.base, "GET", "access/users", full="1")["data"]
    assert audit not in {f"{each['userid']}!{one['tokenid']}" for each in users for one in each.get("tokens") or ()}
    assert [entry for entry in _pve(pve.base, "GET", "access/acl")["data"] if entry["ugid"] == audit] == []
    found = records.read(where)
    assert found is not None and found.retiring is not None
    assert sorted(found.retiring.machines) == ["alpha", "beta", "gamma"]


def test_a_host_that_does_not_answer_is_left_behind_on_its_name_typed_and_the_retire_leaves_it_too(
    two, tmp_path: Path, pki, monkeypatch
) -> None:
    """Review 726's M3: nuc does not answer, and its name is typed at the rebuild's LEAVE: nothing more is asked of it,
    retire.json keeps it behind, none of its VMs is on the list, its mark and token stay as they were; pve is taken
    back whole; control --retire's parties leave nuc out too."""
    pve, nuc = two["pve"], two["nuc"]
    recorded(pve.base, (9010,))
    recorded(nuc.base, (9011,))
    export, logins = _taking(monkeypatch, tmp_path, two, pki, {"nuc"})
    _asking(monkeypatch, {"leave": "nuc"})
    said = _reports(monkeypatch)
    status = _take(export)
    where = paths.home(REPO)
    text = " ".join(" ".join(said).split())
    assert status == EXITS["done"], text
    assert logins.count("nuc") == 1 and "The hosts nuc are left behind, as you typed" in text
    assert retire.behind(where, CONTROLLER) == ("nuc",)
    found = records.read(where)
    assert found is not None and found.retiring is not None and found.retiring.machines == ("alpha",)
    assert mark.parse(_comment(pve.base, pki)) == mark.Mark(pve.fleet, mark.NONE)
    assert mark.parse(_comment(nuc.base, pki)) == mark.Mark(pve.fleet, CONTROLLER)
    vault = _vault(where)[0]
    assert vault["token@nuc"] == nuc.secret and vault["token@pve"] != pve.secret
    assert PERSON.split()[1] in _keys(pve.base, 9010) and PERSON.split()[1] not in _keys(nuc.base, 9011)
    plan = retire.planned(where, tuple)
    made = retire_run._made(SimpleNamespace(stopping=None), where, plan, os.environ, print)  # type: ignore[arg-type]
    try:
        assert [each.host for each in made.over.places] == ["pve"]  # type: ignore[attr-defined]
    finally:
        made.close()


# ---------------------------------------------------------------- a fleet of machines alone (card L95a) ----


def _alone_taken(monkeypatch, typed: list[str]) -> tuple[World, dict, list, list[str], list[str]]:
    """test_control_retire_run.py's fleet of machines alone (control --on's machine ctl, machines m and n), its
    controller dead (Dead: every tell refused), the take-over's handler world stood in as _stood has it but its real
    parties (_made) and the export's import (handback.imported): the world, the boxes, the devices deleted, the
    questions asked and what was said."""
    from test_control_retire_run import _alone

    from claude_vm.control.client import handback

    world, boxes, deleted, _keyed = _alone(monkeypatch)

    def imported(_home, _controller, export: Path, _environ, **_: object) -> retire.Imported:
        world.step("import")
        return retire.Imported(f"Imported {export.name}.", world.digest)

    asked = _stood(monkeypatch, world, typed)
    monkeypatch.setattr(take_over, "PARTS", take_over._made)
    monkeypatch.setattr(handback, "imported", imported)
    monkeypatch.setattr(retire_run, "_held", lambda *_: Dead(world))
    return world, boxes, deleted, asked, _reports(monkeypatch)


def test_a_fleet_of_machines_alone_takes_over_its_dead_controller_and_control_retire_then_finishes(
    monkeypatch,
) -> None:
    """Card L95a (review 740's M2): with no host's folder the take-over is no longer refused at bootstrap.places. Its
    plan says the fleet's words (no host signed in to, no pool's mark or token, the controller on its machine checked
    by the ID typed alone), and anything but the controller's ID declines with nothing done. Typed: the import, the
    machines judged and listed, the record, the mark's copy, no token, exit 0. control --retire then takes the dead
    controller's lines out of both machines, its failed tell settled by the take-over's word (never asked again or
    owed), says what is left on its machine, deletes its tailnet device and makes this computer standalone."""
    from test_control_retire_run import AT, _ends_alone

    world, boxes, deleted, asked, said = _alone_taken(monkeypatch, ["no", CONTROLLER, FLEET, CONTROLLER])
    declined: list[str] = []
    monkeypatch.setattr(attached.Context, "decline", lambda _self, why: declined.append(why))
    assert take_over.take_over(None, import_=str(GIVEN[0]), take_over=True) == EXITS["refused"]
    _ended()
    assert declined == [take_over.DECLINED.format(controller=CONTROLLER)] and "control VM" not in declined[0], declined
    plan = said[0]
    assert plan.startswith("The take-over gives the fleet") and "of machines alone" in plan, plan
    assert take_over.OLD_ON.format(name="ctl", address=AT) in plan and "control VM" not in plan, plan
    assert "token made again" not in plan and "cloud-init" not in plan and "host " not in plan.split("\n")[1], plan
    assert world.calls == [] and records.read(world.home) == _controlled(), world.calls
    assert all(box.acts == [] for box in boxes.values()), [box.acts for box in boxes.values()]
    assert take_over.take_over(None, import_=str(GIVEN[0]), take_over=True) == EXITS["done"], said
    _ended()
    out = "\n".join(said)
    assert asked[:2] == [take_over.ASKED.format(controller=CONTROLLER)] * 2 and world.calls == ["import"], asked
    assert "control VM" not in asked[0], asked
    assert records.read(world.home) == _retiring("m", "n") and retire_run.MACHINES in out, out
    for words in (retire_run.UNMARKED_ALONE.format(controller=CONTROLLER), retire_run.TOKENS_ALONE):
        assert words in out, words
    recorded = {"file": records.path(world.home), "controller": CONTROLLER, "machines": 2}
    assert take_over.RECORDED_ALONE.format(**recorded) in out and "m, n, each marker" in out, out
    assert printer.said(take_over.FINISHED_ALONE, {"retire": retire.RETIRE}) in out, out
    on = {"name": "ctl", "address": AT, "retire": retire.RETIRE}
    assert printer.said(take_over.OLD_ON_LEFT, on) in out and "VMID" not in out, out
    assert all("swap" not in box.acts for box in boxes.values()) and deleted == [], deleted
    start = len(said)
    assert retire_run.control(None, world.home, {"retire": True}, dict(os.environ)) == EXITS["done"], said
    _ended()
    retired = "\n".join(said[start:])
    untold = {"controller": CONTROLLER, "why": UNANSWERED}
    assert retire.UNTOLD_TAKEN_OVER.format(**untold) in retired and "removed next" not in retired, retired
    assert len(asked) == 3 and world.calls.count("told") == 1, (asked, world.calls)
    _ends_alone(world, boxes, deleted, "\n".join(said), told=retire_hosts.ON_UNTOLD)
    unkept = take_over.OLD_UNKEPT_ALONE.format(record=state.folder(world.home) / bootstrap.RECORD)
    assert take_over.old_planned(world.home, dict(os.environ), CONTROLLER, alone=True) == unkept


STOPS_ALONE = ("import", "machines", "record", "mark", "tokens")


@pytest.mark.parametrize("stop", STOPS_ALONE)
def test_a_fleet_of_machines_alone_s_take_over_stopped_at_each_step_is_finished_by_the_take_over_run_again(
    monkeypatch, stop: str
) -> None:
    """Card L95a: the take-over of a fleet of machines alone stopped at the import, at the machines' judging, after its
    record, at the mark's copy or at the tokens' step goes on when run again from the stage its record reads, past the
    record in the fleet's own words (PLAN_AGAIN_ALONE), the import never done twice once kept, and ends with both
    machines on the list."""
    from claude_vm.engine import init

    world, _boxes, _deleted, _asked, _said = _alone_taken(monkeypatch, [CONTROLLER, CONTROLLER])
    said: list[str] = []
    places = {"machines": (retire_run.Here, "adopted"), "record": (retire, "_recorded"), "mark": (init, "mark_copied")}
    module, name = places.get(stop, (retire_run.Alone, "tokens"))
    real = getattr(module, name)

    def written(*args: object) -> object:
        real(*args)
        raise Killed(stop)

    async def refused(*_: object, **__: object) -> str:
        raise Killed(stop)

    def unwritten(*_: object) -> object:
        raise Killed(stop)

    stopping = {"import": None, "machines": refused, "record": written, "mark": unwritten, "tokens": refused}[stop]
    if stopping is None:
        world.stop = stop
    else:
        monkeypatch.setattr(module, name, stopping)

    def run() -> int:
        plan = take_over.planned(world.home)
        ctx = SimpleNamespace(stopping=threading.Event(), job=None)
        return asyncio.run(take_over._taken(ctx, world.home, plan, GIVEN, PERSON, dict(os.environ), said.append))

    with pytest.raises(Killed):
        run()
    world.stop = ""
    monkeypatch.setattr(module, name, real)
    past = stop not in ("import", "machines")
    assert take_over.planned(world.home).stage == (retire.LISTED if past else retire.FRESH)
    assert run() == EXITS["done"], said
    assert world.calls.count("import") == (2 if stop == "import" else 1), world.calls
    assert records.read(world.home) == _retiring("m", "n"), said
    again = take_over.PLAN_AGAIN_ALONE.format(controller=CONTROLLER, fleet=FLEET)
    assert (again in said) == past and retire_run.TOKENS_ALONE in said, said
    left = printer.said(take_over.MACHINES_LEFT, {"names": "m, n", "retire": retire.RETIRE})
    assert (left in said) == past and left.endswith("takes them back from that controller."), said


def test_a_fleet_of_machines_alone_keeping_no_record_of_its_controller_says_so_and_its_retire_deletes_no_device(
    monkeypatch,
) -> None:
    """Card L95a (review 744's L2, L3): with no bootstrap.json the plan and the step before the import each say the
    controller's record is not kept (OLD_UNKEPT_ALONE, never the control VM's), and control --retire then deletes no
    tailnet device and says what to remove yourself (UNRECORDED_ALONE), as FINISHED_ALONE says."""
    world, _boxes, deleted, asked, said = _alone_taken(monkeypatch, [CONTROLLER, FLEET])
    record = state.folder(world.home) / bootstrap.RECORD
    record.unlink()
    assert take_over.take_over(None, import_=str(GIVEN[0]), take_over=True) == EXITS["done"], said
    _ended()
    out = "\n".join(said)
    assert out.count(take_over.OLD_UNKEPT_ALONE.format(record=record)) == 2 and "of the control VM" not in out, out
    assert "deletes no device" in printer.said(take_over.FINISHED_ALONE, {"retire": retire.RETIRE})
    start = len(said)
    assert retire_run.control(None, world.home, {"retire": True}, dict(os.environ)) == EXITS["done"], said
    _ended()
    retired = "\n".join(said[start:])
    assert retire_run.UNRECORDED_ALONE.format(record=record) in retired and deleted == [], retired
    assert len(asked) == 2, asked


def test_a_take_over_refused_after_the_typed_id_leaves_no_word_for_the_hand_back_retire(monkeypatch) -> None:
    """Review 744's M1 (its probe P1): the take-over of a fleet of machines alone, the controller's ID typed, refused at
    the import (a wrong passphrase) keeps taking_over; the controller answers again, so control --retire takes the
    hand-back, which voids that word. Its tell refused, the person's word is asked as L95 asks it (UNTOLD_ASKED),
    never settled by the take-over's (UNTOLD_TAKEN_OVER), and the client folder is kept until it is given."""
    from claude_vm.engine.rekey import TAKING

    world, _boxes, deleted, asked, said = _alone_taken(monkeypatch, [CONTROLLER, FLEET, "nope"])
    real = handback.imported
    refusals = [retire.Refused("error: the export does not open with that passphrase", EXITS["failed"])]

    def imported(*args: object, **kwargs: object) -> retire.Imported:
        if refusals:
            raise refusals.pop()
        return real(*args, **kwargs)

    monkeypatch.setattr(handback, "imported", imported)
    assert take_over.take_over(None, import_=str(GIVEN[0]), take_over=True) == EXITS["failed"], said
    _ended()
    assert retire._kept(world.home, CONTROLLER).get(TAKING) is True and records.read(world.home) == _controlled()
    start = len(said)
    assert retire_run.control(None, world.home, {"retire": True}, dict(os.environ)) == EXITS["failed"], said
    _ended()
    retired = "\n".join(said[start:])
    assert "import" in world.calls and retire._kept(world.home, CONTROLLER).get(TAKING) is False, world.calls
    assert asked[-1] == retire.UNTOLD_ASKED.format(controller=CONTROLLER) and len(asked) == 3, asked
    assert "you typed its ID at the take-over" not in retired and state.folder(world.home).exists(), retired
    assert deleted == [], deleted
