"""The program a job's unit runs after its stop: systemd's result, code and status written into the file the job made in
its unit's runtime directory and handed the service, which writes them into the job's exit record once the unit is gone
(service/starter.py) as the unit's word: the job could have written that file too, so they decide nothing. The jobs'
folder is out of the unit's reach (§16.11)."""

from __future__ import annotations

import json
import os
import stat
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from claude_vm.control import names
from claude_vm.control.job import units
from claude_vm.text import plain_text

SAID: Final = (("result", "SERVICE_RESULT"), ("code", "EXIT_CODE"), ("status", "EXIT_STATUS"))


def main(environ: Mapping[str, str] = os.environ) -> int:
    """systemd's result written: 0 where it is, or where the job made no file for it; 1, said, where its file is none
    of the job's."""
    runtime = environ.get("RUNTIME_DIRECTORY", "")
    if not os.path.isabs(runtime):
        return 0
    said = json.dumps({key: plain_text(environ.get(name, "")) for key, name in SAID}).encode()
    try:
        handle = os.open(Path(runtime) / units.RESULT, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return 0
    except OSError as error:
        print(f"{names.JOB}: systemd's result was not written: {plain_text(error)}", file=sys.stderr)
        return 1
    try:
        seen = os.fstat(handle)
        if not stat.S_ISREG(seen.st_mode) or seen.st_uid != os.getuid():
            print(f"{names.JOB}: the job's {units.RESULT} is no file of its own.", file=sys.stderr)
            return 1
        os.ftruncate(handle, 0)
        os.pwrite(handle, said, 0)
    finally:
        os.close(handle)
    return 0


if __name__ == "__main__":
    sys.exit(main())
