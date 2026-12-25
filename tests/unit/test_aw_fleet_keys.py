"""A machine's SSH host key kept with the fleet: lib/claude_vm/engine/fleet_keys.py and the vault's map of host keys
(§16.6, §16.9). Two fleet folders, one a copy of the other, against one fake Proxmox."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import Layer1, aw_at_a_terminal, run_aw
from aw_machine import layer1_host, ssh_stand_in
from fleet_fixture import Template
from harness import REPO
from pki import proxmox_pki
from pyrage import x25519
from test_aw_create import FIRST, _first_use, _FirstUse, _making, _nothing, _ok
from test_aw_hostkeys import IDENTITY, ONE, OTHER, RSA, TWO

from claude_vm.engine import create, fleet, fleet_keys
from claude_vm.fleet import hosts, paths, record, sealed
from claude_vm.fleet.opened import Held, Refused
from claude_vm.guest import layer1
from claude_vm.hosts.model import Request
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret
from claude_vm.ssh import hostkeys, runner

# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def made(home, tmp_path, worker_fleet):
    yield from _making(home, tmp_path, proxmox_pki(tmp_path / "pki", key_usage=True), True, worker_fleet)


@pytest.fixture
def short() -> Iterator[Path]:
    """A folder whose path is short enough for a shared connection's socket, so that a provision makes one."""
    folder = Path(tempfile.mkdtemp(prefix="aw-", dir="/tmp"))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def _second(made, short: Path) -> Path:
    """A second computer's home: the fleet's folder and the vault's key copied, and no known-hosts file."""
    second = short / "second"
    second.mkdir()
    shutil.copytree(made.home / "fleet", second / "fleet")
    for name in ("vault-key", "client.yml"):
        shutil.copy2(made.home / name, second / name)
    (second / ".ssh").mkdir()
    shutil.copy2(made.home / ".ssh" / "id_ed25519.pub", second / ".ssh")
    return second


def test_a_second_computer_reaches_a_vm_the_first_made_and_refuses_a_key_not_the_fleet_s(made, short, tmp_path) -> None:
    """Configure's reach is a connection of its own, where a provision only asks whether a shared one is live; another
    key's refusal is read from status, since configure waits its SSHD for one."""
    alpha = made.stand_in("one", FIRST)
    _ok(made.deploy("delta"))
    second, calls = _second(made, short), len(alpha.calls())
    known = second / ".ssh" / runner.KNOWN_HOSTS.name
    words = {"home": second, "first_on_path": (ssh_stand_in(short, [alpha]),), "timeout": 60}
    unkeyed = run_aw("status", "delta", **words)
    assert "no host key of delta is filed here" in " ".join(unkeyed.stdout.split()), unkeyed.stdout
    # A read that changes nothing files it too, and the alias leaves no first use to the person's own ssh.
    _ok(run_aw("deploy", "delta", "--only", "ssh-config", **words))
    assert known.read_text() == alpha.line + "\n"
    assert "StrictHostKeyChecking yes" in (second / ".ssh" / "agent-warehouse.conf").read_text()
    known.unlink()
    play = tmp_path / "system.yml"
    tasks = [{"ansible.builtin.debug": {"msg": "nothing of the machine is changed"}}]
    play.write_text(json.dumps([{"hosts": "all", "gather_facts": False, "tasks": tasks}]))
    rc, output = aw_at_a_terminal(
        *("deploy", "delta", "--only", "configure"),
        home=second,
        first_on_path=(ssh_stand_in(short, [alpha]),),
        layer1=Layer1(play, {alpha.identity: layer1_host(alpha)}),
        timeout=60,
    )
    assert rc == EXITS["done"], output.decode(errors="replace")
    assert known.read_text() == alpha.line + "\n"
    # Strictly, from the first connection: no first use took a key from whatever answered.
    reached = [" ".join(call["argv"]) for call in alpha.calls()[calls:]]
    assert reached and not [each for each in reached if "accept-new" in each], reached
    other = dataclasses.replace(alpha, key=ONE.text)
    ran = run_aw("status", "delta", home=second, first_on_path=(ssh_stand_in(short, [other]),), timeout=60)
    assert "is not the one this machine holds for delta" in " ".join(ran.stdout.split()), ran.stdout + ran.stderr
    assert known.read_text() == alpha.line + "\n"


def test_a_provision_vouches_for_no_key_that_no_connection_checked(made) -> None:
    """This home's path is too long for a shared connection's socket, so a keyed VM's provision makes its one login."""
    where = paths.home(REPO)
    vault = sealed.path(where)
    older = vault.read_bytes()
    alpha = made.stand_in("one", FIRST)
    _ok(made.deploy("delta"))
    vault.write_bytes(older)
    known = made.home / ".ssh" / runner.KNOWN_HOSTS.name
    known.write_text(f"{alpha.identity} {ONE.text}\n")
    ran = made.deploy("delta")
    _ok(ran, EXITS["failed"])
    assert "Host key verification failed" in " ".join((ran.stdout + ran.stderr).split()), ran.stdout
    assert vault.read_bytes() == older
    known.write_text(alpha.line + "\n")
    _ok(made.deploy("delta"))
    assert vault.read_bytes() != older


def test_a_key_filed_here_before_an_unkeyed_vm_s_first_provision_is_checked_before_the_vault_keeps_it(made) -> None:
    """Its first use takes no key, since one is filed; this home is too long for a shared connection, so the one login
    checks it."""
    vault = sealed.path(paths.home(REPO))
    older = vault.read_bytes()
    alpha = made.stand_in("one", FIRST)
    (made.home / ".ssh" / runner.KNOWN_HOSTS.name).write_text(f"{alpha.identity} {ONE.text}\n")
    ran = made.deploy("delta")
    _ok(ran, EXITS["failed"])
    assert "Host key verification failed" in " ".join((ran.stdout + ran.stderr).split()), ran.stdout
    assert vault.read_bytes() == older


# ---------------------------------------------------------------- in this process ----


@pytest.fixture
def opened(home) -> SimpleNamespace:
    """What of an opened host a key is kept through: a fleet of the test's own, its vault empty, and the vault's key."""
    where, key = paths.home(REPO), Secret(str(x25519.Identity.generate()))
    record.write(where, record.first(record.new_id()))
    sealed.create(where, key)
    return SimpleNamespace(home=where, vault_key=key, held=None)


def _filed(identity: str, *keys: hostkeys.Key) -> None:
    for key in keys:
        hostkeys.file(runner.KNOWN_HOSTS, identity, key, paths.state(paths.home(REPO)))


def _forgotten() -> None:
    runner.KNOWN_HOSTS.expanduser().unlink()


def test_a_key_is_kept_once_and_taken_where_this_computer_files_none(opened) -> None:
    _filed(IDENTITY, ONE, RSA)
    assert fleet_keys.keep(opened, IDENTITY) == "this computer files 2 keys for it, and a connection checks one"
    _forgotten()
    _filed(IDENTITY, ONE)
    assert fleet_keys.keep(opened, IDENTITY) == fleet_keys.keep(opened, IDENTITY) == ""
    _forgotten()
    # Another key under the identity here: the fleet's is not replaced by it, nor it by the fleet's.
    _filed(IDENTITY, TWO)
    assert "the vault holds another key for it" in fleet_keys.keep(opened, IDENTITY)
    assert fleet_keys.taken(opened, [IDENTITY, OTHER]) == ""
    assert sealed.host_keys(opened.home, opened.vault_key) == {IDENTITY: (ONE.text,)}
    assert hostkeys.kept(runner.KNOWN_HOSTS, IDENTITY) == (TWO,)
    _forgotten()
    assert fleet_keys.taken(opened, [IDENTITY, OTHER]) == ""
    assert hostkeys.kept(runner.KNOWN_HOSTS, IDENTITY) == (ONE,)
    assert hostkeys.kept(runner.KNOWN_HOSTS, OTHER) == ()


def test_a_vault_or_a_known_hosts_file_that_cannot_be_read_is_said_and_ends_nothing(opened) -> None:
    _filed(IDENTITY, ONE)
    shut = SimpleNamespace(home=opened.home, vault_key=Secret(str(x25519.Identity.generate())), held=None)
    assert "does not open with this key" in fleet_keys.keep(shut, IDENTITY)
    assert "were not taken from its vault" in (said := fleet_keys.taken(shut, [OTHER]))
    assert "does not open with this key" in said
    # A host opened without the vault's key keeps and takes none, and says nothing of it; one opened in a controller's
    # job, which holds no vault's key, says why it keeps none (card L46k).
    none = SimpleNamespace(home=opened.home, vault_key=None, unvaulted="", held=None)
    assert fleet_keys.keep(none, IDENTITY) == ""
    unheld = SimpleNamespace(home=opened.home, vault_key=None, unvaulted="why", held=None)
    assert fleet_keys.keep(unheld, IDENTITY) == "why"
    # Review 661's L1: and replace says it too, for a listed machine's key.
    unkept = SimpleNamespace(home=opened.home, vault_key=None, unvaulted="why", held=None)
    assert fleet_keys.replace(unkept, IDENTITY, [], None) == "why"  # type: ignore[arg-type]
    assert fleet_keys.taken(none, [OTHER]) == ""
    assert sealed.host_keys(opened.home, opened.vault_key) == {}
    runner.KNOWN_HOSTS.expanduser().chmod(0)
    for said in (fleet_keys.taken(opened, [IDENTITY]), fleet_keys.keep(opened, IDENTITY)):
        assert "Permission denied" in said
    with pytest.raises(layer1.Refused, match="cannot be read"):
        layer1.key_filed(runner.KNOWN_HOSTS, IDENTITY, "delta", "")


def test_a_controller_s_job_takes_and_files_the_vms_keys_through_its_key_holder_and_never_replaces_one(opened) -> None:
    """Card L59: a controller's job opens no vault, so its host's key holder (Host.held) hands the keys of the VMs the
    job's known-hosts file lacks, one it hands none of left lacking; a key a first use took is filed there; one filed
    otherwise raises Differs and nothing is filed (Q6); and a key holder that cannot answer is said, ending nothing."""
    filed: dict[str, str] = {}

    def file(identity: str, key: str) -> bool:
        if filed.get(identity, key) != key:
            raise fleet_keys.Differs(identity)
        now, filed[identity] = identity not in filed, key
        return now

    def keys(identities):
        return {identity: (ONE.text,) for identity in identities if identity == IDENTITY}

    held = Held(keys, file, lambda _identity: True)
    job = SimpleNamespace(home=opened.home, vault_key=None, unvaulted="why", held=held)
    assert fleet_keys.taken(job, [IDENTITY, OTHER]) == ""
    assert hostkeys.kept(runner.KNOWN_HOSTS, IDENTITY) == (ONE,) and hostkeys.kept(runner.KNOWN_HOSTS, OTHER) == ()
    assert fleet_keys.keep(job, IDENTITY) == "" and filed == {IDENTITY: ONE.text}
    _forgotten()
    _filed(IDENTITY, TWO)
    with pytest.raises(fleet_keys.Differs):
        fleet_keys.keep(job, IDENTITY)
    assert filed == {IDENTITY: ONE.text} and sealed.host_keys(opened.home, opened.vault_key) == {}

    def unanswered(_identities):
        raise Refused("the key holder did not answer host.key")

    unheld = Held(unanswered, file, lambda _identity: True)
    shut = SimpleNamespace(home=opened.home, vault_key=None, unvaulted="why", held=unheld)
    said = fleet_keys.taken(shut, [OTHER])
    assert (
        said == "The fleet's SSH host keys were not taken from the controller's key holder: the key holder did not"
        " answer host.key."
    )


# Review 728's H1 (card L88)
WAY = (
    "destroy it from a terminal or an agent with --set destroy_release=false --set destroy_save_sessions=false (the"
    " page's Delete sends no settings), which deletes it neither released nor saved, since a release and a save reach"
    " a VM by its key, and deploy it again"
)


def test_a_controller_s_job_reaches_a_vm_whose_key_its_key_holder_hands_and_refuses_one_it_does_not(opened) -> None:
    """Card L59: in a controller's job (paths.Handed) a VM whose key the job's known-hosts file lacks is reached once
    the key holder hands it (fleet.UNFILED's refusal lifted), and one it hands none of is refused by name: by UNREAD,
    which says to ask again once the read lands, where the service's newest read of its host did not find it, a VM a
    job has just made (card L88), else by UNFILED, whose way out a controlled fleet has, never a computer's deploy."""
    runner.KNOWN_HOSTS.expanduser().unlink(missing_ok=True)
    handed = SimpleNamespace(handed=SimpleNamespace(vms=(("pve", ("alpha", "beta")), ("nuc", ("gamma",)))))
    held = Held(
        lambda identities: {each: (ONE.text,) for each in identities if each == IDENTITY},
        lambda *_: True,
        lambda _identity: True,
    )
    job = SimpleNamespace(name="pve", home=opened.home, vault_key=None, held=held, layout=SimpleNamespace(home=handed))
    alpha = fleet.Target(kind=fleet.KIND, name="alpha", identity=IDENTITY, host="pve", node="pve", vmid=101, user="dev")
    beta = dataclasses.replace(alpha, name="beta", identity=OTHER, vmid=102)
    made = [
        dataclasses.replace(alpha, name=name, identity=f"{IDENTITY[:-3]}20{n}", vmid=103 + n)
        for n, name in enumerate("cd")
    ]
    fleet._unfiled(job, [alpha])
    assert hostkeys.kept(runner.KNOWN_HOSTS, IDENTITY) == (ONE,)
    with pytest.raises(fleet.Refused) as refused:
        fleet._unfiled(job, [alpha, beta])
    assert str(refused.value) == fleet.UNFILED.format(names="beta", be="is", why="", them="it")
    assert WAY in str(refused.value) and "computer" not in str(refused.value)
    with pytest.raises(fleet.Refused) as unread:
        fleet._unfiled(job, [beta, *made])
    assert str(unread.value) == fleet.UNREAD.format(host="pve", names="c, d", be="are", why="", them="them")
    assert "ask again once that read has landed" in str(unread.value)

    def unanswered(_identities):
        raise Refused("the key holder did not answer host.key for x (store.sealed)")

    shut = SimpleNamespace(**{**vars(job), "held": Held(unanswered, lambda *_: True, lambda _identity: True)})
    with pytest.raises(fleet.Refused) as sealed_refused:
        fleet._unfiled(shut, [beta])
    assert str(sealed_refused.value).endswith(
        f"{WAY}. The fleet's SSH host keys were not taken from the controller's key holder:"
        " the key holder did not answer host.key for x (store.sealed)"
    ), str(sealed_refused.value)


def test_a_controller_s_route_files_a_first_use_s_key_with_its_key_holder(monkeypatch) -> None:
    """Card L59: the route a controller's job settles (routes.settle, Host.held) files the key a failed first login
    took with the key holder and logs in again (routes.Filing), as the build's; a computer's route is its own."""
    from claude_vm.engine import routes

    settled = SimpleNamespace(take=None)

    async def _settled(*_args) -> SimpleNamespace:
        return settled

    monkeypatch.setattr(routes, "_settled", _settled)
    held = Held(lambda _identities: {}, lambda *_: True, lambda _identity: True)
    fields = dict(name="pve", host_flag="", fields=None, values={}, environ={}, home=None, proxmox=True)
    route = asyncio.run(routes.settle(None, SimpleNamespace(**fields, held=held)))  # type: ignore[arg-type]
    assert isinstance(route, routes.Filing) and route.route is settled
    assert asyncio.run(routes.settle(None, SimpleNamespace(**fields, held=None))) is settled  # type: ignore[arg-type]


def test_a_vm_whose_key_the_controller_s_key_holder_files_otherwise_fails_and_files_nothing(monkeypatch) -> None:
    """Q6 (card L59): a made VM whose first use took a key another than the one the controller's key holder files under
    its identity fails, naming it (create.DIFFERS), never filed; at its first use's login, or at its keep."""
    monkeypatch.setattr(create.hostkeys, "taken", lambda *_: None)
    monkeypatch.setattr(create.hostkeys, "file", lambda *_: None)
    monkeypatch.setattr(create.Making, "_keyed", _nothing)

    def differs(_host, identity):
        raise fleet_keys.Differs(identity)

    monkeypatch.setattr(create.fleet_keys, "keep", differs)
    making = _first_use(_FirstUse([runner.Done(0, (), "")]))
    with pytest.raises(create.Failed, match="is not the one the controller's key holder files under"):
        asyncio.run(making._key("192.0.2.38"))

    async def refused(*_args) -> str:
        raise fleet_keys.Differs("agent-warehouse-x")

    monkeypatch.setattr(create, "let_in", refused)
    with pytest.raises(create.Failed, match="nothing was filed"):
        asyncio.run(_first_use(_FirstUse([runner.Done(0, (), "")]))._key("192.0.2.38"))


def test_a_key_the_vault_does_not_take_is_said_and_fails_nothing(monkeypatch) -> None:
    monkeypatch.setattr(create.hostkeys, "taken", lambda *_: None)
    monkeypatch.setattr(create.hostkeys, "file", lambda *_: None)
    monkeypatch.setattr(create.Making, "_keyed", _nothing)
    monkeypatch.setattr(create.fleet_keys, "keep", lambda *_: "a made-up reason")
    said: list[str] = []
    monkeypatch.setattr(create.report, "say", lambda _ctx, _key, _part, text, _then: said.append(text))
    asyncio.run(_first_use(_FirstUse([runner.Done(0, (), "")]))._key("192.0.2.38"))
    assert len(said) == 1 and said[0].endswith("takes it: a made-up reason."), said


def test_a_host_s_repr_holds_nothing_of_the_vault_s_key(made) -> None:
    where = paths.home(REPO)
    with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
        assert host.vault_key is not None and "vault_key" not in repr(host)
