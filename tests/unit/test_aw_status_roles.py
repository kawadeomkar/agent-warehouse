"""aw status says of Tailscale and gh on a VM what the 2.x roles said (lib/claude_vm/status/found.py), on E4's fleet
folder against the fake Proxmox.

One VM per state STATES names, each a stand-in machine (tests/unit/aw_machine.py) its VM reports, is read by aw status.
tests/unit/status_roles.json holds what the tailscale and github_projects roles' own tasks said of the same states, read
in check mode at the last commit that had them (card K28 deleted them); each state's tailscale and github parts are
the same both ways. Under auto, a VM signed out and never joined is told the web login alone with no key in the vault,
and the key with one: a second run, the key put in the vault. Every run here has an ssh stand-in first on PATH.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from aw_machine import Machine, filed, machine, planted, ssh_stand_in
from fleet_fixture import Template, recorded
from harness import REPO, _pve, _pve_vm
from pki import proxmox_pki
from test_aw_status_inputs import _key
from test_aw_status_pool import LONG, _aw, _made, _report
from test_aw_tailscale import KEYS
from test_status_vms import NODE, RUNNING, _joined

from claude_vm.cli import status_inputs
from claude_vm.fleet import hosts, paths, sealed
from claude_vm.secret import Secret

# One VM per state the two roles' lines tell apart.
TOKEN = "ghp_" + "2" * 36
STATES = {
    "ready": {"ts": _joined("ready"), "marker": NODE},
    "ts-renamed": {"ts": _joined("ts-renamed", hostname="other", ssh="true"), "marker": NODE},
    "ts-by-hand": {"ts": _joined("ts-by-hand"), "marker": "9" * 64},
    "ts-taken": {"ts": {**_joined("ts-taken"), "name-taken": ""}, "marker": NODE},
    "ts-tailnet": {"ts": {**_joined("ts-tailnet"), "tailnet": "example.github"}, "marker": NODE},
    "ts-pending-login": {"ts": _joined("ts-pending-login"), "marker": "pending", "raw_marker": True},
    "ts-expired": {"ts": {"expired": NODE}, "marker": NODE},
    "ts-expired-by-hand": {"ts": {"expired": "3" * 64}, "marker": "9" * 64},
    "ts-signed-out": {"ts": {}},
    "ts-signed-out-keyed": {"ts": {}, "key": KEYS["good"]},
    "ts-page": {"ts": {"state": "NeedsLogin", "authurl": "https://login.tailscale.com/a/abc"}},
    "ts-starting": {"ts": {**_joined("ts-starting"), "starting": ""}, "marker": NODE},
    "ts-stopped": {"ts": {**_joined("ts-stopped"), "state": "Stopped"}, "marker": NODE},
    "ts-approval": {"ts": {**_joined("ts-approval"), "state": "NeedsMachineAuth"}, "marker": NODE},
    "ts-daemon-down": {"ts": {"daemon-down": ""}},
    "ts-no-package": {"ts": {}, "no_package": True},
    "ts-not-ours": {"ts": _joined("ts-not-ours"), "no_marker": True},
    "gh-pat-ours": {"gh": {"fake-token": TOKEN, "fake-login": "octocat"}, "gh_marker": True},
    "gh-pat-own": {"gh": {"fake-token": TOKEN, "fake-login": "octocat"}},
    "gh-device": {"gh": {"fake-token": "gho_" + "4" * 36, "fake-login": "octocat"}},
    "gh-env": {"gh": {"fake-token": TOKEN, "fake-source": "GH_TOKEN"}},
    "gh-unchecked": {"gh": {"fake-token": TOKEN, "fake-unchecked": ""}},
    "gh-timeout": {"gh": {"fake-token": TOKEN, "fake-timeout": ""}},
    # The product's login, as the controller's renewal leaves one: the roles said it alike with no marker.
    "gh-refused": {"gh": {"fake-token": TOKEN, "fake-refused": ""}, "gh_marker": True},
    "gh-too-old": {"gh": {"fake-old": ""}},
}
# What the 2.x roles' own tasks said of each state.
ROLES_SAID = Path(__file__).resolve().parent / "status_roles.json"
# The VMs of the states: clones of the fake's template from here on, past E4's fleet.
FIRST_VMID = 9100
KEYED = "ts-signed-out-keyed"
# Live check F15: a login gh holds whose check failed is never "not signed in", as the roles said, but as layer 2 says
# it: each such state's keys aw says otherwise, held apart below.
PAST_THE_ROLES = {"gh-refused": {"github.line", "github.refused"}, "gh-unchecked": {"github.line"}}
# gh's third state of a login it holds, its check out of time, which the roles' stand-in never gave: held below alone.
UNREAD_BY_THE_ROLES = {"gh-timeout"}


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
    words = ("--json", "--only", "sign-ins", "--set", "vpn=tailscale", "--set", "github_username=octocat")
    report = _report(_aw(made, home, tmp_path, *[name for name in cases if name != KEYED], *words, first=first))
    # The key in the vault, fleet-wide: the keyed state is read on its own, as every other would then be told the key.
    sealed.put(paths.home(REPO), _key(paths.home(REPO)), "tailscale_auth_key", Secret(cases[KEYED]["key"]))
    keyed = _report(_aw(made, home, tmp_path, KEYED, *words, first=first))
    # aw's lines name the program by the path it was run by, the test's checkout's; the roles' name it aw.
    program = f"{tmp_path / LONG}/made/checkout/aw "
    engine = json.loads(
        json.dumps({vm["name"]: vm["ssh"] for vm in [*report["vms"], *keyed["vms"]]}).replace(program, "aw ")
    )
    roles = json.loads(ROLES_SAID.read_text())
    assert sorted(engine) == sorted(cases) and set(cases) - set(roles) == UNREAD_BY_THE_ROLES
    differ = {
        name: {
            f"{part}.{key}": (engine[name][part].get(key), roles[name][role].get(key))
            for part, role in (("tailscale", "role_tailscale"), ("github", "role_github"))
            for key in sorted(set(engine[name][part]) | set(roles[name][role]))
            if not _same(engine[name][part].get(key), roles[name][role].get(key))
            and f"{part}.{key}" not in PAST_THE_ROLES.get(name, ())
        }
        for name in cases
        if name not in UNREAD_BY_THE_ROLES
    }
    said = [
        f"{name} {key}: aw {pair[0]!r}, the roles {pair[1]!r}"
        for name, parts in differ.items()
        for key, pair in parts.items()
    ]
    assert said == [], "\n".join(said)

    # GitHub refused the token: said so, with the line that signs gh in again; not checked: no sign-in advised. Each
    # line is judged as it is said, its program's path in it: a cut at LINE_LIMIT may fall in that path, or after it.
    line = {vm["name"]: vm["ssh"]["github"]["line"] for vm in report["vms"]}
    refused, holds = engine["gh-refused"]["github"], "gh holds a login to GitHub as molecule"
    why = "by this product's token, whose token GitHub refused (HTTP 401: Bad credentials (https://api.github.com/))."
    whole = f"{holds} {why} Sign gh in again with {program}login gh-refused --only github"
    assert why in line["gh-refused"] and _same(line["gh-refused"], whole), line["gh-refused"]
    assert refused.get("refused") is True and refused["left"] is True, refused
    for name, met in (
        ("gh-unchecked", "dial tcp: lookup api.github.com: no such host"),
        ("gh-timeout", "context deadline exceeded"),
    ):
        unchecked = engine[name]["github"]
        assert line[name] == (
            f'{holds}, which it could not check with GitHub (Get "https://api.github.com/": {met}): the check failed,'
            " not the login, so it needs no new sign-in."
        )
        assert unchecked["unchecked"] is True and unchecked["left"] is False, unchecked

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


def test_the_states_held_equal_are_as_various_as_the_lines() -> None:
    # A table that stopped covering the lines would still pass: the cases it reaches are named.
    source = Path(__file__).read_text()
    for name in ("ts-page", "ts-expired", "ts-expired-by-hand", "ts-approval", "gh-device", "gh-too-old"):
        assert f'"{name}"' in source
