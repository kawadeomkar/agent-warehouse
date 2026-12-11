"""X47's scrub: every line the run prints, on its way into the job's log, with what names the machine, the account
or the repository's owner taken out.

    /bin/bash x47/run.sh 2>&1 | python3 -I x47/scrub.py

The replacements are plain strings, the longest first, read from the patterns file the run writes (one "from<TAB>to"
a line, ~/x47/scrub.tsv, or X47_SCRUB), read again whenever it changes, since the run learns some of them only as it
goes (the tag's signer once the tag is cloned); and from the start: this machine's host name and the owner's login the
job's environment names. Then any e-mail address, as a last guard. Python 3.9 or later, the standard library alone.
"""

import os
import re
import socket
import sys

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
SHORTEST = 4


def builtin():
    pairs = []
    for name in ("GITHUB_REPOSITORY_OWNER", "GITHUB_ACTOR", "GITHUB_TRIGGERING_ACTOR"):
        value = os.environ.get(name, "")
        if len(value) >= SHORTEST:
            pairs += [(value, "<owner>"), (value.lower(), "<owner>")]
    host = socket.gethostname()
    for each in (host, host.split(".")[0]):
        if len(each) >= SHORTEST:
            pairs.append((each, "<host>"))
    return pairs


def read(path):
    pairs = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                src, tab, dst = line.rstrip("\n").partition("\t")
                if tab and len(src) >= SHORTEST:
                    pairs.append((src, dst))
    except OSError:
        pass
    return pairs


def main():
    path = os.environ.get("X47_SCRUB") or os.path.join(os.path.expanduser("~"), "x47", "scrub.tsv")
    fixed = builtin()
    seen = None
    pairs = sorted(fixed, key=lambda pair: -len(pair[0]))
    out = sys.stdout
    for raw in sys.stdin.buffer:
        try:
            stat = os.stat(path)
            mark = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            mark = None
        if mark != seen:
            seen = mark
            pairs = sorted(fixed + read(path), key=lambda pair: -len(pair[0]))
        line = raw.decode("utf-8", errors="replace")
        for src, dst in pairs:
            if src in line:
                line = line.replace(src, dst)
        line = EMAIL.sub("<email>", line)
        out.write(line)
        out.flush()


if __name__ == "__main__":
    main()
