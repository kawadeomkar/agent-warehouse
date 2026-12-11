"""The trials of the runs layer as built, with real children (experiments 37, 39 and 40; docs/development/testing.md).

Every test here is marked `trial`, and tests/unit/conftest.py leaves each out of every run that is not given
`--trials <folder>`: `just test unit`, `just test engine` and CI's gate never run one. A person runs them on a test
machine, and CI's manual job `trials` on Ubuntu and on macOS (docs/architecture/ci.md):

    tools/env-run pytest tests/unit/test_aw_trials.py --trials <folder> -n auto --dist loadgroup

Each run here is a child process of the test's, made by runs.run as a verb makes one (RIG). Its children are real: an
`ansible-playbook` started by guest/layer1.py as C2 starts it, in a session of its own with its events on a pipe, over
F3's test-only local connection to a stand-in host of the harness's, its play a task that sleeps; and, against an sshd
the test starts on loopback with keys and a configuration in its own folder, a real `ssh` command, a held child (B3's
runner.Held) and a real forward (runner.forward's far end, on a pipe the run holds), each started by children.start as
the SSH runner starts its own. What each trial saw -
the process table, the job's record and its state, the locks - is written as JSON into the folder `--trials` names, one
file a test, before anything is asserted, so that a trial that fails still says what it found.

- T-1 (experiment 37): Ctrl-C once, Ctrl-C twice, a closed pseudo-terminal, SIGTERM and SIGKILL of the command, and
  what is left 1, 30 and 36 seconds after it: every end but SIGKILL leaves nothing of the run's and an exit record, and
  after SIGKILL the job reads lost and its locks are free; what SIGKILL left, and which of it carries the job's marker
  (what experiment 38's sweep would find), is written.
- T-3 (experiment 39): after SIGKILL of the run, whether its play ends once its events pipe has closed, how soon, and
  what its task's worker does - the task in flight finished or abandoned, a next task begun - while a second run takes
  the machine's lock the kernel freed; the same with the run ended by its ladder (SIGTERM), as the control.
- T-8 (experiment 40): C6's locks from several processes: two runs on two machines, two on one, a create and a
  configure of one name, a run of the whole fleet beside them, `exclusive` beside a run, a holder killed, the two
  sections under contention, a detached run holding its own locks, and twenty runs at once on one machine.
"""

from __future__ import annotations

import contextlib
import fcntl
import importlib.metadata
import json
import os
import platform
import pty
import pwd
import re
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import types
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import harness
import pytest
from aw_kit import environment
from harness import REPO
from test_processes import _by_argv, _until

from claude_vm import checks, proc
from claude_vm.fleet import paths
from claude_vm.runs import job as jobs
from claude_vm.runs import locks
from claude_vm.ssh import hostkeys, runner

pytestmark = pytest.mark.trial

LIB = REPO / "lib"
# The system's own folders: the computer's ssh, ssh-keygen and sshd, found by their paths and never on the PATH the
# engine's guard gives a test, whose ssh is a failing stand-in.
SYSTEM = os.pathsep.join(("/usr/bin", "/bin", "/usr/sbin", "/sbin"))
SSH = shutil.which("ssh", path=SYSTEM)
KEYGEN = shutil.which("ssh-keygen", path=SYSTEM)
SSHD = shutil.which("sshd", path=SYSTEM)
NEEDS_SSH = pytest.mark.skipif(
    not (SSH and KEYGEN and SSHD), reason="this computer has no ssh, ssh-keygen or sshd in its system folders"
)
NEEDS_KEYGEN = pytest.mark.skipif(not KEYGEN, reason="this computer has no ssh-keygen in its system folders")
# The far end's timeout (runner.bounded), found by an sshd session on the system's folders alone. macOS keeps none
# there, where the ssh step's far end said nothing and T-1 failed (A52's run on macos-26): the sshd then puts BOUNDS
# first on its sessions' PATH, a stand-in that bounds its command as timeout does, its signals handed on.
TIMEOUT = shutil.which("timeout", path=SYSTEM)
BOUNDS = """\
import signal, subprocess, sys
child = subprocess.Popen(sys.argv[2:])
for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
    signal.signal(number, lambda signum, frame: child.send_signal(signum))
try:
    code = child.wait(float(sys.argv[1]))
except subprocess.TimeoutExpired:
    child.terminate()
    child.wait()
    sys.exit(124)
sys.exit(128 - code if code < 0 else code)
"""
HOST = "pve"
# A run's machine's address in its Target: RFC 5737's, which reaches nothing; layer 1's play goes over the local
# connection.
ADDRESS = "203.0.113.10"
# How long the trials' task and remote commands sleep: far past every wait here.
ASLEEP = 600
# The far end's bound of the ssh step (runner.bounded): past the first of T-1's samples, short of the second.
BOUND = 25
# When T-1 reads the process table, in seconds after the run's end began: at once, at the Ctrl-C's grace
# (attached.STOP_GRACE), and once the grace and the kill's settle (attached.SETTLE) have both passed.
SAMPLES = (1, 30, 36)
ENDINGS = ("Ctrl-C once", "Ctrl-C twice", "a closed pseudo-terminal", "SIGTERM", "SIGKILL")
# How long each of T-3's tasks sleeps, and how long T-3 watches what the play does once its run has ended.
STEP = 6
WATCHED = 45
STOPPING = b"aw: stopping"
# How long T-8 gives a run killed or ended by a signal to be gone: past the ladder's settle (attached.SETTLE).
HOLDER_ENDS = 15

# A run, in a child process, as a verb makes one: its one argument is a JSON object. "mode" is `children` (a deploy of
# the machines "names" whose body starts the real children "kinds" asks for, says them, and waits on them), `locks`
# (a deploy of "names" with "values", which says it took its locks, enters each of "sections" in turn, and holds until
# a file <name>.release is there or "hold" seconds have passed), or `exclusive` (locks.exclusive with "command", held
# the same way). Each says what it did in <name>.json, written beside and renamed into place, and its sections' steps
# in <name>.events; one refused at its locks says the refusal and exits 3. "go", where given, is a file each waits for
# before it begins, so that many begin together; "detached" makes the run a detached one (detached.begin). SIGUSR1
# writes where each of its threads is to its standard error, for a run that outlives what should have ended it.
RIG = r"""
import asyncio, dataclasses, faulthandler, json, os, signal, sys, time
faulthandler.register(signal.SIGUSR1, all_threads=True)
config = json.loads(sys.argv[1])
sys.path.insert(0, config["lib"])
from pathlib import Path
from claude_vm import runs
from claude_vm.fleet import paths
from claude_vm.runs import children, detached, lock_sets, locks

folder = Path(config["folder"])
name = config["name"]
PIPE, DEVNULL = asyncio.subprocess.PIPE, asyncio.subprocess.DEVNULL


def said(**fields):
    part = folder / (name + ".json.part")
    part.write_text(json.dumps({"at": time.time(), **fields}))
    os.rename(part, folder / (name + ".json"))


def noted(**fields):
    with open(folder / (name + ".events"), "a") as events:
        events.write(json.dumps({"at": time.time(), **fields}) + "\n")


def held_until_released():
    release = folder / (name + ".release")
    ends = time.monotonic() + config.get("hold", 600)
    while not release.exists() and time.monotonic() < ends:
        time.sleep(0.02)


async def answered(port):
    for _ in range(300):
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
        except OSError:
            await asyncio.sleep(0.1)
            continue
        banner = await asyncio.wait_for(reader.readline(), 20)
        if banner.startswith(b"SSH-"):
            return reader, writer
        writer.close()
        await asyncio.sleep(0.1)
    raise RuntimeError("the forward never answered as an SSH server")


async def started(ctx):
    from claude_vm.ssh import runner

    pids, waits, kept = {}, [], []
    kinds, words, there = config["kinds"], config.get("ssh", []), config.get("there", "")
    if "ansible" in kinds:
        from claude_vm.guest import layer1

        at = runner.machine(config["identity"], config["address"], "dev", folder / "cp", known_hosts=config["known"])
        at = dataclasses.replace(at, routed_as="direct", routed_from=runner.decided_from(at))
        playing = layer1.run(
            ctx.job,
            at,
            Path(config["play"]),
            name="alpha",
            host_flag="",
            env=dict(os.environ),
            started=lambda process: pids.setdefault("ansible", process.pid),
            test_connection=config["connection"],
        )
        waits.append(asyncio.ensure_future(playing))
    if "ssh" in kinds:
        # Bounded at its far end as the SSH runner bounds a step (runner.bounded), by BOUND seconds.
        import shlex

        asleep = ["sh", "-c", "echo up; exec sleep " + str(config["asleep"])]
        command = [*words, "--", "127.0.0.1", there + shlex.join(runner.bounded(asleep, config["bound"]))]
        process = await children.start(
            ctx.job, command, children.GROUP, dict(os.environ), DEVNULL, PIPE, PIPE, children.SSH
        )
        up = await asyncio.wait_for(process.stdout.readline(), 30)
        if up != b"up\n":
            raise RuntimeError("the ssh command said " + repr(up))
        pids["ssh"] = process.pid
        waits.append(asyncio.ensure_future(process.wait()))
    if "held" in kinds:
        command = [*words, "--", "127.0.0.1", there + "exec cat"]
        env = dict(os.environ)
        process = await children.start(ctx.job, command, children.GROUP, env, PIPE, PIPE, PIPE, children.SSH)
        held = runner.Held(process, runner.LIMITS, None)
        await held.send("held")
        lines = held.lines()
        echoed = await asyncio.wait_for(lines.__anext__(), 30)
        if echoed != "held":
            raise RuntimeError("the held child said " + repr(echoed))
        pids["held"] = process.pid
        kept += [held, lines]
    if "forward" in kinds:
        # The SSH runner's forward (runner.forward): its far end, runner._far_end's, on a pipe the run holds.
        import shlex

        spec = "127.0.0.1:%d:127.0.0.1:%d" % (config["forward_port"], config["sshd_port"])
        far = shlex.join(runner._far_end(config["asleep"]))
        command = [*config["ssh_forward"], "-L", spec, "--", "127.0.0.1", there + far]
        process = await children.start(
            ctx.job, command, children.GROUP, dict(os.environ), PIPE, PIPE, PIPE, children.SSH
        )
        pids["forward"] = process.pid
        kept.append(await answered(config["forward_port"]))
    if "ansible" in kinds:
        while not (folder / "t1.began").exists():
            if waits[0].done():
                raise RuntimeError("the play ended before its first task began: " + repr(waits[0].result()))
            await asyncio.sleep(0.1)
    return pids, waits, kept


async def body(ctx):
    if config["mode"] == "children":
        pids, waits, kept = await started(ctx)
        said(job=ctx.job.id, pid=os.getpid(), directory=str(ctx.directory), pids=pids)
        await asyncio.gather(*waits, return_exceptions=True)
        return 130 if ctx.cancelled.is_set() else 0
    record = ctx.job.read()
    said(took=True, job=ctx.job.id, pid=os.getpid(), locks=record.get("locks"), starter=record.get("starter"))
    for step in config.get("sections", []):
        section = lock_sets.section_name(step["word"], config["host"])
        noted(section=section, step="asked")
        async with locks.section(ctx, section, shared=step.get("shared", False)):
            noted(section=section, step="entered")
            await asyncio.sleep(step["hold"])
        noted(section=section, step="left")
    await asyncio.to_thread(held_until_released)
    return 0


home = paths.home(config["repo"])
go = config.get("go")
if go:
    noted(step="ready")
    while not os.path.exists(go):
        time.sleep(0.001)
noted(step="begins")
if config["mode"] == "exclusive":
    try:
        with locks.exclusive(paths.state(home), config["command"]):
            said(took=True, pid=os.getpid())
            held_until_released()
    except locks.Held as refused:
        said(took=False, refused=str(refused), lock=refused.lock, holder=refused.job)
        sys.exit(3)
    sys.exit(0)
names = config.get("names", [])
if config.get("detached"):
    detached.begin()
draft = runs.Draft(
    paths.jobs_dir(home),
    "deploy",
    " ".join(["aw", "deploy", *([",".join(names)] if names else [])]),
    config["host"],
    names,
    {"kind": "terminal"},
    True,
    values=config.get("values", {"names": names} if names else {}),
    lock_machines=[(config["host"], each) for each in names],
    detached_limit=0,
)
try:
    status = runs.run(draft, body)
except locks.Held as refused:
    said(took=False, refused=str(refused), lock=refused.lock, holder=refused.job)
    sys.exit(3)
sys.exit(status)
"""

# A task of a trial's play: it writes <name>.began with when, sleeps the seconds it is given, then writes <name>.ended,
# each in the trial's folder, which its command line names, so that what is left of it is found by that name.
TASK = (
    "import sys, time\n"
    "folder, name, seconds = sys.argv[1:4]\n"
    "open(folder + '/' + name + '.began', 'w').write(repr(time.time()))\n"
    "time.sleep(float(seconds))\n"
    "open(folder + '/' + name + '.ended', 'w').write(repr(time.time()))\n"
)


# ---------------------------------------------------------------- what the trials see ----


def _ended(pid: int) -> bool:
    """Whether pid has ended: no such process, or one dead whose parent has not reaped it yet."""
    found = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return not found or found.startswith("Z")


def _shown(folder: Path, text: str) -> str:
    """text with the trial's folder said as <trial>: the findings name no folder of this computer's."""
    return text.replace(str(folder), "<trial>")


def _ps(pids: list[int], folder: Path) -> list[dict]:
    """Each of pids still running, as ps lists it: its pid, parent, group, state and command."""
    if not pids:
        return []
    table = subprocess.run(
        ["ps", "-o", "pid=,ppid=,pgid=,stat=,command=", "-p", ",".join(map(str, pids))], capture_output=True, text=True
    ).stdout
    rows = []
    for line in table.splitlines():
        fields = line.split(None, 4)
        if len(fields) == 5 and fields[0].isdigit() and not fields[3].startswith("Z"):
            pid, ppid, pgid, stat, command = fields
            shown = _shown(folder, command)[:200]
            rows.append({"pid": int(pid), "ppid": int(ppid), "pgid": int(pgid), "stat": stat, "command": shown})
    return rows


def _marked(pid: int, job_id: str) -> bool | None:
    """Whether pid carries the job's marker in its environment (children.MARKER), as experiment 38's sweep would find
    it: /proc on Linux, ps's environment on macOS; None where it cannot be read."""
    wanted = f"AGENT_WAREHOUSE_JOB={job_id}"
    environ = Path(f"/proc/{pid}/environ")
    if sys.platform.startswith("linux"):
        try:
            return wanted.encode() in environ.read_bytes().split(b"\0")
        except OSError:
            return None
    shown = subprocess.run(["ps", "eww", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    return (wanted in shown.split()) if shown else None


def _sessions(port: int, folder: Path) -> list[int]:
    """Every process of this account's that a session of the sshd on port started, whatever its parent is now: the
    ones whose environment both names that port in SSH_CONNECTION and has the sshd's folder for HOME (its SetEnv),
    read from /proc on Linux and from ps's environment on macOS. A far end whose client has ended is handed to init,
    out of the sshd's tree, and is found here still; a process of the account's that merely names the port is not."""
    connection = rf"SSH_CONNECTION=127\.0\.0\.1 [0-9]+ 127\.0\.0\.1 {port}"
    home = f"HOME={folder}"
    found = []
    if sys.platform.startswith("linux"):
        for entry in Path("/proc").iterdir():
            if entry.name.isdigit():
                with contextlib.suppress(OSError):
                    environ = [each.decode(errors="replace") for each in (entry / "environ").read_bytes().split(b"\0")]
                    if home in environ and any(re.fullmatch(connection, each) for each in environ):
                        found.append(int(entry.name))
        return found
    listed = subprocess.run(
        ["ps", "-E", "-ww", "-o", "pid=,command=", "-U", str(os.getuid())], capture_output=True, text=True
    ).stdout
    for line in listed.splitlines():
        pid, _, rest = line.strip().partition(" ")
        named = re.search(rf"(?:\A|\s){connection}(?![0-9])", rest)
        if pid.isdigit() and named and re.search(rf"(?:\A|\s){re.escape(home)}(?=\s|\Z)", rest):
            found.append(int(pid))
    return found


def _working_in(folder: Path) -> list[int]:
    """Every process of this account's whose working folder is folder or under it, by another means than _sessions:
    /proc/<pid>/cwd on Linux, lsof's cwd on macOS. Each remote command of the trials' starts in the sshd's folder."""
    inside = os.path.realpath(folder)
    found = []
    if sys.platform.startswith("linux"):
        for entry in Path("/proc").iterdir():
            if entry.name.isdigit():
                with contextlib.suppress(OSError):
                    if entry.stat().st_uid == os.getuid():
                        cwd = os.readlink(entry / "cwd")
                        if cwd == inside or cwd.startswith(inside + os.sep):
                            found.append(int(entry.name))
        return found
    lsof = shutil.which("lsof", path=SYSTEM)
    assert lsof, "macOS has lsof in its system folders"
    listed = subprocess.run(
        [lsof, "-a", "-d", "cwd", "-u", str(os.getuid()), "-Fpn"], capture_output=True, text=True
    ).stdout
    pid = None
    for line in listed.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith("n") and pid is not None:
            cwd = os.path.realpath(line[1:])
            if cwd == inside or cwd.startswith(inside + os.sep):
                found.append(pid)
    return found


def _far(sshd: Sshd) -> list[int]:
    """The far end of each connection to the sshd: what is under it, and every process its sessions started."""
    under = set(proc.descendants(sshd.process.pid)) | set(_sessions(sshd.port, sshd.folder))
    return sorted(pid for pid in under if pid != sshd.process.pid and not _ended(pid))


def _looked(folder: Path, sshd: Sshd | None = None, job_id: str | None = None) -> dict:
    """What runs now that the trial made: every process whose command line names its folder (the run, its children
    and theirs, by their arguments), the sshd itself aside; and the far end of each connection to the sshd."""
    far = _far(sshd) if sshd is not None else []
    own = sshd.process.pid if sshd is not None else None
    near = [pid for pid in _by_argv(str(folder)) if pid != own and pid not in far and not _ended(pid)]
    found: dict = {"left": _ps(near, folder)}
    if job_id is not None:
        found["marked"] = sorted(pid for pid in near if _marked(pid, job_id))
    if sshd is not None:
        found["far end"] = _ps(far, folder)
    return found


def _kill(pids: list[int]) -> None:
    for pid in pids:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)


def _end_left(folder: Path, sshd: Sshd | None = None) -> None:
    """Whatever a trial left, ended: every process that names its folder, and every far end of the sshd's, but the
    sshd itself, which its fixture ends."""
    own = sshd.process.pid if sshd is not None else None
    _kill([pid for pid in _by_argv(str(folder)) if pid != own])
    if sshd is not None:
        _kill(_far(sshd))


def _system() -> dict:
    """The system a trial ran on."""
    ssh = subprocess.run([SSH, "-V"], capture_output=True, text=True).stderr.strip() if SSH else None
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "ansible-core": importlib.metadata.version("ansible-core"),
        "ssh": ssh,
    }


@pytest.fixture
def findings(request) -> Callable[[dict], Path]:
    """Write what a trial found as JSON into the folder --trials names, one file for the test, named after it."""
    folder = Path(request.config.getoption("--trials")).resolve()

    def write(found: dict) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^\w.-]+", "-", request.node.name).strip("-")
        path = folder / f"{name}.json"
        text = json.dumps({"trial": request.node.nodeid, "system": _system(), **found}, indent=2, sort_keys=True)
        path.write_text(text + "\n")
        return path

    return write


@pytest.fixture
def jobs_dir(home: Path) -> Path:
    """The jobs folder of the test's own fleet home, as fleet/paths.py names it."""
    return paths.jobs_dir(paths.home(REPO))


@pytest.fixture
def state(home: Path) -> Path:
    """The state folder of the test's own fleet home, which holds locks/."""
    return paths.state(paths.home(REPO))


# ---------------------------------------------------------------- an sshd of the test's own ----


class Sshd:
    """An sshd of the test's own on loopback: its process, port and folder (its sessions' home), the identity its host
    key is filed under in a known-hosts file of the test's own, and the words of an ssh that reaches it as a machine's
    ssh does (words), with the test's own key and nothing of the computer's or the person's configuration read."""

    def __init__(
        self, process: subprocess.Popen | None, port: int, folder: Path, account: str, identity: str, known: Path
    ) -> None:
        self.process = process
        self.port = port
        self.folder = folder
        self.account = account
        self.identity = identity
        self.known = known
        # Each remote command starts in the folder, where the session's HOME is too (SetEnv in its configuration).
        self.there = f"cd {shlex.quote(str(folder))} && "

    def words(self, forward: bool = False) -> list[str]:
        """ssh's words to the sshd, as ssh/runner.py's options() makes a machine's connection of its own
        (ControlPath=none) once its host key is pinned: its own calls (vm_ssh_args, MACHINE_FIRST, _pinned), so that
        the trials try what the product runs, with the test's key and no configuration file (-F /dev/null) first."""
        machine = types.SimpleNamespace(first_use=False, is_host=False)
        mine = [f"IdentityFile={checks.vm_ssh_word(self.folder / 'user')}", "IdentitiesOnly=yes"]
        mine += ["PasswordAuthentication=no"]
        return [
            str(SSH),
            *("-F", "/dev/null"),
            *shlex.split(checks.vm_ssh_args(self.identity, self.known)),
            *(word for option in runner.MACHINE_FIRST for word in ("-o", option)),
            *("-o", "ControlPath=none"),
            *runner._pinned(machine, forward),
            *(word for option in mine for word in ("-o", option)),
            *("-p", str(self.port), "-l", self.account),
        ]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _keypair(folder: Path, name: str) -> str:
    """A new ed25519 key at folder/name, no passphrase; its public line."""
    subprocess.run(
        [str(KEYGEN), "-q", "-t", "ed25519", "-N", "", "-C", f"trial-{name}", "-f", str(folder / name)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
    )
    return (folder / f"{name}.pub").read_text().strip()


def _answers(port: int) -> bool:
    with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
        return connection.recv(64).startswith(b"SSH-")
    return False


@pytest.fixture
def sshd(tmp_path: Path) -> Iterator[Sshd]:
    """An sshd of the test's own, run as this account on a free loopback port, with a host key, a key to log in with
    and a configuration in the test's folder: public keys alone, the account's own, its sessions' HOME the folder (so
    the shell's rc files are the folder's, never the account's), no ~/.ssh/rc and no environment of the account's read,
    local forwards allowed. Ended after the test, with everything under it and every process its sessions started."""
    if not (SSH and KEYGEN and SSHD):
        pytest.skip("this computer has no ssh, ssh-keygen or sshd in its system folders")
    folder = tmp_path / "sshd"
    folder.mkdir(mode=0o700)
    host = _keypair(folder, "host")
    (folder / "authorized_keys").write_text(_keypair(folder, "user") + "\n")
    identity = f"agent-warehouse-{uuid.uuid4()}"
    known = folder / "known_hosts"
    hostkeys.file(known, identity, hostkeys.parse(host), paths.state(paths.home(REPO)))
    account = pwd.getpwuid(os.getuid()).pw_name
    path = ""
    if TIMEOUT is None:
        (folder / "bin").mkdir()
        (folder / "bin" / "timeout").write_text(f"#!{sys.executable} -I\n{BOUNDS}")
        (folder / "bin" / "timeout").chmod(0o755)
        path = f" PATH={folder / 'bin'}{os.pathsep}{SYSTEM}"
    said = ""
    for _ in range(3):
        port = _free_port()
        (folder / "sshd_config").write_text(
            "\n".join(
                [
                    f"Port {port}",
                    "ListenAddress 127.0.0.1",
                    f"HostKey {folder / 'host'}",
                    f"AuthorizedKeysFile {folder / 'authorized_keys'}",
                    f"PidFile {folder / 'sshd.pid'}",
                    f"AllowUsers {account}",
                    f"SetEnv HOME={folder}{path}",
                    "PubkeyAuthentication yes",
                    "PasswordAuthentication no",
                    "KbdInteractiveAuthentication no",
                    "UsePAM no",
                    "StrictModes no",
                    "PermitUserRC no",
                    "PermitUserEnvironment no",
                    "AllowTcpForwarding local",
                    "X11Forwarding no",
                    "PermitTTY no",
                    "PrintMotd no",
                    "LogLevel VERBOSE",
                    "",
                ]
            )
        )
        log = folder / "sshd.log"
        with open(log, "wb") as out:
            process = subprocess.Popen(
                [str(SSHD), "-D", "-e", "-f", str(folder / "sshd_config")],
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        deadline = time.monotonic() + 15
        while process.poll() is None and time.monotonic() < deadline and not _answers(port):
            time.sleep(0.1)
        if process.poll() is None and _answers(port):
            break
        harness._end(process)
        said = log.read_text(errors="replace")
    else:
        pytest.fail(f"the test's own sshd did not answer on loopback:\n{said}")
    started = Sshd(process, port, folder, account, identity, known)
    try:
        yield started
    finally:
        _kill(_far(started))
        harness._end(process)
        _kill(_sessions(port, folder))
        deadline = time.monotonic() + 20
        while (left := [pid for pid in _working_in(folder) if not _ended(pid)]) and time.monotonic() < deadline:
            time.sleep(0.1)
        if left:
            shown = _ps(left, folder)
            _kill(left)
            pytest.fail(f"the sshd's sessions left what the far ends' finder did not end: {shown}")


# ---------------------------------------------------------------- a run of the rig's ----


def _rig_argv(config: dict) -> list[str]:
    return [sys.executable, "-I", "-c", RIG, json.dumps(config)]


def _config(folder: Path, name: str, mode: str, **given) -> dict:
    given = {"name": name, "mode": mode, "host": HOST, **given}
    return {"lib": str(LIB), "repo": str(REPO), "folder": str(folder), **given}


def _rig(
    home: Path, folder: Path, name: str, mode: str = "locks", *, session: bool = False, **given
) -> subprocess.Popen:
    """A run of the rig's in a child process, its standard output and error in <name>.out and <name>.err; in a session
    of its own where session, as a detached run is started."""
    temporary = folder / "tmp"
    temporary.mkdir(exist_ok=True)
    with open(folder / f"{name}.out", "wb") as out, open(folder / f"{name}.err", "wb") as err:
        return subprocess.Popen(
            _rig_argv(_config(folder, name, mode, **given)),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            env=environment(home, {"TMPDIR": str(temporary)}),
            start_new_session=session,
            preexec_fn=None if session else harness._default_signals,  # only signal, safe beside xdist's thread
        )


def _report(folder: Path, name: str, process: subprocess.Popen | None = None, within: float = 60) -> dict:
    """What a run of the rig's said, once it has said it; a failure, with its standard error, where it ended first or
    said nothing within the seconds given."""
    path = folder / f"{name}.json"
    deadline = time.monotonic() + within
    while not path.exists():
        if (process is not None and process.poll() is not None) or time.monotonic() > deadline:
            if path.exists():
                break
            err = folder / f"{name}.err"
            pytest.fail(f"the run {name} said nothing:\n{err.read_text(errors='replace') if err.exists() else ''}")
        time.sleep(0.02)
    return json.loads(path.read_text())


def _events(folder: Path, name: str) -> list[dict]:
    path = folder / f"{name}.events"
    return harness._json_lines(path)


def _release(folder: Path, name: str) -> None:
    (folder / f"{name}.release").write_text("")


def _record(jobs_dir: Path, job_id: str) -> dict | None:
    job = jobs.find(jobs_dir, job_id)
    if job is None:
        return None
    record = job.read()
    kept = ("verb", "command", "starter", "locks", "stop", "outcome", "exit", "why", "machine_outcomes", "waiting")
    return {"state": jobs.state(job), **{field: record.get(field) for field in kept}}


@pytest.fixture
def rigs(tmp_path: Path) -> Iterator[list[subprocess.Popen]]:
    """The runs a test starts, each ended with what is under it after the test, and anything left that names its
    folder."""
    started: list[subprocess.Popen] = []
    try:
        yield started
    finally:
        for process in started:
            if process.poll() is None:
                harness._end(process)
        _end_left(tmp_path)


def _play(folder: Path, tasks: list[tuple[str, float]]) -> Path:
    """A play of TASK's tasks, by name and seconds, over every host, its facts not gathered."""
    steps = [
        {"name": name, "ansible.builtin.command": {"argv": [sys.executable, "-c", TASK, str(folder), name, f"{wait}"]}}
        for name, wait in tasks
    ]
    play = folder / "play.yml"
    play.write_text(json.dumps([{"hosts": "all", "gather_facts": False, "tasks": steps}]))
    return play


def _children(folder: Path, sshd: Sshd | None, tasks: list[tuple[str, float]], kinds: tuple[str, ...]) -> dict:
    """The rig's words for a run of the children kinds names on the machine alpha: its play's stand-in host (harness's
    over the local connection), an identity with a key filed under it, which layer 1 asks for before it starts, and,
    where an sshd is given, the words of an ssh that reaches it and a free port for the forward."""
    hosts = harness._local_hosts(folder / "hosts", ["alpha"])
    connection = {**hosts["alpha"], "ansible_remote_tmp": str(folder / "remote-tmp")}
    if sshd is not None:
        identity, known = sshd.identity, sshd.known
    else:
        identity, known = f"agent-warehouse-{uuid.uuid4()}", folder / "known_hosts"
        keys = folder / "keys"
        keys.mkdir()
        hostkeys.file(known, identity, hostkeys.parse(_keypair(keys, "machine")), paths.state(paths.home(REPO)))
    given = {
        "names": ["alpha"],
        "kinds": list(kinds),
        "play": str(_play(folder, tasks)),
        "identity": identity,
        "address": ADDRESS,
        "known": str(known),
        "connection": connection,
        "asleep": ASLEEP,
        "bound": BOUND,
    }
    if sshd is not None:
        given.update(ssh=sshd.words(), ssh_forward=sshd.words(forward=True), there=sshd.there)
        given.update(sshd_port=sshd.port, forward_port=_free_port())
    return given


class _Terminal:
    """A pseudo-terminal of the trial's own whose session the run leads, read on a thread until the trial closes it,
    which hangs the run's terminal up as a closed window does."""

    def __init__(self) -> None:
        self.master, self.slave = pty.openpty()
        self.output = b""
        self._stop = threading.Event()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        while not self._stop.is_set():
            ready, _, _ = select.select([self.master], [], [], 0.1)
            if ready:
                try:
                    chunk = os.read(self.master, 65536)
                except OSError:
                    return
                if not chunk:
                    return
                self.output += chunk

    def close(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        self._reader.join(5)
        os.close(self.master)


@contextlib.contextmanager
def _run_with_children(
    home: Path, folder: Path, config: dict, *, at_a_terminal: bool = False
) -> Iterator[tuple[subprocess.Popen, _Terminal | None]]:
    """A children run of the rig's in a child process: at a pseudo-terminal of its own whose session it leads, or with
    its output in the trial's folder. Ended with what is under it, and anything left, after the block."""
    temporary = folder / "tmp"
    temporary.mkdir(exist_ok=True)
    argv = _rig_argv(_config(folder, "run", "children", **config))
    env = environment(home, {"TMPDIR": str(temporary)})
    terminal = _Terminal() if at_a_terminal else None
    if terminal is not None:
        process = subprocess.Popen(
            argv,
            stdin=terminal.slave,
            stdout=terminal.slave,
            stderr=terminal.slave,
            env=env,
            preexec_fn=harness._take_the_terminal,  # only signal, setsid and ioctl, safe beside xdist's thread
        )
        os.close(terminal.slave)
    else:
        with open(folder / "run.out", "wb") as out, open(folder / "run.err", "wb") as err:
            process = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                env=env,
                preexec_fn=harness._default_signals,  # only signal, safe beside xdist's thread
            )
    try:
        yield process, terminal
    finally:
        if terminal is not None:
            terminal.close()
        if process.poll() is None:
            harness._end(process)
        _end_left(folder)


def _said_on_err(folder: Path, terminal: _Terminal | None) -> bytes:
    if terminal is not None:
        return terminal.output
    err = folder / "run.err"
    return err.read_bytes() if err.exists() else b""


def _end(ending: str, process: subprocess.Popen, folder: Path, terminal: _Terminal | None) -> float:
    """The run ended the trial's way; when the end began, by the monotonic clock. A second Ctrl-C is sent once the run
    says it is stopping."""
    began = time.monotonic()
    if ending.startswith("Ctrl-C"):
        os.kill(process.pid, signal.SIGINT)
        if ending == "Ctrl-C twice":
            _until(lambda: STOPPING in _said_on_err(folder, terminal), "the run's first Ctrl-C taken")
            os.kill(process.pid, signal.SIGINT)
    elif ending == "a closed pseudo-terminal":
        assert terminal is not None
        terminal.close()
    else:
        os.kill(process.pid, getattr(signal, ending))
    return began


def _fleet_held(state: Path) -> bool:
    """Whether any process holds the fleet's lock: an exclusive lock on its file tried without waiting, and let go at
    once where it is taken (the probe locks.py's changing_run_lives was, which nothing of the engine asks now)."""
    try:
        probe = os.open(state / paths.LOCKS / locks.FLEET, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(probe)
    return False


def _waited(until: float) -> None:
    left = until - time.monotonic()
    if left > 0:
        time.sleep(left)


# ---------------------------------------------------------------- the sshd's sessions ----


@NEEDS_SSH
def test_the_sshd_s_sessions_have_the_test_s_folder_for_their_home_and_start_there(home, sshd, findings) -> None:
    # SetEnv HOME and each command's cd: the session's shell reads the rc files of the sshd's folder, never the
    # account's own, and runs the trial's command there; a far end is found by its session, whatever its parent.
    for name in (".bashrc", ".zshenv", ".profile"):
        (sshd.folder / name).write_text(f'printf x >> "$HOME/{name}.read"\n')
    asked = sshd.there + 'printf "%s|%s" "$HOME" "$(pwd -P)"'
    said = subprocess.run(
        [*sshd.words(), "--", "127.0.0.1", asked],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=environment(home, {}),
        timeout=60,
    )
    client = subprocess.Popen(
        [*sshd.words(), "--", "127.0.0.1", sshd.there + f"exec sleep {ASLEEP}"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=environment(home, {}),
    )
    asleep = f"sleep {ASLEEP}"

    def found() -> list[dict]:
        return _ps(_sessions(sshd.port, sshd.folder), sshd.folder)

    _until(lambda: any(row["command"] == asleep for row in found()), "the far end")
    client.kill()
    client.wait(30)
    time.sleep(3)
    left = found()
    under = set(proc.descendants(sshd.process.pid))
    outside = [row for row in left if row["command"] == asleep and row["pid"] not in under]
    working = _working_in(sshd.folder)
    read = sorted(path.name for path in sshd.folder.glob(".*.read"))
    findings(
        {
            "said": _shown(sshd.folder, said.stdout),
            "its errors": said.stderr[-2000:],
            "rc files read": read,
            "3 s after its client's SIGKILL, the far end": left,
            "the far end is under the sshd": any(row["pid"] in under for row in left),
            "the far end works in the sshd's folder": bool(outside) and {row["pid"] for row in outside} <= set(working),
        }
    )
    assert said.returncode == 0, said.stderr
    assert said.stdout == f"{sshd.folder}|{os.path.realpath(sshd.folder)}", said.stdout
    assert outside, left
    assert not any(row["pid"] in under for row in left), (left, under)
    assert {row["pid"] for row in outside} <= set(working), (outside, working)


@NEEDS_SSH
def test_the_far_ends_finder_takes_no_process_that_names_the_port_or_the_home_alone(sshd, tmp_path) -> None:
    # The teardown ends what _sessions finds: a process of the account's whose environment names the sshd's port but
    # not its folder for HOME (another sshd's far end on a port since reused), or its HOME but not its port, is not
    # the sshd's, and is neither found nor ended; one with both, as a session's, is found.
    other = tmp_path / "other"
    other.mkdir()
    connection = "127.0.0.1 40000 127.0.0.1 %d"
    planted = {
        "the port alone": {"SSH_CONNECTION": connection % sshd.port, "HOME": str(other)},
        "the home alone": {"SSH_CONNECTION": connection % (sshd.port + 1), "HOME": str(sshd.folder)},
        "both": {"SSH_CONNECTION": connection % sshd.port, "HOME": str(sshd.folder)},
    }
    sleep = shutil.which("sleep", path=SYSTEM)
    started = {name: subprocess.Popen([sleep, str(ASLEEP)], env=env, cwd=other) for name, env in planted.items()}
    try:
        pids = [process.pid for process in started.values()]
        _until(lambda: [row["command"] for row in _ps(pids, other)] == [f"{sleep} {ASLEEP}"] * 3, "the planted sleeps")
        found = _sessions(sshd.port, sshd.folder)
        assert [name for name, process in started.items() if process.pid in found] == ["both"], found
    finally:
        for process in started.values():
            process.kill()
            process.wait(30)


# ---------------------------------------------------------------- T-1: how an attached run ends ----


@NEEDS_SSH
@pytest.mark.parametrize("ending", ENDINGS)
def test_t1_what_each_end_of_an_attached_run_leaves_of_its_real_children(
    ending, home, jobs_dir, state, sshd, tmp_path, findings
) -> None:
    config = _children(tmp_path, sshd, [("t1", ASLEEP)], ("ansible", "ssh", "held", "forward"))
    with _run_with_children(home, tmp_path, config, at_a_terminal=ending == "a closed pseudo-terminal") as (
        process,
        terminal,
    ):
        said = _report(tmp_path, "run", process, within=180)
        before = _looked(tmp_path, sshd, said["job"])
        began = _end(ending, process, tmp_path, terminal)
        samples = {}
        for second in SAMPLES:
            _waited(began + second)
            samples[str(second)] = {
                **_looked(tmp_path, sshd, said["job"]),
                "run lives": process.poll() is None,
                "a changing run holds the fleet's lock": _fleet_held(state),
            }
        status = process.poll()
        record = _record(jobs_dir, said["job"])
    findings(
        {
            "ending": ending,
            "children": said["pids"],
            "before the end": before,
            "after": samples,
            "the run's status": status,
            "the record": record,
            "said": _shown(tmp_path, _said_on_err(tmp_path, terminal).decode(errors="replace"))[-4000:],
        }
    )
    assert record is not None, said
    # The ssh step's far end, which no end of the run reaches (experiment 37), ends by its own bound there.
    step = f"timeout {BOUND} "

    def bounded(row: dict) -> bool:
        return row["command"].startswith(step) or f"/{step}" in row["command"]

    assert any(bounded(row) for row in samples["1"]["far end"]), samples["1"]
    assert not [row for row in samples["30"]["far end"] if bounded(row)], samples["30"]
    # The forward's far end reads the end of the pipe the run held, however the run ended (experiment 26; review 196,
    # finding 3): at the first sample its run is gone, nothing of the forward is left on either side.
    gone = next((str(second) for second in SAMPLES if not samples[str(second)]["run lives"]), str(SAMPLES[-1]))
    far, forward = shlex.join(runner._far_end(ASLEEP)), said["pids"]["forward"]
    assert not [row for row in samples[gone]["left"] if row["pid"] == forward], (gone, samples[gone])
    assert not [row for row in samples[gone]["far end"] if far in row["command"]], (gone, samples[gone])
    if ending == "SIGKILL":
        assert record["state"] == "lost" and record["outcome"] is None, record
        assert not samples["1"]["a changing run holds the fleet's lock"], samples["1"]
        return
    assert record["outcome"] == "cancelled", record
    assert samples["36"]["left"] == [], samples["36"]
    assert status is not None, "the run still lived 36 s after its end began"


# ---------------------------------------------------------------- T-3: an Ansible child whose run is gone ----


def _ended_within(process: subprocess.Popen, seconds: float, at: float) -> float | None:
    """When process ended, in seconds after at (a time.time()), waiting for it at most seconds; None if it lives."""
    try:
        process.wait(seconds)
    except subprocess.TimeoutExpired:
        return None
    return round(time.time() - at, 3)


def _began(folder: Path, name: str, part: str) -> float | None:
    path = folder / f"{name}.{part}"
    return float(path.read_text()) if path.exists() and path.read_text() else None


def _left_in(directory: Path, folder: Path) -> dict:
    """What the run's own directory still holds: each file's name and size, and the last of what the play printed."""
    if not directory.is_dir():
        return {}
    files = sorted(path for path in directory.rglob("*") if path.is_file())
    found: dict = {"files": {str(path.relative_to(directory)): path.stat().st_size for path in files}}
    printed = [path for path in files if path.suffix not in (".yml", ".cfg", ".json")]
    if printed:
        largest = max(printed, key=lambda path: path.stat().st_size)
        found["printed"] = _shown(folder, largest.read_text(errors="replace")[-1500:])
    return found


@NEEDS_KEYGEN
@pytest.mark.parametrize("ending", ["SIGKILL", "SIGTERM"])
def test_t3_what_an_ansible_child_does_once_its_run_is_gone(ending, home, jobs_dir, rigs, tmp_path, findings) -> None:
    tasks = [(name, STEP) for name in ("t1", "t2", "t3")]
    config = _children(tmp_path, None, tasks, ("ansible",))
    with _run_with_children(home, tmp_path, config) as (process, _):
        said = _report(tmp_path, "run", process, within=180)
        playbook = said["pids"]["ansible"]
        time.sleep(1)
        workers = [pid for pid in proc.descendants(playbook) if not _ended(pid)]
        before = _looked(tmp_path, job_id=said["job"])
        at = time.time()
        began = _end(ending, process, tmp_path, None)
        if ending != "SIGKILL":
            run_ended = _ended_within(process, 30, at)
        rigs.append(_rig(home, tmp_path, "second", names=["alpha"], hold=0))
        second = _report(tmp_path, "second", rigs[-1])
        if ending == "SIGKILL":
            run_ended = _ended_within(process, 30, at)
        second["playbook lived"] = not _ended(playbook)
        second["t1 had ended"] = _began(tmp_path, "t1", "ended") is not None
        playbook_ended = None
        workers_ended: dict[int, float] = {}
        while time.monotonic() < began + WATCHED:
            if playbook_ended is None and _ended(playbook):
                playbook_ended = time.time() - at
            for pid in workers:
                if pid not in workers_ended and _ended(pid):
                    workers_ended[pid] = time.time() - at
            if playbook_ended is not None and len(workers_ended) == len(workers):
                break
            time.sleep(0.2)
        after = _looked(tmp_path, job_id=said["job"])
        record = _record(jobs_dir, said["job"])
    markers = {
        f"{name}.{part}": (round(when - at, 2) if (when := _began(tmp_path, name, part)) is not None else None)
        for name, _ in tasks
        for part in ("began", "ended")
    }
    findings(
        {
            "ending": ending,
            "the run ended, in seconds after the end": run_ended,
            "the second run started": "once the first had ended" if ending != "SIGKILL" else "at once",
            "the play's tasks, by when each began and ended, in seconds after the end": markers,
            "the playbook ended, in seconds after the end": playbook_ended and round(playbook_ended, 2),
            "its workers, and when each ended": {str(pid): round(when, 2) for pid, when in workers_ended.items()},
            "its workers": workers,
            "before the end": before,
            f"{WATCHED} s after the end": after,
            "a second run on the same machine": {**second, "at": round(second["at"] - at, 3)},
            "the record": record,
            "the run's directory": _left_in(Path(said["directory"]), tmp_path),
        }
    )
    assert run_ended is not None, f"the run still lived 30 s after its {ending}"
    assert second["took"] is True, second
    if ending == "SIGTERM":
        assert record is not None and record["outcome"] == "cancelled", record
        assert playbook_ended is not None, "the ladder's SIGTERM left the play running"
        assert markers["t2.began"] is None, markers


# ---------------------------------------------------------------- T-8: the locks from several processes ----


def _took(report: dict) -> bool:
    return report.get("took") is True


def _refusals(tmp_path: Path, names: list[str]) -> list[dict]:
    return [_report(tmp_path, name) for name in names]


def test_t8_two_runs_on_two_machines_go_side_by_side(home, rigs, tmp_path, findings) -> None:
    rigs.append(_rig(home, tmp_path, "alpha", names=["alpha"]))
    alpha = _report(tmp_path, "alpha", rigs[-1])
    rigs.append(_rig(home, tmp_path, "beta", names=["beta"]))
    beta = _report(tmp_path, "beta", rigs[-1])
    findings({"alpha": alpha, "beta": beta})
    assert _took(alpha) and _took(beta), (alpha, beta)


@pytest.mark.parametrize(
    "second",
    [{"names": ["alpha"]}, {"names": ["alpha"], "only": "configure"}],
    ids=["two runs on one machine", "a create and a configure of one name"],
)
def test_t8_a_second_run_on_one_machine_is_refused_at_once_naming_the_first(
    second, home, rigs, tmp_path, findings
) -> None:
    rigs.append(_rig(home, tmp_path, "first", names=["alpha"]))
    first = _report(tmp_path, "first", rigs[-1])
    asked = time.time()
    rigs.append(_rig(home, tmp_path, "second", names=["alpha"], values=second))
    refused = _report(tmp_path, "second", rigs[-1])
    status = rigs[-1].wait(30)
    findings({"first": first, "second": refused, "its status": status, "refused within": refused["at"] - asked})
    assert _took(first) and not _took(refused), refused
    assert refused["holder"] == first["job"] and f"aw cancel {first['job']}" in refused["refused"], refused


def test_t8_a_run_of_the_whole_fleet_and_runs_on_machines_keep_each_other_out(home, rigs, tmp_path, findings) -> None:
    rigs.append(_rig(home, tmp_path, "alpha", names=["alpha"]))
    alpha = _report(tmp_path, "alpha", rigs[-1])
    rigs.append(_rig(home, tmp_path, "fleet-refused", names=[]))
    fleet_refused = _report(tmp_path, "fleet-refused", rigs[-1])
    _release(tmp_path, "alpha")
    rigs[0].wait(30)
    rigs.append(_rig(home, tmp_path, "fleet", names=[]))
    fleet = _report(tmp_path, "fleet", rigs[-1])
    rigs.append(_rig(home, tmp_path, "beta", names=["beta"]))
    beta = _report(tmp_path, "beta", rigs[-1])
    findings({"alpha": alpha, "the fleet beside alpha": fleet_refused, "the fleet": fleet, "beta beside it": beta})
    assert _took(alpha) and not _took(fleet_refused), fleet_refused
    assert _took(fleet) and not _took(beta), beta
    assert beta["holder"] == fleet["job"], beta


def test_t8_exclusive_beside_a_run_and_a_run_beside_exclusive(home, rigs, tmp_path, findings) -> None:
    rigs.append(_rig(home, tmp_path, "alpha", names=["alpha"]))
    alpha = _report(tmp_path, "alpha", rigs[-1])
    rigs.append(_rig(home, tmp_path, "host-refused", "exclusive", command="aw host pve2"))
    host_refused = _report(tmp_path, "host-refused", rigs[-1])
    _release(tmp_path, "alpha")
    rigs[0].wait(30)
    rigs.append(_rig(home, tmp_path, "host", "exclusive", command="aw host pve2"))
    host = _report(tmp_path, "host", rigs[-1])
    rigs.append(_rig(home, tmp_path, "beta", names=["beta"]))
    beta = _report(tmp_path, "beta", rigs[-1])
    findings({"alpha": alpha, "host beside alpha": host_refused, "host": host, "beta beside host": beta})
    assert not _took(host_refused) and _took(host) and not _took(beta), (host_refused, beta)
    assert "aw host pve2" not in beta["refused"], beta


@pytest.mark.parametrize("signum", [signal.SIGKILL, signal.SIGTERM, signal.SIGHUP], ids=lambda each: each.name)
def test_t8_a_holder_killed_holds_nothing_at_once(signum, home, jobs_dir, state, rigs, tmp_path, findings) -> None:
    rigs.append(_rig(home, tmp_path, "holder", names=["alpha"]))
    holder = _report(tmp_path, "holder", rigs[-1])
    killed = time.monotonic()
    os.kill(rigs[-1].pid, signum)
    while rigs[-1].poll() is None and time.monotonic() < killed + HOLDER_ENDS:
        time.sleep(0.001)
    reaped = time.monotonic() if rigs[-1].poll() is not None else None
    where = None
    if reaped is None:
        os.kill(rigs[-1].pid, signal.SIGUSR1)
        time.sleep(1)
        where = _shown(tmp_path, (tmp_path / "holder.err").read_text(errors="replace"))[-6000:]
        harness._end(rigs[-1])
    ended = time.monotonic()
    while _fleet_held(state) and time.monotonic() < ended + 10:
        time.sleep(0.001)
    free = time.monotonic()
    rigs.append(_rig(home, tmp_path, "next", names=["alpha"]))
    after = _report(tmp_path, "next", rigs[-1])
    findings(
        {
            "holder": holder,
            "signal": signum.name,
            "its status": rigs[0].returncode,
            "the record": _record(jobs_dir, holder["job"]),
            "reaped, in ms after the signal": reaped and round((reaped - killed) * 1000, 1),
            f"where its threads were, {HOLDER_ENDS} s after the signal": where,
            "the fleet's lock free, in ms after the signal": round((free - killed) * 1000, 1),
            "the next run on alpha": after,
        }
    )
    assert reaped is not None, where
    assert _took(after), after


def _steps(events: list[dict], section: str) -> dict[str, float]:
    return {event["step"]: event["at"] for event in events if event.get("section") == section}


def test_t8_the_two_sections_wait_their_turn_under_contention(home, jobs_dir, rigs, tmp_path, findings) -> None:
    nextid, template = f"nextid-{HOST}", f"template-{HOST}"
    rigs.append(_rig(home, tmp_path, "first", names=["alpha"], sections=[{"word": "nextid", "hold": 4}], hold=0))
    _until(lambda: "entered" in _steps(_events(tmp_path, "first"), nextid), "the first run in the next id's section")
    rigs.append(_rig(home, tmp_path, "second", names=["beta"], sections=[{"word": "nextid", "hold": 0.2}], hold=0))
    second = _report(tmp_path, "second", rigs[-1])
    _until(lambda: "asked" in _steps(_events(tmp_path, "second"), nextid), "the second run at the section")
    time.sleep(0.5)
    waiting = (_record(jobs_dir, second["job"]) or {}).get("waiting")
    shared = [{"word": "template", "shared": True, "hold": 4}]
    rigs.append(_rig(home, tmp_path, "clone-a", names=["gamma"], sections=shared, hold=0))
    rigs.append(_rig(home, tmp_path, "clone-b", names=["delta"], sections=shared, hold=0))
    _until(
        lambda: all("entered" in _steps(_events(tmp_path, name), template) for name in ("clone-a", "clone-b")),
        "both clones in the template's section",
    )
    rigs.append(_rig(home, tmp_path, "build", names=["eps"], sections=[{"word": "template", "hold": 0.2}], hold=0))
    for process in rigs:
        process.wait(60)
    first, second_steps = _steps(_events(tmp_path, "first"), nextid), _steps(_events(tmp_path, "second"), nextid)
    clones = [_steps(_events(tmp_path, name), template) for name in ("clone-a", "clone-b")]
    build = _steps(_events(tmp_path, "build"), template)
    findings(
        {
            "the next id": {"first": first, "second": second_steps, "the second's record while it waits": waiting},
            "the template": {"clones": clones, "build": build},
            "the second entered, in ms after the first left": round(1000 * (second_steps["entered"] - first["left"])),
            "the build entered, in ms after the last clone left": round(
                (build["entered"] - max(clone["left"] for clone in clones)) * 1000, 1
            ),
        }
    )
    assert second_steps["entered"] >= first["left"], (first, second_steps)
    assert waiting is not None and nextid in json.dumps(waiting), waiting
    assert max(clone["entered"] for clone in clones) < min(clone["left"] for clone in clones), clones
    assert build["entered"] >= max(clone["left"] for clone in clones), (clones, build)


def test_t8_a_detached_run_holds_its_own_locks(home, jobs_dir, rigs, tmp_path, findings) -> None:
    rigs.append(_rig(home, tmp_path, "detached", names=["alpha"], detached=True, session=True))
    away = _report(tmp_path, "detached", rigs[-1])
    rigs.append(_rig(home, tmp_path, "here", names=["alpha"]))
    here = _report(tmp_path, "here", rigs[-1])
    _release(tmp_path, "detached")
    status = rigs[0].wait(30)
    findings({"detached": away, "a run at a terminal beside it": here, "its status": status})
    assert _took(away) and away["starter"] == {"kind": "detach"}, away
    assert not _took(here) and here["holder"] == away["job"], here
    assert (_record(jobs_dir, away["job"]) or {}).get("outcome") == "succeeded"


def test_t8_twenty_runs_at_once_on_one_machine_let_exactly_one_through(home, rigs, tmp_path, findings) -> None:
    go = tmp_path / "go"
    names = [f"run-{each:02d}" for each in range(20)]
    for name in names:
        rigs.append(_rig(home, tmp_path, name, names=["alpha"], go=str(go), hold=3))
    _until(
        lambda: all(any(event.get("step") == "ready" for event in _events(tmp_path, name)) for name in names),
        "the twenty ready",
        120,
    )
    go.write_text("")
    reports = _refusals(tmp_path, names)
    took = [report for report in reports if _took(report)]
    sentences: dict[str, int] = {}
    for report in reports:
        if not _took(report):
            form = "names its holder" if report.get("holder") else "starting or ending: try again"
            sentences[form] = sentences.get(form, 0) + 1
    begun = [event["at"] for name in names for event in _events(tmp_path, name) if event.get("step") == "begins"]
    findings(
        {
            "took": len(took),
            "refused": sentences,
            "begun within, in ms": round((max(begun) - min(begun)) * 1000, 1),
            "reports": reports,
        }
    )
    assert len(took) == 1, reports
