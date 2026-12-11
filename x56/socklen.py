"""X56's socket paths: the longest ControlPath ssh takes on this system, and whether a control socket at each path a run
could use opens.

    socklen.py bound --base <folder> --lengths 84,86,... --key <k> --user <u> --port <p>
    socklen.py paths --key <k> --user <u> --port <p> <path>...

bound: for each length, a folder is made under --base so that `<folder>/s` is exactly that many bytes; a master is
opened there to this computer's own sshd, checked, then closed with -O exit. paths: the same for each path given, as
it is (its folder made at 0700 where missing, removed after where this made it). Each try is one JSON line: the
length, ssh's exit statuses and words, whether the socket was there, and the engine's route.socket_fits (main
155cedc9) for it."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.environ.get("X56_AW_LIB", ""))

from claude_vm import route  # noqa: E402


def attempt(path: str, a: argparse.Namespace) -> dict[str, object]:
    ssh = ["ssh", "-F", "/dev/null", "-i", a.key, "-l", a.user, "-p", a.port, "-o", "BatchMode=yes",
           "-o", "IdentitiesOnly=yes", "-o", "UserKnownHostsFile=/dev/null", "-o", "StrictHostKeyChecking=no",
           "-o", "LogLevel=ERROR", "-o", f"ControlPath={path}", "-o", "ControlPersist=30"]
    opened = subprocess.run([*ssh, "-o", "ControlMaster=yes", "-N", "-f", "127.0.0.1"],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    check = subprocess.run([*ssh, "-O", "check", "127.0.0.1"], stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=10)
    there = os.path.exists(path)
    subprocess.run([*ssh, "-O", "exit", "127.0.0.1"], stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    return {"path": path, "length": len(os.fsencode(path)), "socket_fits": route.socket_fits(path),
            "open_rc": opened.returncode, "open_said": opened.stderr.strip()[-240:], "check_rc": check.returncode,
            "check_said": check.stderr.strip()[-160:], "socket_there": there}


def main() -> int:
    given = argparse.ArgumentParser()
    given.add_argument("what", choices=("bound", "paths"))
    given.add_argument("rest", nargs="*")
    given.add_argument("--base", default=tempfile.gettempdir())
    given.add_argument("--lengths", default="84,85,86,87,88,90,96,100,102,103,104,105")
    given.add_argument("--key", required=True)
    given.add_argument("--user", required=True)
    given.add_argument("--port", default="22")
    a = given.parse_args()
    if a.what == "bound":
        for length in (int(n) for n in a.lengths.split(",")):
            top = tempfile.mkdtemp(prefix="x56-len-", dir=a.base)
            pad = length - len(os.fsencode(top)) - len("/s") - 1
            if pad < 1:
                print(json.dumps({"length": length, "skipped": "the base is too long"}), flush=True)
                shutil.rmtree(top)
                continue
            folder = os.path.join(top, "d" * pad)
            os.mkdir(folder, 0o700)
            path = os.path.join(folder, "s")
            assert len(os.fsencode(path)) == length, (path, length)
            print(json.dumps(attempt(path, a)), flush=True)
            shutil.rmtree(top, ignore_errors=True)
        return 0
    for path in a.rest:
        folder = os.path.dirname(path)
        made = not os.path.isdir(folder)
        if made:
            os.makedirs(folder, 0o700)
        print(json.dumps(attempt(path, a)), flush=True)
        if made:
            shutil.rmtree(folder, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
