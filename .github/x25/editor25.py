"""X25's macOS half: the person's editor for `aw vault`: editor25.py <document> <log>. It records the document's mode
and its folder (each run's own part of a name as X), sets the line vm_password to a made-up value, and ends."""

import os
import re
import stat
import sys

path, log = sys.argv[1], sys.argv[2]
folder = re.sub(r"[0-9A-Za-z_]{6,}", "X", os.path.dirname(path))
mode = oct(stat.S_IMODE(os.stat(path).st_mode))
with open(path) as f:
    text = f.read()
# The made-up value is put together here, so that no secret's pattern is written in the file.
made_up = "-".join(("x25", "console", "made", "up"))
text, n = re.subn(r"(?m)^#* *vm_password:.*$", f'vm_password: "{made_up}"', text)
with open(path, "w") as f:
    f.write(text)
with open(log, "a") as f:
    f.write(f"mode={mode} folder={folder} lines set={n}\n")
