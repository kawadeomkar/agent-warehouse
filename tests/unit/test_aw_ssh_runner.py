"""The SSH runner (lib/claude_vm/ssh/runner.py; docs/architecture/engine/6-ssh.md §16.6).

Every child here is a stand-in ssh, first on the test's own PATH by engine_guard.first_on_path, that records the words,
the environment and the standard input it was given in the test's own directory, and then does what the command it was
asked to run says: prints lines, prints one with no end or past the bound, says nothing, never ends, exits 255 as an
unreachable machine does, as a command that printed first and died does, or with nothing said once it printed, as a
connection lost in a sleep and an ssh at its SIGTERM end, holds its standard input open for a line,
or, for a forward, plays the far end: with a command, cat, it reads its standard input to its end and ends, as ssh ends
with the command on the machine, and with none (-N) it never ends; a forward's far end is held on a stand-in machine
too (aw_machine), where its cat runs as a machine's own command. This machine's real ssh is run by its path for ssh -G
with no configuration (or one of the test's own), which dials nothing, to show the values the built options hold. The
rules with a test of their own: in the new subpackages a child named ssh is started only in ssh/ (and route.py, today's,
outside them); no option is made of a value a machine supplied but its address; accept-new is written in ssh/ only for
a first use and the Proxmox host; and no ssh of the runner's carries a ControlMaster but no.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import copy
import dataclasses
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import aw_machine
import harness
import pytest
import test_aw_trials
from aw_kit import searched_for
from harness import REPO, repo_files
from test_aw_packages import NEW
from test_processes import _by_argv, _until

from claude_vm import checks, route
from claude_vm.fleet import paths
from claude_vm.guest import remote
from claude_vm.guest.layer2 import claude_install, claude_settings, clones, github, tailscale
from claude_vm.runs import children
from claude_vm.runs import job as jobs
from claude_vm.schema import printer
from claude_vm.secret import Secret
from claude_vm.ssh import runner

RUNNER = REPO / "lib" / "claude_vm" / "ssh" / "runner.py"
IDENTITY = "agent-warehouse-0f0e0d0c-0b0a-4908-8706-050403020100"
ADDRESS = "192.0.2.9"
# The shared control directory: short, as a socket's path must be, and never made - no stand-in opens a socket.
CONTROL = Path("/aw-test/cp")
CANARY = "unit-test-aw-ssh-runner-secret"
# Bounds a stand-in passes in a moment, each kind on its own: a line, the whole and what it says; the time to say
# anything; the time to end.
BYTES = runner.Limits(line=64, most=256, seconds=30, silent=30, said=64)
SILENCE = runner.Limits(seconds=30, silent=1)
DEADLINE = runner.Limits(seconds=30, silent=None)
# The leader's state as the second signal goes (_state): exited and not yet reaped, but where asyncio's child watcher
# reaps on a thread of its own (children.reaps_in_a_thread), where _caught does not look and the signal always goes
# after the reap under the fallback's checks (§16.6). One state per system, never either: a look that found nothing
# would pass.
SECOND = "reaped" if children.reaps_in_a_thread(sys.platform, sys.version_info[:3]) else "exited"
# A forward's deadline on a stand-in machine, and the time within which nothing of it is left: well within the deadline,
# so that a far end that waits for its deadline is told from one that ends with its run.
FAR = 60
LEFT = 10

# The stand-in ssh: what it was given, a call a line in calls.jsonl beside it; its standard input in stdin.bin where it
# reads one; then what the command (the word after the address) asks.
STAND_IN = r"""
import json, os, shlex, signal, stat, subprocess, sys, time

here = os.path.dirname(os.path.abspath(__file__))
argv = sys.argv[1:]
piped = stat.S_ISFIFO(os.fstat(0).st_mode)
with open(os.path.join(here, "calls.jsonl"), "a") as out:
    call = {"argv": argv, "env": dict(os.environ), "pid": os.getpid(), "group": os.getpgrp(), "piped": piped}
    out.write(json.dumps(call) + "\n")
after = argv[argv.index("--") + 2:]
command = shlex.split(after[0]) if after else ["forward"]
lingering = []


def bound_reached(*_):
    # ssh ends its ProxyCommand as it exits.
    for child in lingering:
        child.kill()
    os._exit(124)


if command[0] == "timeout":
    # The far end's bound: once its seconds are up the far end's command ends, and ssh with it, passing on timeout's
    # 124, whatever this computer did meanwhile.
    signal.signal(signal.SIGALRM, bound_reached)
    signal.alarm(int(command[1]))
    command = command[2:]
what, rest = command[0], command[1:]


def say(*lines):
    for line in lines:
        sys.stdout.write(line + "\n")
    sys.stdout.flush()


def linger(marker):
    # A grandchild in the stand-in's own group, as ssh's ProxyCommand is: a kill of the group ends it too. The far end
    # of a command with one is slow to say that its bound was reached: both bounds are the same seconds, and a test
    # process that a busy machine ran late would find the ssh ended by the far one, never by its own.
    lingering.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)", marker]))
    left = signal.alarm(0)
    if left:
        signal.alarm(4 * left + 5)


def record(data):
    with open(os.path.join(here, "stdin.bin"), "ab") as out:
        out.write(data)


if what == "say":
    record(sys.stdin.buffer.read())
    say(*rest)
elif what == "exit":
    sys.stderr.write(rest[1] + "\n")
    sys.exit(int(rest[0]))
elif what == "unreachable":
    sys.stderr.write("ssh: connect to host 192.0.2.9 port 22: Connection refused\n")
    sys.exit(255)
elif what == "ran255":
    # A command that printed and then ended without a status ssh could pass on: its own 255, or a signal.
    say(*rest)
    sys.stderr.write("it died\n")
    sys.exit(255)
elif what == "lost":
    # A command that printed, then a connection lost with nothing said, as across a sleep (X61's night leg).
    say(*rest)
    sys.exit(255)
elif what == "termed":
    # ssh at the SIGTERM a held child's end() sends: 255, saying nothing at LogLevel=ERROR.
    signal.signal(signal.SIGTERM, lambda *_: os._exit(255))
    say(*rest)
    time.sleep(300)
elif what == "noend":
    sys.stdout.write("partial")
elif what == "flood":
    say("x" * int(rest[0]))
elif what == "much":
    say(*["y" * 40] * int(rest[0]))
elif what == "noisy":
    sys.stderr.write("e" * 100000)
    say("done")
elif what == "escape":
    sys.stderr.write("\x1b]52;c;ZXZpbA==\x07\x1b[31mwarning\x1b[0m: refused\n")
    say("\x1b]0;a title\x07plain line")
elif what == "quiet":
    linger(rest[0])
    time.sleep(300)
elif what == "hang":
    linger(rest[0])
    say("first")
    time.sleep(300)
elif what == "held":
    say("one", "two", "three")
    record(sys.stdin.buffer.readline())
    say("got it")
elif what == "wait":
    linger(rest[0])
    say("ready")
    time.sleep(300)
elif what == "spill":
    linger(rest[0])
    say("z" * int(rest[1]))
    time.sleep(300)
elif what == "still":
    # A command that neither reads nor writes, named by the mark in its own words, and nothing under it.
    time.sleep(300)
elif what == "forward":
    # ssh -N: nothing runs at the far end, and the connection lives until something here ends it.
    linger(os.environ.get("AW_FORWARD_MARK", "no-mark"))
    time.sleep(300)
elif what == "cat":
    # The far end's command: ssh ends when it does, at its input's end, and what it read is recorded in stdin.bin; it
    # names the forward's mark until then.
    mark = os.environ.get("AW_FORWARD_MARK", "no-mark")
    read = "import sys; data = sys.stdin.buffer.read(); open(sys.argv[1], 'ab').write(data)"
    os.execv(sys.executable, [sys.executable, "-c", read, os.path.join(here, "stdin.bin"), mark])
"""


@pytest.fixture
def stand_in(engine_guard, tmp_path) -> Path:
    """The stand-in ssh's folder, first on this test's own PATH."""
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "ssh.py").write_text(STAND_IN)
    harness._executable(folder / "ssh", f'#!/bin/sh\nexec "{sys.executable}" -I "{folder / "ssh.py"}" "$@"\n')
    engine_guard.first_on_path(folder)
    return folder


@pytest.fixture
def made(home: Path) -> Iterator[jobs.Job]:
    """A job of this process's own, as the run that starts the children has; dropped after the test."""
    job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True
    )
    yield job
    jobs.drop(job)


def _calls(folder: Path) -> list[dict]:
    log = folder / "calls.jsonl"
    return harness._json_lines(log)


def _machine(tmp_path: Path, **over) -> runner.Target:
    """A machine's Target, marked as the route marks one (_marked): routed_as among over gives another mark."""
    routed_as = over.pop("routed_as", None)
    made = runner.machine(IDENTITY, ADDRESS, "dev", CONTROL, **{"known_hosts": tmp_path / "known_hosts", **over})
    return _marked(made, routed_as)


def _marked(target: runner.Target, routed_as: str | None = None) -> runner.Target:
    """target marked as connections.target_for marks one, which a test of the runner reaches without a route: through
    the hop where it has one, else straight at its address; routed_as gives another mark, "" none. A mark is given
    with what it was decided from (runner.decided_from), as target_for gives it."""
    mark = ("hop" if target.hop is not None else "direct") if routed_as is None else routed_as
    if not mark:
        return target
    return dataclasses.replace(target, routed_as=mark, routed_from=runner.decided_from(target))


def _run(job, target, command, stdin=None, limits=runner.LIMITS, started=None) -> runner.Result:
    return asyncio.run(runner.run(job, target, command, stdin, limits, dict(os.environ), started))


def _ample(made, target) -> runner.Limits:
    """A deadline, and no other bound, that a command starts its child and prints well within on this machine as busy as
    it is now: ten times what a call that prints and ends takes here, a second at least, DEADLINE's at most."""
    began = time.monotonic()
    assert isinstance(_run(made, target, ["say", "now"]), runner.Done)
    return dataclasses.replace(DEADLINE, seconds=min(DEADLINE.seconds, max(1, 10 * (time.monotonic() - began))))


def _marker() -> str:
    return f"aw-ssh-runner-{uuid.uuid4().hex}"


def _gone(marker: str, within: float = 20) -> None:
    """Every process marked marker ended within seconds; else the failure lists each one left as ps prints it, with its
    parent, group, state and time running, which tell a process that ends late from one left for good."""
    deadline = time.monotonic() + within
    while _by_argv(marker):
        if time.monotonic() > deadline:
            table = subprocess.run(
                ["ps", "-axwwo", "pid=,ppid=,pgid=,stat=,etime=,command="], capture_output=True, text=True
            ).stdout
            left = "\n".join(line.strip() for line in table.splitlines() if marker in line)
            pytest.fail(
                f"not within {within} s: every process marked {marker} ended; left (pid ppid pgid stat etime"
                f" command):\n{left}"
            )
        time.sleep(0.1)


def _alpha(tmp_path: Path, engine_guard) -> aw_machine.Machine:
    """A stand-in machine alpha, its key filed, and the stand-in ssh for it first on this test's PATH."""
    root = tmp_path / "machines"
    made = aw_machine.machine(root, "alpha")
    aw_machine.filed(made)
    engine_guard.first_on_path(aw_machine.ssh_stand_in(root, [made]))
    return made


def _far_end_ran(made: aw_machine.Machine) -> bool:
    """Whether the stand-in ssh took a forward to made and started its far end's command there."""
    return any(call["outcome"] == "forward, never opened" for call in made.calls())


def _group_left(group: int) -> bool:
    """Whether a process of the group is left: the forward's ssh here, its group's leader."""
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _left(group: int, made: aw_machine.Machine) -> bool:
    """Whether anything of a forward is left: its ssh here, or its far end's command on the stand-in machine made, which
    runs in a session of its own, as sshd runs one, found by the pid the stand-in recorded (aw_machine.left)."""
    return _group_left(group) or aw_machine.left(made) != []


def _state(pid: int) -> str:
    """What is of the child pid: running, exited and not yet reaped (its pid no new process's), or reaped."""
    try:
        exited = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except ChildProcessError:
        return "reaped"
    return "running" if exited is None else "exited"


def _system(platform: str, version: tuple[int, ...]):
    """A stand-in for the runner's sys, as _caught reads it to decide whether it looks (§16.6)."""
    return dataclasses.make_dataclass("System", ["platform", "version_info"])(platform, version)


def _missing_the_first(monkeypatch, leaders: list[int]) -> tuple[list[int], list[tuple[int, str]]]:
    """os.killpg made to signal the leader alone the first time it is sent to the group of one of leaders, as macOS's
    can miss a child forked while it goes out; every other call as it is. The groups it missed so, and every signal
    but 0 sent to one of those groups, in order, each with its leader's _state as it went. The look for the leader's
    exit, which ends as it finds it, is given the time a busy machine may take to end it."""
    real, missed, sent = os.killpg, [], []
    monkeypatch.setattr(runner, "UNREAPED_GRACE", 20)

    def killpg(group: int, signum: int) -> None:
        if group in leaders and signum:
            sent.append((signum, _state(group)))
        if group in leaders and group not in missed:
            missed.append(group)
            os.kill(group, signum)
        else:
            real(group, signum)

    monkeypatch.setattr(os, "killpg", killpg)
    return missed, sent


def _grandchild(marker: str, leaders: list[int]) -> None:
    """Waited for until a process marked marker but the stand-in that leaders names has started."""
    _until(lambda: bool(leaders) and bool(set(_by_argv(marker)) - set(leaders)), "the stand-in's grandchild started")


def _hop(address: str = ADDRESS) -> runner.Hop:
    settled = route.hop_settings(user="root", host="198.51.100.4", control_dir=str(CONTROL))
    return runner.Hop(" ".join(route.hop_argv(settled, address, "accept-new")), os.path.basename(settled["socket"]))


def _real_ssh() -> str:
    found = shutil.which("ssh", path=os.defpath)
    if found is None:
        pytest.skip("this machine has no ssh to ask ssh -G of")
    return found


def _shown(words: list[str], config: Path | None = None) -> dict[str, list[str]]:
    """What this machine's own ssh says the options words hold for the address after --: ssh -G -F /dev/null, which
    reads no configuration file and dials nothing, or -F config, a file of the test's own, as a person's own would be
    read. Each key lower case, with its values as ssh prints them, a flag's true and false read as yes and no."""
    shown = subprocess.run(
        [_real_ssh(), "-G", "-F", str(config or "/dev/null"), *words],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        env=dict(os.environ),
        check=True,
    ).stdout
    found: dict[str, list[str]] = {}
    for line in shown.splitlines():
        key, _, value = line.partition(" ")
        found.setdefault(key, []).append({"true": "yes", "false": "no"}.get(value, value))
    return found


# ---------------------------------------------------------------- the command line ----


def test_the_trials_rig_gives_ssh_the_options_the_product_gives_a_machine_s(tmp_path) -> None:
    # test_aw_trials.py's Sshd.words against options for a machine's Target with the same identity, file and key: the
    # rig's own words (no configuration file, its key alone, no password, the port and the account) aside, they are
    # one, so that the trials, which no gate runs, try what the product runs (review 133, item 3; review 139).
    rig = test_aw_trials.Sshd(None, 2222, tmp_path, "dev", IDENTITY, tmp_path / "known_hosts")
    target = _machine(tmp_path, identity_file=tmp_path / "user")
    own = {"IdentitiesOnly=yes", "PasswordAuthentication=no"}
    for forward in (False, True):
        words = rig.words(forward)
        assert words[:3] == [str(test_aw_trials.SSH), "-F", "/dev/null"], words
        assert words[-4:] == ["-p", "2222", "-l", "dev"], words
        options = [pair for pair in zip(words[3:-4:2], words[4:-4:2], strict=True) if pair[1] not in own]
        product = runner.options(target, forward)
        product = [
            ("-o", "ControlPath=none") if value.startswith("ControlPath=") else (flag, value)
            for flag, value in zip(product[::2], product[1::2], strict=True)
        ]
        assert options == product, (forward, options, product)


def test_the_identity_file_then_the_hop_then_the_person_s_options_follow_the_product_s(tmp_path) -> None:
    hop = _hop()
    target = _machine(
        tmp_path,
        identity_file=tmp_path / "id ed25519",
        hop=hop,
        given={"Compression": "yes", "ServerAliveInterval": "60"},
    )
    shown = _shown(runner.argv(target, ["true"])[1:-1])
    name = checks.vm_control_name(IDENTITY, ADDRESS, hop.name)
    assert {key: shown.get(key) for key in EXPECTED} == {
        **EXPECTED,
        "userknownhostsfile": [str(tmp_path / "known_hosts")],
        "identityfile": [str(tmp_path / "id ed25519")],
        "controlpath": [f"{CONTROL}/{name}-dev-22"],
    }
    assert (shown["proxycommand"], shown["compression"]) == ([hop.proxy_command], ["yes"])


def test_the_default_limits_are_today_s() -> None:
    # status/reach.py's, which the runner keeps a copy of.
    from claude_vm.status import reach

    assert (runner.LINE_BYTES, runner.SECONDS, runner.CONNECT_SECONDS, runner.START_SECONDS) == (
        reach.LINE_BYTES,
        reach.SECONDS,
        reach.CONNECT_SECONDS,
        reach.START_SECONDS,
    )
    line, seconds, silent = reach.LINE_BYTES, reach.SECONDS, reach.START_SECONDS
    assert runner.LIMITS == runner.Limits(line=line, most=4 * line, seconds=seconds, silent=silent, said=1 << 16)
    options = runner.options(_marked(runner.machine(IDENTITY, ADDRESS, "dev", CONTROL)))
    assert f"ConnectTimeout={reach.CONNECT_SECONDS}" in options


def test_this_machine_s_ssh_shows_the_values_the_options_hold(tmp_path) -> None:
    target = _machine(tmp_path, port=2222, identity_file=tmp_path / "key")
    shown = _shown(runner.argv(target, ["true"])[1:-1])
    name = checks.vm_control_name(IDENTITY, ADDRESS)
    assert {key: shown.get(key) for key in EXPECTED} == {
        **EXPECTED,
        "userknownhostsfile": [str(tmp_path / "known_hosts")],
        "identityfile": [str(tmp_path / "key")],
        "controlpath": [f"{CONTROL}/{name}-dev-2222"],
        "port": ["2222"],
    }


EXPECTED = {
    "user": ["dev"],
    "hostname": [ADDRESS],
    "port": ["22"],
    "hostkeyalias": [IDENTITY],
    "userknownhostsfile": None,
    "checkhostip": ["no"],
    "updatehostkeys": ["no"],
    "forwardagent": ["no"],
    "controlpath": None,
    "controlmaster": ["no"],
    "batchmode": ["yes"],
    "forwardx11": ["no"],
    "permitlocalcommand": ["no"],
    "stricthostkeychecking": ["yes"],
    "connecttimeout": ["10"],
    "serveraliveinterval": ["15"],
    "serveralivecountmax": ["3"],
    "preferredauthentications": ["publickey"],
    "clearallforwardings": ["yes"],
    "requesttty": ["no"],
    "loglevel": ["ERROR"],
    "identityfile": None,
}


def test_the_person_s_options_change_what_the_product_leaves_and_nothing_it_pins(tmp_path) -> None:
    given = {
        "Compression": "yes",
        "ProxyJump": "jumper@jump.example.test",
        "ServerAliveInterval": "60",
        "ConnectTimeout": "3",
        "LogLevel": "DEBUG3",
        "RequestTTY": "force",
        "StrictHostKeyChecking": "yes",
        "IdentitiesOnly": "yes",
    }
    shown = _shown(runner.argv(_machine(tmp_path, given=given), ["true"])[1:-1])
    # The person's, where the product sets nothing.
    assert (shown["compression"], shown["proxyjump"], shown["identitiesonly"]) == (
        ["yes"],
        ["jumper@jump.example.test"],
        ["yes"],
    )
    # The product's, where it pins one: ssh keeps the first value it is given.
    assert (shown["serveraliveinterval"], shown["connecttimeout"], shown["loglevel"], shown["requesttty"]) == (
        ["15"],
        ["10"],
        ["ERROR"],
        ["no"],
    )
    assert (shown["batchmode"], shown["stricthostkeychecking"], shown["hostkeyalias"]) == (["yes"], ["yes"], [IDENTITY])


# Values a keyword of ssh's may take, each tried until ssh takes one that is not what it shows with no option.
TRIED = ("yes", "no", "none", "auto", "2200", "/aw-test/other", "other", "1")


def test_no_keyword_ssh_reads_moves_a_pin_of_the_product_s_as_a_person_s_option(tmp_path) -> None:
    """Every keyword this machine's own ssh shows (ssh -G, its keyword table), given in vm_ssh_options with a value ssh
    takes for it: refused, or every option the product gives a machine's connection shows as it did without it - a
    keyword ssh adds to its table among them. A value ssh takes for no keyword's but its own is no pin moved."""
    target = _machine(tmp_path, identity_file=tmp_path / "key")
    product = runner.options(target)
    pins = {word.partition("=")[0].lower() for flag, word in zip(product, product[1:], strict=False) if flag == "-o"}
    pinned, plain = _shown(runner.argv(target, ["true"])[1:-1]), _shown([ADDRESS])
    tried = 0
    for keyword in sorted(plain):
        for value in TRIED:
            shown = subprocess.run(
                [_real_ssh(), "-G", "-F", "/dev/null", "-o", f"{keyword}={value}", ADDRESS],
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                env=dict(os.environ),
            )
            if shown.returncode == 0 and f"{keyword} {plain[keyword][0]}" not in shown.stdout.splitlines():
                break
        else:
            continue
        try:
            given = _machine(tmp_path, identity_file=tmp_path / "key", given={keyword: value})
        except runner.Refused:
            continue
        tried += 1
        moved = _shown(runner.argv(given, ["true"])[1:-1])
        assert {pin: moved.get(pin) for pin in pins} == {pin: pinned.get(pin) for pin in pins}, (keyword, value)
    assert tried > len(plain) // 2, tried


@pytest.mark.parametrize(
    "given",
    [
        {"HostKeyAlias": "other"},
        {"userknownhostsfile": "/dev/null"},
        {"CheckHostIP": "yes"},
        {"UpdateHostKeys": "yes"},
        {"BatchMode": "no"},
        {"ControlPath": "/tmp/mine"},
        {"CONTROLMASTER": "auto"},
        {"ForwardAgent": "yes"},
        {"IdentityFile": "~/.ssh/other"},
        {"IdentityFile2": "~/.ssh/other"},
        {"identityfile2": "~/.ssh/other"},
        {"GlobalKnownHostsFile": "~/.ssh/other_known_hosts"},
        {"KnownHostsCommand": "/usr/bin/printf %s"},
        {"HostName": "elsewhere.example.test"},
        {"User": "root"},
        {"Port": "2200"},
    ],
)
def test_an_option_the_product_writes_itself_is_refused_by_its_name(tmp_path, given) -> None:
    [(name, _)] = given.items()
    with pytest.raises(runner.Refused, match=rf"vm_ssh_options sets {runner.REFUSED_OPTIONS[name.lower()]}, which"):
        _machine(tmp_path, given=given)


@pytest.mark.parametrize(
    "given",
    [
        {"StdinNull": "yes"},
        {"forkafterauthentication": "yes"},
        {"SessionType": "none"},
        {"RemoteCommand": "id"},
        {"ForwardX11": "yes"},
        {"ForwardX11Trusted": "yes"},
        {"ForwardX11Timeout": "1h"},
        {"PermitLocalCommand": "yes"},
        {"LocalCommand": "touch /tmp/x"},
        {"PKCS11Provider": "/usr/lib/x86_64-linux-gnu/opensc-pkcs11.so"},
        {"SmartcardDevice": "/usr/lib/x86_64-linux-gnu/opensc-pkcs11.so"},
        {"SecurityKeyProvider": "/usr/local/lib/sk-middleware.so"},
    ],
)
def test_an_option_that_undoes_what_every_connection_holds_is_refused_by_its_name(tmp_path, given) -> None:
    # Each would undo a rule of the runner's from vm_ssh_options: StdinNull, and a secret never arrives while the call
    # is Done; ForkAfterAuthentication, and ssh leaves its group; a display, a program or a library of this computer's
    # handed on or run here.
    [(name, _)] = given.items()
    named = runner.UNDOING_OPTIONS[name.lower()]
    with pytest.raises(runner.Refused, match=rf"vm_ssh_options sets {named}, which undoes what every connection holds"):
        _machine(tmp_path, given=given)
    assert set(runner.UNDOING_OPTIONS).isdisjoint(runner.REFUSED_OPTIONS)


# ssh's other names for an option refused, each read by ssh as the option itself (its keyword table): IdentityFile2,
# obsolete, for IdentityFile, and SmartcardDevice for PKCS11Provider.
OTHER_NAMES = {"IdentityFile2": "identityfile", "SmartcardDevice": "pkcs11provider"}


@pytest.mark.parametrize(("name", "read_as"), OTHER_NAMES.items())
def test_ssh_s_other_name_for_a_refused_option_is_refused_by_the_name_given(tmp_path, name, read_as) -> None:
    # A refusal by one name that another name undoes is none: this machine's own ssh shows each read as the option
    # refused, and the runner refuses it by the name it was given.
    value = str(tmp_path / "given")
    shown = subprocess.run(
        [_real_ssh(), "-G", "-F", "/dev/null", "-o", f"{name}={value}", ADDRESS],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        env=dict(os.environ),
    )
    if shown.returncode != 0 or f"{read_as} {value}" not in shown.stdout.splitlines():
        pytest.skip(f"this machine's ssh does not read {name} as {read_as}: {shown.stderr.strip()}")
    refused = {**runner.REFUSED_OPTIONS, **runner.UNDOING_OPTIONS}
    assert read_as in refused and refused[name.lower()] == name
    with pytest.raises(runner.Refused, match=rf"vm_ssh_options sets {name}, which"):
        _machine(tmp_path, given={name: value})


def test_forward_x11_and_local_commands_are_pinned_off_whatever_a_person_s_config_says(tmp_path) -> None:
    config = tmp_path / "config"
    config.write_text("Host *\n  ForwardX11 yes\n  ForwardX11Trusted yes\n  PermitLocalCommand yes\n")
    for name, target in _forms(tmp_path):
        shown = _shown(runner.argv(target, ["true"])[1:-1], config)
        assert (shown["forwardx11"], shown["permitlocalcommand"]) == (["no"], ["no"]), name


def test_a_machine_s_key_is_checked_in_no_global_known_hosts_file_whatever_a_person_s_config_says(tmp_path) -> None:
    """A global known-hosts file a Host * names, the person's or the computer's, would hand the strict check a key the
    product's file does not hold: every machine's line names none, first use included, and the Proxmox host's keeps
    the person's own files, where its key is."""
    config = tmp_path / "config"
    config.write_text(f"Host *\n  GlobalKnownHostsFile {tmp_path / 'global_known_hosts'}\n")
    for name, target in _forms(tmp_path):
        shown = _shown(runner.argv(target, ["true"])[1:-1], config)["globalknownhostsfile"]
        assert shown == ([str(tmp_path / "global_known_hosts")] if target.is_host else ["/dev/null"]), name


@pytest.mark.parametrize(
    ("given", "said"),
    [
        ({"StrictHostKeyChecking": "no"}, "StrictHostKeyChecking to other than yes"),
        ({"StrictHostKeyChecking": "accept-new"}, "StrictHostKeyChecking to other than yes"),
        ({"Compression": "yes\nProxyCommand evil"}, "value for the first option is one line"),
        ({"Compression": ""}, "value for the first option is one line"),
        ({"Proxy Command": "x"}, "a letter, then letters and digits"),
        ({"-oProxyCommand": "x"}, "a letter, then letters and digits"),
        ({"9Compression": "yes"}, "a letter, then letters and digits"),
        ((("Compression", "yes"), ("compression", "no")), "second option names the same option as the first"),
        ({"Compression": 1}, "value for the first option is a number"),
    ],
)
def test_an_option_given_wrongly_is_refused_and_its_value_never_said(tmp_path, given, said) -> None:
    with pytest.raises(runner.Refused, match=re.escape(said)) as refused:
        _machine(tmp_path, given=given)
    assert "evil" not in str(refused.value) and "compression" not in str(refused.value).lower()


def test_a_machine_given_a_jump_of_its_own_takes_no_hop(tmp_path) -> None:
    for jump in ({"ProxyJump": "jump.example.test"}, {"proxycommand": "nc %h %p"}):
        with pytest.raises(runner.Refused, match="a jump of its own"):
            _machine(tmp_path, hop=_hop(), given=jump)
    # ProxyCommand none is no jump.
    assert _machine(tmp_path, hop=_hop(), given={"ProxyCommand": "none"}).hop is not None


def test_a_hop_to_another_address_is_refused(tmp_path) -> None:
    with pytest.raises(runner.Refused, match="another address"):
        _machine(tmp_path, hop=_hop("192.0.2.10"))


def test_a_machine_s_target_carries_the_route_s_mark_and_none_unmarked_is_connected_to(tmp_path) -> None:
    # The mark connections.target_for gives (review 46, G7.md 2): one of three, through the hop only with a hop, and the
    # Proxmox host none. dataclasses.replace carries it, so a hop taken off a Target marked through it is refused as it
    # is made; and no command line is made of a machine's Target the route did not mark.
    with pytest.raises(runner.Refused, match="marked with the route it was given: direct, hop, own"):
        _machine(tmp_path, routed_as="elsewhere")
    with pytest.raises(runner.Refused, match="has lost its hop, and would be dialled from here"):
        _machine(tmp_path, routed_as="hop")
    for mark in ("direct", "own"):
        with pytest.raises(runner.Refused, match="takes no hop through the host"):
            _machine(tmp_path, hop=_hop(), routed_as=mark)
    with pytest.raises(runner.Refused, match="no route's mark"):
        dataclasses.replace(runner.proxmox_host("pve.example.test", "root", CONTROL), routed_as="direct")
    through = _machine(tmp_path, hop=_hop())
    assert dataclasses.replace(through, known_hosts=tmp_path / "elsewhere").routed_as == "hop"
    with pytest.raises(runner.Refused, match="has lost its hop"):
        dataclasses.replace(through, hop=None)
    lines = (
        runner.options,
        runner.ansible_vars,
        lambda target: runner.forward_argv(target, ["127.0.0.1:5000:127.0.0.1:5000"], 60),
    )
    for unmarked in (runner.machine(IDENTITY, ADDRESS, "dev", CONTROL), _machine(tmp_path, routed_as="")):
        for line in lines:
            with pytest.raises(runner.Refused, match="this one is unmarked, so nothing was started"):
                line(unmarked)


def test_a_mark_goes_with_what_the_route_decided_it_from_and_nothing_else(tmp_path) -> None:
    # The mark is bound to the fields the route decided it from (review 56, G29.md 2): routed_from is what decided_from
    # reads, one pair for each of ROUTED_FROM. A Target unmarked, or the Proxmox host's, carries none; a mark given
    # with another's is refused as it is made, and so is one whose fields changed since, by a replace; where a field
    # is changed by other means, every line refuses it. What decides no road - the known-hosts file, a first use, the
    # identity file, the control directory - goes with the mark. The route's own Targets are test_aw_routes.py's.
    at = _machine(tmp_path, given={"ServerAliveInterval": "5"})
    record = (
        ("address", ADDRESS),
        ("account", "dev"),
        ("port", 22),
        ("ssh", "ssh"),
        ("given", (("ServerAliveInterval", "5"),)),
        ("hop", None),
    )
    assert at.routed_from == runner.decided_from(at) == record
    assert tuple(name for name, _ in at.routed_from) == runner.ROUTED_FROM
    unmarked = runner.machine(IDENTITY, ADDRESS, "dev", CONTROL, known_hosts=tmp_path / "known_hosts")
    with pytest.raises(runner.Refused, match="no route marked carries nothing a route decided from"):
        dataclasses.replace(unmarked, routed_from=at.routed_from)
    with pytest.raises(runner.Refused, match="no route's mark"):
        dataclasses.replace(runner.proxmox_host("pve.example.test", "root", CONTROL), routed_from=at.routed_from)
    another = tuple((name, "192.0.2.99" if name == "address" else value) for name, value in at.routed_from)
    with pytest.raises(runner.Refused, match="its address changed since"):
        dataclasses.replace(at, routed_from=another)
    for kept in (None, (), "address", (("address", ADDRESS),)):
        with pytest.raises(runner.Refused, match="address, account, port, ssh program, vm_ssh_options, hop changed"):
            dataclasses.replace(at, routed_from=kept)
    changes = {
        "address": ("192.0.2.99", "address"),
        "account": ("other", "account"),
        "port": (2222, "port"),
        "ssh": ("ssh-other", "ssh program"),
        "given": ((), "vm_ssh_options"),
        "hop": (_hop(), "hop"),
    }
    lines = (
        lambda target: runner.argv(target, ["true"]),
        runner.ansible_vars,
        lambda target: runner.forward_argv(target, ["127.0.0.1:5000:127.0.0.1:5000"], 60),
    )
    for name, (value, said) in changes.items():
        moved = f"its {said} changed since, so the mark is no longer the route's: nothing was started"
        if name != "hop":
            with pytest.raises(runner.Refused, match=moved):
                dataclasses.replace(at, **{name: value})
        changed = dataclasses.replace(at)
        object.__setattr__(changed, name, value)
        for line in lines:
            with pytest.raises(runner.Refused, match=moved if name != "hop" else "has been given a hop: nothing"):
                line(changed)
    # The spellings of a change to the person's options that no scan sees (review 56, G29.md 7): an aliased replace,
    # setattr on a copy, the instance's own dict.
    moved = "its vm_ssh_options changed since"
    rep = dataclasses.replace
    with pytest.raises(runner.Refused, match=moved):
        rep(at, given=())
    copied = copy.copy(at)
    object.__setattr__(copied, "given", ())
    in_dict, updated = dataclasses.replace(at), dataclasses.replace(at)
    vars(in_dict)["given"] = ()
    updated.__dict__.update(given=())
    for changed in (copied, in_dict, updated):
        with pytest.raises(runner.Refused, match=moved):
            runner.argv(changed, ["true"])
    through = _machine(tmp_path, hop=_hop())
    with pytest.raises(runner.Refused, match="its hop changed since"):
        dataclasses.replace(through, hop=runner.Hop(through.hop.proxy_command, "awh-000000000000"))
    for name, value in (
        ("known_hosts", tmp_path / "scratch"),
        ("first_use", True),
        ("identity_file", tmp_path / "id"),
        ("control_dir", tmp_path / "cp"),
    ):
        kept = dataclasses.replace(at, **{name: value})
        assert (kept.routed_as, kept.routed_from) == (at.routed_as, at.routed_from)
        assert runner.argv(kept, ["true"])[-1] == "true"


def test_a_machine_s_target_made_the_host_s_in_place_is_refused_at_every_line(tmp_path) -> None:
    # Review 56b's N1 (G29.md, its last section): options branched on is_host before the mark's check, so a machine's
    # Target whose identity was set to None in place, by any spelling, dialled as the host's by first use, its
    # known-hosts file and its mark skipped. The host's branch now refuses what making a host's Target refuses.
    at = _machine(tmp_path)
    lines = (
        lambda target: runner.argv(target, ["true"]),
        runner.ansible_vars,
        lambda target: runner.forward_argv(target, ["127.0.0.1:5000:127.0.0.1:5000"], 60),
        runner.options,
    )
    for changed in (copy.copy(at), dataclasses.replace(at)):
        object.__setattr__(changed, "identity", None)
        assert changed.is_host
        for line in lines:
            with pytest.raises(runner.Refused, match="the Proxmox host's key is the person's own known-hosts file's"):
                line(changed)
    # The host's own Target is untouched by the check.
    assert "ControlPath=" in " ".join(runner.options(runner.proxmox_host("pve.example.test", "root", CONTROL)))


def test_a_first_use_takes_the_key_into_its_scratch_file_under_the_identity_and_never_by_address(tmp_path) -> None:
    scratch = tmp_path / "scratch" / "known_hosts"
    words = runner.argv(_machine(tmp_path, known_hosts=scratch, first_use=True), ["true"])
    options = words[: words.index("--")]
    assert "StrictHostKeyChecking=accept-new" in options and "StrictHostKeyChecking=yes" not in options
    assert f'UserKnownHostsFile="{scratch}"' in options and f"HostKeyAlias={IDENTITY}" in options
    assert not [word for word in options if ADDRESS in word]
    shown = _shown(words[1:-1])
    assert (shown["stricthostkeychecking"], shown["userknownhostsfile"], shown["hostkeyalias"]) == (
        ["accept-new"],
        [str(scratch)],
        [IDENTITY],
    )
    # A connection of its own: a master of the identity and the address that still lives would carry it, and ssh would
    # write no key. ControlPath=none is no socket at all, which ssh -G leaves unsaid.
    assert [word for word in options if word.startswith("ControlPath=")] == ["ControlPath=none"]
    assert "controlpath" not in shown


@pytest.mark.parametrize("kept", ["~/.ssh/agent-warehouse.known_hosts", "~/.ssh/known_hosts", "~/.ssh/known_hosts2"])
def test_a_first_use_never_writes_the_product_s_file_or_the_person_s(tmp_path, kept) -> None:
    with pytest.raises(runner.Refused, match="scratch file of its own"):
        _machine(tmp_path, known_hosts=Path(kept), first_use=True)


def _forms(tmp_path: Path) -> list[tuple[str, runner.Target]]:
    """Every form of target the runner takes, each kind of option on it: name, target."""
    known = runner.KNOWN_HOSTS
    machines = [
        ("a machine", runner.machine(IDENTITY, ADDRESS, "dev", CONTROL)),
        (
            "with a key",
            runner.machine(IDENTITY, ADDRESS, "dev", CONTROL, identity_file=tmp_path / "k", known_hosts=known),
        ),
        ("through the hop", runner.machine(IDENTITY, ADDRESS, "dev", CONTROL, hop=_hop())),
        ("with options", runner.machine(IDENTITY, ADDRESS, "dev", CONTROL, given={"ProxyJump": "j.example.test"})),
        ("on a port", runner.machine(IDENTITY, ADDRESS, "dev", CONTROL, port=2200, ssh="/usr/bin/ssh")),
        ("a first use", runner.machine(IDENTITY, ADDRESS, "dev", CONTROL, known_hosts=tmp_path / "s", first_use=True)),
    ]
    host = runner.proxmox_host("pve.example.test", "root", CONTROL, identity_file=tmp_path / "k")
    return [*((name, _marked(target)) for name, target in machines), ("the proxmox host", host)]


def test_every_form_carries_batch_mode_a_client_s_control_master_and_its_one_policy(tmp_path) -> None:
    product = f'UserKnownHostsFile="{runner.KNOWN_HOSTS.expanduser()}"'
    for name, target in _forms(tmp_path):
        for words in (
            runner.argv(target, ["true"]),
            runner.forward_argv(target, ["127.0.0.1:5000:127.0.0.1:5000"], 60),
        ):
            options = words[: words.index("--")]
            assert options.count("BatchMode=yes") == 1, name
            # The runner's own: the hop's ssh inside a ProxyCommand is the route's, a master of the hop's own.
            assert [word for word in options if word.startswith("ControlMaster")] == ["ControlMaster=no"], name
            policies = [word for word in options if word.startswith("StrictHostKeyChecking=")]
            known = [word for word in options if word.startswith("UserKnownHostsFile=")]
            if name == "a first use":
                assert (policies, known) == (
                    ["StrictHostKeyChecking=accept-new"],
                    [f'UserKnownHostsFile="{tmp_path / "s"}"'],
                )
            elif name == "the proxmox host":
                # The person's own known_hosts, as ansible.cfg's ssh_args reach the host today; no identity.
                assert (policies, known) == (["StrictHostKeyChecking=accept-new"], [])
                assert not [word for word in options if word.startswith("HostKeyAlias=")]
            else:
                assert (policies, known) == (["StrictHostKeyChecking=yes"], [product]), name
                assert f"HostKeyAlias={IDENTITY}" in options, name


def test_a_forward_s_far_end_is_cat_bounded_by_its_deadline_each_l_its_own_connection_and_its_failure_said(tmp_path):
    """No -N, which leaves a killed run's forward listening here for good, and no sleep, which is left on the machine
    after every end until its deadline (experiment 26): cat on the input the run holds, which ends with the run,
    bounded by timeout for the deadline, rounded up, so that the local end ends it first and the far end where nothing
    here can."""
    specs = ["127.0.0.1:5000:127.0.0.1:5000", "[::1]:5000:127.0.0.1:5000"]
    words = runner.forward_argv(_machine(tmp_path), specs, 59.2)
    options = words[: words.index("--")]
    assert words[0] == "ssh" and "-N" not in words and words[words.index("--") :] == ["--", ADDRESS, "timeout 60 cat"]
    assert options[options.index("-L") :] == ["-L", specs[0], "-L", specs[1], "-l", "dev", "-p", "22"]
    for option in (
        "ExitOnForwardFailure=yes",
        "ControlPath=none",
        "ControlMaster=no",
        "ClearAllForwardings=no",
        "AddressFamily=any",
    ):
        assert option in options, option
    # Each loopback family bound whatever a person's configuration says: one of AddressFamily inet is outranked.
    config = tmp_path / "config"
    config.write_text("Host *\n  AddressFamily inet\n  ClearAllForwardings yes\n")
    shown = _shown(words[1:-1], config)
    assert (shown["exitonforwardfailure"], shown["clearallforwardings"], shown["addressfamily"]) == (
        ["yes"],
        ["no"],
        ["any"],
    )
    # ControlPath=none is no socket at all, which ssh -G leaves unsaid.
    assert "controlpath" not in shown and len(shown["localforward"]) == 2


@pytest.mark.parametrize(
    ("line", "name", "pinned"), [("SessionType none", "sessiontype", "default"), ("StdinNull yes", "stdinnull", "no")]
)
def test_a_forward_runs_its_far_end_on_its_input_whatever_a_person_s_config_says(tmp_path, line, name, pinned) -> None:
    """A person's SessionType none would make the forward -N again, which a closed pipe never ends, and StdinNull yes
    would end it at once: the forward's line pins each ahead of their configuration, which ssh reads after it (review
    196, finding 6). A connection that is no forward refuses them in vm_ssh_options rather than pins them."""
    words = runner.forward_argv(_machine(tmp_path), ["127.0.0.1:5000:127.0.0.1:5000"], 60)
    config = tmp_path / "config"
    config.write_text(f"Host *\n  {line}\n")
    assert _shown(words[1:-1], config)[name] == [pinned]
    assert not [word for word in runner.argv(_machine(tmp_path), ["true"]) if word.lower().startswith(f"{name}=")]


@pytest.mark.parametrize("spec", ["5000", "127.0.0.1:5000:127.0.0.1", "-oProxyCommand=x", "a b:1:c:2", "1:h:2\n"])
def test_a_forward_s_spec_is_one_plain_l_spec(tmp_path, spec) -> None:
    with pytest.raises(runner.Refused, match="a forward's spec"):
        runner.forward_argv(_machine(tmp_path), [spec], 60)


@pytest.mark.parametrize("seconds", [0, -1, float("nan"), float("inf"), True, "60", None, runner.FORWARD_MOST + 1])
def test_a_forward_s_deadline_is_a_number_of_seconds(tmp_path, seconds) -> None:
    with pytest.raises(runner.Refused, match="a forward's deadline is a number of seconds"):
        runner.forward_argv(_machine(tmp_path), ["127.0.0.1:5000:127.0.0.1:5000"], seconds)


def test_the_ansible_child_is_given_the_same_options_in_the_same_order(tmp_path) -> None:
    for name, target in _forms(tmp_path):
        given = runner.ansible_vars(target)
        common = shlex.split(given["ansible_ssh_common_args"])
        words = runner.argv(target, ["true"])
        assert common == runner.options(target) == words[1 : words.index("-l")], name
        assert (
            given["ansible_host"],
            given["ansible_port"],
            given["ansible_user"],
            given["ansible_ssh_executable"],
        ) == (
            target.address,
            target.port,
            target.account,
            target.ssh,
        ), name
        for option in ("StrictHostKeyChecking=", "BatchMode=yes", "ControlPath=", "ControlMaster=no"):
            assert any(word.startswith(option) for word in common), (name, option)


def test_the_proxmox_host_takes_its_account_port_key_and_ssh_from_its_fields(tmp_path, stand_in, made) -> None:
    key = tmp_path / "pve_key"
    target = runner.proxmox_host(
        "pve.example.test", "admin", CONTROL, port=2222, identity_file=key, ssh=str(stand_in / "ssh")
    )
    socket = route.hop_settings(
        ssh=str(stand_in / "ssh"),
        user="admin",
        host="pve.example.test",
        port=2222,
        key=str(key),
        control_dir=str(CONTROL),
    )["socket"]
    words = runner.argv(target, ["hostname", "-s"])
    assert words[0] == str(stand_in / "ssh") and words[-7:] == [
        "-l",
        "admin",
        "-p",
        "2222",
        "--",
        "pve.example.test",
        "hostname -s",
    ]
    assert f'IdentityFile="{key}"' in words and f"ControlPath={socket}" in words
    assert not [word for word in words if word.startswith(("UserKnownHostsFile=", "HostKeyAlias="))]
    # Run: the program the field names is the one that ran.
    result = _run(made, target, ["say", "on the host"])
    assert result == runner.Done(0, ("on the host",), "")
    [call] = _calls(stand_in)
    assert call["argv"] == words[1:-1] + ["timeout 45 say 'on the host'"]


@pytest.mark.parametrize(
    ("over", "said"),
    [
        ({"address": "pve example"}, "not one host name or address"),
        ({"address": "-oProxyCommand=x"}, "not one host name or address"),
        ({"account": "root@pve"}, "not an account name"),
        ({"port": 0}, "a port is a number"),
        ({"identity_file": "/k ey"}, "has a character other than"),
        ({"ssh": "/usr/bin/ssh;id"}, "plain word"),
    ],
)
def test_a_setting_of_the_proxmox_host_s_that_is_not_one_plain_word_is_refused(over, said) -> None:
    given = {"address": "pve.example.test", "account": "root", "port": 22, "identity_file": None, "ssh": "ssh"} | over
    with pytest.raises(runner.Refused, match=said):
        runner.proxmox_host(given.pop("address"), given.pop("account"), CONTROL, **given)


def test_the_proxmox_host_takes_no_hop_no_options_and_no_scratch_file(tmp_path) -> None:
    for over in ({"hop": _hop()}, {"given": (("Compression", "yes"),)}, {"first_use": True}, {"known_hosts": tmp_path}):
        with pytest.raises(runner.Refused, match="person's own known-hosts file"):
            runner.Target(identity=None, address="pve.example.test", account="root", control_dir=CONTROL, **over)


@pytest.mark.parametrize(
    "address",
    [
        "192.0.2.9\n",
        "192.0.2.9 -oProxyCommand=x",
        "-oProxyCommand=x",
        "2001:db8::9",
        "vm.example.test",
        "192.0.2.256",
        "192.0.2.09",
        "0.0.0.0",
        "127.0.0.1",
        "224.0.0.1",
        "240.0.0.1",
        "255.255.255.255",
        "",
        None,
    ],
)
def test_an_address_that_is_not_one_ipv4_address_is_refused_before_any_child_starts(tmp_path, stand_in, address):
    with pytest.raises(runner.Refused, match="not one IPv4 address a machine is reached at"):
        runner.machine(IDENTITY, address, "dev", CONTROL, known_hosts=tmp_path / "known_hosts")
    assert _calls(stand_in) == []


@pytest.mark.parametrize(
    "identity", [IDENTITY + "\n", IDENTITY.upper(), "agent-warehouse-xyz", "-oProxyCommand=x", "", "pve", 42]
)
def test_an_identity_that_is_not_one_is_refused_before_any_child_starts(tmp_path, stand_in, identity) -> None:
    with pytest.raises(runner.Refused, match="not a machine's identity"):
        runner.machine(identity, ADDRESS, "dev", CONTROL, known_hosts=tmp_path / "known_hosts")
    assert _calls(stand_in) == []


LISTED = "agent-warehouse-machine-pi"


@pytest.mark.parametrize("address", ["192.0.2.50", "pi.example.net", "127.0.0.1"])
def test_a_listed_machine_is_checked_under_its_identity_in_the_product_s_file_never_by_address(
    tmp_path, address
) -> None:
    # Card J3: BatchMode, its port, strict checking in the product's known-hosts file, under HostKeyAlias; an owner's
    # host name is taken, so that their own ~/.ssh/config applies to it, and is never the alias.
    known = tmp_path / "known_hosts"
    target = _marked(runner.machine(LISTED, address, "pi", CONTROL, port=2222, known_hosts=known))
    words = runner.argv(target, ["true"])
    assert words[-7:] == ["-l", "pi", "-p", "2222", "--", address, "true"]
    options = words[: words.index("-l")]
    assert {"BatchMode=yes", "StrictHostKeyChecking=yes", f"HostKeyAlias={LISTED}"} <= set(options), options
    assert f"UserKnownHostsFile={checks.vm_ssh_word(known)}" in options, options
    assert not any(address in word for word in options), options


def test_two_listed_machines_at_one_address_each_take_a_socket_of_their_own(tmp_path) -> None:
    # Review 326's low 7: two names listed at one address, account and port never ride one master, on which no key is
    # checked again.
    known = tmp_path / "known_hosts"
    sockets = [
        next(word for word in runner.options(_marked(made)) if word.startswith("ControlPath="))
        for made in (
            runner.machine(LISTED, "pi.example.net", "pi", CONTROL, known_hosts=known),
            runner.machine("agent-warehouse-machine-nas", "pi.example.net", "pi", CONTROL, known_hosts=known),
        )
    ]
    assert sockets[0] != sockets[1], sockets


@pytest.mark.parametrize("address", ["10.1", "0.0.0.0", "pi..net", "-oProxyCommand=x", "224.0.0.1"])
def test_a_listed_machine_s_address_that_is_none_is_refused_before_any_child_starts(
    tmp_path, stand_in, address
) -> None:
    with pytest.raises(runner.Refused):
        runner.machine(LISTED, address, "pi", CONTROL, known_hosts=tmp_path / "known_hosts")
    assert _calls(stand_in) == []


@pytest.mark.parametrize(
    ("over", "said"),
    [
        ({"account": "-l"}, "not an account name"),
        ({"port": 70000}, "a port is a number"),
        ({"port": True}, "a port is a number"),
        ({"known_hosts": "relative/known_hosts"}, "absolute path"),
        ({"known_hosts": "/a%h/known_hosts"}, "absolute path"),
        ({"identity_file": '/a"b'}, "absolute path"),
        ({"ssh": "-oProxyCommand=x"}, "plain word"),
        ({"ssh": "ssh tool"}, "plain word"),
    ],
)
def test_a_machine_s_other_values_are_held_before_any_child_starts(tmp_path, over, said) -> None:
    given = {"known_hosts": tmp_path / "known_hosts"} | over
    with pytest.raises(runner.Refused, match=said):
        runner.machine(IDENTITY, ADDRESS, given.pop("account", "dev"), CONTROL, **given)


@pytest.mark.parametrize("control", ["relative/cp", "/a b/cp", "/a%C/cp"])
def test_a_control_directory_that_ssh_could_not_bind_a_socket_in_is_refused(tmp_path, control) -> None:
    with pytest.raises(runner.Refused, match="control directory"):
        runner.machine(IDENTITY, ADDRESS, "dev", control, known_hosts=tmp_path / "known_hosts")


def test_a_machine_whose_socket_s_path_would_be_too_long_connects_alone(tmp_path) -> None:
    # A home long enough that a socket's path there would pass what macOS binds: every connection of the machine logs
    # in alone (ControlPath=none), and it is no refusal; the length is held by what fits and what does not.
    name = checks.vm_control_name(IDENTITY, ADDRESS)
    fits = "/" + "c" * (route.SOCKET_MOST - len(f"/{name}-dev-22") - 1)
    for control, shared in ((fits, True), (fits + "c", False), ("/" + "c" * 70, False)):
        target = _marked(runner.machine(IDENTITY, ADDRESS, "dev", control, known_hosts=tmp_path / "known_hosts"))
        assert target.shared is shared, control
        [socket] = [word for word in runner.options(target) if word.startswith("ControlPath=")]
        assert (socket == "ControlPath=none") is not shared, control
        assert runner.ansible_vars(target)["ansible_ssh_common_args"].count("ControlPath=none") == (not shared)
    assert runner.proxmox_host("pve.example.test", "root", CONTROL).shared


def test_a_target_marked_alone_logs_in_by_itself_where_its_socket_fits(tmp_path) -> None:
    # control --retire's proof (section 16.11): a login of its own, never a master's that still lives; never one that
    # only rides, which a master alone carries.
    target = _marked(runner.machine(IDENTITY, ADDRESS, "dev", CONTROL, known_hosts=tmp_path / "known_hosts"))
    assert target.shared
    for alone, said in ((False, f"ControlPath={CONTROL}/"), (True, "ControlPath=none")):
        options = runner.options(dataclasses.replace(target, alone=alone))
        [socket] = [word for word in options if word.startswith("ControlPath=")]
        assert socket.startswith(said), socket
    with pytest.raises(runner.Refused, match="logs in alone"):
        dataclasses.replace(target, alone=True, rides=True)


def test_the_proxmox_host_from_a_long_home_connects_alone_as_a_machine_does(stand_in, made) -> None:
    # A home so long that the hop's socket would pass what macOS binds: no master can be bound there, and the hop's is
    # opened only where the route through the host is settled, which such a home refuses (connections.LONG_HOP). So
    # root SSH to the host logs in alone (ControlPath=none), as a machine's connections do, and nothing is refused;
    # every line is still a child's, never a master's (ControlMaster=no).
    fits = "/" + "c" * (route.SOCKET_MOST - len("/awh-") - 12 - 1)
    spec = "127.0.0.1:5000:127.0.0.1:5000"
    for control, shared in ((fits, True), (fits + "c", False), ("/" + "c" * 80, False)):
        host = runner.proxmox_host("pve.example.test", "root", control)
        assert host.shared is shared, control
        socket = route.hop_settings(user="root", host="pve.example.test", port=22, control_dir=control, sized=False)
        expected = f"ControlPath={socket['socket']}" if shared else "ControlPath=none"
        for words, path in (
            (runner.argv(host, ["hostname", "-s"]), expected),
            (runner.forward_argv(host, [spec], 60), "ControlPath=none"),
            (shlex.split(runner.ansible_vars(host)["ansible_ssh_common_args"]), expected),
        ):
            assert [word for word in words if word.startswith("ControlPath=")] == [path], control
            assert [word for word in words if word.startswith("ControlMaster=")] == ["ControlMaster=no"], control
    # Run: it reaches the host, alone.
    host = runner.proxmox_host("pve.example.test", "root", "/" + "c" * 80)
    assert _run(made, host, ["say", "on the host"]) == runner.Done(0, ("on the host",), "")
    [call] = _calls(stand_in)
    assert "ControlPath=none" in call["argv"] and call["argv"][-2:] == [
        "pve.example.test",
        "timeout 45 say 'on the host'",
    ]


def test_a_command_that_is_not_a_list_of_words_starts_nothing(tmp_path, stand_in, made) -> None:
    for command in ("echo hi", [], ["echo", "a\0b"], [b"echo"]):
        with pytest.raises(runner.Refused):
            _run(made, _machine(tmp_path), command)
    with pytest.raises(runner.Refused, match="standard input"):
        _run(made, _machine(tmp_path), ["say"], stdin=42)
    assert _calls(stand_in) == []


# ---------------------------------------------------------------- a bounded call ----


def test_a_call_hands_its_input_and_gets_its_lines_with_the_secret_on_standard_input_alone(
    tmp_path, stand_in, made
) -> None:
    seen = []

    def started(process) -> None:
        # Handed asyncio's own process, already entered in the run's registry as an ssh child for the run's end.
        seen.append((process, [child.process for child in children.live(made, children.SSH)]))

    result = _run(
        made,
        _machine(tmp_path),
        ["say", "first line", "second line"],
        stdin=[b"#!helper\n", Secret(CANARY), "\n"],
        started=started,
    )
    assert result == runner.Done(0, ("first line", "second line"), "")
    [call] = _calls(stand_in)
    # The job's marker reached the child, in a process group of its own.
    assert call["env"][children.MARKER] == made.id and call["group"] == call["pid"]
    [(process, registered)] = seen
    assert registered == [process] and children.live(made) == []
    assert isinstance(process, asyncio.subprocess.Process) and process.pid == call["pid"]
    assert (stand_in / "stdin.bin").read_bytes() == f"#!helper\n{CANARY}\n".encode()
    assert searched_for([CANARY], stand_in / "stdin.bin") == [(stand_in / "stdin.bin", CANARY)]
    # In no word and no variable: what ssh was given, and what the call said back.
    assert searched_for([CANARY], stand_in / "calls.jsonl") == []
    assert CANARY not in repr(result)
    assert call["argv"][call["argv"].index("BatchMode=yes") - 1] == "-o"


@pytest.mark.parametrize(("seconds", "said"), [(30, "30"), (2.1, "3"), (0.2, "1")])
def test_a_command_is_bounded_at_its_far_end_by_timeout_for_its_seconds_rounded_up(seconds, said) -> None:
    assert runner.bounded(["printf", "%s\\n", "a b"], seconds) == ["timeout", said, "printf", "%s\\n", "a b"]
    with pytest.raises(runner.Refused):
        runner.bounded("printf a", seconds)


@pytest.mark.parametrize("seconds", [0, -1, float("nan"), float("inf"), True, "60", None])
def test_a_far_end_s_bound_is_a_finite_number_of_seconds(tmp_path, seconds) -> None:
    with pytest.raises(runner.Refused, match="a far end's bound is a number of seconds"):
        runner.bounded(["true"], seconds)
    with pytest.raises(runner.Refused):
        _run(None, _machine(tmp_path), ["true"], limits=dataclasses.replace(runner.LIMITS, seconds=float("inf")))


def test_a_call_s_far_end_is_bounded_by_its_limit_and_a_held_child_s_by_its_deadline(tmp_path, stand_in, made) -> None:
    # Experiment 37: sshd sends a command no signal when the ssh here ends, so the command ends at its own bound there.
    target = _machine(tmp_path)
    assert _run(made, target, ["say", "one"], limits=DEADLINE) == runner.Done(0, ("one",), "")

    async def held(deadline: float | None) -> runner.Result:
        child = await runner.hold(made, target, ["exit", "0", "two"], dict(os.environ), deadline=deadline)
        return await child.result()

    assert asyncio.run(held(28.5)) == runner.Done(0, (), "two")
    assert asyncio.run(held(None)) == runner.Done(0, (), "two")
    ran = [call["argv"][-1] for call in _calls(stand_in)]
    assert ran == ["timeout 30 say one", "timeout 29 exit 0 two", "exit 0 two"]


def test_a_call_s_far_end_ends_by_its_limit_after_its_run_was_killed(tmp_path, stand_in, home) -> None:
    """A run killed outright (SIGKILL) ends nothing it holds, and sshd signals no command: the ssh step's command ends
    at its far end by its own limit, and its ssh with it (experiment 37)."""
    marker, seconds = _marker(), 3
    argv = [
        sys.executable,
        "-I",
        "-c",
        KILLED_CALL,
        str(REPO / "lib"),
        str(paths.jobs_dir(paths.home(REPO))),
        IDENTITY,
        ADDRESS,
        str(CONTROL),
        str(tmp_path / "known_hosts"),
        str(seconds),
    ]
    env = {**os.environ, "AW_STILL_MARK": marker}
    run = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, text=True, preexec_fn=harness._default_signals)
    try:
        _until(lambda: _by_argv(marker) != [], "the call's far end up")
        assert run.pid not in _by_argv(marker)
        run.kill()
        run.wait(timeout=10)
        began = time.monotonic()
        _until(lambda: _by_argv(marker) == [], "the call ended by itself", timeout=seconds + 10)
        assert time.monotonic() - began < seconds + 5
        [call] = _calls(stand_in)
        assert call["argv"][-1] == f"timeout {seconds} still {marker}"
    finally:
        run.kill()
        run.wait(timeout=10)
        for pid in _by_argv(marker):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


def test_a_call_says_how_the_child_ended(tmp_path, stand_in, made) -> None:
    target = _machine(tmp_path)
    assert _run(made, target, ["exit", "3", "it failed"]) == runner.Done(3, (), "it failed")
    assert _run(made, target, ["unreachable"]) == runner.Unreachable(
        "ssh: connect to host 192.0.2.9 port 22: Connection refused", ()
    )
    noisy = _run(made, target, ["noisy"], limits=BYTES)
    assert noisy == runner.Done(0, ("done",), "e" * BYTES.said)


def test_a_255_after_output_keeps_its_lines_and_says_no_more(tmp_path, stand_in, made) -> None:
    # ssh's 255 is also the command's own, or a signal that ended it: what it printed is kept.
    result = _run(made, _machine(tmp_path), ["ran255", "first line", "second line"])
    assert result == runner.Unreachable("it died", ("first line", "second line"))
    # And nothing more: a command that ran and printed nothing reads as a machine never reached, and one that printed
    # may go on after a connection lost, so nothing in it says whether a command ran (§16.6). A caller whose
    # command changes something reads the machine's state again before it tries it again.
    assert [field.name for field in dataclasses.fields(runner.Unreachable)] == ["said", "lines"]
    ran = _run(made, _machine(tmp_path), ["ran255"])
    never = _run(made, _machine(tmp_path), ["unreachable"])
    assert isinstance(ran, runner.Unreachable) and isinstance(never, runner.Unreachable) and ran.lines == never.lines


def test_a_255_with_nothing_said_once_the_command_began_says_the_connection_was_lost(
    tmp_path, stand_in, made, monkeypatch
) -> None:
    """X61's night leg: a step whose far side had printed lost its connection across a sleep, and ssh exited 255 saying
    nothing at LogLevel=ERROR. Lost says so in one sentence, that the command may have run or still run, and the run's
    log by its job's line through the printer, as the program was started; ssh's own words keep their place (ran255),
    and a 255 before the command printed anything is Unreachable with nothing said, a call and a held child alike."""
    target = _machine(tmp_path)
    monkeypatch.setattr(printer, "_program", printer.PROGRAM)
    printer.started_as("./aw")
    sentence = runner.LOST.format(logs=printer.line("logs", {"job": made.id}, refused=True))
    lost = _run(made, target, ["lost", "began"])
    # Every branch of a 255 keeps a Lost as it keeps an Unreachable: it never says the command did not run.
    assert lost == runner.Lost(sentence, ("began",)) and isinstance(lost, runner.Unreachable)
    assert sentence.startswith("the connection to the machine ended once its command had begun, and ssh said nothing")
    assert "it may have run there, or be running still" in sentence and f"(./aw logs {made.id} has what" in sentence
    assert _run(made, target, ["lost"]) == runner.Unreachable("", ())

    async def held() -> runner.Result:
        child = await runner.hold(made, target, ["lost", "began"], dict(os.environ), deadline=60)
        try:
            return await child.result()
        finally:
            await child.end()

    assert asyncio.run(held()) == runner.Lost(sentence, ("began",))


def test_a_held_child_its_caller_ended_is_never_lost(tmp_path, stand_in, made) -> None:
    """ssh exits 255 at the SIGTERM end() sends, saying nothing, after the command printed: the caller's own end, which
    no lost connection explains, stays an Unreachable with nothing said."""

    async def ended() -> runner.Result:
        child = await runner.hold(made, _machine(tmp_path), ["termed", "began"], dict(os.environ), deadline=60)
        async for _ in child.lines():
            break
        await child.end()
        return await child.result()

    assert asyncio.run(ended()) == runner.Unreachable("", ("began",))


def test_a_lost_connection_s_sentence_is_what_each_step_of_layer_2_says_and_a_password_struck_keeps_it_lost() -> None:
    logs = printer.line("logs", {"job": "0123456789abcdef"}, refused=True)
    lost = runner.Lost(runner.LOST.format(logs=logs), ("began",))
    silent, worded = runner.Unreachable("", ()), runner.Unreachable("Connection closed by remote host.", ())
    for failure in (
        claude_install._failure,
        claude_settings._failure,
        clones._failure,
        github._failure,
        tailscale.failure,
    ):
        assert failure(lost) == lost.said, failure
        # A silent 255 may have ended a command that printed nothing yet; ssh's own words keep the step's.
        assert failure(silent) == runner.UNSAID, failure
        assert failure(worded).startswith("the machine was not reached (ssh's exit 255)"), failure
    struck = remote._struck(lost, (Secret(CANARY),), runner.LIMITS.said)
    assert struck == lost and type(struck) is runner.Lost


def test_escape_sequences_in_what_the_machine_said_are_gone(tmp_path, stand_in, made) -> None:
    result = _run(made, _machine(tmp_path), ["escape"])
    assert result == runner.Done(0, ("plain line",), "warning: refused")


@pytest.mark.parametrize(
    ("command", "why"),
    [
        (["noend"], "it sent a line with no end"),
        (["flood", "100"], "it sent a line longer than 64 bytes"),
        (["much", "10"], "it sent more than 256 bytes"),
    ],
)
def test_a_child_that_sends_more_than_it_may_is_cut(tmp_path, stand_in, made, command, why) -> None:
    result = _run(made, _machine(tmp_path), command, limits=BYTES)
    assert isinstance(result, runner.Cut) and (result.why, result.said) == (why, ""), result
    # What came before the line that broke a bound, each line whole.
    assert set(result.lines) <= {"y" * 40} and len(result.lines) <= 6
    assert children.live(made) == []


def test_a_child_that_sends_more_lines_than_it_may_is_cut_where_a_bound_on_lines_is_set(tmp_path, stand_in, made):
    four = dataclasses.replace(BYTES, lines=4)
    result = _run(made, _machine(tmp_path), ["much", "5"], limits=four)
    assert result == runner.Cut("it sent more than 4 lines", ("y" * 40,) * 4, ""), result
    assert children.live(made) == []
    assert _run(made, _machine(tmp_path), ["much", "4"], limits=four) == runner.Done(0, ("y" * 40,) * 4, "")
    # None, the default, bounds them by their bytes alone.
    assert runner.LIMITS.lines is None
    assert isinstance(_run(made, _machine(tmp_path), ["much", "5"], limits=BYTES), runner.Done)
    for wrong in (0, -1, True, 2.5, "4"):
        with pytest.raises(runner.Refused, match=r"\Athe limit lines is a number of lines, 1 or more, or none\Z"):
            runner.Limits(lines=wrong)


def test_a_child_that_says_nothing_is_silent_and_leaves_nothing(tmp_path, stand_in, made) -> None:
    marker = _marker()
    assert _run(made, _machine(tmp_path), ["quiet", marker], limits=SILENCE) == runner.Silent("")
    _gone(marker)
    assert children.live(made) == []


def test_a_child_that_never_ends_times_out_and_leaves_nothing(tmp_path, stand_in, made) -> None:
    marker, target = _marker(), _machine(tmp_path)
    limits = _ample(made, target)
    assert _run(made, target, ["hang", marker], limits=limits) == runner.TimedOut(("first",), "")
    _gone(marker)


def test_a_call_cancelled_by_its_run_leaves_nothing(tmp_path, stand_in, made) -> None:
    """Cancelled once the stand-in is seen, which may be while it forks its grandchild, as a cancel may land while ssh
    forks its ProxyCommand: on macOS that one may miss the group's signal (B34), and the cases named
    ..._signal_missed_... hold what ends it; or before asyncio has connected its pipes (K14d), which the next case
    holds."""
    marker = _marker()

    async def cancelled() -> None:
        call = asyncio.ensure_future(
            runner.run(made, _machine(tmp_path), ["wait", marker], None, runner.LIMITS, dict(os.environ))
        )
        await asyncio.to_thread(_until, lambda: _by_argv(marker) != [], "the stand-in started")
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call

    asyncio.run(cancelled())
    _gone(marker)


def test_a_call_cancelled_while_asyncio_connects_its_ssh_s_pipes_ends_its_group(tmp_path, stand_in, made, monkeypatch):
    """Cancelled once the stand-in has forked its grandchild and before asyncio has connected its pipes, where asyncio
    kills the ssh alone and reaps it, the grandchild left in a group with no leader, as on CI's macOS under 3.13
    (K14d): children.start ends the ssh's group itself, its second signal included, and the cancel comes out."""
    marker, gate = _marker(), {}
    real = asyncio.BaseEventLoop.connect_write_pipe

    async def connecting(self, factory, pipe):
        gate["reached"].set()
        await gate["released"].wait()
        return await real(self, factory, pipe)

    async def cancelled() -> None:
        gate.update(reached=asyncio.Event(), released=asyncio.Event())
        call = asyncio.ensure_future(
            runner.run(made, _machine(tmp_path), ["wait", marker], None, runner.LIMITS, dict(os.environ))
        )
        await gate["reached"].wait()
        await asyncio.to_thread(_until, lambda: len(_by_argv(marker)) == 2, "the stand-in's grandchild started")
        call.cancel()
        gate["released"].set()
        with pytest.raises(asyncio.CancelledError):
            await call

    monkeypatch.setattr(asyncio.BaseEventLoop, "connect_write_pipe", connecting)
    asyncio.run(cancelled())
    _gone(marker)
    assert children.live(made) == []


def test_a_child_the_group_s_signal_missed_ends_once_the_cancelled_call_s_ssh_is_reaped(
    tmp_path, stand_in, made, monkeypatch
) -> None:
    """The first signal to the group reaches its leader alone, as macOS's killpg can miss a child forked while it goes
    out: the group is signalled again at its leader's exit, before its reap (where asyncio's watcher reaps on a thread
    of its own and _caught does not look, always after it under the fallback's checks: SECOND), and the child left in
    it ends."""
    marker, leaders = _marker(), []
    missed, sent = _missing_the_first(monkeypatch, leaders)

    async def cancelled() -> None:
        call = asyncio.ensure_future(
            runner.run(
                made,
                _machine(tmp_path),
                ["wait", marker],
                None,
                runner.LIMITS,
                dict(os.environ),
                lambda process: leaders.append(process.pid),
            )
        )
        await asyncio.to_thread(_grandchild, marker, leaders)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call

    asyncio.run(cancelled())
    assert (missed, sent) == (leaders, [(signal.SIGKILL, "running"), (signal.SIGKILL, SECOND)])
    _gone(marker)


def test_a_child_the_group_s_signal_missed_ends_once_a_held_child_s_end_has_reaped_its_ssh(
    tmp_path, stand_in, made, monkeypatch
) -> None:
    """As above for a held child's end(), its SIGTERM the signal that missed: SIGKILL follows once its ssh is reaped,
    where no process has its pid and the child left still holds the group."""
    marker, leaders = _marker(), []
    missed, sent = _missing_the_first(monkeypatch, leaders)

    async def held() -> int | None:
        child = await runner.hold(
            made, _machine(tmp_path), ["wait", marker], dict(os.environ), lambda process: leaders.append(process.pid)
        )
        await asyncio.to_thread(_grandchild, marker, leaders)
        await child.end()
        return child.process.returncode

    assert asyncio.run(held()) == -signal.SIGTERM
    assert (missed, sent) == (leaders, [(signal.SIGTERM, "running"), (signal.SIGKILL, "reaped")])
    _gone(marker)


def test_a_child_the_group_s_signal_missed_ends_once_a_call_past_its_deadline_has_reaped_its_ssh(
    tmp_path, stand_in, made, monkeypatch
) -> None:
    """As above for a breach: a call past its deadline, its SIGKILL the signal that missed."""
    marker, leaders, target = _marker(), [], _machine(tmp_path)
    limits = _ample(made, target)
    missed, sent = _missing_the_first(monkeypatch, leaders)
    result = _run(made, target, ["hang", marker], limits=limits, started=lambda p: leaders.append(p.pid))
    assert result == runner.TimedOut(("first",), "")
    assert (missed, sent) == (leaders, [(signal.SIGKILL, "running"), (signal.SIGKILL, SECOND)])
    _gone(marker)


def test_a_child_the_group_s_signal_missed_ends_once_a_held_child_s_deadline_has_reaped_its_ssh(
    tmp_path, stand_in, made, monkeypatch
) -> None:
    """As above for a held child's deadline: without the second signal its result() reads until the child that
    missed ends, so it is bounded here."""
    marker, leaders, target = _marker(), [], _machine(tmp_path)
    seconds = _ample(made, target).seconds
    missed, sent = _missing_the_first(monkeypatch, leaders)

    async def held() -> runner.Result:
        child = await runner.hold(
            made, target, ["wait", marker], dict(os.environ), lambda p: leaders.append(p.pid), deadline=seconds
        )
        return await asyncio.wait_for(child.result(), seconds + 20)

    result = asyncio.run(held())
    assert isinstance(result, runner.TimedOut) and result.said == "", result
    assert (missed, sent) == (leaders, [(signal.SIGKILL, "running"), (signal.SIGKILL, SECOND)])
    _gone(marker)


def test_a_child_the_group_s_signal_missed_ends_once_a_held_child_s_cut_has_reaped_its_ssh(
    tmp_path, stand_in, made, monkeypatch
) -> None:
    """As above for a held child's cut, its lines() read to the line past its bound and nothing after."""
    marker, leaders = _marker(), []
    missed, sent = _missing_the_first(monkeypatch, leaders)

    async def held() -> int | None:
        child = await runner.hold(
            made,
            _machine(tmp_path),
            ["spill", marker, "100"],
            dict(os.environ),
            lambda p: leaders.append(p.pid),
            limits=BYTES,
        )
        async for _ in child.lines():
            pass
        return child.process.returncode

    assert asyncio.run(held()) == -signal.SIGKILL
    assert (missed, sent) == (leaders, [(signal.SIGKILL, "running"), (signal.SIGKILL, SECOND)])
    _gone(marker)


@pytest.mark.parametrize(
    ("found", "a_process", "a_member", "events"),
    [
        ("killed", True, True, ["killpg", "wait"]),
        ("exited", False, True, ["wait"]),
        ("reaped", True, True, ["wait"]),
        ("reaped", False, False, ["wait"]),
        ("reaped", False, True, ["wait", "killpg"]),
        ("running", False, True, ["wait", "killpg"]),
        ("no waitid", True, True, ["wait"]),
        ("no waitid", False, True, ["wait", "killpg"]),
    ],
)
def test_a_group_is_signalled_again_before_its_ssh_s_reap_or_after_it_only_where_its_id_is_still_the_call_s(
    monkeypatch, found, a_process, a_member, events
) -> None:
    """On a system where _caught looks, a killed ssh found exited and not yet reaped is a zombie whose pid no new
    process takes: its group is signalled then. Once it is reaped the group's id is a pid: a process that has it took
    it anew, and an empty group's id is free for a new group to take, so the second SIGKILL goes only to a group a
    member of the call's still holds."""
    seen = []

    def kill(pid: int, signum: int) -> None:
        if not a_process:
            raise ProcessLookupError

    def killpg(group: int, signum: int) -> None:
        if signum:
            seen.append("killpg")
        elif not a_member:
            raise ProcessLookupError

    def waitid(idtype: int, pid: int, options: int):
        assert (idtype, pid, options) == (os.P_PID, 4242, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        if found == "reaped":
            raise ChildProcessError
        if found == "running":
            return None
        return dataclasses.make_dataclass("Exited", ["si_code"])(os.CLD_EXITED if found == "exited" else os.CLD_KILLED)

    class Reaped:
        pid, returncode = 4242, None

        async def wait(self) -> int:
            seen.append("wait")
            self.returncode = 0 if found == "exited" else -signal.SIGKILL
            return self.returncode

    monkeypatch.setattr(os, "kill", kill)
    monkeypatch.setattr(os, "killpg", killpg)
    monkeypatch.setattr(runner, "UNREAPED_GRACE", 0.05)
    monkeypatch.setattr(runner, "sys", _system("linux", (3, 14, 0)))
    if found == "no waitid":
        monkeypatch.delattr(os, "waitid")
    else:
        monkeypatch.setattr(os, "waitid", waitid)
    asyncio.run(runner._reaped(Reaped()))
    assert seen == events


@pytest.mark.parametrize(
    ("platform", "version", "looks"),
    [
        ("darwin", (3, 14, 6), False),
        ("darwin", (3, 14, 7), True),
        ("linux", (3, 13, 17), True),
        ("linux", (3, 14, 6), True),
    ],
    ids=["darwin-version1-False", "darwin-version2-True", "linux-version5-True", "linux-version6-True"],
)
def test_the_look_before_the_reap_is_never_taken_where_asyncio_s_watcher_reaps_on_a_thread_of_its_own(
    monkeypatch, platform, version, looks
) -> None:
    """macOS's threaded watcher before 3.14.7 reaps on a thread of its own, so a look there finds the ssh exited or
    reaped by the scheduler's timing and could be reaped between the look and the signal: _caught takes none, and the
    second signal goes after the reap alone; where the loop reaps (Linux's pidfd watcher, macOS's from 3.14.7), it
    looks."""
    looked, sent = [], []

    def waitid(idtype: int, pid: int, options: int):
        looked.append(pid)
        return dataclasses.make_dataclass("Exited", ["si_code"])(os.CLD_KILLED)

    monkeypatch.setattr(runner, "sys", _system(platform, version))
    monkeypatch.setattr(os, "waitid", waitid)
    monkeypatch.setattr(os, "killpg", lambda group, signum: sent.append((group, signum)))
    caught = runner._caught(type("Killed", (), {"pid": 4242, "returncode": None})())
    assert (caught, looked, sent) == ((True, [4242], [(4242, signal.SIGKILL)]) if looks else (False, [], []))


@pytest.mark.parametrize(
    ("found", "returncode", "signalled"),
    [
        ("running", None, True),
        ("exited", None, True),
        ("reaped", None, False),
        ("no waitid", None, True),
        ("running", -signal.SIGKILL, False),
    ],
)
def test_the_first_signal_goes_only_to_a_group_whose_ssh_is_not_yet_reaped(
    monkeypatch, found, returncode, signalled
) -> None:
    """Python 3.13 sets returncode a turn of the loop after the reap, later on macOS: until then an ssh os.waitid
    finds reaped has a pid that is free or another's, and its group is sent nothing; one that runs, or has exited and
    is not yet reaped, holds the id."""
    sent = []

    def waitid(idtype: int, pid: int, options: int):
        assert (idtype, pid, options) == (os.P_PID, 4242, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        if found == "reaped":
            raise ChildProcessError
        return None if found == "running" else dataclasses.make_dataclass("Exited", ["si_code"])(os.CLD_KILLED)

    monkeypatch.setattr(os, "killpg", lambda group, signum: sent.append((group, signum)))
    if found == "no waitid":
        monkeypatch.delattr(os, "waitid")
    else:
        monkeypatch.setattr(os, "waitid", waitid)
    runner._kill(type("Ending", (), {"pid": 4242, "returncode": returncode})(), signal.SIGTERM)
    assert sent == ([(4242, signal.SIGTERM)] if signalled else [])


def test_a_held_child_ended_after_its_deadline_and_before_its_reap_is_signalled_again_once(
    tmp_path, stand_in, made, monkeypatch
) -> None:
    """The deadline's own callback, then end() before the loop has reaped the child: end() waits for the deadline's
    reap rather than signal again, so the group is sent the missed SIGKILL and one more, and nothing else."""
    marker, leaders = _marker(), []
    missed, sent = _missing_the_first(monkeypatch, leaders)

    async def held() -> None:
        child = await runner.hold(
            made, _machine(tmp_path), ["wait", marker], dict(os.environ), lambda p: leaders.append(p.pid), deadline=60
        )
        await asyncio.to_thread(_grandchild, marker, leaders)
        child._expire()
        await child.end()

    asyncio.run(held())
    assert (missed, sent) == (leaders, [(signal.SIGKILL, "running"), (signal.SIGKILL, SECOND)])
    _gone(marker)


# ---------------------------------------------------------------- a held child ----


def test_a_held_child_s_lines_arrive_while_it_runs_and_a_line_sent_later_reaches_it(tmp_path, stand_in, made) -> None:
    async def held() -> tuple[list[str], bool, list, runner.Result]:
        child = await runner.hold(made, _machine(tmp_path), ["held"], dict(os.environ), deadline=60)
        read = []
        async for line in child.lines():
            read.append(line)
            if len(read) == 3:
                break
        running = child.process.returncode is None
        registered = [entry.process for entry in children.live(made, children.SSH)]
        await child.send(Secret(CANARY))
        return read, running, registered == [child.process], await child.result()

    read, running, registered, result = asyncio.run(held())
    assert (read, running, registered) == (["one", "two", "three"], True, True)
    assert result == runner.Done(0, ("one", "two", "three", "got it"), "")
    assert (stand_in / "stdin.bin").read_bytes() == f"{CANARY}\n".encode()
    assert searched_for([CANARY], stand_in / "calls.jsonl") == []


def test_a_held_child_takes_one_line_at_a_time_and_none_once_it_has_ended(tmp_path, stand_in, made) -> None:
    async def held() -> None:
        child = await runner.hold(made, _machine(tmp_path), ["held"], dict(os.environ), deadline=60)
        with pytest.raises(runner.Refused, match="one line is sent at a time") as refused:
            await child.send(Secret(f"{CANARY}\nmore"))
        assert CANARY not in str(refused.value)
        await child.close()
        assert isinstance(await child.result(), runner.Done)
        with pytest.raises(runner.Ended):
            await child.send("late")

    asyncio.run(held())


def test_a_held_child_is_written_bytes_as_they_are_and_never_a_secret_or_text(tmp_path, stand_in, made) -> None:
    data = b"\x00raw\nbytes\r\nwith no end"

    async def held() -> runner.Result:
        child = await runner.hold(made, _machine(tmp_path), ["say", "done"], dict(os.environ), deadline=60)
        for wrong in (Secret(CANARY), "text", bytearray(b"x")):
            with pytest.raises(runner.Refused, match=r"\Awhat is written to a held child is bytes, never a Secret"):
                await child.write(wrong)
        await child.send("a line")
        await child.write(data)
        await child.close()
        result = await child.result()
        with pytest.raises(runner.Ended):
            await child.write(b"late")
        return result

    assert asyncio.run(held()) == runner.Done(0, ("done",), "")
    assert (stand_in / "stdin.bin").read_bytes() == b"a line\n" + data
    assert searched_for([CANARY], stand_in) == []


def test_end_leaves_nothing_of_a_held_child(tmp_path, stand_in, made) -> None:
    marker = _marker()

    async def held() -> runner.Result:
        child = await runner.hold(made, _machine(tmp_path), ["wait", marker], dict(os.environ))
        assert await child.lines().__anext__() == "ready"
        await child.end()
        return await child.result()

    result = asyncio.run(held())
    assert isinstance(result, runner.Done) and result.status < 0 and result.lines == ("ready",)
    _gone(marker)
    assert children.live(made) == []


def test_a_held_child_past_its_deadline_is_ended(tmp_path, stand_in, made) -> None:
    marker = _marker()

    async def held() -> runner.Result:
        child = await runner.hold(made, _machine(tmp_path), ["wait", marker], dict(os.environ), deadline=3)
        return await child.result()

    # A loaded machine may start the stand-in after its first second: its "ready" may or may not have come.
    result = asyncio.run(held())
    assert isinstance(result, runner.TimedOut) and result.lines in ((), ("ready",)) and result.said == "", result
    _gone(marker)


# A command on a stand-in machine that says two lines on its standard error a second apart or more, the second once
# the file read-one is made, which the test makes once it has read the first (a minute at most), then waits for a line,
# says a third, waits for one more and prints its last.
TWO_APART = (
    "printf 'one\\n' >&2; sleep 1; i=0; while [ ! -e read-one ] && [ $i -lt 600 ]; do sleep 0.1; i=$((i+1)); done;"
    " printf 'two\\n' >&2; read -r code; printf 'asked again\\n' >&2; read -r code; printf 'done\\n'"
)
# One that says past BYTES.said on its standard error, with an escape sequence, then waits for a line, says one more
# and prints its last: 17 bytes kept of its first two lines, 47 of its third, and nothing of its fourth.
PAST_SAID = (
    "printf 'one\\n\\033[31mred\\033[0m\\n' >&2; printf '%0100d\\n' 0 >&2; read -r go; printf 'late\\n' >&2;"
    " printf 'done\\n'"
)
# One that says a line and a part line on its standard error and prints its last.
SAYS_PART = "printf 'one\\ntw' >&2; printf 'done\\n'"
# A ProxyCommand of a person's own that leaves a process on this computer in a session of its own, its words marked,
# holding the ssh's standard error, which it was handed, to the file released (a minute at most), and answers as an
# SSH server first does.
LEAVES = (
    'python3 -c "import os, time; os.setsid();'
    " any(os.path.exists('{released}') or time.sleep(0.1) for _ in range(600))\" {marker} </dev/null >/dev/null &"
    " printf 'SSH-2.0-OpenSSH_9.6\\r\\n'"
)


def _next(errors, seconds: float = 30):
    """The next line errors() gives, waited for seconds at most."""
    return asyncio.wait_for(errors.__anext__(), seconds)


async def _all(errors, seconds: float = 30) -> list[str]:
    """Every line errors() has left, waited for seconds at most."""

    async def read() -> list[str]:
        return [line async for line in errors]

    return await asyncio.wait_for(read(), seconds)


def test_a_held_child_s_standard_error_is_read_a_line_at_a_time_while_it_runs(tmp_path, engine_guard, made) -> None:
    """Claude Code asks its second question on its standard error after a line was sent, with the child still running,
    and gh prints its device code there (X26 sections 3 and 5): on a stand-in machine each line is read as it is said,
    the next said only once it was read, before the child ends; the end's said is every line, read or not; errors()
    read again gives nothing more; no Secret sent is kept."""
    alpha = _alpha(tmp_path, engine_guard)

    async def held() -> tuple[list[str], list[bool], list[str], list[str], runner.Result]:
        target = aw_machine.target(alpha)
        child = await runner.hold(made, target, ["sh", "-c", TWO_APART], dict(os.environ), deadline=60)
        try:
            errors = child.errors()
            read, running = [await _next(errors)], [child.process.returncode is None]
            (alpha.home / "read-one").touch()
            read.append(await _next(errors))
            running.append(child.process.returncode is None)
            await child.send(Secret(CANARY))
            read.append(await _next(errors))
            running.append(child.process.returncode is None)
            await child.send("whole")
            result = await asyncio.wait_for(child.result(), 30)
            return read, running, await _all(errors), await _all(child.errors()), result
        finally:
            await child.end()

    read, running, rest, again, result = asyncio.run(held())
    assert (read, running, rest, again) == (["one", "two", "asked again"], [True, True, True], [], [])
    assert result == runner.Done(0, ("done",), "one\ntwo\nasked again"), result
    assert CANARY not in repr(result)
    assert searched_for([CANARY], alpha.directory) == []


def test_a_held_child_s_standard_error_is_kept_to_its_bound_as_a_call_keeps_it(tmp_path, engine_guard, made) -> None:
    """The lines given are those of the bytes said keeps, plain: the line that reaches the bound cut there and given at
    once, with the child still running, as a call's said is cut, and nothing after it; the end's said the same bounded
    text a bounded call gives."""
    alpha = _alpha(tmp_path, engine_guard)
    kept = "one\nred\n" + "0" * 47

    async def held() -> tuple[list[str], list[str], list[str], runner.Result]:
        target = aw_machine.target(alpha)
        child = await runner.hold(made, target, ["sh", "-c", PAST_SAID], dict(os.environ), deadline=60, limits=BYTES)
        try:
            errors = child.errors()
            read = [await _next(errors) for _ in range(3)]
            await child.send("go")
            rest = await _all(errors)
            result = await asyncio.wait_for(child.result(), 30)
            return read, rest, await _all(child.errors()), result
        finally:
            await child.end()

    read, rest, again, result = asyncio.run(held())
    assert (read, rest, again) == (["one", "red", "0" * 47], [], []), (read, rest, again)
    assert result == runner.Done(0, ("done",), kept), result
    assert _run(made, aw_machine.target(alpha), ["sh", "-c", PAST_SAID], limits=BYTES) == result


def test_a_held_child_that_says_nothing_on_its_standard_error_gives_no_line(tmp_path, engine_guard, made) -> None:
    alpha = _alpha(tmp_path, engine_guard)

    async def held() -> tuple[list[str], runner.Result]:
        child = await runner.hold(made, aw_machine.target(alpha), ["printf", "done\\n"], dict(os.environ), deadline=60)
        try:
            return await _all(child.errors()), await asyncio.wait_for(child.result(), 30)
        finally:
            await child.end()

    assert asyncio.run(held()) == ([], runner.Done(0, ("done",), ""))


def test_standard_error_held_open_past_the_ssh_s_end_gives_what_was_kept_by_then(tmp_path, engine_guard, made) -> None:
    """What the ssh's ProxyCommand leaves on this computer holds the ssh's standard error past the ssh's end, which ssh
    hands it: a person's own jump's helper, or a ControlPersist master an ssh -v in it forks into a session of its own
    (OpenSSH 9.6p1 on a lane; the hop's, at INFO, holds none, and what a command leaves on the machine keeps the ssh
    itself running). SAID_GRACE after the ssh, said is what was kept by then, a part line with it, for a call and a held
    child alike, and errors() gave the same lines, so that no line errors() gave is missing from the result (§16.6)."""
    alpha = _alpha(tmp_path, engine_guard)
    marker = _marker()
    released = tmp_path / "released"
    jump = {"ProxyCommand": LEAVES.format(released=released, marker=marker)}
    target = aw_machine.target(alpha, routed_as="own", given=jump)
    command = ["sh", "-c", SAYS_PART]

    async def held() -> tuple[list[str], runner.Result]:
        child = await runner.hold(made, target, command, dict(os.environ), deadline=60)
        try:
            errors = child.errors()
            first = await _next(errors)
            result = await asyncio.wait_for(child.result(), 30)
            return [first, *await _all(errors)], result
        finally:
            await child.end()

    try:
        read, result = asyncio.run(held())
        ran = _run(made, target, command)
        holding = len(_by_argv(marker))
    finally:
        released.touch()
    _gone(marker)
    assert holding == 2, "both processes holding the ssh's standard error outlived it"
    assert (read, result) == (["one", "tw"], runner.Done(0, ("done",), "one\ntw")), (read, result)
    assert ran == result, ran


def test_a_forward_is_held_on_a_pipe_until_its_end_and_takes_no_input(tmp_path, stand_in, made) -> None:
    """Its standard input is a pipe the run holds open, so that its far end's cat runs until the run's end, and never
    writes: the pipe is kept from its process, a line sent, bytes written or input fed are refused, the far end still
    runs after them, and once the pipe is closed it has read nothing (review 196, finding 1)."""
    marker = _marker()
    specs = ["127.0.0.1:5000:127.0.0.1:5000"]

    async def held() -> runner.Result:
        env = {**os.environ, "AW_FORWARD_MARK": marker}
        child = await runner.forward(made, _machine(tmp_path), specs, env, deadline=60)
        try:
            assert isinstance(child, runner.Forwarded) and child.process.stdin is None
            await asyncio.to_thread(_until, lambda: _by_argv(marker) != [], "the forward's far end up")
            for given in (child.send("anything"), child.send(Secret(CANARY)), child.write(b"x\n"), child.feed(b"x")):
                with pytest.raises(runner.Refused, match="a forward takes no input"):
                    await given
            await asyncio.sleep(0.5)
            assert child.process.returncode is None and _by_argv(marker) != []
            await child.close()
            return await asyncio.wait_for(child.result(), LEFT)
        finally:
            await child.end()

    assert asyncio.run(held()) == runner.Done(0, (), "")
    _gone(marker)
    [call] = _calls(stand_in)
    assert call["argv"] == runner.forward_argv(_machine(tmp_path), specs, 60)[1:] and call["piped"] is True
    assert (stand_in / "stdin.bin").read_bytes() == b""


def test_every_writer_of_a_held_child_takes_its_input_from_one_place() -> None:
    """A held child's standard input is read in Held only by __init__, which keeps it, and by _stdin, which every
    writer calls, and close: so a Forwarded, which overrides _stdin to refuse and keeps the pipe from its process,
    refuses a writer Held gains later too, and a write through process.stdin has no stream (review 196, finding 4)."""
    classes = {node.name: node for node in ast.parse(RUNNER.read_text()).body if isinstance(node, ast.ClassDef)}
    found = {}
    for name in ("Held", "Forwarded"):
        for method in classes[name].body:
            if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for node in ast.walk(method):
                    if isinstance(node, ast.Attribute) and node.attr in ("stdin", "_input"):
                        found.setdefault(f"{name}.{method.name}", set()).add(node.attr)
    assert found == {
        "Held.__init__": {"stdin", "_input"},
        "Held._stdin": {"_input"},
        "Held.close": {"_input"},
        "Forwarded.__init__": {"stdin"},
    }, found


# A run that holds a forward and is then killed: its child process makes a job, holds the forward and says so, with
# the forward's pid, its group's.
KILLED_RUN = r"""
import asyncio, dataclasses, os, sys
from pathlib import Path

lib, jobs_dir, identity, address, control, known, deadline = sys.argv[1:]
sys.path.insert(0, lib)
from claude_vm.runs import job as jobs
from claude_vm.ssh import runner

job = jobs.create(Path(jobs_dir), "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True)
# Marked as a route settled straight at it marks one (connections.target_for), with what it was decided from.
made = runner.machine(identity, address, "dev", control, known_hosts=known)
target = dataclasses.replace(made, routed_as="direct", routed_from=runner.decided_from(made))


async def main():
    env = dict(os.environ)
    held = await runner.forward(job, target, ["127.0.0.1:5000:127.0.0.1:5000"], env, deadline=float(deadline))
    print("held", held.process.pid, flush=True)
    await asyncio.sleep(300)


asyncio.run(main())
"""


# The same run with an ssh step in place of the forward: a command that never ends, named by the test's mark.
KILLED_CALL = KILLED_RUN.replace(
    """    held = await runner.forward(job, target, ["127.0.0.1:5000:127.0.0.1:5000"], env, deadline=float(deadline))
    print("held", held.process.pid, flush=True)
    await asyncio.sleep(300)""",
    """    limits = runner.Limits(seconds=float(deadline), silent=None)
    await runner.run(job, target, ["still", os.environ["AW_STILL_MARK"]], None, limits, env)""",
)


def test_a_forward_leaves_nothing_on_either_side_at_once_after_its_run_was_killed(tmp_path, engine_guard, home):
    """A run killed outright (SIGKILL, an OOM kill) ends nothing it holds, but the kernel closes the pipe it held: on a
    stand-in machine the far end's cat reads its end, and the forward ends on both sides at once, long before its
    deadline, where a far end's sleep would stay on the machine and keep the ssh here to the deadline (experiment 26,
    c22 and c23)."""
    alpha, deadline = _alpha(tmp_path, engine_guard), FAR
    argv = [
        sys.executable,
        "-I",
        "-c",
        KILLED_RUN,
        str(REPO / "lib"),
        str(paths.jobs_dir(paths.home(REPO))),
        alpha.identity,
        alpha.address,
        str(CONTROL),
        str(aw_machine.known_hosts(alpha)),
        str(deadline),
    ]
    run = subprocess.Popen(argv, stdout=subprocess.PIPE, text=True, preexec_fn=harness._default_signals)
    group = None
    try:
        assert run.stdout is not None
        said, _, pid = run.stdout.readline().partition(" ")
        assert said == "held", said
        group = int(pid)
        _until(lambda: _far_end_ran(alpha), "the forward's far end started on the machine")
        time.sleep(0.5)
        assert _group_left(group) and aw_machine.left(alpha), "the forward ended while its run held it"
        run.kill()
        run.wait(timeout=10)
        _until(lambda: not _left(group, alpha), "nothing of the forward left on either side", timeout=LEFT)
        assert [call["outcome"] for call in alpha.calls()] == ["forward, never opened"]
        assert alpha.calls()[0]["argv"][-1] == f"timeout {deadline} cat"
    finally:
        run.kill()
        run.wait(timeout=10)
        if group is not None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(group, signal.SIGKILL)


@pytest.mark.parametrize("ending", ["close", "end"])
def test_a_forward_leaves_nothing_on_either_side_at_its_run_s_end(tmp_path, engine_guard, made, ending) -> None:
    """On a stand-in machine the far end's cat runs while the run holds the forward, and its end - the pipe closed, as
    a run's exit closes it, or its ssh ended, as the run's end ends it - leaves nothing on the machine or here, long
    before its deadline: a closed pipe ends it as a command that ended, with nothing killed."""
    alpha = _alpha(tmp_path, engine_guard)

    async def held() -> tuple[int, runner.Result]:
        spec = ["127.0.0.1:5000:127.0.0.1:5000"]
        child = await runner.forward(made, aw_machine.target(alpha), spec, dict(os.environ), deadline=FAR)
        try:
            await asyncio.to_thread(_until, lambda: _far_end_ran(alpha), "the forward's far end started on the machine")
            await asyncio.sleep(0.5)
            assert child.process.returncode is None and aw_machine.left(alpha), "ended while held"
            await (child.close() if ending == "close" else child.end())
            return child.process.pid, await asyncio.wait_for(child.result(), LEFT)
        finally:
            await child.end()

    group, result = asyncio.run(held())
    # Ended by B3's end, the ssh exits 255 as OpenSSH's does at SIGTERM: Unreachable, never the command's answer.
    assert result == runner.Done(0, (), "") if ending == "close" else isinstance(result, runner.Unreachable), result
    _until(lambda: not _left(group, alpha), "nothing of the forward left on either side", timeout=LEFT)
    assert [call["argv"][-1] for call in alpha.calls()] == [f"timeout {FAR} cat"]


# ---------------------------------------------------------------- the rules ----

# A string that names the ssh program: ssh, a path to it, or a command line that starts with it.
NAMES_SSH = re.compile(r"(?:\S*/)?ssh(?:\s.*)?", re.S)


def _callee(node: ast.Call) -> str:
    return getattr(node.func, "attr", getattr(node.func, "id", ""))


def _names_ssh(source: str, kind_named: bool = False) -> list[str]:
    """Each place source names the ssh program, or starts a child of the ssh kind: a string that is ssh, a path to it
    or a command line that starts with it, but a docstring; and a call of start given children.SSH. kind_named: the
    one assignment of the kind's own name, SSH = "ssh", is children.py's."""
    tree = ast.parse(source)
    skipped = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    if kind_named:
        skipped |= {
            id(node.value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign) and [getattr(target, "id", "") for target in node.targets] == ["SSH"]
        }
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skipped:
            if NAMES_SSH.fullmatch(node.value):
                found.append(f"line {node.lineno}: {node.value!r}")
        if isinstance(node, ast.Call) and _callee(node) == "start":
            given = [*node.args, *(keyword.value for keyword in node.keywords)]
            if any(getattr(arg, "attr", getattr(arg, "id", "")) == "SSH" for arg in given):
                found.append(f"line {node.lineno}: a child of the ssh kind")
    return found


# The modules that name ssh as a value of their own, never the program, each with why. There the bare word alone
# passes: a path to ssh, a command line that starts with it, and a start of the ssh kind are found as anywhere else.
SSH_AS_A_VALUE = {
    "lib/claude_vm/fleet/registry.py": "the settings table: ssh is github_projects_clone_protocol's choice, and"
    " proxmox_template_route's default and choice (card E17)",
    "lib/claude_vm/cli/status_inputs.py": "aw status's settings: ssh is the key of Tailscale's SSH setting; the program"
    " is the runner's SSH_PROGRAM",
}
BARE = ": 'ssh'"
# How many bare words each module of SSH_AS_A_VALUE holds, each a value its reason names: one more is a finding the
# exemption would let through unseen (review/code/D3.md 7).
SSH_BARE = {"lib/claude_vm/fleet/registry.py": 3, "lib/claude_vm/cli/status_inputs.py": 1}
OWN_MASTERS = {
    "lib/claude_vm/control/job/main.py": "a job's unit on the control VM closes its own masters with ssh -O exit at its"
    " end, with no run of the engine's: no other job rides them (card L13, X4)",
    "lib/claude_vm/control/client/transport.py": "a controller's client reaches the bridge's account on the controller,"
    " never a machine, with its own fixed options, device key and pinned host key (card L21, N-13 section 1)",
    "lib/claude_vm/control/bootstrap.py": "control's step 4 reaches the control VM's bootstrap account, never a"
    " machine, once, with its own fixed options, the bootstrap key and the host key pinned by address (card L18b)",
}
# How many bare words each module of OWN_MASTERS holds, the program its reason names: a second is an ssh child the row
# would let through unseen (review 470 L2).
OWN_MASTERS_BARE = {
    "lib/claude_vm/control/job/main.py": 1,
    "lib/claude_vm/control/client/transport.py": 1,
    "lib/claude_vm/control/bootstrap.py": 1,
}


def test_a_child_named_ssh_is_started_only_in_ssh() -> None:
    code = [
        path for path in repo_files(*(f"lib/claude_vm/{name}" for name in NEW), untracked=True) if path.suffix == ".py"
    ]
    code.append(REPO / "tools" / "aw")
    assert RUNNER in code and REPO / "lib" / "claude_vm" / "runs" / "children.py" in code, code
    found = {}
    for path in code:
        rel = str(path.relative_to(REPO))
        if path.is_relative_to(RUNNER.parent):
            continue
        where = _names_ssh(path.read_text(), kind_named=path.name == "children.py")
        if rel in SSH_AS_A_VALUE:
            where = [each for each in where if not each.endswith(BARE)]
        if rel in OWN_MASTERS and len(where) == OWN_MASTERS_BARE[rel] and all(each.endswith(BARE) for each in where):
            where = []
        if where:
            found[rel] = where
    assert found == {}, "an ssh child is the SSH runner's: start it through lib/claude_vm/ssh/"


@pytest.mark.parametrize("rel", sorted(SSH_AS_A_VALUE))
def test_a_module_that_names_ssh_as_a_value_still_does_and_starts_nothing(rel: str) -> None:
    # An entry no longer needed goes: the word is still there, as a value, and the module imports nothing that starts
    # a child.
    found = _names_ssh((REPO / rel).read_text())
    assert found and all(each.endswith(BARE) for each in found), found
    assert len(found) == SSH_BARE[rel], found
    tree = ast.parse((REPO / rel).read_text())
    imported = {
        alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names
    }
    imported |= {(node.module or "").split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not imported & {"subprocess", "asyncio", "os", "pty"}, imported


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("await children.start(job, argv, GROUP, env, a, b, c, children.SSH)", True),
        ('SSH = "ssh"', True),
        ('argv = ["ssh", "-G", host]', True),
        ('program = "/usr/bin/ssh"', True),
        ('line = "ssh -o BatchMode=yes host"', True),
        ("await start(job, argv, GROUP, env, a, b, c, kind=SSH)", True),
        ('daemon = "sshd"', False),
        ('"""ssh as a child, every option on its line."""', False),
        ('stage = "ssh-config"', False),
        ("children.live(job, children.SSH)", False),
    ],
)
def test_the_scan_sees_each_way_ssh_is_named(source, found) -> None:
    assert bool(_names_ssh(source)) is found
    assert _names_ssh('SSH = "ssh"', kind_named=True) == []


def test_no_option_is_made_of_a_value_a_machine_supplied_but_its_address(tmp_path) -> None:
    # The address is the one value a machine supplies (its guest agent's, or what it says it is): two machines that
    # differ in it alone differ in no option but their socket's name, a digest that holds it.
    one, two = (_marked(runner.machine(IDENTITY, address, "dev", CONTROL)) for address in (ADDRESS, "198.51.100.77"))
    first, second = runner.options(one), runner.options(two)
    differ = [at for at, (a, b) in enumerate(zip(first, second, strict=True)) if a != b]
    assert [first[at].split("=", 1)[0] for at in differ] == ["ControlPath"]
    assert not [word for word in first if ADDRESS in word]
    words = runner.argv(one, ["true"])
    assert [at for at, word in enumerate(words) if ADDRESS in word] == [words.index("--") + 1]


def _strings(path: Path) -> list[ast.Constant]:
    """Every string path's code holds, but a docstring: what it writes, never what it says of itself."""
    tree = ast.parse(path.read_text())
    said = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in said
    ]


def test_accept_new_is_written_in_ssh_only_for_a_first_use_and_the_proxmox_host() -> None:
    files = [path for path in repo_files("lib/claude_vm/ssh", untracked=True) if path.suffix == ".py"]
    assert RUNNER in files, files
    written = {
        str(path.relative_to(REPO)): [node.lineno for node in _strings(path) if "accept-new" in node.value]
        for path in files
    }
    # Once, as the constant's value, which _policy alone reads: a first use's, and the Proxmox host's.
    tree = ast.parse(RUNNER.read_text())
    [constant] = [
        node
        for node in tree.body
        if isinstance(node, ast.Assign) and [getattr(target, "id", "") for target in node.targets] == ["ACCEPT_NEW"]
    ]
    assert {name: lines for name, lines in written.items() if lines} == {
        str(RUNNER.relative_to(REPO)): [constant.lineno]
    }
    readers = {
        function.name
        for function in ast.walk(tree)
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        for node in ast.walk(function)
        if isinstance(node, ast.Name) and node.id == "ACCEPT_NEW"
    }
    assert readers == {"_policy"}


def test_no_ssh_of_the_runner_s_carries_a_control_master_but_no() -> None:
    written = [node.value for node in _strings(RUNNER) if re.search(r"(?i)controlmaster\s*=", node.value)]
    assert written == ["ControlMaster=no"]
