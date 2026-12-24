"""Readers racing two writers of the adoption marker, as root on a container, run by driver.py
(docs/architecture/testing.md §11.3).

`race.py <account> <seconds>`: two writers replace the marker with A and with C as fast as they can, each through the
helper's own marker.py's write, while a reader as the account reads it through marker_read.py's read, the one the
helper's marker-read and aw status's probe make, for the seconds given. One line of JSON: how many reads and writes,
what the reads saw (A, C, or `changed`, the name replaced between the look and the open), how many saw anything else,
the names left in the marker's folder, and which marker stands last.
"""

from __future__ import annotations

import base64
import json
import os
import pwd
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# marker.py imports its reading half and the walk as the helper's script defines them.
for _package in ("ansible", "ansible.module_utils"):
    sys.modules[_package] = type(sys)(_package)

import marker_read
import walk

sys.modules["ansible.module_utils.marker_read"] = marker_read
sys.modules["ansible.module_utils.walk"] = walk

import marker

A = b"adopted as race on 2026-12-06\nfleet=6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b\ncontroller=none\n"
C = b"adopted as race on 2026-12-06\nfleet=0c8d5e7a-1b2c-4d3e-9f40-5a6b7c8d9e0f\ncontroller=none\n"
NAMES = {A: "A", C: "C"}


def _forked(work) -> tuple[int, int]:
    """work() run in a child of its own, its result read back as JSON through a pipe: the child's pid and the pipe."""
    out, into = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(out)
        code = 0
        try:
            os.write(into, json.dumps(work()).encode())
        except BaseException:
            code = 1
        os._exit(code)
    os.close(into)
    return pid, out


def _writer(content: bytes, until: float):
    def work() -> dict:
        writes = failed = 0
        while time.monotonic() < until:
            status, _ = marker.write(content)
            writes += 1
            failed += status != marker.DONE
        return {"writes": writes, "failed": failed}

    return work


def _reader(account: str, until: float):
    def work() -> dict:
        found = pwd.getpwnam(account)
        os.setgid(found.pw_gid)
        os.setuid(found.pw_uid)
        reads = half = 0
        seen: set[str] = set()
        while time.monotonic() < until:
            got = marker_read.read()
            reads += 1
            if got["state"] == "present":
                label = NAMES.get(base64.b64decode(got["data"]), "other")
            else:
                label = got.get("reason", got["state"])
            if label not in ("A", "C", "changed"):
                half += 1
            seen.add(label)
        return {"reads": reads, "half": half, "seen": sorted(seen)}

    return work


def main(account: str, seconds: float) -> int:
    status, _ = marker.write(A)
    if status != marker.DONE:
        return 1
    until = time.monotonic() + seconds
    children = [_forked(_writer(A, until)), _forked(_writer(C, until)), _forked(_reader(account, until))]
    results = []
    for pid, out in children:
        chunks = []
        while chunk := os.read(out, 65536):
            chunks.append(chunk)
        os.close(out)
        _, code = os.waitpid(pid, 0)
        results.append(json.loads(b"".join(chunks)) if code == 0 else {"failed": "the child ended badly"})
    first, second, read = results
    folder = os.path.join("/", *marker.FOLDER)
    with open(os.path.join(folder, marker.NAME), "rb") as last:
        stands = NAMES.get(last.read(), "other")
    print(json.dumps({**read, "writers": [first, second], "left": sorted(os.listdir(folder)), "last": stands}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], float(sys.argv[2])))
