"""just clean's part of the fleet's state folder (docs/architecture/engine/8-runs.md §16.8): runs/prune.py's clean.

<python> -I tools/clean_state.py, as the recipe runs it: exit 0, or 1, nothing removed, where the fleet's home is not
known or a run, or one write of a verb, holds the fleet's lock."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))  # the controller's package (docs/architecture/custom-code.md §7.10)
import claude_vm

claude_vm.own(str(ROOT / "lib"))  # this checkout's package, never another's that sys.path had first

from claude_vm.fleet import paths
from claude_vm.runs import locks, prune

COMMAND = "just clean"


def main() -> int:
    try:
        cleaned = prune.clean(ROOT, COMMAND)
    except (paths.Refused, locks.Held) as refused:
        print(f"error: the fleet's state folder is left as it is: {refused}", file=sys.stderr)
        return 1
    for said in cleaned.said:
        print(said, file=sys.stderr)
    print(
        f"Deleted {len(cleaned.jobs)} ended job(s) and {len(cleaned.directories)} folder(s) of the fleet's state"
        " folder; its locks, and the jobs that still run, are kept."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
