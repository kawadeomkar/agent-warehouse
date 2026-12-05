"""X25's macOS half: one command as a person runs it, within a limit: drive25.py <output> <plan> <seconds> <words...>.

With the plan `-` it runs with no terminal: standard input /dev/null, its output in <output>, its error in
<output>.err. Otherwise it runs at a pseudo-terminal of its own (160 by 50), with a person at it: the plan is a JSON
list of [awaited text, keys, raw], each used once, whichever appears first; once the text (escape sequences left out,
white space one space) appears after the last step's, the keys are typed one by one, once the terminal is raw where raw
is true. A key "\\r" is Enter. Both streams are the terminal's, in <output> (and as written, in <output>.raw).

At the limit a terminal is sent Ctrl-C, and a run with no terminal SIGINT; eight seconds on, its session is ended.
The exit status is the command's (124 where the limit ended it, as timeout's)."""

import fcntl
import json
import os
import pty
import re
import select
import signal
import struct
import subprocess
import sys
import termios
import time

out, plan_file, limit, *words = sys.argv[1:]
deadline = time.monotonic() + float(limit)


def end(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGINT)
    except OSError:
        pass
    for _ in range(80):
        time.sleep(0.1)
        try:
            os.killpg(pid, 0)
        except OSError:
            return
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass


if plan_file == "-":
    with open(out, "wb") as o, open(out + ".err", "wb") as e:
        child = subprocess.Popen(words, stdin=subprocess.DEVNULL, stdout=o, stderr=e, start_new_session=True)
        try:
            rc = child.wait(timeout=max(1.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            end(child.pid)
            child.wait()
            sys.stderr.write("x25: the run did not end in time\n")
            sys.exit(124)
    sys.exit(rc % 256)

with open(plan_file) as f:
    plan = json.load(f)
CSI = re.compile(rb"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[=>()][0-9A-B]?")
pid, master = pty.fork()
if pid == 0:
    try:
        os.execvp(words[0], words)
    finally:
        os._exit(127)
fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 160, 0, 0))
raw, at, late = b"", 0, False


def plain() -> bytes:
    return re.sub(rb"\s+", b" ", CSI.sub(b"", raw))


while True:
    if time.monotonic() >= deadline:
        late = True
        break
    ready, _, _ = select.select([master], [], [], 0.2)
    if ready:
        try:
            chunk = os.read(master, 65536)
        except OSError:
            break
        if not chunk:
            break
        raw += chunk
    seen = plain()
    due = []
    for i, (text, _, israw) in enumerate(plan):
        where = seen.find(text.encode(), at)
        if where >= 0 and (not israw or not termios.tcgetattr(master)[3] & termios.ICANON):
            due.append((where, i))
    if due:
        where, i = min(due)
        text, keys, _ = plan.pop(i)
        at = where + len(text.encode())
        time.sleep(0.5)
        for key in keys:
            os.write(master, key.encode())
            time.sleep(0.2)
if late:
    try:
        os.write(master, b"\x03")
    except OSError:
        pass
    time.sleep(8)
    end(pid)
    sys.stderr.write("x25: the run did not end in time\n")
try:
    while select.select([master], [], [], 2)[0]:
        chunk = os.read(master, 65536)
        if not chunk:
            break
        raw += chunk
except OSError:
    pass
_, status = os.waitpid(pid, 0)
with open(out, "wb") as o:
    o.write(CSI.sub(b"", raw).replace(b"\r\n", b"\n").replace(b"\r", b"\n"))
with open(out + ".raw", "wb") as o:
    o.write(raw)
if plan:
    sys.stderr.write(f"x25: never asked: {[step[0] for step in plan]}\n")
sys.exit(124 if late else os.waitstatus_to_exitcode(status) % 256)
