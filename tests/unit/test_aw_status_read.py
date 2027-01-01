"""aw status reading the fleet's machines, on E4's fleet folder against the fake Proxmox (lib/claude_vm/cli/status.py;
docs/architecture/lifecycle.md §4.6): the runs of the status engine 2.x's tests made, rebuilt on aw.

Three stand-in machines (tests/unit/aw_machine.py) are the fleet's running VMs, each in one of test_status_vms.py's
CASES: signed in to everything, just made, and with what is down; a fourth's key filed here is another's, and it is
said unread for that; a fifth's gh holds an expiring login GitHub refuses. One aw status reads inside each with
status's own probe and changes nothing there, the stand-ins' own logs holding nothing but reads; each VM's ssh is given
status's host key options first, then the person's vm_ssh_options, fleet-wide or the machine's own, and the key the
settings name; every request to the API is a GET; and the report says of each what is to do, in aw's words, a name
given that matches no VM unread and the editor set by its key and its name. A Proxmox that does not answer is one
unread line whose way on names the host's own file, and a log that cannot be written is said and the run goes on. Every
run here has an ssh stand-in first on PATH, and keeps nothing outside the test's own directory.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from aw_machine import Machine, filed, machine, planted, ssh_stand_in
from fleet_fixture import HOST, Template, recorded, with_port
from harness import FAKES, REPO, _pve, _pve_requests, _pve_vm
from pki import proxmox_pki
from test_aw_status_inputs import _put
from test_aw_status_pool import _aw, _made, _report
from test_status import PROMISED_KEYS
from test_status_vms import CASES

from claude_vm.cli import status_inputs
from claude_vm.fleet import hosts, paths
from claude_vm.tui import status as T

# The fleet's three VMs, each made a machine in one of CASES's states; gamma, stopped in the fleet, is started first.
STATES = {"alpha": (9010, "ready"), "beta": (9011, "fresh"), "gamma": (9012, "down")}
# A fourth, cloned for the run, whose key filed here is another machine's: its host key has changed.
CHANGED = (9013, "delta")
# A fifth, whose gh holds an expiring login past its eight hours, which gh refreshes as it reads its token.
EXPIRED = (9014, "epsilon")
FLOW = ("auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web", "--skip-ssh-key")
# The stand-ins' own logs and state, which they keep themselves: never a file the read wrote.
OWN = {".tailscale-fake", "calls.log", "systemctl.log"}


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


def _machines(made, home, tmp_path) -> dict[str, Machine]:
    """The fleet's VMs made the stand-ins of STATES, each planted, recorded and its key filed here."""
    _pve(made.base, "POST", "nodes/pve/qemu/9012/status/start")
    _pve(made.base, "PUT", "fake/agent-ready-after", polls=0)
    known = home.joinpath(*hosts.ALIASES).parent / status_inputs.KNOWN_HOSTS
    made_here = {}
    for name, (vmid, case) in STATES.items():
        one = machine(tmp_path / "machines", name, **CASES[case])
        planted(made.base, vmid, one)
        filed(one, known)
        made_here[name] = one
    vmid, name = CHANGED
    _pve_vm(made.base, vmid, name, running=True, agent_polls=0)
    made_here[name] = machine(tmp_path / "machines", name, **CASES["ready"])
    planted(made.base, vmid, made_here[name])
    with known.open("a") as file:
        file.write(f"{made_here[name].identity} {made_here['alpha'].key}\n")
    _pve_vm(made.base, EXPIRED[0], EXPIRED[1], running=True, agent_polls=0)
    made_here[EXPIRED[1]] = _expired(tmp_path)
    planted(made.base, EXPIRED[0], made_here[EXPIRED[1]])
    filed(made_here[EXPIRED[1]], known)
    recorded(made.base, (*(vmid for vmid, _ in STATES.values()), vmid, EXPIRED[0]))
    return made_here


def _expired(tmp_path: Path) -> Machine:
    """EXPIRED's machine: signed in by the stand-in gh's own expiring device flow, GitHub's clock then nine hours on."""
    github = tmp_path / "github"
    github.mkdir()
    case = {**CASES["ready"], "gh": {"fake-github": str(github), "fake-approve-after": "0"}}
    one = machine(tmp_path / "machines", EXPIRED[1], **case)
    gh = one.home / ".config" / "gh"
    environ = {**os.environ, "HOME": str(one.home), "FAKE_GH_PYTHON": sys.executable}
    flow = ["/bin/sh", str(FAKES / "fake_gh.sh"), *FLOW, "--expiring"]
    subprocess.run(flow, env=environ, capture_output=True, check=True, timeout=30)
    [token] = re.findall(r" access_token: (\S+)", (gh / "hosts.yml").read_text())
    (gh / "fake-token").write_text(f"{token}\n")
    (github / "now").write_text(str(time.time() + 9 * 3600))
    return one


def _files(root: Path) -> dict[str, object]:
    """Every file under a machine's home and what it holds, but the stand-ins' own logs and state."""
    kept: dict[str, object] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if path.is_dir() or OWN & set(relative.parts):
            continue
        kept[str(relative)] = path.readlink() if path.is_symlink() else path.read_bytes()
    return kept


def _items(report: dict, name: str) -> list[tuple[str, str, str, str]]:
    return [(it["level"], it["source"], it["text"], it["command"]) for it in report["attention"] if it["vm"] == name]


def _options(argv: list[str]) -> list[str]:
    return [argv[at + 1] for at, word in enumerate(argv) if word == "-o"]


def test_status_reads_inside_every_vm_changes_nothing_there_and_says_what_is_to_do(made, home, tmp_path) -> None:
    machines = _machines(made, home, tmp_path)
    where = paths.home(REPO)
    key = tmp_path / "id_status"
    key.write_text("not a key: never read by the stand-in\n")
    _put(where, "vm_ssh_options", {"ServerAliveInterval": "7"})
    _put(where, "vm_ssh_options", {"ConnectionAttempts": "2"}, "beta")
    _put(where, "claude_ssh_identity_file", str(key))
    before = {name: _files(one.directory / "home") for name, one in machines.items()}
    # What made a machine's login asked of gh, before status.
    asked = {EXPIRED[1]: (machines[EXPIRED[1]].home / ".config" / "gh" / "calls.log").read_text().splitlines()}
    sent_before = len(_pve_requests(tmp_path / "fake"))
    first = ssh_stand_in(tmp_path / "ssh", list(machines.values()))
    sets = ("vpn=tailscale", "editor=zed", "github_username=octocat")
    names = ("alpha", "beta", "gamma", "delta", "epsilon", "gama")
    words = (*names, "--json", *(word for each in sets for word in ("--set", each)))
    ran = _aw(made, home, tmp_path, *words, first=first)
    report = _report(ran)
    assert ran.returncode == report["exit"] == 2, ran.stderr[-2000:]
    assert [vm["name"] for vm in report["vms"]] == ["alpha", "beta", "delta", "epsilon", "gamma"]

    # Read only: GETs to the API, and on each machine nothing written and nothing asked of its programs but reads.
    sent = _pve_requests(tmp_path / "fake")[sent_before:]
    assert sent and {request["method"] for request in sent} == {"GET"}
    for name, one in machines.items():
        assert _files(one.directory / "home") == before[name], name
        if name == CHANGED[1]:
            continue
        home_of = one.directory / "home"
        gh = (home_of / ".config" / "gh" / "calls.log").read_text().splitlines()[len(asked.get(name, ())) :]
        assert set(gh) <= {"auth status --hostname github.com --json hosts", "auth token --hostname github.com"}, gh
        tailscale = (home_of / ".tailscale-fake" / "calls.log").read_text().splitlines()
        assert set(tailscale) <= {"status --json", "debug prefs"}, tailscale
        systemctl = (home_of / "systemctl.log").read_text().splitlines()
        assert {line.split()[0] for line in systemctl} <= {"show", "--version"}, systemctl

    # Status's host key options first, which ssh keeps; then the person's own, fleet-wide or the machine's; the key.
    for name, one in machines.items():
        if name == CHANGED[1]:
            continue
        calls = [call["argv"] for call in one.calls() if "argv" in call]
        assert calls, f"{name} was never reached"
        for argv in calls:
            options = _options(argv)
            assert options[:2] == ["StrictHostKeyChecking=yes", "UpdateHostKeys=no"], argv
            assert ("ConnectionAttempts=2" if name == "beta" else "ServerAliveInterval=7") in options[2:], argv
            assert str(key) in argv, argv

    # An expiring login GitHub refuses is said, its token read, and above all not refreshed: its hosts.yml is as it was.
    dead = next(vm for vm in report["vms"] if vm["name"] == EXPIRED[1])["ssh"]["github"]
    assert dead.get("refused") is True and dead["left"] is True, dead
    gh = (machines[EXPIRED[1]].home / ".config" / "gh" / "calls.log").read_text().splitlines()
    assert gh[-1] == "auth token --hostname github.com", gh

    # Signed in to everything: nothing to do, every key 1.x promised, and no token or login said anywhere.
    ready = next(vm for vm in report["vms"] if vm["name"] == "alpha")["ssh"]
    assert ready["reached"] and ready["claude"]["version"] == "2.1.310" and ready["claude"]["login_stored"], ready
    assert ready["github"]["account"] == "octocat" and ready["tailscale"]["case"] == "Running", ready
    assert ready["system"]["os"] == "Ubuntu 24.04.3 LTS" and ready["system"]["load"] == [0.42, 0.31, 0.2]
    assert PROMISED_KEYS["ssh"] - set(ready) == set() and PROMISED_KEYS["system"] - set(ready["system"]) == set()
    signs_in = ("claude_code", "github_projects", "tailscale")
    assert [item for item in _items(report, "alpha") if item[1] in signs_in] == []
    for case in CASES.values():
        token = case["gh"].get("fake-token")
        assert not token or token not in ran.stdout + ran.stderr, token
    assert "never-read" not in ran.stdout + ran.stderr

    # Just made: its three sign-ins, each on aw's line, and its commit on no remote shown in WORK, never counted.
    items = [item for item in _items(report, "beta") if item[1] in signs_in]
    assert [source for _, source, _, _ in items] == ["claude_code", "github_projects", "tailscale"], items
    assert all(level == "todo" for level, *_ in items)
    for (_, _, text, _), part in zip(items, ("claude", "github", "tailscale"), strict=True):
        assert f"aw login beta --only {part}" in text, text
    text = T.status_text(report, lines=status_inputs.lines(""))
    work = next(vm for vm in report["vms"] if vm["name"] == "beta")["ssh"]["work"]
    assert work["checkouts"] == 1 and work["repositories"][0]["commits_on_no_remote"] == 1
    row = next(line for line in text.splitlines() if line.startswith(" beta") and "1 checkout" in line)
    assert "proj: 1 commit on 1 branch" in row, row
    assert all("proj" not in it["text"] for it in report["attention"])

    # What is down, and what was not checked, for what each is; the reboot naming each editor's windows.
    levels = {text.split(":")[0]: level for level, _, text, _ in _items(report, "gamma")}
    assert levels["Remote Control is not running"] == "problem"
    assert levels["gh could not check its login with GitHub"] == "unread"
    assert levels["tailscaled is not running"] == "problem"
    assert (
        "waits for a reboot: kernel 6.8.0-87 is installed, 6.8.0-85 runs; 2 claude processes, 1 VS Code window and"
        " 2 Zed windows are open there"
    ) in [text for _, _, text, _ in _items(report, "gamma")]

    # A key that is not the one filed here: said for what it is, the VM unread.
    [changed] = [it for it in report["attention"] if it["vm"] == "delta" and it["level"] == "unread"]
    assert f"the SSH host key at {machines['delta'].address} is not the one" in changed["text"], changed

    # A name given that matches no VM is unread, never read; the editor set names the access line.
    assert [it["level"] for it in report["attention"] if it["vm"] == "gama"] == ["unread"]
    assert (report["settings"]["editor"], report["settings"]["editor_name"]) == ("zed", "Zed")


def test_a_proxmox_that_does_not_answer_is_said_and_the_run_goes_on(made, home, tmp_path) -> None:
    # Nothing listens at port 9 on the loopback: the host refuses the connection at once.
    with_port(9, HOST)
    ran = _aw(made, home, tmp_path, "--json")
    report = _report(ran)
    assert ran.returncode == report["exit"] == 2, ran.stderr[-2000:]
    [item] = [it for it in report["attention"] if it["vm"] == "proxmox"]
    assert item["level"] == "unread" and item["text"].startswith("Proxmox did not answer: "), item
    assert f"{hosts.HOSTS_REL}/{HOST}/{hosts.HOST_FILE}" in item["command"] and "aw init" in item["command"], item
    # The editor's default, by its key and its name.
    assert (report["settings"]["editor"], report["settings"]["editor_name"]) == ("vscode", "VS Code")
    assert re.search(r"\bjust \w", json.dumps(report)) is None
