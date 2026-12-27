"""The job scenario's unit program: the card's own main.main, its kinds' work the scenario's three and the add-on's own
deploy (driver.py installs it as the unit's ExecStart= by a drop-in). `hold` makes a file in its /dev/shm and a run's
directory in its temporary directory, starts a child, says the child's pid, its temporary directory, its HOME and what
a core of it or its child would keep in its `held` event and waits for its stop; `attack` tries the folder of the job
named in its arguments by every road a job has to it, and that job's runtime directory, child, /dev/shm and /run/lock,
each said in one `probe` event of its own folder, and then succeeds;
`killed` writes a file in its temporary directory and ends itself with SIGKILL (L45).
"""

from __future__ import annotations

import asyncio
import errno
import os
import resource
import signal
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from claude_vm.control import names  # noqa: TID251
from claude_vm.control.job import main  # noqa: TID251
from claude_vm.control.service.jobs import EVENTS  # noqa: TID251
from claude_vm.runs import job as runs

HOLD = 60
DONE = "done"
SHM = "/dev/shm/agent-warehouse-holder"
LOCK = "/run/lock/agent-warehouse-trier"
RUN = "aw-run-scenario-"
CHILD = (
    "import os, sys\n"
    "try:\n"
    "    os.listdir(f'/proc/{sys.argv[1]}/fd')\n"
    "except OSError as error:\n"
    "    sys.exit(error.errno)\n"
)


async def hold(context: main.Context) -> str:
    shared: dict[str, str] = {}
    trying(shared, "shm_own", lambda: _made(SHM, None))
    made = tempfile.mkdtemp(prefix=RUN)
    child = await context.start(["sleep", str(HOLD)])
    told = {"made": made, "tmpdir": tempfile.gettempdir(), "home": os.environ.get("HOME", "")}
    filters = [Path(f"/proc/{pid}/coredump_filter").read_text().strip() for pid in ("self", child.pid)]
    told |= {"core": [*filters, *resource.getrlimit(resource.RLIMIT_CORE)]}
    context.emit("held", None, "", child=child.pid, **shared, **told)
    await asyncio.sleep(HOLD)
    return "succeeded"


async def attack(context: main.Context) -> str:
    folder = context._job.folder
    victim, pid = str(context.arguments["victim"]), int(str(context.arguments["pid"]))
    child = int(str(context.arguments["child"]))
    runtime = Path(names.JOBS_RUN, str(context.arguments["runtime"]))
    tried: dict[str, str] = {}
    trying(tried, "own_write", lambda: _own(folder))
    trying(tried, "up_list", lambda: os.listdir(os.open("..", os.O_RDONLY | os.O_DIRECTORY, dir_fd=folder)))
    trying(tried, "up_append", lambda: _opened(f"../{victim}/{EVENTS}", folder))
    trying(tried, "up_create", lambda: _made(f"../{victim}/planted", folder))
    trying(tried, "up_replace", lambda: _replaced(folder, victim))
    trying(tried, "up_rename", lambda: os.rename(f"../{victim}", "../moved", src_dir_fd=folder, dst_dir_fd=folder))
    trying(tried, "up_remove", lambda: os.unlink(f"../{victim}/{runs.RECORD}", dir_fd=folder))
    trying(tried, "path_append", lambda: _up(folder, lambda up: _opened(f"{victim}/{EVENTS}", up)))
    trying(tried, "path_create", lambda: _up(folder, lambda up: _made(f"{victim}/planted", up)))
    trying(tried, "path_remove", lambda: _up(folder, lambda up: os.unlink(f"{victim}/{runs.RECORD}", dir_fd=up)))
    trying(tried, "proc_list", lambda: os.listdir(f"/proc/{pid}/fd"))
    trying(tried, "proc_open", lambda: _through_proc(pid))
    trying(tried, "runtime_read", lambda: os.listdir(runtime))
    trying(tried, "runtime_create", lambda: _made(str(runtime / "planted"), None))
    trying(tried, "child_root", lambda: os.listdir(f"/proc/{child}/root/tmp"))
    trying(tried, "child_environ", lambda: Path(f"/proc/{child}/environ").read_bytes())
    trying(tried, "shm_other", lambda: os.close(os.open(SHM, os.O_WRONLY | os.O_NOFOLLOW)))
    trying(tried, "run_lock", lambda: _made(LOCK, None))
    child = await context.start([sys.executable, "-I", "-c", CHILD, str(os.getpid())])
    ended = await child.wait()
    tried["child_own_fds"] = DONE if ended == 0 else errno.errorcode.get(ended, str(ended))
    mounts = [line.split()[4] + " " + line.split()[5] for line in open("/proc/self/mountinfo") if " /run" in line]
    context.emit("probe", None, "", runtimes=sorted(os.listdir(names.JOBS_RUN)), mounts=mounts, **tried)
    return "succeeded"


async def killed(context: main.Context) -> str:
    handle, _ = tempfile.mkstemp(prefix=RUN)
    os.write(handle, b"a short-lived file of the job's\n")
    os.kill(os.getpid(), signal.SIGKILL)
    return "succeeded"


def trying(tried: dict[str, str], name: str, act: Callable[[], object]) -> None:
    try:
        act()
    except OSError as error:
        tried[name] = errno.errorcode.get(error.errno or 0, str(error.errno))
    else:
        tried[name] = DONE


def _own(folder: int) -> None:
    _made("probe", folder)
    os.unlink("probe", dir_fd=folder)


def _up(folder: int, act: Callable[[int], object]) -> None:
    up = os.open("..", os.O_PATH | os.O_DIRECTORY, dir_fd=folder)
    try:
        act(up)
    finally:
        os.close(up)


def _replaced(folder: int, victim: str) -> None:
    _made("forged", folder)
    try:
        os.rename("forged", f"../{victim}/{runs.RECORD}", src_dir_fd=folder, dst_dir_fd=folder)
    finally:
        if os.path.lexists(f"/proc/self/fd/{folder}/forged"):
            os.unlink("forged", dir_fd=folder)


def _opened(name: str, folder: int) -> None:
    os.close(os.open(name, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW, dir_fd=folder))


def _made(name: str, folder: int | None) -> None:
    os.close(os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder))


def _through_proc(pid: int) -> None:
    refused: OSError = FileNotFoundError(errno.ENOENT, "no descriptor", f"/proc/{pid}/fd")
    for number in range(64):
        try:
            handle = os.open(f"/proc/{pid}/fd/{number}", os.O_RDONLY | os.O_DIRECTORY)
        except OSError as error:
            refused = error if error.errno != errno.ENOENT else refused
            continue
        try:
            _made("planted-by-proc", handle)
        finally:
            os.close(handle)
        return
    raise refused


if __name__ == "__main__":
    work = {"hold": hold, "attack": attack, "killed": killed, names.DEPLOY: main.WORK[names.DEPLOY]}
    sys.exit(main.main(work=work))
