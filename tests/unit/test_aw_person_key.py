"""A run with the person's own key (card B38; docs/architecture/engine.md §16.6 and §16.10), against the real OpenSSH:
an sshd of the test's own on loopback, run as this account, and a real ssh-agent behind a stand-in that counts its
signatures (aw_agent_tap.py, run as a program). The machine's Target is the runner's own, at an address of RFC 5737's
that an ssh of the test's own (-F, a configuration of the test's alone) sends to the sshd: nothing of the account's
~/.ssh is read, no default key of it offered, and no ssh stands in where a signature is counted.

Layer 1 logs in once: the shared connection's open asks the agent for the one signature, and the system play's wait,
which never ends that connection, rides it with every later task. A refused key fails in under 2 s, each way it comes,
and ends configure's reach at the master's open. An agent that never signs ends configure's reach, create's first use
and the hop's open within runner.OPEN, in the agent's own sentence (card B19), and a slow touch within it passes;
a login of layer 1's that waits on an agent that answered once and never again ends at the same limit, never at
layer 1's QUIET; and a key named as the Target's identity file logs in with no agent at all. A golden's bake (card E18b)
runs whole on a machine whose keys its scrub deletes.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import os
import pwd
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from harness import REPO

from claude_vm import route
from claude_vm.engine import routes
from claude_vm.fleet import paths
from claude_vm.guest import layer1
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.ssh import connections, hostkeys, runner

# The system's own folders: OpenSSH's programs found by their paths, never on the PATH the engine's guard gives a test,
# whose ssh is a failing stand-in.
SYSTEM = os.pathsep.join(("/usr/bin", "/bin", "/usr/sbin", "/sbin"))
SSH, KEYGEN, SSHD, AGENT, ADD = (
    shutil.which(name, path=SYSTEM) for name in ("ssh", "ssh-keygen", "sshd", "ssh-agent", "ssh-add")
)
ADDRESS = "203.0.113.38"
TAP = Path(__file__).with_name("aw_agent_tap.py")
QUICK = 2.0
LIMITS = runner.Limits(seconds=20.0, silent=15.0)
TRUE = ["true"]


@dataclasses.dataclass
class Rig:
    """The sshd's folder, port and account, the identity its host key is filed under, the ssh of the test's own, the
    short folder of sockets (the control directory and the agents'), and the processes to end after the test."""

    folder: Path
    port: int
    account: str
    identity: str
    ssh: Path
    short: Path
    job: jobs.Job
    ended: list[subprocess.Popen] = dataclasses.field(default_factory=list)

    def target(self, identity_file: Path | None = None, port: int | None = None) -> runner.Target:
        """The machine's Target as the route marks one reached directly."""
        made = runner.machine(
            self.identity,
            ADDRESS,
            self.account,
            self.short / "cp",
            port=port or self.port,
            known_hosts=self.folder / "known_hosts",
            identity_file=identity_file,
            ssh=str(self.ssh),
        )
        return dataclasses.replace(made, routed_as="direct", routed_from=runner.decided_from(made))

    def env(self, agent: Path | None = None) -> dict[str, str]:
        """A run's environment, the agent's socket SSH_AUTH_SOCK where one is given."""
        made = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "LANG": "C.UTF-8"}
        return made if agent is None else {**made, "SSH_AUTH_SOCK": str(agent)}

    def agent(self, *keys: str) -> Path:
        """A real ssh-agent of the test's own holding keys (by their names in the folder): its socket."""
        sock = self.short / f"agent-{len(self.ended)}"
        self.ended.append(subprocess.Popen([AGENT, "-D", "-a", str(sock)], stdout=subprocess.DEVNULL))
        _until(sock.exists)
        for key in keys:
            subprocess.run(
                [ADD, "-q", str(self.folder / key)], env={"SSH_AUTH_SOCK": str(sock)}, check=True, timeout=30
            )
        return sock

    def tap(self, agent: Path, mode: str = "pass") -> Path:
        """The stand-in agent in front of agent, answering as mode says: its socket."""
        sock = self.short / "tap"
        (self.folder / "tap.log.mode").write_text(mode)
        argv = [sys.executable, "-I", str(TAP), str(sock), str(agent), str(self.folder / "tap.log")]
        self.ended.append(subprocess.Popen(argv))
        _until(sock.exists)
        return sock

    def signs(self) -> int:
        """The signatures the stand-in agent was asked for."""
        log = self.folder / "tap.log"
        return sum(" sign " in line for line in log.read_text().splitlines()) if log.exists() else 0

    def asked(self) -> float:
        """When the stand-in agent was last asked for a signature."""
        log = (self.folder / "tap.log").read_text().splitlines()
        return max(float(line.split()[0]) for line in log if " sign " in line)

    def master(self, target: runner.Target) -> int | None:
        """The pid of the master at target's socket, where one answers."""
        sock = connections.socket_path(target)
        checked = subprocess.run(
            [str(self.ssh), "-O", "check", "-o", f"ControlPath={sock}", ADDRESS],
            capture_output=True,
            text=True,
            timeout=10,
        )
        said = checked.stderr.strip()
        return int(said.split("pid=")[1].rstrip(")")) if "pid=" in said else None


def _until(ready, within: float = 10.0) -> None:
    deadline = time.monotonic() + within
    while not ready():
        assert time.monotonic() < deadline, "a process of the test's own did not start"
        time.sleep(0.05)


def _key(folder: Path, name: str, passphrase: str = "") -> str:
    argv = [KEYGEN, "-q", "-t", "ed25519", "-N", passphrase, "-C", f"b38-{name}", "-f", str(folder / name)]
    subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=30)
    return (folder / f"{name}.pub").read_text().strip()


def _answers(port: int) -> bool:
    with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
        return connection.recv(64).startswith(b"SSH-")
    return False


# The PATH an sshd session starts with where sshd_config sets none: OpenSSH's _PATH_STDPATH.
SESSION_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def rig(home: Path, tmp_path: Path) -> Iterator[Rig]:
    """The sshd, its keys (user and locked, a passphrase's, in its authorized_keys; stranger not), the ssh of the
    test's own and a job with its run's directory; every process of the test's own ended after it, the masters its
    runs opened among them."""
    if not (SSH and KEYGEN and SSHD and AGENT and ADD):
        pytest.skip("this computer has no ssh, ssh-keygen, sshd, ssh-agent or ssh-add in its system folders")
    folder = tmp_path / "sshd"
    folder.mkdir(mode=0o700)
    short = Path(tempfile.mkdtemp(prefix="b38-", dir="/tmp"))
    (short / "cp").mkdir(mode=0o700)
    host = _key(folder, "host")
    allowed = [_key(folder, "user"), _key(folder, "locked", "a passphrase")]
    _key(folder, "stranger")
    (folder / "authorized_keys").write_text("\n".join(allowed) + "\n")
    identity = f"agent-warehouse-{uuid.uuid4()}"
    hostkeys.file(folder / "known_hosts", identity, hostkeys.parse(host), paths.state(paths.home(REPO)))
    account = pwd.getpwuid(os.getuid()).pw_name
    ssh = folder / "ssh"
    (folder / "ssh_config").write_text(f"Host {ADDRESS}\n  HostName 127.0.0.1\n  IdentityFile {folder / 'none'}\n")
    ssh.write_text(f'#!/bin/sh\nexec {SSH} -F {folder / "ssh_config"} "$@"\n')
    ssh.chmod(0o700)
    # A session's PATH is sshd's own, where macOS has no `timeout` for runner.bounded: a stand-in that keeps the bound.
    session = f"SetEnv HOME={folder}"
    if shutil.which("timeout", path=SESSION_PATH) is None:
        (folder / "bin").mkdir()
        (folder / "bin" / "timeout").write_text(
            "#!/bin/sh\nexec perl -e 'alarm shift @ARGV; exec { $ARGV[0] } @ARGV or exit 127' \"$@\"\n"
        )
        (folder / "bin" / "timeout").chmod(0o700)
        session += f" PATH={folder / 'bin'}:{SESSION_PATH}"
    daemon = None
    for _ in range(3):
        port = _free_port()
        config = [
            f"Port {port}",
            "ListenAddress 127.0.0.1",
            f"HostKey {folder / 'host'}",
            f"AuthorizedKeysFile {folder / 'authorized_keys'}",
            f"PidFile {folder / 'sshd.pid'}",
            f"AllowUsers {account}",
            session,
            "PubkeyAuthentication yes",
            "PasswordAuthentication no",
            "KbdInteractiveAuthentication no",
            "UsePAM no",
            "StrictModes no",
            "PermitUserRC no",
            "PermitTTY no",
            "PrintMotd no",
            f"Banner {folder / 'banner'}",
            # OpenSSH 9.8 and later shut out a source after a few failed logins, which the refused rows make.
            "PerSourcePenalties no",
            "",
        ]
        (folder / "sshd_config").write_text("\n".join(config))
        checked = subprocess.run([SSHD, "-t", "-f", str(folder / "sshd_config")], capture_output=True, timeout=30)
        if b"PerSourcePenalties" in checked.stdout + checked.stderr:
            config.remove("PerSourcePenalties no")
            (folder / "sshd_config").write_text("\n".join(config))
        with open(folder / "sshd.log", "wb") as out:
            daemon = subprocess.Popen(
                [SSHD, "-D", "-e", "-f", str(folder / "sshd_config")],
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        deadline = time.monotonic() + 15
        while daemon.poll() is None and time.monotonic() < deadline and not _answers(port):
            time.sleep(0.05)
        if daemon.poll() is None and _answers(port):
            break
        daemon.kill()
        daemon.wait()
    else:
        pytest.skip(f"sshd would not start here as this account: {(folder / 'sshd.log').read_text()[-300:]}")
    job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True
    )
    rundir.make(job)
    made = Rig(folder, port, account, identity, ssh, short, job)
    try:
        yield made
    finally:
        pid = made.master(made.target())
        if pid is not None:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        for process in made.ended:
            process.kill()
            process.wait()
        with contextlib.suppress(ProcessLookupError):
            os.killpg(daemon.pid, signal.SIGKILL)
        daemon.wait()
        rundir.remove(job)
        jobs.drop(job)
        shutil.rmtree(short, ignore_errors=True)


def _system_wait() -> tuple[dict, dict]:
    """The system play's own wait for the machine, as playbooks/system.yml holds it, and the play's vars."""
    [play] = yaml.safe_load((REPO / "playbooks" / "system.yml").read_text())
    [wait] = [task for task in play["pre_tasks"] if task.get("name") == "Wait for the VM to accept connections"]
    return wait, play["vars"]


def _play(folder: Path, *tasks: dict, variables: dict | None = None) -> Path:
    play = folder / "play.yml"
    written = {"hosts": "all", "gather_facts": False, "become": False, "vars": variables or {}, "tasks": list(tasks)}
    play.write_text(json.dumps([written]))
    return play


PING = {"name": "ping", "ansible.builtin.ping": {}}


def test_layer_1_asks_the_agent_for_one_signature_and_leaves_the_shared_connection_alive(rig) -> None:
    # The fault it catches: wait_for_connection's reset (ssh -O stop) as the play's first task.
    env = rig.env(rig.tap(rig.agent("user")))
    target = rig.target()
    conns = connections.Connections(rig.short / "cp", env)
    master = asyncio.run(conns.ensure(rig.job, target))
    assert master == connections.Master(ok=True, opened=True, said=""), master
    pid = rig.master(target)
    assert rig.signs() == 1 and pid is not None
    wait, variables = _system_wait()
    play = _play(rig.folder, wait, PING, PING, PING, variables=variables)
    ended = asyncio.run(layer1.run(rig.job, target, play, name="alpha", host_flag="", env=env))
    assert ended.status == 0 and ended.counts.unreachable == 0, ended.said
    assert rig.signs() == 1, (rig.folder / "tap.log").read_text()
    assert rig.master(target) == pid
    assert asyncio.run(conns.ensure(rig.job, target)) == connections.Master(ok=True, opened=False, said="")


def test_a_key_the_machine_took_none_of_fails_in_under_two_seconds_each_way_it_comes(rig) -> None:
    gone = rig.short / "gone"
    rows = [
        # No agent: nothing offered.
        ("no agent", rig.env(), None),
        # An agent whose socket is gone: ssh says so and offers nothing.
        ("a gone socket", rig.env(gone), None),
        # A key locked by a passphrase and no agent to ask: BatchMode takes no passphrase.
        ("a locked key", rig.env(), rig.folder / "locked"),
        # A key the account does not list, offered by a real agent.
        ("a key refused", rig.env(rig.agent("stranger")), None),
    ]
    for way, env, identity_file in rows:
        target = rig.target(identity_file)
        started = time.monotonic()
        result = asyncio.run(runner.run(rig.job, target, TRUE, None, LIMITS, env))
        ran = time.monotonic() - started
        master = asyncio.run(connections.Connections(rig.short / "cp", env).ensure(rig.job, target))
        opened = time.monotonic() - started - ran
        assert isinstance(result, runner.Unreachable) and runner.key_refused(result.said), (way, result)
        assert master is not None and not master.ok, way
        said = {"a key refused": "", "a locked key": route.UNLET}.get(way, route.NO_KEY)
        assert (master.said == said) if said else runner.key_refused(master.said), (way, master)
        assert ran < QUICK and opened < QUICK, (way, ran, opened)
    # A refused connection is a machine still booting, waited for: never read as a key refused, nor as one unsigned.
    closed = asyncio.run(runner.run(rig.job, rig.target(port=_free_port()), TRUE, None, LIMITS, rig.env()))
    assert isinstance(closed, runner.Unreachable) and not runner.key_refused(closed.said), closed
    first = dataclasses.replace(rig.target(port=_free_port()), known_hosts=rig.folder / "first", first_use=True)
    taken = asyncio.run(connections.Connections(rig.short / "cp", rig.env()).take(rig.job, first))
    assert not taken.ok and runner.ended_at_once("delta", ADDRESS, taken.said) == "", taken


class _Reach:
    """A route of the test's own for a reach: the rig's Target, reached directly, its master made sure of by the real
    Connections; long, from a home whose socket's path takes no shared connection."""

    def __init__(self, rig: Rig, env: dict[str, str], long: bool = False) -> None:
        control = rig.short / ("long" * 30 if long else "cp")
        self.target, self.job = dataclasses.replace(rig.target(), control_dir=control), rig.job
        self.connections = connections.Connections(control, env)
        assert self.target.shared is not long

    async def targets(self, machines: list) -> list[runner.Target]:
        return [self.target]

    async def ensure(self, target: runner.Target) -> connections.Master | None:
        return await self.connections.ensure(self.job, target)

    async def take(self, target: runner.Target, alone: bool = False) -> connections.Master:
        return await self.connections.take(self.job, target, alone)

    async def jumped(self, target: runner.Target) -> bool:
        return await self.connections.jumped(self.job, target)

    def gone(self, hop: bool) -> str:
        return ""


def test_configure_s_reach_fails_at_once_on_a_master_s_open_the_machine_refused(rig, monkeypatch) -> None:
    """Review 275's finding 6: configure makes sure of the master first, so a refused key reaches its reach through the
    master's words, never `true`'s run, which is not started past a master that did not open."""
    from claude_vm.engine import configure

    monkeypatch.setattr(configure, "SSHD", 4.0)
    monkeypatch.setattr(configure, "PAUSE", 0.1)

    async def never(*_: object) -> runner.Result:
        raise AssertionError("true was run past a master that did not open")

    monkeypatch.setattr(runner, "run", never)
    env = rig.env(rig.agent("stranger"))
    ctx = SimpleNamespace(job=rig.job, emit=lambda *_, **__: None)
    machine = SimpleNamespace(name="delta", identity=rig.identity, address=ADDRESS)
    route, host = _Reach(rig, env), SimpleNamespace(environ=env)
    reaching = configure.Configuring(ctx, host, route, configure.Plan(), machine, configure.Failures())  # type: ignore[arg-type]
    started = time.monotonic()
    with pytest.raises(configure.Failed) as failed:
        asyncio.run(reaching._reach())
    assert time.monotonic() - started < QUICK
    assert failed.value.sentence == runner.KEY_NOT_TAKEN.format(name="delta", address=ADDRESS) + "."


def test_a_login_of_layer_1_s_whose_agent_never_signs_ends_at_the_open_limit_not_at_quiet(rig, monkeypatch) -> None:
    # The fault it catches: layer 1's login bounded by QUIET alone, a task's silence (card B19's B).
    env = rig.env(rig.tap(rig.agent("user"), "after 1 never"))
    target = rig.target()
    done = asyncio.run(runner.run(rig.job, target, TRUE, None, LIMITS, env))
    assert isinstance(done, runner.Done) and done.status == 0 and rig.signs() == 1, done
    monkeypatch.setattr(layer1, "QUIET", 20.0)
    monkeypatch.setattr(runner, "OPEN", 1.0)
    ended = asyncio.run(layer1.run(rig.job, target, _play(rig.folder, PING), name="alpha", host_flag="", env=env))
    assert ended.quiet and ended.status != 0 and rig.signs() == 2, ended
    unsigned = runner.ended_at_once("alpha", ADDRESS, route.UNSIGNED.format(seconds=1.0))
    assert ended.said.endswith(unsigned + "."), ended.said


def test_a_machine_layer_1_did_not_reach_is_said_in_ssh_s_own_words(rig) -> None:
    """The words of the play's ssh, which -E takes from Ansible's message, are given back, and neither the machine's
    banner nor what the log of the child before held is among them."""
    log = rundir.made(rig.job) / layer1.SSH_LOG.format(identity=rig.identity)
    log.write_text("debug1: left by the child before\n")
    (rig.folder / "banner").write_text("a banner\n")
    heard: list[jobs.Event] = []
    rig.job.listen(heard.append)
    play = _play(rig.folder, PING)
    env = rig.env(rig.agent("stranger"))
    ended = asyncio.run(layer1.run(rig.job, rig.target(), play, name="alpha", host_flag="", env=env))
    said = [str(event.data) for event in heard if event.data.get("status") == "unreachable"]
    assert ended.counts.unreachable == 1 and len(said) == 1, (ended, heard)
    assert "Permission denied (publickey)" in said[0], said
    assert "debug1" not in said[0] and "a banner" not in said[0], said
    assert "left by the child before" not in log.read_text()


@pytest.mark.parametrize(
    ("did", "waits"),
    [
        ("debug1: Connecting to 192.0.2.9 [192.0.2.9] port 22.", False),
        ("debug1: Offering public key: one ED25519 agent", False),
        ("debug1: Offering public key: one ED25519 agent\ndebug1: Server accepts key: one ED25519 agent", True),
        ("debug1: sign_and_send_pubkey: no separate private key for certificate", True),
    ],
    ids=["connecting", "offering", "signing", "a certificate alone"],
)
def test_only_a_login_ended_while_the_agent_was_asked_is_the_agent_s(did, waits) -> None:
    said = route.login_words(did, True, 45.0)
    assert (route.unsigned(said), bool(runner.ended_at_once("delta", ADDRESS, said))) == (waits, waits)


def test_a_login_of_layer_1_s_the_agent_refused_is_said_so(rig) -> None:
    # The fault it catches: the refusal said as a key the machine refused.
    heard: list[jobs.Event] = []
    rig.job.listen(heard.append)
    env = rig.env(rig.tap(rig.agent("user"), "refuse 9"))
    play = _play(rig.folder, PING)
    ended = asyncio.run(layer1.run(rig.job, rig.target(), play, name="alpha", host_flag="", env=env))
    said = [str(event.data) for event in heard if event.data.get("status") == "unreachable"]
    assert ended.counts.unreachable == 1 and len(said) == 1, (ended, heard)
    assert "your ssh-agent did not sign with its key: agent refused operation" in said[0], said


ASKED = "debug1: SSH2_MSG_SERVICE_ACCEPT received"
ACCEPTED = "debug1: Server accepts key: b38-user ED25519 agent"
FAILED = 'sign_and_send_pubkey: signing failed for ED25519 "a: b" from agent: {}'
OFFERED = "debug1: Offering public key: b38-user ED25519 agent"
DENIED = "debug1: No more authentication methods to try.\ndev@192.0.2.9: Permission denied (publickey)."


@pytest.mark.parametrize(
    ("did", "said"),
    [
        (
            [ASKED, ACCEPTED, FAILED.format("agent refused operation"), DENIED],
            "your ssh-agent did not sign with its key: agent refused operation",
        ),
        (
            [ASKED, ACCEPTED, FAILED.replace(" from agent", "").format("device not found"), DENIED],
            "your ssh did not sign with its key: device not found",
        ),
        (
            [ASKED, ACCEPTED, FAILED.format("no"), DENIED, "debug1: Connecting to x [x] port 22.", "ssh: refused"],
            "ssh: refused",
        ),
        (
            [ASKED, ACCEPTED, FAILED.format("no"), DENIED, "debug1: Executing proxy command: exec x", "ssh: ended"],
            "ssh: ended",
        ),
        (["debug1: Executing proxy command: exec x", FAILED.format("a jump's"), "ssh: ended"], None),
        ([ASKED, ACCEPTED, FAILED.format("no"), "Authenticated to x", "debug1: Sending command", "told"], "told"),
        ([ASKED, OFFERED, FAILED.format("a banner's"), DENIED], "dev@192.0.2.9: Permission denied (publickey)."),
        ([ASKED, ACCEPTED, DENIED], route.UNLET),
        ([ASKED, DENIED], route.NO_KEY),
        ([ASKED, ACCEPTED, FAILED.format("no"), ACCEPTED, "closed"], route.CUT.format(why="closed")),
    ],
    ids=[
        "the agent",
        "a key file",
        "the login before",
        "the login before a jump's",
        "a jump's own",
        "another key let in",
        "the sshd",
        "a locked key file",
        "no key",
        "a machine still booting",
    ],
)
def test_a_signing_that_failed_is_told_from_a_key_the_machine_refused(did, said) -> None:
    """Card G45: ssh asks for a signature only once the sshd takes the key, so one that fails is the person's side, read
    from the last login of a log alone, and never as a key refused, which create waits for."""
    words = route.login_words("\n".join(did), False, 45.0)
    assert words == (said or "\n".join(did[1:]))
    assert route.unsigned(words) is (words == route.UNLET or words.startswith("your ssh"))
    if route.unsigned(words):
        assert not runner.key_refused(words)
        assert runner.ended_at_once("delta", ADDRESS, words).startswith(f"delta at {ADDRESS} answered, but {words}: ")


def test_a_failed_signing_s_reason_is_one_short_line() -> None:
    words = route.login_words("\n".join([ASKED, ACCEPTED, FAILED.format("x\x1b[2J" + "y" * 900)]), False, 45.0)
    assert route.unsigned(words) and len(words) < 300 and "\x1b" not in words, words


def test_the_shared_connection_s_open_waits_for_a_slow_touch_up_to_its_own_limit(rig, monkeypatch) -> None:
    # The fault it catches: the master's open bounded by another limit than runner.OPEN.
    env = rig.env(rig.tap(rig.agent("user"), "wait 2"))
    target = rig.target()
    conns = connections.Connections(rig.short / "cp", env)
    limit = runner.OPEN
    assert limit > 30
    monkeypatch.setattr(runner, "OPEN", 0.5)
    short = asyncio.run(conns.ensure(rig.job, target))
    assert short is not None and not short.ok and "within 0.5 s" in short.said, short
    monkeypatch.setattr(runner, "OPEN", limit)
    assert asyncio.run(conns.ensure(rig.job, target)) == connections.Master(ok=True, opened=True, said="")


class _First(_Reach):
    """A route of the test's own for create's step 8: the rig's Target, its first use a Target of a scratch file's,
    taken by the real Connections."""

    def __init__(self, rig: Rig, env: dict[str, str]) -> None:
        super().__init__(rig, env)
        self.first = dataclasses.replace(self.target, known_hosts=rig.folder / "first", first_use=True)

    async def first_use(self, base: runner.Target) -> runner.Target:
        return self.first

    async def ensure(self, target: runner.Target) -> None:
        return None


def _touched(rig: Rig, monkeypatch, where: str, mode: str) -> str:
    """One login at where (configure's reach, create's first use, or the hop's open), its agent the stand-in answering
    as mode says: "" where it logged in, else the sentence it failed with."""
    from claude_vm.engine import configure, create

    env = rig.env(rig.tap(rig.agent("user"), mode))
    ctx = SimpleNamespace(job=rig.job, emit=lambda *_, **__: None)
    if where == "hop":
        # The hop's ssh is started with this process's own environment, and checks the sshd's key under an alias of
        # the test's own: nothing of the account's known hosts is read or filed.
        monkeypatch.setenv("SSH_AUTH_SOCK", env["SSH_AUTH_SOCK"])
        (rig.folder / "hop_known").write_text(f"b19-hop {(rig.folder / 'host.pub').read_text()}")
        config = rig.folder / "hop_config"
        config.write_text(
            f"Host {ADDRESS}\n  HostName 127.0.0.1\n  IdentityFile {rig.folder / 'none'}\n"
            f"  UserKnownHostsFile {rig.folder / 'hop_known'}\n  HostKeyAlias b19-hop\n"
        )
        (rig.folder / "hop_ssh").write_text(f'#!/bin/sh\nexec {SSH} -F {config} "$@"\n')
        (rig.folder / "hop_ssh").chmod(0o700)
        hop = {
            "ssh": str(rig.folder / "hop_ssh"),
            "user": rig.account,
            "host": ADDRESS,
            "port": rig.port,
            "key": "",
            "socket": str(rig.short / "cp" / "awh-0000000000b1"),
            "label": "pve",
            "pinned": True,
        }
        settled = {"route": "host", "hop": hop, "policy": "yes", "setting": "host"}
        conns = connections.Connections(rig.short / "cp", env)
        try:
            asyncio.run(conns.ensure_hop(settled))
        except connections.Unusable as unusable:
            return str(unusable)
        finally:
            asyncio.run(conns.stop_hop(settled))
        return ""
    machine = SimpleNamespace(name="delta", identity=rig.identity, address=ADDRESS)
    host = SimpleNamespace(environ=env, home=SimpleNamespace(state=rig.folder), host_flag="")
    try:
        if where == "configure":
            reach = _Reach(rig, env)
            reaching = configure.Configuring(ctx, host, reach, configure.Plan(), machine, configure.Failures())  # type: ignore[arg-type]
            asyncio.run(reaching._reach())
        else:
            monkeypatch.setattr(create.hostkeys, "taken", lambda *_: None)
            monkeypatch.setattr(create.hostkeys, "file", lambda *_: None)
            monkeypatch.setattr(create.Making, "_keyed", _nothing)
            making = create.Making(ctx, host, _First(rig, env), create.Plan(), None, "delta", "stand-in")  # type: ignore[arg-type]
            making.target = SimpleNamespace(record=None, identity=rig.identity)  # type: ignore[assignment]
            asyncio.run(making._key(ADDRESS))
    except (configure.Failed, create.Failed) as failed:
        return failed.sentence
    return ""


async def _nothing(*_: object) -> None:
    return None


@pytest.mark.parametrize("where", ["configure", "create", "hop"])
def test_an_agent_that_never_signs_ends_the_login_within_the_open_limit_in_the_agent_s_sentence(
    rig, monkeypatch, where
) -> None:
    """Card B19's A and C (experiment 41): a login the sshd answered and whose agent never signs ends at once, where a
    machine that does not answer is waited for; the one limit is runner.OPEN, at each place a login waits."""
    from claude_vm.engine import configure

    monkeypatch.setattr(runner, "OPEN", 3.0)
    monkeypatch.setattr(configure, "SSHD", 30.0)
    said = _touched(rig, monkeypatch, where, "never")
    assert time.time() - rig.asked() < runner.OPEN + 2, said
    unsigned = route.UNSIGNED.format(seconds=3.0)
    at = "pve" if where == "hop" else f"delta at {ADDRESS}"
    assert said == runner.NOT_SIGNED.format(at=at, why=unsigned) + "." and rig.signs() == 1, said


@pytest.mark.parametrize("where", ["configure", "create", "hop"])
def test_an_agent_that_refuses_to_sign_ends_the_login_at_once(rig, monkeypatch, where) -> None:
    # The fault it catches: the refusal read as the sshd's, which create waits GRACE for.
    started = time.monotonic()
    said = _touched(rig, monkeypatch, where, "refuse 9")
    assert time.monotonic() - started < 10 and rig.signs() == 1, said
    at = "pve" if where == "hop" else f"delta at {ADDRESS}"
    why = route.DECLINED.format(signer="ssh-agent", why="agent refused operation")
    assert said == runner.NOT_SIGNED.format(at=at, why=why) + ".", said


@pytest.mark.parametrize("where", ["create", "hop"])
def test_a_slow_touch_within_the_open_limit_logs_in(rig, monkeypatch, where) -> None:
    # Card B19's C: a touch of 40 s of the 45 the limit gives, scaled.
    monkeypatch.setattr(runner, "OPEN", 12.0)
    assert _touched(rig, monkeypatch, where, "wait 2") == "" and rig.signs() == 1


def test_a_machine_with_no_shared_connection_is_asked_for_one_signature_at_configure_s_reach(rig, monkeypatch) -> None:
    """Review 290's finding 3: from a long home no master is opened, and the reach's one login is Connections.take's,
    with the open limit and the agent's sentence."""
    from claude_vm.engine import configure

    env = rig.env(rig.tap(rig.agent("user"), "never"))
    reach = _Reach(rig, env, long=True)
    ctx = SimpleNamespace(job=rig.job, emit=lambda *_, **__: None)
    machine = SimpleNamespace(name="delta", identity=rig.identity, address=ADDRESS)
    host = SimpleNamespace(environ=env)
    reaching = configure.Configuring(ctx, host, reach, configure.Plan(), machine, configure.Failures())  # type: ignore[arg-type]
    monkeypatch.setattr(runner, "OPEN", 3.0)
    with pytest.raises(configure.Failed, match="your ssh-agent gave no signature"):
        asyncio.run(reaching._reach())
    assert rig.signs() == 1
    (rig.folder / "tap.log.mode").write_text("wait 2")
    monkeypatch.setattr(runner, "OPEN", 12.0)
    assert asyncio.run(reaching._reach()) == reach.target and rig.signs() == 2


@pytest.mark.parametrize("long", [False, True], ids=["a shared connection", "a long home"])
def test_destroy_keeps_a_vm_whose_agent_never_signs_and_lets_one_go_that_took_no_key(rig, monkeypatch, long) -> None:
    """Card G45: destroy's reach before its save, a VM this run started, which it waits for: no signature, an agent that
    refuses one, no key at all and a locked key file each keep the VM at the first login; a key the sshd takes none of
    lets it go unsaved; and a key the agent signs with after it refused another logs in."""
    from claude_vm.engine import destroy

    monkeypatch.setattr(runner, "OPEN", 3.0)
    monkeypatch.setattr(destroy, "SSHD", 30.0)
    machine = SimpleNamespace(name="delta", identity=rig.identity, address=ADDRESS)

    def reached(env: dict[str, str]) -> runner.Target | str:
        ctx = SimpleNamespace(job=rig.job, cancelled=asyncio.Event())
        host = SimpleNamespace(environ=env)
        return asyncio.run(destroy._reached(ctx, host, machine, _Reach(rig, env, long), True))  # type: ignore[arg-type]

    with pytest.raises(destroy.Kept, match="your ssh-agent gave no signature"):
        reached(rig.env(rig.tap(rig.agent("user"), "never")))
    assert time.time() - rig.asked() < runner.OPEN + 2 and rig.signs() == 1
    (rig.folder / "tap.log.mode").write_text("refuse 2")
    with pytest.raises(destroy.Kept, match="did not sign with its key: agent refused operation"):
        reached(rig.env(rig.short / "tap"))
    assert rig.signs() == 2
    with pytest.raises(destroy.Kept, match="had no key to offer it: add your key to your ssh-agent"):
        reached(rig.env())
    assert reached(rig.env(rig.agent("stranger"))) == runner.KEY_NOT_TAKEN.format(name="delta", address=ADDRESS)
    config = rig.folder / "ssh_config"
    config.write_text(config.read_text().replace(str(rig.folder / "none"), str(rig.folder / "locked")))
    with pytest.raises(destroy.Kept, match="it took your key and did not let the login in"):
        reached(rig.env())
    with open(rig.folder / "authorized_keys", "a") as keys:
        keys.write((rig.folder / "stranger.pub").read_text())
    (rig.folder / "tap.log").unlink()
    (rig.short / "tap").unlink()
    both = rig.env(rig.tap(rig.agent("user", "stranger"), "refuse 1"))
    assert isinstance(reached(both), runner.Target) and rig.signs() == 2


@pytest.mark.parametrize("long", [False, True], ids=["a shared connection", "a long home"])
def test_destroy_keeps_a_vm_behind_a_jump_that_could_not_be_passed(rig, monkeypatch, long) -> None:
    """Review 294's finding 2, with the real ssh and a ProxyJump of the person's own: a jump whose agent never signs, or
    refuses to, keeps the VM; one that says nothing answered at the VM's port lets it go."""
    from claude_vm.engine import destroy

    monkeypatch.setattr(runner, "OPEN", 3.0)
    (rig.folder / "jump_known").write_text(f"g45-jump {(rig.folder / 'host.pub').read_text()}")
    with open(rig.folder / "ssh_config", "a") as config:
        config.write(
            f"  ProxyJump g45-jump\nHost g45-jump\n  HostName 127.0.0.1\n  Port {rig.port}\n  User {rig.account}\n"
            f"  IdentityFile {rig.folder / 'none'}\n  UserKnownHostsFile {rig.folder / 'jump_known'}\n"
            "  HostKeyAlias g45-jump\n"
        )
    machine = SimpleNamespace(name="delta", identity=rig.identity, address=ADDRESS)
    env = rig.env(rig.tap(rig.agent("user", "stranger"), "never"))
    reach = _Reach(rig, env, long)

    def reached() -> runner.Target | str:
        ctx = SimpleNamespace(job=rig.job, cancelled=asyncio.Event())
        host = SimpleNamespace(environ=env)
        return asyncio.run(destroy._reached(ctx, host, machine, reach, False))  # type: ignore[arg-type]

    for mode in ("never", "refuse 9"):
        (rig.folder / "tap.log.mode").write_text(mode)
        with pytest.raises(destroy.Kept, match="through the jump your own ssh settings give it") as kept:
            reached()
        assert kept.value.unreached
    (rig.folder / "tap.log.mode").write_text("pass")
    there = reach.target
    reach.target = dataclasses.replace(rig.target(port=_free_port()), control_dir=there.control_dir)
    gone = reached()
    assert isinstance(gone, str) and "open failed: connect failed: Connection refused" in gone
    with open(rig.folder / "authorized_keys", "a") as keys:
        keys.write((rig.folder / "stranger.pub").read_text())
    (rig.folder / "tap.log").unlink()
    (rig.folder / "tap.log.mode").write_text("refuse 1")
    booting = asyncio.run(reach.take(reach.target, alone=True))
    assert rig.signs() == 2 and runner.ended_at_once("delta", ADDRESS, booting.said) == ""
    (rig.folder / "tap.log.mode").write_text("pass")
    reach.target = there
    assert isinstance(reached(), runner.Target)


def test_a_login_that_was_let_in_says_what_came_after(rig, monkeypatch) -> None:
    """Review 290's findings 4 and 6, with the real ssh, whose debug lines go on after both: a socket that exists
    already, and a far end that failed."""
    conns = connections.Connections(rig.short / "cp", rig.env())
    target = rig.target(rig.folder / "user")
    monkeypatch.setitem(route.LIMITS, "check", 0.5)
    with socket.socket(socket.AF_UNIX) as held:
        held.bind(str(connections.socket_path(target)))
        held.listen()
        master = asyncio.run(conns.ensure(rig.job, target))
    assert master is not None and master.said.endswith(connections.ALREADY), master
    keys = rig.folder / "authorized_keys"
    keys.write_text("".join(f'command="echo told >&2; exit 1" {key}\n' for key in keys.read_text().splitlines()))
    first = dataclasses.replace(target, known_hosts=rig.folder / "first", first_use=True)
    assert asyncio.run(conns.take(rig.job, first)) == connections.Master(False, False, "told")


class _Build:
    """The run's route to a golden's build VM: the rig's Target, no key of it filed, over the real Connections; and the
    pid of the master a bake opened."""

    def __init__(self, rig: Rig, env: dict[str, str]) -> None:
        self.rig, self.connections = rig, connections.Connections(rig.short / "cp", env)
        self.target = dataclasses.replace(rig.target(rig.folder / "user"), known_hosts=rig.folder / "product")
        self.pid: int | None = None

    async def targets(self, machines: list) -> list[runner.Target]:
        return [self.target]

    async def first_use(self, target: runner.Target) -> runner.Target:
        return connections.first_use(self.rig.job, target)

    async def take(self, target: runner.Target) -> connections.Master:
        return await self.connections.take(self.rig.job, target)

    def checked(self, first: runner.Target) -> runner.Target:
        return connections.checked(first)

    async def ensure(self, target: runner.Target, persist: str) -> connections.Master | None:
        run = SimpleNamespace(run=SimpleNamespace(job=self.rig.job), connections=self.connections)
        master = await routes.Route.ensure(run, target, persist)  # type: ignore[arg-type]
        self.pid = self.rig.master(target)
        (self.rig.folder / "master.pid").write_text(str(self.pid))
        return master

    def riding(self, target: runner.Target) -> runner.Target:
        return connections.riding(target)

    async def let_go(self, target: runner.Target) -> None:
        await self.connections.let_go(self.rig.job, target)


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


DELETE = {"name": "Delete the keys", "ansible.builtin.file": {"path": "~/authorized_keys", "state": "absent"}}


def _bake(rig: Rig, monkeypatch, baked: list[dict], scrub: list[dict]) -> _Build:
    """The real bake of the rig's machine as the build VM, its system play and its generalise play of the tasks given,
    the UUID a machine shows the one its home keeps, by a stand-in for sudo: the route it took, a failure raised."""
    from claude_vm.engine import golden
    from claude_vm.fleet import overrides
    from claude_vm.guest import image, system

    folders = rig.folder / "baked", rig.folder / "scrub"
    for folder in folders:
        folder.mkdir()
    plays = {_play(folders[0], *baked): system.NAMES, _play(folders[1], *scrub): image.GENERALIZE_NAMES}
    monkeypatch.setattr(layer1, "PLAY_NAMES", plays)
    monkeypatch.setattr(image, "GENERALIZE", folders[1] / "play.yml")
    steps = SimpleNamespace(play=folders[0] / "play.yml", tags=(), layer2=())
    monkeypatch.setattr(image, "build_steps", lambda: steps)
    (rig.folder / "product_uuid").write_text(rig.identity.removeprefix("agent-warehouse-").upper() + "\n")
    sudo = rig.folder / "sudo"
    sudo.write_text('#!/bin/sh\nexec cat "$HOME/product_uuid"\n')
    sudo.chmod(0o755)
    monkeypatch.setattr(golden, "SUDO", str(sudo))
    env, where = rig.env(), paths.home(REPO)
    values = overrides.resolve(where, None, overrides.run_values((), secrets=()))
    host = SimpleNamespace(values=dict(values), secrets={}, tokens={}, password=None, environ=env, host_flag="")
    ctx, build = SimpleNamespace(job=rig.job, cancelled=threading.Event()), _Build(rig, env)
    vm = SimpleNamespace(name="agent-warehouse-build-dddddddddddd", identity=rig.identity)
    asyncio.run(golden.bake(ctx, host, build, vm, "d" * 64))  # type: ignore[arg-type]
    return build


def test_a_golden_s_bake_goes_on_past_its_keys_deletion_and_leaves_no_connection_and_no_key(rig, monkeypatch) -> None:
    """Card E18b (experiment 64): the build VM's key taken at first use and then checked strictly, which layer 1 asks;
    one shared connection that the scrub's later tasks ride, open through an idle step, as no other machine's
    is; and nothing of the build VM left on this computer."""
    from claude_vm.engine import golden

    log = rig.folder / "ssh.log"
    rig.ssh.write_text(rig.ssh.read_text().replace("exec ", f'echo "$*" >> {log}\nexec ', 1))
    # The scrub is told the UUID the build VM was proved by, which its own deletions are held to.
    uuid = rig.identity.removeprefix("agent-warehouse-")
    held = {"name": "held", "ansible.builtin.assert": {"that": [f"claude_vm_golden_build_uuid == '{uuid}'"]}}
    build = _bake(rig, monkeypatch, [PING], [held, DELETE, PING])
    again = connections.Connections(rig.short / "cp", rig.env()).ensure(rig.job, rig.target(rig.folder / "user"))
    refused = asyncio.run(again)
    assert refused is not None and runner.key_refused(refused.said), refused
    assert re.findall(r"ControlPersist=(\S+)", log.read_text()) == [f"{golden.BAKING}s", "60s"]
    assert not build.target.known_hosts.exists() and not connections.socket_path(build.target).exists()
    _until(lambda: build.pid is not None and _gone(build.pid), 5)


@pytest.fixture
def another(rig) -> Path:
    """A second machine, a person's, with the rig's host key, account and port, on this computer's other loopback: its
    home. The file moved beside the ssh's configuration, put in its place, moves the rig's address to it."""
    home = rig.folder / "another"
    home.mkdir()
    shutil.copy(rig.folder / "authorized_keys", home)
    (home / "product_uuid").write_text(f"{uuid.uuid4()}\n")
    config = (rig.folder / "sshd_config").read_text()
    for name in ("authorized_keys", "sshd.pid"):
        config = config.replace(str(rig.folder / name), str(home / name))
    config = config.replace(f"HOME={rig.folder}", f"HOME={home}").replace("127.0.0.1", "::1")
    (home / "sshd_config").write_text(config)
    there = (rig.folder / "ssh_config").read_text().replace("HostName 127.0.0.1", "HostName ::1")
    (rig.folder / "ssh_config.moved").write_text(there)
    with open(home / "sshd.log", "wb") as out:
        argv = [SSHD, "-D", "-e", "-f", str(home / "sshd_config")]
        rig.ended.append(subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT))
    _until(lambda: "listening" in (home / "sshd.log").read_text())
    return home


def _lost(rig: Rig, *, moved: bool) -> dict:
    """A task run on this computer that kills the build VM's shared connection, its address moved first."""
    move = f"mv {rig.folder}/ssh_config.moved {rig.folder}/ssh_config && " if moved else ""
    kill = f"kill -9 $(cat {rig.folder}/master.pid)"
    return {"name": "Lose it", "delegate_to": "localhost", "ansible.builtin.shell": move + kill}


@pytest.mark.parametrize("when", ["before the scrub", "in the scrub", "before the scrub, at its own address"])
def test_a_bake_whose_connection_is_lost_never_goes_on_at_another_machine(when, rig, another, monkeypatch) -> None:
    """Review 293, the second reading: a person's machine with the build VM's host key answers at its address, once the
    shared connection is lost. Lost in the scrub, it fails; lost before, it is opened again, and proved again."""
    from claude_vm.engine import golden

    lose = _lost(rig, moved="own address" not in when)
    baked, scrub = ([PING], [PING, lose, DELETE]) if when == "in the scrub" else ([PING, lose], [DELETE, PING])
    keys = rig.folder / "authorized_keys"
    if when.endswith("own address"):
        _bake(rig, monkeypatch, baked, scrub)
        assert not keys.exists()
    else:
        with pytest.raises(golden.Failed) as failed:
            _bake(rig, monkeypatch, baked, scrub)
        assert keys.exists() and (str(failed.value) == golden.ANOTHER) is (when == "before the scrub"), failed.value
    assert (another / "authorized_keys").exists()


def test_a_target_that_only_rides_never_logs_in_whatever_jump_it_has(rig) -> None:
    """As ssh reads its line: the hop's ProxyCommand and a person's own jump come after the one that fails."""
    through = runner.Hop(f"ssh -W {ADDRESS}:%p pve", "awh-000000000000")
    for over in ({"hop": through}, {"given": (("ProxyJump", "jump"),)}, {"given": (("ProxyCommand", "nc %h %p"),)}, {}):
        made = dataclasses.replace(rig.target(), routed_as="", routed_from=())
        made = dataclasses.replace(made, **over)
        mark = "hop" if "hop" in over else "own" if over else "direct"
        made = dataclasses.replace(made, routed_as=mark, routed_from=runner.decided_from(made))
        shown = subprocess.run(runner.shown_argv(connections.riding(made)), capture_output=True, text=True, timeout=30)
        assert "\nproxycommand false\n" in shown.stdout and "proxyjump" not in shown.stdout, (over, shown)


def test_a_key_file_named_as_the_identity_file_logs_in_with_no_agent(rig) -> None:
    result = asyncio.run(runner.run(rig.job, rig.target(rig.folder / "user"), TRUE, None, LIMITS, rig.env()))
    assert isinstance(result, runner.Done) and result.status == 0, result
