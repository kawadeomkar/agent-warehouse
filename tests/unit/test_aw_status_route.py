"""aw status through the Proxmox host (lib/claude_vm/route.py, status/engine.py's route), on E4's fleet folder against
the fake Proxmox, the host a stand-in hop (tests/unit/aw_machine.py's hop) at the fake's own address.

Under vm_ssh_route: host, a VM is read through the hop: the hop's own ssh checks its master and logs in before the
probes, asking nothing, holding the host's key to what this computer knows, with the key given for the host, on a socket
in the person's control directory, and the VM's ssh goes through it by a forward of the hop's; a hop that refuses the
login is one line, however late it fails, and no VM is reached; a VM the hop refuses to forward to, or that closes the
connection without a word, gets the hop's words, and no connection is stopped; a VM that answers a forward of its own
but not the read had a stale connection, stopped (never exited) and read again; a VM whose forward of its own is
refused hides no stale connection behind it; three VMs at most are asked of the hop. A VM's own words through the hop -
a time-out, its sshd's refusal - are its own, and stop nothing; a jump of its own is its route, read beside a hop that
cannot be used, and said as its route where it fails; under direct a VM not reached names the route through the host;
a line ssh refuses is never started. A run with nothing to read over ssh logs in nowhere, and none of a run's ssh is
started on its main thread. Every run here has the ssh stand-in of its machines first on PATH.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import yaml
from aw_kit import environment, run_aw
from aw_machine import LOOPBACK, Machine, filed, hop, hop_modes, machine, planted, says, ssh_stand_in
from fleet_fixture import HOST, Template, recorded
from harness import REPO, _pve, _pve_vm
from pki import proxmox_pki
from test_aw_status_inputs import _put
from test_aw_status_pool import _made, _report

from claude_vm.cli import status_inputs
from claude_vm.fleet import hosts, paths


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


@pytest.fixture
def short() -> Iterator[Path]:
    """A folder whose path is short enough for the hop's socket in a home's .ansible/cp (paths.control_dir)."""
    folder = Path(tempfile.mkdtemp(prefix="aw-", dir="/tmp"))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


# The fleet's VMs a test may plant a machine for: the fake's own, and two more it makes running.
VMIDS = {"alpha": 9010, "beta": 9011, "delta": 9013, "eps": 9014}


def _through(
    made, home, tmp_path, short, names: tuple[str, ...] = ("alpha",), set_up: Callable[[], None] = lambda: None
) -> tuple[Machine, dict[str, Machine], Path]:
    """The hop, pve, at the fake's address with its key filed here, and a machine for each of names that its VM
    reports, with its own key filed; set_up's settings; the home then copied to short, where the hop's socket fits:
    (pve, the machines by name, that home)."""
    _pve(made.base, "PUT", "fake/agent-ready-after", polls=0)
    pve = hop(tmp_path / "machines", address=LOOPBACK)
    machines = {}
    for name in names:
        if VMIDS[name] > 9012:
            _pve_vm(made.base, VMIDS[name], name, running=True, agent_polls=0, ciuser="dev", onboot="1")
        machines[name] = machine(tmp_path / "machines", name)
        planted(made.base, VMIDS[name], machines[name])
        filed(machines[name], home.joinpath(*hosts.ALIASES).parent / status_inputs.KNOWN_HOSTS)
    recorded(made.base, [VMIDS[name] for name in names])
    key = tmp_path / "id_hop"
    key.write_text("not a key: never read by the stand-in\n")
    _put(paths.home(REPO), "ssh_identity_file", str(key))
    set_up()
    with (home / ".ssh" / "known_hosts").open("a") as file:
        file.write(f"{LOOPBACK} {pve.key}\n")
    shutil.copytree(home, short / "h", symlinks=True)
    return pve, machines, short / "h"


def _status(home: Path, short: Path, *machines: Machine, words: tuple[str, ...] = ()):
    """aw status through the hop from home, of alpha alone unless words name the VMs, the stand-ins' ssh first on its
    PATH."""
    first = (ssh_stand_in(short / "ssh", list(machines)),)
    return run_aw("status", *(words or ("alpha",)), *ROUTED, home=home, first_on_path=first, timeout=180)


ROUTED = ("--json", "--only", "sign-ins,system", "--set", "vm_ssh_route=host")
LABEL = f"pve (root@{LOOPBACK})"
CLOSED = "Connection closed by UNKNOWN port 65535"


def _unread(report: dict, name: str) -> dict:
    """The one line that says why the VM name was not read."""
    [item] = [it for it in report["attention"] if it["vm"] == name and it["level"] == "unread"]
    return item


def _own(options: dict[str, str]) -> Callable[[], None]:
    """alpha's own ssh options, set for it alone (vm_ssh_options under machines)."""
    return lambda: _put(paths.home(REPO), "vm_ssh_options", options, "alpha")


JUMP = {"ProxyJump": "jump.invalid"}


def _outcomes(made_machine: Machine) -> list[str]:
    return [call["outcome"] for call in made_machine.calls()]


def test_through_the_proxmox_host_a_vm_is_read_by_the_hop_s_forward_and_no_key_is_taken(made, home, tmp_path, short):
    pve, machines, second = _through(made, home, tmp_path, short)
    alpha = machines["alpha"]
    ran = _status(second, short, pve, alpha)
    report = _report(ran)
    [vm] = report["vms"]
    said = [(it["text"], it["command"]) for it in report["attention"] if it["vm"] == "proxmox"]
    assert vm["ssh"]["reached"], (said, vm["ssh"], _outcomes(pve), _outcomes(alpha), ran.stderr[-2000:])
    # The login, before the probes: the hop's own ssh holds the host's key to what this computer knows.
    assert _outcomes(pve)[:3] == ["-O check", "a master, opened", "-O check"], _outcomes(pve)
    # Its own ssh asks nothing, takes the key given for the host, and shares one connection on a socket in the
    # control directory of the person's home.
    control = second / ".ansible" / "cp"
    for call in pve.calls():
        argv = call["argv"]
        options = [argv[at + 1] for at, word in enumerate(argv) if word == "-o"]
        assert "StrictHostKeyChecking=yes" in options and "BatchMode=yes" in options, argv
        assert argv[argv.index("-i") + 1] == str(tmp_path / "id_hop"), argv
        assert any(option.startswith(f"ControlPath={control}/") for option in options), argv
    assert f"forward {alpha.address}:22" in _outcomes(pve), _outcomes(pve)
    assert "ran" in _outcomes(alpha), _outcomes(alpha)


@pytest.mark.parametrize(
    ("login", "forward", "said", "hint"),
    [
        # The fault each case catches: a VM read with no hop to read it by, and the certificate's note said beside the
        # hop's line, where the API's certificate is always checked; one whose hop refused it said in the VM's own
        # words, or with the console as its way on; and a VM that closed the hop's connection without a word taken
        # for a stale connection, and one stopped.
        ("refused", "answer", "which could not be used as the hop", ""),
        ("open", "prohibited", "refused to forward to", "allow forwarding to the VMs in the host's sshd"),
        ("open", "wordless", "took the connection and closed it without a word", "check alpha in Proxmox's console"),
    ],
    ids=["login-refused", "forward-prohibited", "closed-without-a-word"],
)
def test_a_hop_that_refuses_is_said_in_its_own_words_and_no_vm_is_reached(
    made, home, tmp_path, short, login, forward, said, hint
):
    pve, machines, second = _through(made, home, tmp_path, short)
    alpha = machines["alpha"]
    hop_modes(pve, login=login, forward=forward)
    report = _report(_status(second, short, pve, alpha))
    unread = [it for it in report["attention"] if it["vm"] == "alpha" and it["level"] == "unread"]
    assert unread and all(said in it["text"] for it in unread), report["attention"]
    if hint:
        assert all(it["command"].startswith(hint) for it in unread), unread
    if forward == "prohibited":
        assert not [it for it in unread if "check alpha" in it["command"]], unread
    if login == "refused":
        # The hop's line alone under PROXMOX: the API's certificate is checked, and no note is said of it.
        [line] = [it for it in report["attention"] if it["vm"] == "proxmox"]
        assert line["level"] == "problem" and "could not log in" in line["text"] and "the VMs' hop" in line["text"]
    assert "-O stop" not in _outcomes(pve) and "ran" not in _outcomes(alpha), (_outcomes(pve), _outcomes(alpha))


def test_a_hop_s_login_that_fails_late_is_said_under_proxmox_for_each_vm(made, home, tmp_path, short):
    # The login is made by the first VM that takes the hop, on a thread of the pool, and fails after the fleet was first
    # landed: wherever a VM points at the line said under PROXMOX, PROXMOX holds it.
    pve, machines, second = _through(made, home, tmp_path, short)
    hop_modes(pve, login="refused", slow=2)
    report = _report(_status(second, short, pve, machines["alpha"]))
    assert "(said under PROXMOX)" in _unread(report, "alpha")["text"], report["attention"]
    [line] = [it for it in report["attention"] if it["vm"] == "proxmox" and "could not log in" in it["text"]]
    assert line["text"].startswith(f"ssh could not log in to {LABEL}, the VMs' hop: "), line


def test_a_stale_connection_is_stopped_never_exited_and_the_vm_read_again(made, home, tmp_path, short):
    # alpha answers a forward of its own where the read through the shared connection did not: the connection had
    # gone stale. -O stop lets another run's forwards finish; the next login opens a new one, and alpha is read again.
    pve, machines, second = _through(made, home, tmp_path, short)
    alpha = machines["alpha"]
    says(alpha, CLOSED)
    report = _report(_status(second, short, pve, alpha))
    outcomes = _outcomes(pve)
    stop = outcomes.index("-O stop")
    assert f"forward {alpha.address}:22" in outcomes[3:stop] and outcomes.count("-O stop") == 1, outcomes
    assert outcomes[stop + 1 : stop + 3] == ["-O check", "a master, opened"], outcomes
    assert not [one for one in outcomes if "exit" in one], outcomes
    assert _outcomes(alpha) == ["said", "said"], _outcomes(alpha)
    # Read again, it still did not answer: the hop's words for it, never ssh's bare ones.
    assert _unread(report, "alpha")["text"] == f"not read: it answered a forward through {LABEL}, but not the read"


def test_a_vm_whose_forward_of_its_own_is_refused_hides_no_stale_connection_behind_it(made, home, tmp_path, short):
    # alpha is down (the host's connection to it refused), and asked first by its name; beta answers a forward of its
    # own: the connection was stale, stopped, and both are read again.
    pve, machines, second = _through(made, home, tmp_path, short, ("alpha", "beta"))
    alpha, beta = machines["alpha"], machines["beta"]
    hop_modes(pve, forward="refused", to=alpha.address)
    says(beta, CLOSED)
    report = _report(_status(second, short, pve, alpha, beta, words=("alpha", "beta")))
    outcomes = _outcomes(pve)
    stop = outcomes.index("-O stop")
    # Each forward of its own is a login of its own (unshared), alpha's first by name, then beta's.
    asked = [one for one in outcomes[:stop] if one.endswith(" unshared")]
    assert asked == [f"forward {alpha.address}:22 unshared", f"forward {beta.address}:22 unshared"], outcomes
    assert outcomes[stop + 1 : stop + 3] == ["-O check", "a master, opened"], outcomes
    assert _outcomes(beta) == ["said", "said"], _outcomes(beta)
    assert "did not take the connection: Connection refused" in _unread(report, "alpha")["text"], report["attention"]


def test_vms_that_do_not_answer_get_the_hop_s_words_three_at_most(made, home, tmp_path, short):
    # Every VM's connection refused by the host: a forward of its own for the first three by name, and the fourth
    # said as not having answered through the hop, unasked.
    names = ("alpha", "beta", "delta", "eps")
    pve, machines, second = _through(made, home, tmp_path, short, names)
    hop_modes(pve, forward="refused")
    report = _report(_status(second, short, pve, *machines.values(), words=names))
    outcomes = _outcomes(pve)
    # Each VM's read is one forward through the shared connection; a forward of its own, a login of its own.
    assert sorted(one for one in outcomes if one.startswith("forward") and not one.endswith(" unshared")) == sorted(
        f"forward {made_.address}:22" for made_ in machines.values()
    ), outcomes
    own = [one for one in outcomes if one.endswith(" unshared")]
    assert own == [f"forward {machines[name].address}:22 unshared" for name in names[:3]], outcomes
    for name in names[:3]:
        assert (
            f"{machines[name].address} did not take the connection: Connection refused" in _unread(report, name)["text"]
        )
    assert _unread(report, "eps")["text"] == f"not read: it did not answer through {LABEL}", report["attention"]
    assert "-O stop" not in outcomes


@pytest.mark.parametrize(
    ("words", "said", "hint"),
    [
        # The fault each case catches: a time-out late in the read taken for a stale connection, or said as the VM not
        # answering at its address; and the VM's own sshd's refusal taken for the hop's, the hop asked of it again.
        (
            "Timeout, server {address} not responding.",
            f"not read: through {LABEL}, it did not answer in time: Timeout, server {{address}} not responding.",
            "over a slow link to the Proxmox host",
        ),
        (
            "Received disconnect from UNKNOWN port 65535:2: Too many authentication failures\n"
            "Disconnected from UNKNOWN port 65535",
            "Too many authentication failures",
            "",
        ),
    ],
    ids=["too-late", "its-own-refusal"],
)
def test_a_vm_s_own_words_through_the_hop_are_its_own_and_stop_no_connection(
    made, home, tmp_path, short, words, said, hint
):
    pve, machines, second = _through(made, home, tmp_path, short)
    alpha = machines["alpha"]
    says(alpha, words.format(address=alpha.address))
    report = _report(_status(second, short, pve, alpha))
    item = _unread(report, "alpha")
    assert said.format(address=alpha.address) in item["text"], item
    assert item["command"].startswith(hint), item
    if hint:
        assert "aw status alpha" in item["command"] and alpha.address not in item["command"], item
    # The read's own forward through the shared connection, and nothing asked of the hop after it.
    assert _outcomes(pve) == ["-O check", "a master, opened", "-O check", f"forward {alpha.address}:22"], _outcomes(pve)


@pytest.mark.parametrize(
    "words",
    [("alpha",), ("alpha", "beta")],
    ids=["every-vm-its-own-jump", "beside-a-hop-that-cannot-be-used"],
)
def test_a_vm_given_a_jump_of_its_own_is_read_by_it_whatever_the_hop(made, home, tmp_path, short, words):
    # The fault each case catches: the hop logged in to where no VM needs it; and a VM with a jump of its own left
    # unread for a hop it never takes.
    pve, machines, second = _through(made, home, tmp_path, short, words, set_up=_own(JUMP))
    hop_modes(pve, login="refused")
    report = _report(_status(second, short, pve, *machines.values(), words=words))
    alpha = next(vm for vm in report["vms"] if vm["name"] == "alpha")
    assert alpha["ssh"]["reached"] and "ran" in _outcomes(machines["alpha"]), (alpha["ssh"], report["attention"])
    if words == ("alpha",):
        assert pve.calls() == [] and not [it for it in report["attention"] if it["vm"] == "proxmox"]
    else:
        assert "which could not be used as the hop" in _unread(report, "beta")["text"], report["attention"]
        assert not [one for one in _outcomes(pve) if one.startswith("forward")], _outcomes(pve)


def test_a_vm_whose_own_jump_fails_is_said_as_reached_by_it(made, home, tmp_path, short):
    # Live, a jump given for another command took every VM past the hop, and each line read as the VM's own failure:
    # the line says whose route it was, and where such a jump comes from.
    pve, machines, second = _through(made, home, tmp_path, short, set_up=_own(JUMP))
    alpha = machines["alpha"]
    says(alpha, CLOSED)
    item = _unread(_report(_status(second, short, pve, alpha)), "alpha")
    assert (
        item["text"]
        == f"not read: SSH to {alpha.address} by a jump of its own, ProxyJump jump.invalid, failed: {CLOSED}"
    )
    assert item["command"].startswith("a jump in vm_ssh_options is its route, never the hop"), item
    assert pve.calls() == []


def test_under_direct_a_vm_not_reached_names_the_route_through_the_host(made, home, tmp_path, short):
    # Live, under direct from a network without the VMs', status said only to check the console: where a Proxmox host
    # is there to go through, it names vm_ssh_route: host.
    pve, machines, second = _through(made, home, tmp_path, short)
    alpha = machines["alpha"]
    says(alpha, f"ssh: connect to host {alpha.address} port 22: Operation timed out")
    first = (ssh_stand_in(short / "ssh", [pve, alpha]),)
    words = ("alpha", *ROUTED[:-1], "vm_ssh_route=direct")
    item = _unread(_report(run_aw("status", *words, home=second, first_on_path=first, timeout=180)), "alpha")
    assert item["text"] == f"not read: it did not answer SSH at {alpha.address}", item
    assert item["command"].endswith(
        "Where this machine reaches the Proxmox host but not its VMs' network, vm_ssh_route: host carries every"
        " connection through the host."
    ), item
    assert pve.calls() == []


def test_a_line_ssh_refuses_is_never_started_and_says_what_ssh_said(made, home, tmp_path, short):
    # An option ssh cannot read: asked of ssh first (ssh -G, nothing dialled), the line is never started.
    pve, machines, second = _through(made, home, tmp_path, short, set_up=_own({"ServerAliveInterval": "never"}))
    alpha = machines["alpha"]
    item = _unread(_report(_status(second, short, pve, alpha)), "alpha")
    assert "its ssh would not go where the route says: ssh refused its options: " in item["text"], item
    assert alpha.calls() == [] and not [one for one in _outcomes(pve) if one.startswith("forward")], _outcomes(pve)


def test_a_jump_account_that_is_more_than_an_account_is_refused_by_its_file(made, home, tmp_path, short):
    # host.yml's jump is one account on the host: one with a host too is the file's to refuse, before the hop or a VM
    # is asked anything.
    def jump() -> None:
        path = hosts.Layout(paths.home(REPO)).hosts_dir / HOST / hosts.HOST_FILE
        kept = yaml.safe_load(path.read_text())
        path.write_text(yaml.safe_dump({**kept, "jump": "forwarder@other"}))

    pve, machines, second = _through(made, home, tmp_path, short, set_up=jump)
    ran = _status(second, short, pve, machines["alpha"])
    assert (
        f"{hosts.HOST_FILE} line " in ran.stderr
        and "jump takes an account on the host, alone: no @ and no host" in ran.stderr
    )
    assert ran.stdout == "" and ran.returncode != 0, ran
    assert pve.calls() == [] and machines["alpha"].calls() == [], ran


# aw status's handler in a Python of its own, from the home given, each ssh it starts - the route's, the hop's and
# each probe's - noted with the thread it was started on (argv[2]).
THREADS_OF_STARTS = r"""
import sys, threading
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
from claude_vm import route
from claude_vm.cli import status
from claude_vm.status import reach

record = sys.argv[2]
real_started, real_attempt = route._started, reach._attempt


def noted(kind):
    with open(record, "a") as written:
        written.write(f"{kind} {'main' if threading.current_thread() is threading.main_thread() else 'pool'}\n")


def started(argv, **popen):
    noted("route")
    return real_started(argv, **popen)


def attempt(argv, stdin, early):
    noted("reach")
    return real_attempt(argv, stdin, early)


route._started, reach._attempt = started, attempt
run = SimpleNamespace(set=("vm_ssh_route=host",))
sys.exit(status.main(run, names=["alpha"], only="sign-ins,system", json=True))
"""


def test_no_ssh_of_a_status_run_is_started_on_the_main_thread(made, home, tmp_path, short):
    # Through the host, with a stale connection: every road a status run's ssh takes - the hop's login, each VM's line
    # asked of its ssh, the probes, a forward of its own, the stop, the login again - is off the main thread, which
    # takes a Ctrl-C.
    pve, machines, second = _through(made, home, tmp_path, short)
    alpha = machines["alpha"]
    says(alpha, CLOSED)
    record = tmp_path / "starts"
    env = environment(second, first_on_path=(ssh_stand_in(short / "ssh", [pve, alpha]),))
    done = subprocess.run(
        [sys.executable, "-I", "-c", THREADS_OF_STARTS, str(REPO / "lib"), str(record)],
        cwd=second,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert done.returncode in (0, 1, 2), done.stderr[-2000:]
    assert "-O stop" in _outcomes(pve) and _outcomes(alpha) == ["said", "said"], (_outcomes(pve), done.stderr[-2000:])
    assert sorted(set(record.read_text().splitlines())) == ["reach pool", "route pool"], record.read_text()


@pytest.mark.parametrize(
    "words",
    [("--only", "vms"), ("gamma", "--only", "sign-ins")],
    ids=["the-api-sections-alone", "no-vm-running"],
)
def test_a_run_with_no_vm_to_read_over_ssh_makes_no_login_and_checks_no_hop(made, home, tmp_path, short, words):
    # Only the API's sections, or gamma, stopped, alone: nothing to read over ssh, so neither the hop nor a VM is asked.
    pve, machines, second = _through(made, home, tmp_path, short)
    alpha = machines["alpha"]
    first = (ssh_stand_in(short / "ssh", [pve, alpha]),)
    ran = run_aw("status", *words, "--json", "--set", "vm_ssh_route=host", home=second, first_on_path=first)
    _report(ran)
    assert pve.calls() == [] and alpha.calls() == []
