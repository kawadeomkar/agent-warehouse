"""A machine's SSH host key kept with the fleet: lib/claude_vm/engine/fleet_keys.py and the vault's map of host keys
(docs/architecture/engine.md §16.6, §16.9). Two fleet folders, one a copy of the other, against one fake Proxmox."""

from __future__ import annotations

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
from test_aw_create import FIRST, _making, _ok
from test_aw_hostkeys import IDENTITY, ONE, OTHER, RSA, TWO

from claude_vm.engine import fleet, fleet_keys
from claude_vm.fleet import hosts, paths, record, sealed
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


# ---------------------------------------------------------------- in this process ----


@pytest.fixture
def opened(home) -> SimpleNamespace:
    """What of an opened host a key is kept through: a fleet of the test's own, its vault empty, and the vault's key."""
    where, key = paths.home(REPO), Secret(str(x25519.Identity.generate()))
    record.write(where, record.first(record.new_id()))
    sealed.create(where, key)
    return SimpleNamespace(home=where, vault_key=key)


def _filed(identity: str, *keys: hostkeys.Key) -> None:
    for key in keys:
        hostkeys.file(runner.KNOWN_HOSTS, identity, key, paths.state(paths.home(REPO)))


def _forgotten() -> None:
    runner.KNOWN_HOSTS.expanduser().unlink()


def test_a_key_is_kept_once_and_taken_where_this_computer_files_none(opened) -> None:
    _filed(IDENTITY, ONE, RSA)
    assert fleet_keys.keep(opened, IDENTITY) == ""
    _forgotten()
    # Another key under the identity here: the fleet's is not replaced by it, nor it by the fleet's.
    _filed(IDENTITY, TWO)
    assert fleet_keys.keep(opened, IDENTITY) == ""
    fleet_keys.taken(opened, [IDENTITY, OTHER])
    assert sealed.host_keys(opened.home, opened.vault_key) == {IDENTITY: (ONE.text, RSA.text)}
    assert hostkeys.kept(runner.KNOWN_HOSTS, IDENTITY) == (TWO,)
    _forgotten()
    fleet_keys.taken(opened, [IDENTITY, OTHER])
    assert hostkeys.kept(runner.KNOWN_HOSTS, IDENTITY) == (ONE, RSA)
    assert hostkeys.kept(runner.KNOWN_HOSTS, OTHER) == ()


def test_a_vault_that_does_not_open_is_said_and_no_key_taken_as_if_the_fleet_had_none(opened) -> None:
    _filed(IDENTITY, ONE)
    shut = SimpleNamespace(home=opened.home, vault_key=Secret(str(x25519.Identity.generate())))
    assert "does not open with this key" in fleet_keys.keep(shut, IDENTITY)
    with pytest.raises(fleet.Refused, match="does not open with this key"):
        fleet_keys.taken(shut, [OTHER])
    # A host opened without the vault's key keeps and takes none, and says nothing of it.
    none = SimpleNamespace(home=opened.home, vault_key=None)
    assert fleet_keys.keep(none, IDENTITY) == ""
    fleet_keys.taken(none, [OTHER])
    assert sealed.host_keys(opened.home, opened.vault_key) == {}


def test_a_host_s_repr_holds_nothing_of_the_vault_s_key(made) -> None:
    where = paths.home(REPO)
    with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as host:
        assert host.vault_key is not None and "vault_key" not in repr(host)
