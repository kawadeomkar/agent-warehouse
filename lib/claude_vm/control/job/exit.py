"""The program a job's unit runs after its stop: systemd's result written into the job's exit record whether or not the
job wrote one, the outcome the job's own but where its unit ended it or it wrote none, and then an end event too. It
finds the job by the marker the job left, and never takes the control group for empty (§16.11)."""

from __future__ import annotations

import json
import os
import stat
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Final

from claude_vm import store
from claude_vm.control import names
from claude_vm.control.job import main as job
from claude_vm.control.job import units
from claude_vm.runs import job as runs
from claude_vm.schema import patterns
from claude_vm.text import plain_text

MARKER_MOST: Final = 64
BY_UNIT: Final[Mapping[str, str]] = MappingProxyType(
    {
        "timeout": "it ran past a time limit of its unit",
        "watchdog": "it stopped answering its unit's watchdog",
        "oom-kill": "the kernel ended it for want of memory",
    }
)


def ended(record: Mapping[str, object], result: str, code: str, status: str) -> tuple[str, str] | None:
    """The outcome and why the exit record takes from systemd's result, code and status; None where it keeps the
    job's own."""
    own = record.get("outcome")
    if result in BY_UNIT and own != "succeeded":
        return "failed", f"systemd ended the job: {BY_UNIT[result]}."
    if own in runs.OUTCOMES:
        return None
    return "failed", f"The job ended without saying how: systemd says {result} ({code}, {status})."


def main(environ: Mapping[str, str] = os.environ, state: Path = Path(names.JOBS_STATE)) -> int:
    """The record of the job the unit's marker names written: 0 where it is, or where there is no marker to read."""
    found = _marker(environ.get("RUNTIME_DIRECTORY", ""))
    if found is None:
        return 0
    folder = state / found
    record = job.document(folder / runs.RECORD, os.getuid())
    said = (plain_text(environ.get(name, "")) for name in ("SERVICE_RESULT", "EXIT_CODE", "EXIT_STATUS"))
    result, code, status = said
    decided = ended(record, result, code, status)
    record["systemd"] = {"result": result, "code": code, "status": status}
    record.setdefault("id", found)
    try:
        if decided is not None:
            outcome, why = decided
            exited = int(status) if code == "exited" and status.isdigit() else None
            record.update(outcome=outcome, why=why, exit=exited, ended=time.time())
            events = job.Events(folder)
            events.add("end", None, why, outcome=outcome)
            events.close()
        store.replace(folder / runs.RECORD, json.dumps(record, indent=2) + "\n", mode_if_new=job.MODE)
    except (OSError, job.Refused) as error:
        print(f"{names.JOB}: job {found}'s record was not written: {plain_text(error)}", file=sys.stderr)
        return 1
    return 0


def _marker(runtime: str) -> str | None:
    if not os.path.isabs(runtime):
        return None
    try:
        handle = os.open(Path(runtime) / units.MARKER, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return None
    with os.fdopen(handle, "rb") as stream:
        if not stat.S_ISREG(os.fstat(handle).st_mode):
            return None
        said = stream.read(MARKER_MOST).decode(errors="replace").strip()
    return said if patterns.full("job_id", said) else None


if __name__ == "__main__":
    sys.exit(main())
