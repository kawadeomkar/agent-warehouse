"""X56's starter: the engine's own, claude_vm.runs.detached.detach (main 155cedc9), which starts standin.py as a detached
run (runs/children.py's start_detached: a session of its own, standard input /dev/null, its output one pipe, the
signals at their defaults), reads it until `started <id>`, prints the job's ID and the two lines that follow and stop
it, and exits 0. Every argument is handed to standin.py; X56_AW_LIB names the engine's lib/ folder."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.environ.get("X56_AW_LIB", ""))

from claude_vm.runs import detached  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))

sys.exit(detached.detach([sys.executable, "-I", os.path.join(HERE, "standin.py"), *sys.argv[1:]], dict(os.environ)))
