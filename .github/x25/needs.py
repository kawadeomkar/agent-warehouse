"""X25's macOS half: what one run needed of the computer, where the Linux half read it with strace, which macOS has no
form of (dtruss needs System Integrity Protection off): needs.py <spy log> <label> <vendors' sink log> <its first line>.

- started: each program of the spy's list (run.sh's SPIED) that the run started by its name on PATH, as the stand-in of
  that name first on PATH logged it, by the label the run was given. A program started by its absolute path, or from
  a PATH the run built without the spy's folder, is not seen.
- vendors asked: each vendor's name a connection to the loopback sink was made for, from the sink's log, the lines
  written since the run began: every vendor's name leads there (/etc/hosts), so that none is reached.
No argument of any program is printed."""

import sys
from collections import Counter

spy, label, sink, first = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
ran = Counter()
try:
    with open(spy, errors="replace") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 2 and parts[0] == label:
                ran[parts[1]] += 1
except FileNotFoundError:
    pass
asked = Counter()
try:
    with open(sink, errors="replace") as f:
        for line in f.readlines()[first:]:
            parts = line.split()
            if len(parts) >= 3:
                asked[f"{parts[2]}:{parts[1]}"] += 1
except FileNotFoundError:
    pass
print("started:", ", ".join(sorted(f"{n}" + (f" x{c}" if c > 1 else "") for n, c in ran.items())) or "none")
print("vendors asked:", ", ".join(sorted(f"{n}" + (f" x{c}" if c > 1 else "") for n, c in asked.items())) or "none")
