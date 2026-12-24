"""Two roots racing on the adoption marker's compare-and-write, and a writer killed before its rename, as root on a
container, run by driver.py (docs/architecture/testing.md §11.3; X75's B2, B5 and C1).

`swap_race.py <trials>`: for each trial two writers, each its own process, swap the marker with the one token both
read, released at one moment: over a marker (B2), and where the marker's folder is missing (B5). Then a plain write
killed by SIGKILL before its rename, its temporary file left, and a swap with the token of the marker before it (C1).
One line of JSON: each part's trials, how many held, and the first of those that did not.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import sys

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
B = b"adopted as race on 2026-12-07\nfleet=0c8d5e7a-1b2c-4d3e-9f40-5a6b7c8d9e0f\ncontroller=none\n"
C = b"adopted as race on 2026-12-08\nfleet=9a1b2c3d-4e5f-4a6b-8c7d-0e1f2a3b4c5d\ncontroller=none\n"
NAMES = {A: "A", B: "B", C: "C"}
FOLDER = os.path.join("/", *marker.FOLDER)
# A live writer's temporary file: pid 1, the container's init, never ends.
LIVE = f".{marker.NAME}.1.0123456789abcdef"
KEPT = 5


def _token(content: bytes) -> str:
    return marker.DIGEST + hashlib.sha256(content).hexdigest()


def _stands() -> str:
    try:
        with open(os.path.join(FOLDER, marker.NAME), "rb") as last:
            return NAMES.get(last.read(), "other")
    except OSError as error:
        return type(error).__name__


def _released(content: bytes, expect: str, gate: int) -> tuple[int, int]:
    """A child that waits on gate, then swaps content in expecting expect: its pid and the pipe its answer comes on."""
    out, into = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(out)
        code = 0
        try:
            os.read(gate, 1)
            os.write(into, json.dumps(marker.swap(content, expect)).encode())
        except BaseException:
            code = 1
        os._exit(code)
    os.close(into)
    return pid, out


def _raced(start: bytes | None) -> dict:
    """One trial: the marker start, or no folder where None, then B and C swapped in at once with its token."""
    if start is None:
        shutil.rmtree(FOLDER, ignore_errors=True)
        expect = marker.ABSENT
    else:
        marker.write(start)
        expect = marker.look()[1]["now"]
    gate, release = os.pipe()
    racers = [_released(content, expect, gate) for content in (B, C)]
    os.write(release, b"go")
    os.close(release)
    os.close(gate)
    answers = []
    for pid, out in racers:
        chunks = []
        while chunk := os.read(out, 65536):
            chunks.append(chunk)
        os.close(out)
        _, code = os.waitpid(pid, 0)
        answers.append(json.loads(b"".join(chunks)) if code == 0 else [None, {"failed": "the child ended badly"}])
    statuses = [status for status, _ in answers]
    won = [content for content, (status, _) in zip((B, C), answers, strict=True) if status == marker.DONE]
    lost = [line for status, line in answers if status == marker.DIFFERS]
    held = (
        sorted(statuses) == [marker.DONE, marker.DIFFERS]
        and _stands() == NAMES[won[0]]
        and lost == [{"error": "differs", "now": _token(won[0])}]
        and sorted(os.listdir(FOLDER)) == [marker.NAME]
    )
    return {"held": held, "answers": answers, "stands": _stands(), "left": sorted(os.listdir(FOLDER))}


def _part(trials: int, start: bytes | None) -> dict:
    found = [_raced(start) for _ in range(trials)]
    missed = [trial for trial in found if not trial["held"]]
    return {"trials": trials, "held": trials - len(missed), "missed": missed[:KEPT]}


def _killed() -> dict:
    """A plain write of B killed before its rename, a live writer's temporary file beside it, then C swapped in with
    A's token: what the kill left, the swap's answer, and what stands after it."""
    marker.write(A)
    with open(os.path.join(FOLDER, LIVE), "wb"):
        pass
    pid = os.fork()
    if pid == 0:
        marker.os.rename = lambda *given, **named: os.kill(os.getpid(), signal.SIGKILL)
        marker.write(B)
        os._exit(0)
    _, code = os.waitpid(pid, 0)
    litter = sorted(name for name in os.listdir(FOLDER) if name not in (marker.NAME, LIVE))
    killed = os.WIFSIGNALED(code) and os.WTERMSIG(code) == signal.SIGKILL
    before = _stands()
    answer = marker.swap(C, _token(A))
    left = sorted(os.listdir(FOLDER))
    os.unlink(os.path.join(FOLDER, LIVE))
    shapely = len(litter) == 1 and marker.LITTER.fullmatch(litter[0]) is not None
    held = (
        killed
        and shapely
        and before == "A"
        and answer == (marker.DONE, {"changed": True})
        and left == sorted([marker.NAME, LIVE])
        and _stands() == "C"
    )
    return {"held": held, "killed": killed, "litter": litter, "before": before, "answer": answer, "left": left}


def main(trials: int) -> int:
    raced = {"b2": _part(trials, A), "b5": _part(trials, None), "c1": _killed()}
    shutil.rmtree(FOLDER, ignore_errors=True)
    print(json.dumps(raced))
    return 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1])))
