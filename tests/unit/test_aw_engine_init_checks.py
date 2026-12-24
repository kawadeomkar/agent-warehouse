"""init's checks (lib/claude_vm/engine/init_checks.py; docs/architecture/engine/4-engine.md §16.4).

`aw init --check`, and the end of `aw init`, run as a person runs them (aw_kit.run_aw), against the fake Proxmox
(harness.fake_fleet, with the engine's pool, role, user and token, its requests held to the engine's table) and a
whole fleet folder (fleet_fixture.whole_fleet), with a refusing ssh first on PATH as the local stand-in for the host's
root SSH. A host set up as init sets one up - the grants of E1's list, the engine's template, an SSH key - passes every
check, each said with today's `ok` prefix; the tests of 2.x's test_init_check.py that held today's checks, carried:
a privilege of A6's table the token lacks, named with its path; a template with no record of the engine's build, a
problem since deploy refuses it, and root SSH that fails where the template is missing, with the line that installs the
key; the template's bridge without SDN.Use; the hop's login where the route goes through the host. And the pool's mark
that names another fleet or a control VM, with D2's sentence; a pool that is not there, said, never a traceback;
`VM.Audit` on `/vms` missing (a `--` line) or with more beside it (a problem); the node settled and written where the
host's own settings.yml sets none, and `--check` writing nothing, nor taking `--set`, which a plain init's checks say
in a note they never read, and init never writes (card L94); the storage and the bridge where
it sets none, with nobody there, written only where the default is the one the node lists, else a problem naming the
option that gives one (card E21); a redirect, never followed; a
name the host reports outside Proxmox's own format (a template's bridge) never written and said as JSON, and one the
client refuses a problem, never a traceback (review 81). The exit status is 1 exactly when a `!!` line was said. The
invariants with tests of their own: every call the checks make is a read (the fake records each request's method, and
the tests hold them to GETs alone), and no check runs while the certificate is not settled (an impostor's refusal among
them): init stops before any request that carries the token.
"""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path

import pytest
from aw_kit import run_aw
from fleet_fixture import Fleet, Template, mark_pool, refusing_ssh, whole_fleet, with_port
from harness import (
    ENGINE_POOL,
    ENGINE_TOKEN,
    ENGINE_USER,
    REPO,
    _pve,
    _pve_requests,
    engine_grant,
    engine_token,
    fake_fleet,
)
from pki import proxmox_pki
from test_aw_engine_template import Fleet as Templates

from claude_vm import trust
from claude_vm.engine import init_checks
from claude_vm.fleet import overrides, paths, record, sealed, vaultkey
from claude_vm.pve import pin, privileges
from claude_vm.pve.client import Token
from claude_vm.secret import Secret

PROBLEM = init_checks.PREFIX[init_checks.PROBLEM]
OK = init_checks.PREFIX[init_checks.OK]
UNCHECKED = init_checks.PREFIX[init_checks.UNCHECKED]
NOTE = init_checks.PREFIX[init_checks.NOTE]
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestKeyDoNotUse+/= dev@laptop"
OTHER = "00000000-0000-4000-8000-000000000000"
SETTINGS = "fleet/hosts/pve/settings.yml"
# The grants E1's list makes beside the role on the pool, each its own role here: the privileges the one table needs on
# the storage, the template's bridge and the node, and VM.Audit on every guest (proxmox_audit_scope: node).
GRANTS = {
    "/storage/local-lvm": ",".join(sorted(privileges.needed("storage"))),
    "/sdn/zones/localnetwork/vmbr0": ",".join(sorted(privileges.needed("bridge"))),
    "/nodes/pve": ",".join(sorted(privileges.needed("node"))),
    "/vms": "VM.Audit",
}


@dataclasses.dataclass(frozen=True)
class Lab:
    """A whole fleet folder against the fake (made), its state in directory, the certificates it serves, and the
    refusing ssh a run finds first on PATH."""

    made: Fleet
    directory: Path
    pki: dict
    ssh: Path

    def templates(self) -> Templates:
        return Templates(self.made.base, self.directory, Token(self.made.token, Secret(self.made.secret)), self.pki)

    def set_up(self, *, template: bool = True, **grants: str | None) -> None:
        """The host as init sets it up: GRANTS, each in grants (by its path's last part) given otherwise or left out;
        the engine's template where template says so; and the fleet's VMs an SSH key."""
        for path, privs in GRANTS.items():
            held = grants.get(path.rsplit("/", 1)[-1], privs)
            if held:
                engine_grant(self.made.base, path, held)
        if template:
            self.templates().built()
        where = paths.home(REPO)
        overrides.set(where, "vm_ssh_public_keys", [KEY], None, overrides.read(where, None).fleet.digest)
        # What whole_fleet's own init tried over root SSH (its checks, against no template) is not the test's.
        (self.ssh / "unrouted.log").unlink(missing_ok=True)

    def aw(self, *words: str):
        ran = run_aw("init", *words, home=self.made.home, first_on_path=(self.ssh,))
        assert ran.returncode == (1 if PROBLEM in ran.stdout else 0), ran
        return ran

    def sent(self) -> list[dict]:
        return [entry for entry in _pve_requests(self.directory) if entry["agent"] == pin.USER_AGENT]


def _files() -> dict[str, bytes]:
    """Every file of the fleet's home but its state folder, by its path there."""
    where = paths.home(REPO)
    return {
        str(path.relative_to(where.root)): path.read_bytes()
        for path in sorted(where.root.rglob("*"))
        if path.is_file() and paths.STATE not in path.relative_to(where.root).parts
    }


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker: a folder of its own, empty until the first
    test that asks makes the fleet there (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def lab(home, tmp_path, pki, worker_fleet):
    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"]), enforce=True):
        made = whole_fleet(home, base, directory, pki, template=worker_fleet)
        yield Lab(made, directory, pki, refusing_ssh(home))


def _lines(ran, prefix: str) -> list[str]:
    return [line for line in ran.stdout.splitlines() if line.startswith(prefix)]


# ---------------------------------------------------------------- a host set up passes every check ----


def test_every_check_passes_on_a_host_set_up_as_init_sets_one_up(lab) -> None:
    lab.set_up()
    files = _files()
    ran = lab.aw("--check")
    assert ran.returncode == 0, ran
    said = ran.stdout
    assert f"{OK}Proxmox VE 9.2.21 at 127.0.0.1:{lab.made.port} accepted {ENGINE_USER}!{ENGINE_TOKEN}" in said
    assert f"{OK}the pool {ENGINE_POOL} carries this fleet's mark (fleet {lab.made.fleet}, controller=none)" in said
    assert f"{OK}node pve: deploy creates the VMs there" in said
    assert f'{OK}The base template "ubuntu-24.04-cloudinit" (9000) is as its settings would build it.' in said
    assert (
        f"{OK}the token holds every privilege the engine uses on /pool/{ENGINE_POOL}, /storage/local-lvm,"
        " /sdn/zones/localnetwork/vmbr0, /nodes/pve" in said
    )
    assert f"{OK}storage local-lvm: the token can use it" in said and f"{OK}the VMs get 1 SSH key" in said
    assert not _lines(ran, PROBLEM) and not _lines(ran, UNCHECKED), said
    # The template is there: no root SSH at all, and --check wrote nothing.
    assert not (lab.ssh / "unrouted.log").exists()
    assert _files() == files
    # The invariant: every call the checks make is a read.
    assert {entry["method"] for entry in lab.sent()} == {"GET"}


def test_init_ends_with_the_same_checks_and_writes_the_node_it_settles_where_none_is_set(lab) -> None:
    lab.set_up()
    where = paths.home(REPO)
    overrides.unset(where, "proxmox_node", "pve", overrides.read(where, "pve").host.digest)
    files = _files()
    # init --check says the node, and writes nothing.
    checked = lab.aw("--check")
    assert checked.returncode == 1
    assert _lines(checked, PROBLEM) == [
        f"{PROBLEM}proxmox_node is not set for pve: it is pve, since it is the only node online (pve, pve2), and aw"
        " init writes it"
    ], checked.stdout
    assert _files() == files
    # init with nobody there writes it, once, and its checks pass.
    ran = lab.aw("--no-prompt")
    assert ran.returncode == 0, ran
    assert f"{OK}node pve: written into {SETTINGS} as proxmox_node, since it is the only node online (pve, pve2)" in (
        ran.stdout
    )
    assert overrides.read(where, "pve").host.settings["proxmox_node"] == "pve"
    assert {entry["method"] for entry in lab.sent()} == {"GET"}
    # X5's run (card L94): a --set given to init is this run's alone, as its help says. The checks read the fleet's
    # files (the template at 9000, not 9051), the first of their lines a note that says so, naming what init's own
    # steps before them took (review 732, L4), with the line that writes one, and nothing is written.
    files = _files()
    given = ["proxmox_template_vmid=9051", "vm_ssh_route=direct", "proxmox_audit_scope=node"]
    again = lab.aw("--no-prompt", *[word for value in given for word in ("--set", value)])
    assert again.returncode == 0 and "written into" not in again.stdout, again
    checks = [line for line in again.stdout.splitlines() if line.startswith(tuple(init_checks.PREFIX.values()))]
    assert checks[0] == (
        f"{NOTE}--set proxmox_template_vmid, vm_ssh_route, proxmox_audit_scope: for this run alone (init's own steps"
        " before these checks took proxmox_audit_scope), so these checks, which read the fleet's files, read none of"
        " it, and init writes none of it: aw settings <name> --value <value> writes one"
    ), again.stdout
    assert f'{OK}The base template "ubuntu-24.04-cloudinit" (9000) is' in again.stdout
    assert _files() == files


def test_with_nobody_there_a_storage_or_bridge_none_sets_is_the_default_only_where_it_is_the_one_listed(lab) -> None:
    # Card E21, from K23a's clean start: local-lvm, the default, was taken because the node listed it, beside the
    # storage the owner puts every VM on. No template, so that the bridge is the one in effect, not the template's.
    lab.set_up(template=False)
    where = paths.home(REPO)
    for setting in ("proxmox_storage", "proxmox_bridge"):
        overrides.unset(where, setting, "pve", overrides.read(where, "pve").host.digest)
    engine_grant(lab.made.base, "/storage/tank", "Datastore.Audit")
    engine_grant(lab.made.base, "/sdn/zones/localnetwork/vmbr1", "SDN.Audit")
    _pve(lab.made.base, "PUT", "fake/storages", node="pve", storages="local-lvm:lvmthin,tank:zfspool")
    _pve(lab.made.base, "PUT", "fake/bridges", node="pve", bridges="vmbr0,vmbr1")
    ran = lab.aw("--no-prompt")
    refusals = (
        ("storage", "local-lvm, tank", "local-lvm", "aw init --storage <storage>"),
        ("bridge", "vmbr0, vmbr1", "vmbr0", "aw init --bridge <bridge>"),
    )
    for setting, listed, default, option in refusals:
        [line] = [each for each in _lines(ran, PROBLEM) if f"proxmox_{setting} is not set" in each]
        assert line == (
            f"{PROBLEM}proxmox_{setting} is not set for pve, and the token can use {listed} on pve: init takes the"
            f" default, {default}, only where it is the one listed: {option} gives the one to use"
        ), line
        assert not [each for each in _lines(ran, OK) if each.startswith(f"{OK}{setting} ")], ran.stdout
    assert {"proxmox_storage", "proxmox_bridge"}.isdisjoint(overrides.read(where, "pve").host.settings)
    # The storage given as the line said, beside the two still listed; the bridge's default now the one listed: each
    # taken, and written.
    _pve(lab.made.base, "PUT", "fake/bridges", node="pve", bridges="vmbr0")
    ran = lab.aw("--no-prompt", "--storage", "tank")
    assert not [each for each in _lines(ran, PROBLEM) if " is not set for pve" in each], ran.stdout
    assert f"{OK}storage tank: the token can use it" in ran.stdout, ran.stdout
    assert f"{OK}bridge vmbr0: the token can use it, written into {SETTINGS}" in ran.stdout, ran.stdout
    settings = overrides.read(where, "pve").host.settings
    assert (settings["proxmox_storage"], settings["proxmox_bridge"]) == ("tank", "vmbr0")


def test_a_default_none_chose_has_no_path_of_its_own_checked_for_privileges(lab) -> None:
    # Review 442, M1: the token holds its storage and bridge on the owner's own alone, none set; a line naming the
    # default's path would steer to a grant on the storage nobody chose.
    lab.set_up(template=False, **{"local-lvm": None, "vmbr0": None})
    where = paths.home(REPO)
    for setting in ("proxmox_storage", "proxmox_bridge"):
        overrides.unset(where, setting, "pve", overrides.read(where, "pve").host.digest)
    engine_grant(lab.made.base, "/storage/tank", ",".join(sorted(privileges.needed("storage"))))
    engine_grant(lab.made.base, "/sdn/zones/localnetwork/vmbr1", ",".join(sorted(privileges.needed("bridge"))))
    _pve(lab.made.base, "PUT", "fake/storages", node="pve", storages="local-lvm:lvmthin,tank:zfspool")
    _pve(lab.made.base, "PUT", "fake/bridges", node="pve", bridges="vmbr0,vmbr1")
    ran = lab.aw("--no-prompt")
    assert len([each for each in _lines(ran, PROBLEM) if " is not set for pve" in each]) == 2, ran.stdout
    assert "/storage/local-lvm" not in ran.stdout and "localnetwork/vmbr0" not in ran.stdout, ran.stdout


BRIDGE_PRIVILEGES = ",".join(sorted(privileges.needed("bridge")))


@pytest.mark.parametrize(
    ("vmbr0", "vmbr1"),
    [(None, BRIDGE_PRIVILEGES), (BRIDGE_PRIVILEGES, BRIDGE_PRIVILEGES), (BRIDGE_PRIVILEGES, None)],
    ids=["alone", "both", "unseen"],
)
def test_the_template_s_bridge_set_is_the_bridge_checked_with_nobody_there_and_none_written(lab, vmbr0, vmbr1) -> None:
    # Reviews 445, H4, 446, H1, and 449, M1: proxmox_template_bridge is the bridge the template is built on and the
    # token granted on, so it is the one held to the list, the default listed beside it or not, and the setting the !!
    # names where the token cannot see it; proxmox_bridge, which decides nothing while it is set, is never written.
    lab.set_up(template=False, vmbr0=vmbr0)
    where = paths.home(REPO)
    overrides.unset(where, "proxmox_bridge", "pve", overrides.read(where, "pve").host.digest)
    overrides.set(where, "proxmox_template_bridge", "vmbr1", None, overrides.read(where, "pve").fleet.digest)
    if vmbr1:
        engine_grant(lab.made.base, "/sdn/zones/localnetwork/vmbr1", vmbr1)
    _pve(lab.made.base, "PUT", "fake/bridges", node="pve", bridges="vmbr0,vmbr1")
    ran = lab.aw("--no-prompt")
    said = [each for each in _lines(ran, PROBLEM) if each.startswith(f"{PROBLEM}bridge ")]
    if vmbr1:
        assert said == [], ran.stdout
        assert f"{OK}bridge vmbr1, the template's (proxmox_template_bridge): the token can use it" in ran.stdout
    else:
        assert said == [
            f"{PROBLEM}bridge vmbr1: the token cannot see it on pve (vmbr0): set proxmox_template_bridge in the fleet's"
            " settings.yml to one it can use, before the template is built"
        ], ran.stdout
    assert "proxmox_bridge" not in overrides.read(where, "pve").host.settings


@pytest.mark.parametrize(
    ("card", "template"),
    [("vmbr1", "vmbr1"), ("vmbr0", "vmbr1"), ("vmbr1", "")],
    ids=["the_template_s", "another", "unset"],
)
def test_the_template_there_has_its_card_s_bridge_written_only_where_the_template_s_bridge_is_unset(
    lab, card, template
) -> None:
    # Review 449, H1: the first init after the deploy that built the template on proxmox_template_bridge's vmbr1, and a
    # template on vmbr0 the setting since moved from, which deploy rebuilds: the card's bridge is said, never written.
    # Review 450, L1: with the setting unset, the card's bridge is written, as before card E21.
    _bridged(lab, card)
    where = paths.home(REPO)
    if template:
        overrides.set(where, "proxmox_template_bridge", template, None, overrides.read(where, "pve").fleet.digest)
    engine_grant(lab.made.base, "/sdn/zones/localnetwork/vmbr1", BRIDGE_PRIVILEGES)
    _pve(lab.made.base, "PUT", "fake/bridges", node="pve", bridges="vmbr0,vmbr1")
    ran = lab.aw("--no-prompt")
    own = overrides.read(where, "pve").host.settings
    if template:
        said = f"{OK}bridge {card}, the template's: not written, as proxmox_template_bridge is {template}"
        assert said in ran.stdout and "proxmox_bridge" not in own, ran.stdout
    else:
        assert f"{OK}bridge {card}, the template's: written into {SETTINGS}" in ran.stdout, ran.stdout
        assert own["proxmox_bridge"] == card, own


# ---------------------------------------------------------------- the privileges ----


def test_a_privilege_of_the_table_the_token_lacks_is_named_with_its_path(lab) -> None:
    lab.set_up(**{"local-lvm": "Datastore.Audit"})
    ran = lab.aw("--check")
    assert ran.returncode == 1
    [line] = [each for each in _lines(ran, PROBLEM) if "lacks" in each]
    assert line.startswith(f"{PROBLEM}the token lacks Datastore.AllocateSpace on /storage/local-lvm: add it to"), line
    assert "pveum role modify AgentWarehouse --append 1 --privs 'Datastore.AllocateSpace'" in line
    assert "aw init at a terminal, with root SSH to the host, offers to (answer y)" in line


def test_a_path_the_token_holds_nothing_of_the_engine_s_on_says_the_grant(lab) -> None:
    lab.set_up(pve=None)
    ran = lab.aw("--check")
    assert ran.returncode == 1
    [line] = [each for each in _lines(ran, PROBLEM) if "/nodes/pve" in each]
    assert f"pveum acl modify /nodes/pve --roles AgentWarehouse --users {ENGINE_USER}" in line, line


def test_the_template_s_bridge_without_sdn_use_is_a_problem(lab) -> None:
    lab.set_up(vmbr0="SDN.Audit")
    ran = lab.aw("--check")
    assert ran.returncode == 1
    lacking = f"{PROBLEM}the token lacks SDN.Use on /sdn/zones/localnetwork/vmbr0"
    assert any(each.startswith(lacking) for each in _lines(ran, PROBLEM)), ran.stdout


def test_vm_audit_on_every_guest_missing_is_said_and_more_there_is_a_problem(lab) -> None:
    lab.set_up(vms=None)
    ran = lab.aw("--check")
    assert ran.returncode == 0, ran
    [line] = _lines(ran, UNCHECKED)
    assert line.startswith(f"{UNCHECKED}the token may not read /vms (VM.Audit), so status will not show"), line
    engine_grant(lab.made.base, "/vms", "VM.Audit,VM.PowerMgmt")
    ran = lab.aw("--check")
    assert ran.returncode == 1
    beyond = "VM.PowerMgmt on /vms, beyond VM.Audit, so it can change every VM"
    assert any(beyond in each for each in _lines(ran, PROBLEM)), ran.stdout


# ---------------------------------------------------------------- the pool and its mark ----


@pytest.mark.parametrize("marked", ["another fleet", "a control VM"])
def test_a_mark_that_names_another_fleet_or_a_controller_is_a_problem_with_d2_s_sentence(lab, marked) -> None:
    lab.set_up()
    if marked == "another fleet":
        mark_pool(lab.made.base, OTHER)
        said = f"the pool's mark names another fleet, {OTHER}, where this computer's folder is the fleet"
    else:
        mark_pool(lab.made.base, lab.made.fleet, controller=OTHER)
        said = f"this fleet has a control VM ({OTHER}): change it there, or retire it"
    ran = lab.aw("--check")
    assert ran.returncode == 1
    assert [each for each in _lines(ran, PROBLEM) if said in each], ran.stdout


def test_a_pool_that_is_not_there_is_a_problem_said_never_a_traceback(lab) -> None:
    lab.set_up()
    where = paths.home(REPO)
    overrides.set(where, "proxmox_pool", "not-there", "pve", overrides.read(where, "pve").host.digest)
    ran = lab.aw("--check")
    assert ran.returncode == 1 and "Traceback" not in ran.stderr, ran
    assert any(each.startswith(f"{PROBLEM}the pool not-there could not be read") for each in _lines(ran, PROBLEM)), (
        ran.stdout
    )


def test_a_wrong_secret_names_the_token_and_the_vault_s_line_and_says_no_secret(lab) -> None:
    # 2.x's test_init_check.py held the play's check (K26 deleted it): Proxmox refuses the token, the run says which
    # token and the line that puts its secret right, checks nothing else of the host, and the secret is said nowhere.
    lab.set_up()
    where = paths.home(REPO)
    wrong = "00000000-1111-4222-8333-444444444444"
    sealed.put(where, vaultkey.open(where, key_file="", key_command=()), "token", Secret(wrong), host=lab.made.host)
    ran = lab.aw("--check")
    assert ran.returncode == 1 and "Traceback" not in ran.stderr, ran
    refused = [each for each in _lines(ran, PROBLEM) if "refused the token" in each]
    assert len(refused) == 1, ran.stdout
    assert f"Proxmox at 127.0.0.1:{lab.made.port} refused the token {ENGINE_USER}!{ENGINE_TOKEN} (" in refused[0]
    assert f"aw vault token --host {lab.made.host}" in ran.stdout, ran.stdout
    assert _lines(ran, UNCHECKED) == [
        f"{UNCHECKED}nothing else of the Proxmox host is checked: the API did not take the token, as above"
    ], ran.stdout
    assert not any(each.startswith(f"{OK}the pool") or "privilege" in each for each in _lines(ran, OK)), ran.stdout
    for secret in (wrong, lab.made.secret):
        assert secret not in ran.stdout + ran.stderr


# ---------------------------------------------------------------- the template and root SSH ----


def test_a_template_with_no_record_is_a_problem_since_deploy_refuses_it(lab) -> None:
    lab.set_up(template=False)
    lab.templates().member(9000)
    ran = lab.aw("--check")
    assert ran.returncode == 1
    refused = "keeps no record of this engine's build, so it is never rebuilt"
    assert any(refused in each for each in _lines(ran, PROBLEM)), ran.stdout
    # Refused, never rebuilt: root SSH is not asked.
    assert "root SSH" not in ran.stdout, ran.stdout
    assert not (lab.ssh / "unrouted.log").exists()


def test_root_ssh_that_fails_where_the_template_is_missing_says_how_to_install_the_key(lab) -> None:
    lab.set_up(template=False)
    where = paths.home(REPO)
    overrides.set(where, "proxmox_template_vmid", 9999, "pve", overrides.read(where, "pve").host.digest)
    ran = lab.aw("--check")
    assert ran.returncode == 1
    built = [each for each in _lines(ran, OK) if "is not on the host" in each]
    assert built and built[0].endswith("So deploy builds it, over root SSH"), ran.stdout
    [line] = [each for each in _lines(ran, PROBLEM) if "root SSH" in each]
    assert line.startswith(f"{PROBLEM}root SSH to 127.0.0.1 failed") and "ssh-copy-id root@127.0.0.1" in line, line
    assert (lab.ssh / "unrouted.log").exists()


# ---------------------------------------------------------------- the route ----


def test_where_the_vms_are_reached_through_the_host_a_hop_that_cannot_be_used_is_a_problem(lab) -> None:
    lab.set_up()
    where = paths.home(REPO)
    overrides.set(where, "vm_ssh_route", "host", "pve", overrides.read(where, None).client.digest)
    ran = lab.aw("--check")
    assert ran.returncode == 1
    assert [each for each in _lines(ran, PROBLEM) if "vm_ssh_route" in each], ran.stdout


# ---------------------------------------------------------------- the token's requests ----


def test_a_redirect_is_an_answer_never_followed(lab) -> None:
    lab.set_up()
    _pve(lab.made.base, "PUT", "fake/redirect", location=f"{lab.made.base}/api2/json/fake/elsewhere")
    ran = lab.aw("--check")
    assert ran.returncode == 1
    [line] = [each for each in _lines(ran, PROBLEM) if "redirect" in each]
    assert line.startswith(f"{PROBLEM}nothing that reads as Proxmox answered at https://127.0.0.1:"), line
    assert not [entry for entry in _pve_requests(lab.directory) if "elsewhere" in entry["path"]]


def test_check_takes_no_value_init_writes(lab) -> None:
    files = _files()
    ran = run_aw("init", "--check", "--storage", "local", home=lab.made.home, first_on_path=(lab.ssh,))
    assert ran.returncode == 1 and ran.stdout == "", ran
    assert "error: aw init --check runs the checks alone and writes nothing: it takes no --storage" in ran.stderr
    # Nor --set, a value for this run alone, which the checks, reading the fleet's files, would never read (review 81,
    # E6.md 2).
    ran = run_aw("init", "--check", "--set", "proxmox_storage=nope", home=lab.made.home, first_on_path=(lab.ssh,))
    assert ran.returncode == 1 and ran.stdout == "", ran
    assert "error: aw init --check runs the checks alone and writes nothing: it takes no --set" in ran.stderr, ran
    assert _files() == files


# ---------------------------------------------------------------- names Proxmox reports, held to its format ----


def _bridged(lab: Lab, bridge: str) -> None:
    """The engine's template, its first network card on bridge, and proxmox_bridge unset, as the checks settle it."""
    lab.set_up()
    templates = lab.templates()
    templates.plant(net0=re.sub(r"bridge=[^,]+", f"bridge={bridge}", templates.config()["net0"]))
    where = paths.home(REPO)
    overrides.unset(where, "proxmox_bridge", "pve", overrides.read(where, "pve").host.digest)


def test_a_template_s_bridge_outside_proxmox_s_names_is_never_written_and_said_as_json(lab) -> None:
    # Review 81, E6.md 1, the reviewer's probe A: a card's bridge that is no name Proxmox gives a bridge was written as
    # proxmox_bridge with an ok line.
    _bridged(lab, "vm@br:x")
    ran = lab.aw("--no-prompt")
    assert ran.returncode == 1 and "Traceback" not in ran.stderr, ran
    refused = f"{PROBLEM}the template's network cards name {json.dumps('vm@br:x')}, no name Proxmox gives a bridge"
    assert any(each.startswith(refused) for each in _lines(ran, PROBLEM)), ran.stdout
    assert "proxmox_bridge" not in overrides.read(paths.home(REPO), "pve").host.settings
    # No check says it as a bridge of the node's (E11's compare says the card's difference, bridge vm@br:x -> vmbr0).
    assert not [each for each in ran.stdout.splitlines() if each.startswith(f"{OK}bridge vm@br:x")], ran.stdout


def test_a_template_s_bridge_the_client_would_refuse_is_a_problem_never_a_traceback(lab) -> None:
    # The reviewer's probe A2: vm{{x}} reached the client's ACL path, whose ValueError was a traceback.
    _bridged(lab, "vm{{x}}")
    files = _files()
    ran = lab.aw("--check")
    assert ran.returncode == 1 and "Traceback" not in ran.stderr, ran
    assert any(json.dumps("vm{{x}}") in each for each in _lines(ran, PROBLEM)), ran.stdout
    assert _files() == files


def test_a_name_the_client_refuses_in_a_path_is_a_problem_said_as_json(lab) -> None:
    # A storage of the person's own that the client refuses in an ACL path (a space is no part of one): its ValueError
    # a !! line, the path as JSON.
    lab.set_up()
    where = paths.home(REPO)
    overrides.set(where, "proxmox_storage", "vm x", "pve", overrides.read(where, "pve").host.digest)
    ran = lab.aw("--check")
    assert ran.returncode == 1 and "Traceback" not in ran.stderr, ran
    said = f"{PROBLEM}Proxmox would not say what the token may do on {json.dumps('/storage/vm x')}"
    assert any(each.startswith(said) for each in _lines(ran, PROBLEM)), ran.stdout
    unseen = f"{PROBLEM}storage {json.dumps('vm x')}: the token cannot see it"
    assert any(each.startswith(unseen) for each in _lines(ran, PROBLEM)), ran.stdout


def test_no_check_runs_while_the_certificate_is_not_settled(home, tmp_path, pki) -> None:
    # A fingerprint that is not what the host presents, with nobody to ask and root SSH not answering: init stops
    # before anything that carries the token, and no check is said.
    directory = tmp_path / "fake"
    directory.mkdir()
    for base in fake_fleet(directory, engine=True, certificate=(pki["cert"], pki["key"]), enforce=True):
        mark_pool(base, record.new_id())
        with_port(int(base.rsplit(":", 1)[1]))
        secret = tmp_path / "token-secret"
        secret.write_text(engine_token(directory)[1] + "\n")
        secret.chmod(0o600)
        sent = len(_pve_requests(directory))
        wrong = ":".join(["AB"] * 32)
        assert wrong != trust.pem_fingerprint(pki["node"])
        ran = run_aw(
            "init",
            "--no-prompt",
            "--certificate",
            wrong,
            "--token-secret-file",
            str(secret),
            home=home,
            first_on_path=(refusing_ssh(home),),
        )
        assert ran.returncode == 1, ran
        assert not any(line.startswith(tuple(init_checks.PREFIX.values())) for line in ran.stdout.splitlines()), ran
        assert not any(entry["token"] for entry in _pve_requests(directory)[sent:])
