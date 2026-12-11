"""X56: the job's log scrubbed as it is written, line by line, from standard input to standard output.

The per-account folder of /var/folders (its two names) is masked with as many X's as it has characters, so every
length stays what it was; the runner's host names become <host>; the owner of the repository this branch is pushed to
becomes <owner>; an IPv4 address other than the loopback's becomes <address>. Nothing else is changed."""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys

names = {socket.gethostname(), socket.gethostname().split(".")[0]}
if sys.platform == "darwin":
    for key in ("ComputerName", "LocalHostName", "HostName"):
        try:
            names.add(subprocess.run(["scutil", "--get", key], capture_output=True, text=True, timeout=5).stdout.strip())
        except (OSError, subprocess.SubprocessError):
            pass
HOSTS = sorted((n for n in names if len(n) >= 6), key=len, reverse=True)
OWNER = os.environ.get("GITHUB_REPOSITORY_OWNER", "")
FOLDERS = re.compile(r"(/var/folders/)([^/\s]+)/([^/\s]+)")
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
KEPT = {"127.0.0.1", "0.0.0.0"}


def scrub(line: str) -> str:
    line = FOLDERS.sub(lambda m: m.group(1) + "X" * len(m.group(2)) + "/" + "X" * len(m.group(3)), line)
    for name in HOSTS:
        line = re.sub(re.escape(name), "<host>", line, flags=re.IGNORECASE)
    if len(OWNER) >= 3:
        line = re.sub(re.escape(OWNER), "<owner>", line, flags=re.IGNORECASE)
    return IPV4.sub(lambda m: m.group(0) if m.group(0) in KEPT else "<address>", line)


for raw in sys.stdin.buffer:
    sys.stdout.write(scrub(raw.decode("utf-8", "replace")))
    sys.stdout.flush()
