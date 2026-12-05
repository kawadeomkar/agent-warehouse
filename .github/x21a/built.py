"""X21a: what the product's own check (lib/claude_vm/cli/release.py's verify) says of one tag.

    AGENT_WAREHOUSE_HOME=<a folder of the trial's> python3.14 built.py <aw tree> <git tree> <tag> <signers>

Prints None where it passes, or its refusing sentence. As tests/unit/test_aw_release_signature.py calls it.
"""

import asyncio
import os
import pathlib
import sys

checkout, tree, tag, signers = sys.argv[1:]
sys.path.insert(0, str(pathlib.Path(checkout) / "lib"))

from claude_vm.cli import release
from claude_vm.fleet import paths
from claude_vm.runs import job as jobs

job = jobs.create(paths.jobs_dir(paths.home(checkout)), "install", "aw install", None, [], {"kind": "terminal"}, True)
try:
    print(asyncio.run(release.verify(job, tree, tag, signers, dict(os.environ))))
finally:
    jobs.drop(job)
