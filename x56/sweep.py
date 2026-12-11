"""X56's sweep: the engine's claude_vm.runs.prune.prune (main 155cedc9) over a jobs folder, with no log folder, the
retention given (LOG_RETENTION_DAYS) and its clock `--ahead` days on, since the prune takes only what is whole days past
it. Prints each job's state before, and what the prune deleted and said, as one JSON line."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.environ.get("X56_AW_LIB", ""))

from claude_vm.runs import job as jobs  # noqa: E402
from claude_vm.runs import prune  # noqa: E402

given = argparse.ArgumentParser()
given.add_argument("--jobs", required=True)
given.add_argument("--retention", default="14")
given.add_argument("--ahead", type=float, default=0.0)
a = given.parse_args()
before = {job.id: {"state": jobs.state(job), "directory": job.read().get("directory")} for job in jobs.listed(a.jobs)}
done = prune.prune(None, Path(a.jobs), a.retention, now=time.time() + a.ahead * prune.DAY)
print(json.dumps({
    "before": before, "retention": a.retention, "ahead_days": a.ahead,
    "jobs": done.jobs, "directories": [str(p) for p in done.directories], "said": done.said,
    "left": {d: os.path.lexists(d) for d in (v["directory"] for v in before.values()) if d},
}, sort_keys=True))
