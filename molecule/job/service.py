"""The job scenario's service: the card's starter, as the service's account on the container, starting the job that
holds and then the one that tries it, the holder's pid and its child's in the trier's arguments, cancelling the
holder once the trier has ended, and waiting for both units to be gone, so that the starter writes each exit record;
then starting a job whose inputs.json is its own account's, which must refuse. One line of JSON: each step's word, an
error as its type and text.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

from claude_vm.control import names
from claude_vm.control.service import jobs, starter
from claude_vm.runs import job as runs

HOLDER, TRIER, OWN = "0123456789abcdef", "fedcba9876543210", "00000000ffffffff"
WAIT = 60


async def gone(units: starter.Units, job: str) -> bool:
    deadline = time.monotonic() + WAIT
    while time.monotonic() < deadline:
        if not await units.alive(job):
            return True
        await asyncio.sleep(0.2)
    return False


def pids(folder: Path) -> tuple[int, int]:
    """The holder's pid, from its record, and its child's, from its `held` event, once both are written."""
    deadline = time.monotonic() + WAIT
    while time.monotonic() < deadline:
        try:
            found = json.loads((folder / runs.RECORD).read_text()).get("pid")
            lines = (folder / jobs.EVENTS).read_text().splitlines()
            held = [json.loads(line).get("data", {}) for line in lines if '"held"' in line]
        except (OSError, ValueError):
            found, held = None, []
        child = held[0].get("child") if held else None
        if isinstance(found, int) and isinstance(child, int):
            return found, child
        time.sleep(0.1)
    raise TimeoutError(f"no pid in {folder}")


async def run(said: dict[str, object]) -> None:
    state = Path(names.JOBS_STATE)
    units = starter.Units(folder=state)
    jobs._made(state / HOLDER, json.dumps({"method": "hold", "arguments": {}}).encode())
    await units.start(HOLDER, state / HOLDER, "hold", {})
    said["holder"] = "started"
    held, child = await asyncio.to_thread(pids, state / HOLDER)
    asked = {"victim": HOLDER, "pid": held, "child": child}
    jobs._made(state / TRIER, json.dumps({"method": "attack", "arguments": asked}).encode())
    await units.start(TRIER, state / TRIER, "attack", asked)
    said["trier"] = "started"
    said["trier gone"] = await gone(units, TRIER)
    said["holder alive"] = await units.alive(HOLDER)
    said["cancel"] = await units.cancel(HOLDER, "the scenario")
    said["holder gone"] = await gone(units, HOLDER)
    # a folder of the service's whose inputs.json is the job's account's, as a job could have put there: refused
    try:
        await units.start(OWN, state / OWN, "hold", {})
    except starter.NotStarted:
        said["own inputs"] = "refused"
    else:
        said["own inputs"] = "started"
        await units.cancel(OWN, "the scenario")
        await gone(units, OWN)


def main() -> None:
    os.umask(0o077)
    said: dict[str, object] = {}
    try:
        asyncio.run(run(said))
    except Exception as error:
        said["error"] = f"{type(error).__name__}: {error}"
    print(json.dumps(said))


if __name__ == "__main__":
    main()
