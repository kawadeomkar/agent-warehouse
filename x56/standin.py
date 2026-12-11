"""X56's stand-in run: a detached run as agent-warehouse's engine (main 155cedc9) makes one, around an SSH master in a
control directory of the job's own.

    python -I standin.py --jobs <folder> [--control cp|<absolute path>] [--vm-user <name>] [--port <n>] ...

start.py starts it through the engine's own starter (claude_vm.runs.detached.detach). It calls detached.begin(), makes
its job with runs.job.create (the starter detached.starter() gives, not attached), its directory with runs.rundir.make
(mkdtemp under the per-user temporary directory, never inside XDG_RUNTIME_DIR), names a scratch known-hosts file there
with rundir.path_for, and makes `cp/` in it at 0700: a control directory of this job's own (L13's question), or the one
given by an absolute path. It opens an SSH master to the stand-in VM, this computer's own sshd, with ControlPath
<control>/<checks.vm_control_name>-%r-%p and ControlPersist as the engine keeps a connection (route.PERSIST, 120 s),
writes its facts, and says it is under way with detached.under_way(job), which points its standard output and error
away. Then it beats once a second until `finish` appears in its job's folder (a normal end) or a SIGTERM or SIGHUP
comes (a stop). At either end it closes its own master (-O exit: the directory is the job's alone), removes its
directory (rundir.remove), writes its end (job.emit) and records what was left. A SIGKILL leaves everything for the
sweep (runs.prune). Every fact is JSON in the job's folder, never in the run directory: `x56.json` at the start,
`beat` each second, `end.json` at the end.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.environ.get("X56_AW_LIB", ""))

from claude_vm import checks, route  # noqa: E402
from claude_vm.runs import detached, rundir  # noqa: E402
from claude_vm.runs import job as jobs  # noqa: E402

STOP: list[int] = []


def write(path: Path, value: object) -> None:
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n")
    os.replace(part, path)


def alive(pid: int | None) -> bool:
    """Whether pid is a living process: signal 0 answers, and ps does not call it a zombie."""
    if pid is None:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    stat = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(stat) and not stat.startswith("Z")


def main() -> int:
    given = argparse.ArgumentParser()
    given.add_argument("--jobs", required=True)
    given.add_argument("--key", required=True)
    given.add_argument("--vm-user", required=True)
    given.add_argument("--address", default="127.0.0.1")
    given.add_argument("--port", default="22")
    given.add_argument("--control", default="cp", help="the control directory: a name in the run directory, or a path")
    given.add_argument("--persist", default=os.environ.get("X56_PERSIST", str(route.PERSIST)))
    a = given.parse_args()

    signal.signal(signal.SIGTERM, lambda number, _: STOP.append(number))
    signal.signal(signal.SIGHUP, lambda number, _: STOP.append(number))

    detached.begin()
    job = jobs.create(a.jobs, "x56", "x56 stand-in", None, [], detached.starter(), attached=False)
    made = rundir.make(job)
    # A name is a folder of the run directory; an absolute path is a control directory of the job's own elsewhere,
    # made here and removed at the end.
    control = Path(a.control) if a.control.startswith("/") else made / a.control
    os.mkdir(control, 0o700)
    os.chmod(control, 0o700)
    known = rundir.path_for(job, "known_hosts")
    name = checks.vm_control_name("", a.address)
    socket = control / f"{name}-{a.vm_user}-{a.port}"
    ssh = [
        "ssh", "-F", "/dev/null", "-i", a.key, "-p", a.port, "-l", a.vm_user,
        "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "LogLevel=ERROR",
        "-o", f"UserKnownHostsFile={known}", "-o", "StrictHostKeyChecking=accept-new", "-o", "HostKeyAlias=x56-vm",
        "-o", f"ControlPath={control}/{name}-%r-%p", "-o", f"ControlPersist={a.persist}",
    ]
    with open(job.folder / "ssh.err", "ab") as err:
        opened = subprocess.run([*ssh, "-o", "ControlMaster=yes", "-N", "-f", a.address],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, timeout=30)
    check = subprocess.run([*ssh, "-O", "check", a.address], stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=10)
    master = int(check.stderr.split("pid=")[1].split(")")[0]) if "pid=" in check.stderr else None
    session = subprocess.run([*ssh, "-o", "ControlMaster=no", a.address, "echo over-the-master"],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
    facts = {
        "id": job.id, "pid": os.getpid(), "ppid": os.getppid(), "pgid": os.getpgid(0), "sid": os.getsid(0),
        "uid": os.getuid(), "platform": sys.platform,
        "tempdir": tempfile.gettempdir(), "TMPDIR": os.environ.get("TMPDIR"),
        "XDG_RUNTIME_DIR": os.environ.get("XDG_RUNTIME_DIR"), "parent": rundir.parent(),
        "directory": str(made), "directory_bytes": len(os.fsencode(str(made))), "recorded": job.read().get("directory"),
        "mode": oct(os.stat(made).st_mode & 0o777), "owner": os.stat(made).st_uid,
        "control": str(control), "socket": str(socket), "socket_bytes": len(os.fsencode(str(socket))),
        "socket_fits": route.socket_fits(socket), "known_hosts": str(known), "persist": a.persist,
        "master_open_rc": opened.returncode, "master_check": check.stderr.strip()[-200:], "master_pid": master,
        "session_over_master": session.stdout.strip(), "socket_is_there": os.path.exists(socket),
        "starter": job.read().get("starter"),
    }
    write(job.folder / "x56.json", facts)
    detached.under_way(job)

    finish = job.folder / "finish"
    while not STOP and not finish.exists():
        ok = subprocess.run([*ssh, "-O", "check", a.address], stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=10).returncode == 0
        write(job.folder / "beat", {"t": time.time(), "directory": made.exists(), "master": ok})
        time.sleep(1)

    outcome, status, why = ("succeeded", 0, "finished") if not STOP else ("cancelled", 128 + STOP[0], f"signal {STOP[0]}")
    exited = subprocess.run([*ssh, "-O", "exit", a.address], stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=10)
    for _ in range(50):
        if not alive(master):
            break
        time.sleep(0.1)
    removed = rundir.remove(job)
    if a.control.startswith("/"):
        shutil.rmtree(control, ignore_errors=True)
    job.emit("end", None, why, outcome=outcome, exit=status)
    write(job.folder / "end.json", {
        "t": time.time(), "outcome": outcome, "exit": status, "master_exit": exited.stderr.strip()[-200:],
        "master_alive_after": alive(master), "removed": removed, "directory_after": made.exists(),
        "socket_after": os.path.lexists(socket), "control_after": os.path.lexists(control),
    })
    return 0


if __name__ == "__main__":
    sys.exit(main())
