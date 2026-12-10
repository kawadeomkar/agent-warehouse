"""aw status says of Tailscale and gh on a VM what the roles themselves say (lib/claude_vm/status/found.py; roles/
tailscale and roles/github_projects), on E4's fleet folder against the fake Proxmox.

One VM per state tests/unit/test_status_vms.py's STATES names, each a stand-in machine (tests/unit/aw_machine.py) its
VM reports, is read by aw status; the same states, as stand-in hosts of today's harness (test_status_vms._vms), are
read by the roles' own tasks in check mode, put in a copy of each role. Each state's tailscale and github parts are the
same both ways. Under auto, a VM signed out and never joined is told the web login alone with no key in the vault,
and the key with one: a second run, the key put in the vault. Every run here has an ssh stand-in first on PATH.
"""

from __future__ import annotations

import hashlib
import json
import shutil

import pytest
from aw_machine import Machine, filed, machine, planted, ssh_stand_in
from fleet_fixture import Template, recorded
from harness import REPO, _pve, _pve_vars, _pve_vm, _run
from pki import proxmox_pki
from test_aw_status_inputs import _key
from test_aw_status_pool import LONG, _aw, _made, _report
from test_status import S
from test_status_vms import (
    EXTRA,
    GITHUB_AS_STATUS,
    ROLES_AS_STATUS,
    RUNNING,
    STATES,
    TAILSCALE_AS_STATUS,
    TOKEN,
    _vms,
)
from test_tailscale import KEYS

from claude_vm.cli import status_inputs
from claude_vm.fleet import hosts, paths, sealed
from claude_vm.secret import Secret

# The VMs of the states: clones of the fake's template from here on, past E4's fleet.
FIRST_VMID = 9100
KEYED = "ts-signed-out-keyed"


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def made(home, tmp_path, pki, engine_guard, worker_fleet):
    """E4's whole fleet against the fake, its pool's members with their records; a refusing ssh first on PATH."""
    yield from _made(home, tmp_path, pki, engine_guard, worker_fleet)


def _cases() -> dict[str, dict]:
    """Each state's case as CASES has one: signed in to Claude Code, its service running, and the state's own."""
    return {
        name: {
            "claude": "2.1.310",
            "login": True,
            "units": {"service": RUNNING},
            "gh": {},
            "ts": {},
            "tree": {},
            **state,
        }
        for name, state in STATES.items()
    }


def _as_stated(where, case: dict) -> None:
    """What a state changes in a home made for its case: test_status_vms's _state_vms's, for a home at where."""
    if case.get("raw_marker"):
        (where / "markers" / "tailscale-joined").write_text(f"{case['marker']}\n")
    if case.get("no_package"):
        (where / "dpkg-status").unlink()
    if case.get("no_marker"):
        (where / "markers" / "tailscale-installed").unlink()
    if case.get("gh_marker"):
        state = where / ".config" / "agent-warehouse"
        state.mkdir(parents=True)
        (state / "gh-login").write_text(hashlib.sha256(TOKEN.encode()).hexdigest() + "\n")


def _machines(made, home, tmp_path, cases: dict[str, dict]) -> list[Machine]:
    """A running VM of the fleet for each state, its stand-in machine planted, recorded and its key filed here."""
    _pve(made.base, "PUT", "fake/agent-ready-after", polls=0)
    known = home.joinpath(*hosts.ALIASES).parent / status_inputs.KNOWN_HOSTS
    keep = ("claude", "login", "units", "gh", "ts", "marker", "tree")
    made_here = []
    for vmid, (name, case) in enumerate(cases.items(), FIRST_VMID):
        _pve_vm(made.base, vmid, name, running=True, agent_polls=0)
        one = machine(tmp_path / "machines", name, **{key: case[key] for key in keep if key in case})
        _as_stated(one.home, case)
        planted(made.base, vmid, one)
        filed(one, known)
        made_here.append(one)
    recorded(made.base, range(FIRST_VMID, FIRST_VMID + len(cases)))
    return made_here


def _roles(tmp_path, cases: dict[str, dict]) -> dict[str, dict]:
    """The roles' own reads of each state, in check mode: {vm: its facts, made plain as status makes its own}."""
    hosts_vars = _vms(tmp_path / "vms", cases)
    for name, case in cases.items():
        _as_stated(tmp_path / "vms" / name, case)
        if case.get("key"):
            hosts_vars[name]["tailscale_auth_key"] = case["key"]
    root = tmp_path / "roles"
    for role, tasks in (("tailscale", TAILSCALE_AS_STATUS), ("github_projects", GITHUB_AS_STATUS)):
        shutil.copytree(REPO / "roles" / role, root / "roles" / role)
        (root / "roles" / role / "tasks" / "as_status.yml").write_text(tasks)
    _pve_vars(root, "https://127.0.0.1:9", {"vm_ssh_public_keys": []})
    playbook = root / "as_status.yml"
    playbook.write_text(ROLES_AS_STATUS)
    env = {"ANSIBLE_ROLES_PATH": str(root / "roles")}
    ran = _run(root, playbook, hosts_vars, "--check", "-e", json.dumps(EXTRA), "--forks", "8", timeout=900, env=env)
    failed = [
        (task["task"]["name"], host, result.get("msg", ""))
        for play in ran["plays"]
        for task in play["tasks"]
        for host, result in task["hosts"].items()
        if result.get("failed") or result.get("unreachable")
    ]
    assert ran["rc"] == 0, (failed[:6], ran["stderr"][-3000:])
    facts: dict[str, dict] = {}
    for play in ran["plays"]:
        for task in play["tasks"]:
            for host, result in task["hosts"].items():
                facts.setdefault(host, {}).update(result.get("ansible_facts") or {})
    return {name: S.status_clean(found) for name, found in facts.items()}


def _same(aw: object, role: object) -> bool:
    """aw's value and the role's alike: aw cuts a line past a field's limit (status/model.py's FIELD_LIMIT), measured
    with the program's path, the test's long one, in it."""
    if isinstance(aw, str) and isinstance(role, str) and aw.endswith("…"):
        return role.startswith(aw[:-1])
    return aw == role


def test_aw_status_says_of_each_state_what_the_roles_say_and_the_key_only_where_one_is_filed(
    made, home, tmp_path
) -> None:
    cases = _cases()
    machines = _machines(made, home, tmp_path, cases)
    first = ssh_stand_in(tmp_path / "ssh", machines)
    words = ("--json", "--only", "sign-ins", "--set", "vpn=tailscale")
    report = _report(_aw(made, home, tmp_path, *[name for name in cases if name != KEYED], *words, first=first))
    # The key in the vault, fleet-wide: the keyed state is read on its own, as every other would then be told the key.
    sealed.put(paths.home(REPO), _key(paths.home(REPO)), "tailscale_auth_key", Secret(cases[KEYED]["key"]))
    keyed = _report(_aw(made, home, tmp_path, KEYED, *words, first=first))
    # aw's lines name the program by the path it was run by, the test's checkout's; the roles' name it aw.
    program = f"{tmp_path / LONG}/made/checkout/aw "
    engine = json.loads(
        json.dumps({vm["name"]: vm["ssh"] for vm in [*report["vms"], *keyed["vms"]]}).replace(program, "aw ")
    )
    # The github_projects role's login line still names just (its vars' github_projects_login_command), where
    # tailscale's names aw: held equal but for that word, until the role's line is aw's.
    roles = json.loads(json.dumps(_roles(tmp_path, cases)).replace(". Run just login ", ". Run aw login "))
    assert sorted(engine) == sorted(cases)
    differ = {
        name: {
            f"{part}.{key}": (engine[name][part].get(key), roles[name][role].get(key))
            for part, role in (("tailscale", "role_tailscale"), ("github", "role_github"))
            for key in sorted(set(engine[name][part]) | set(roles[name][role]))
            if not _same(engine[name][part].get(key), roles[name][role].get(key))
        }
        for name in cases
    }
    said = [
        f"{name} {key}: aw {pair[0]!r}, the roles {pair[1]!r}"
        for name, parts in differ.items()
        for key, pair in parts.items()
    ]
    assert said == [], "\n".join(said)

    # Under auto, signed out and never joined: the web login alone with no key filed, the key with one (card G42).
    bare, signed_out_keyed = engine["ts-signed-out"]["tailscale"], engine[KEYED]["tailscale"]
    assert bare["case"] == "NeedsLogin" and bare["left"], bare
    assert bare["line"] == (
        "Tailscale is installed but not signed in. aw login ts-signed-out --only tailscale signs it in from your"
        " browser."
    )
    assert signed_out_keyed["case"] == "would-join" and signed_out_keyed["line"].startswith(
        "Tailscale would join with tailscale_auth_key; check mode sends nothing."
    ), signed_out_keyed
    assert KEYS["good"] not in json.dumps(keyed)
