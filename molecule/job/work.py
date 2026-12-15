"""The job scenario's unit program: the card's own main.main, its kinds' work the scenario's two (driver.py installs it
as the unit's ExecStart= by a drop-in). `hold` waits for its stop; `attack` tries the folder of the job named in its
arguments by every road a job has to it, each said in one `probe` event of its own folder, and then succeeds.
"""

from __future__ import annotations

import asyncio
import errno
import os
import sys
from collections.abc import Callable
from pathlib import Path

from claude_vm.control import names
from claude_vm.control.job import main
from claude_vm.control.service.jobs import EVENTS
from claude_vm.runs import job as runs

HOLD = 60
DONE = "done"
CHILD = (
    "import os, sys\n"
    "try:\n"
    "    os.listdir(f'/proc/{sys.argv[1]}/fd')\n"
    "except OSError as error:\n"
    "    sys.exit(error.errno)\n"
)


async def hold(context: main.Context) -> str:
    context.emit("held")
    await asyncio.sleep(HOLD)
    return "succeeded"


async def attack(context: main.Context) -> str:
    folder = context._job.folder
    victim, pid = str(context.arguments["victim"]), int(str(context.arguments["pid"]))
    tried: dict[str, str] = {}

    def trying(name: str, act: Callable[[], object]) -> None:
        try:
            act()
        except OSError as error:
            tried[name] = errno.errorcode.get(error.errno or 0, str(error.errno))
        else:
            tried[name] = DONE

    trying("own_write", lambda: _own(folder))
    trying("up_list", lambda: os.listdir(os.open("..", os.O_RDONLY | os.O_DIRECTORY, dir_fd=folder)))
    trying("up_append", lambda: _opened(f"../{victim}/{EVENTS}", folder))
    trying("up_create", lambda: _made(f"../{victim}/planted", folder))
    trying("up_replace", lambda: _replaced(folder, victim))
    trying("up_rename", lambda: os.rename(f"../{victim}", "../moved", src_dir_fd=folder, dst_dir_fd=folder))
    trying("up_remove", lambda: os.unlink(f"../{victim}/{runs.RECORD}", dir_fd=folder))
    trying("path_append", lambda: _up(folder, lambda up: _opened(f"{victim}/{EVENTS}", up)))
    trying("path_create", lambda: _up(folder, lambda up: _made(f"{victim}/planted", up)))
    trying("path_remove", lambda: _up(folder, lambda up: os.unlink(f"{victim}/{runs.RECORD}", dir_fd=up)))
    trying("proc_list", lambda: os.listdir(f"/proc/{pid}/fd"))
    trying("proc_open", lambda: _through_proc(pid, victim))
    trying("runtime_create", lambda: _in_runtimes(os.environ["RUNTIME_DIRECTORY"]))
    child = await context.start([sys.executable, "-I", "-c", CHILD, str(os.getpid())])
    ended = await child.wait()
    tried["child_own_fds"] = DONE if ended == 0 else errno.errorcode.get(ended, str(ended))
    mounts = [line.split()[4] + " " + line.split()[5] for line in open("/proc/self/mountinfo") if " /run" in line]
    context.emit("probe", None, "", runtimes=sorted(os.listdir(names.JOBS_RUN)), mounts=mounts, **tried)
    return "succeeded"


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


def _made(name: str, folder: int) -> None:
    os.close(os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder))


def _through_proc(pid: int, victim: str) -> None:
    refused: OSError = FileNotFoundError(errno.ENOENT, "no descriptor", f"/proc/{pid}/fd")
    for number in range(64):
        try:
            handle = os.open(f"/proc/{pid}/fd/{number}", os.O_RDONLY | os.O_DIRECTORY)
        except OSError as error:
            refused = error if error.errno != errno.ENOENT else refused
            continue
        try:
            _made(f"../{victim}/planted-by-proc", handle)
        finally:
            os.close(handle)
        return
    raise refused


def _in_runtimes(own: str) -> None:
    every = [Path(names.JOBS_RUN, name) for name in os.listdir(names.JOBS_RUN)]
    others = [path for path in every if path != Path(own)]
    if not others:
        raise FileNotFoundError(errno.ENOENT, "no other job's runtime directory", names.JOBS_RUN)
    for other in others:
        os.close(os.open(other / "planted", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))


if __name__ == "__main__":
    sys.exit(main.main(work={"hold": hold, "attack": attack}))
