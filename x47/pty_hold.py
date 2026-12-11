"""X47's terminal: a line run at a pseudo-terminal of the trial's own, in the clean environment case.py gives, held at
its question until the run says so, then ended by a Ctrl-C typed there, as a person would.

    python3 -I x47/pty_hold.py --home <home> --label <label> --ready <file> --release <file> [--limit <s>] -- <line>

It writes <ready> once the program has said something and then gone quiet for 1.5 s (it waits at its question), and
types Ctrl-C once <release> exists or the limit has passed; where the program is still there 15 s after that, a
second Ctrl-C, then Enter, then its process group gets SIGTERM, then SIGKILL, and it says which ended it. Then it prints what the terminal
showed, escape sequences taken out, and the exit status. Python 3.9 or later, the standard library alone.
"""

import argparse
import fcntl
import os
import pty
import select
import signal
import struct
import sys
import termios
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import case  # noqa: E402  (the clean environment and the plain text, shared)

QUIET = 1.5
# What ends the held program, in turn, each after the wait before it: what a person types first, then signals.
LADDER = ((15, "ctrl-c typed at the terminal", b"\x03"), (10, "a second ctrl-c typed", b"\x03"),
          (10, "Enter typed", b"\r"), (5, "SIGTERM to its group", signal.SIGTERM),
          (5, "SIGKILL to its group", signal.SIGKILL))


def act(fd, pid, what):
    """Type what at the terminal (bytes), or send it to the program's process group (a signal)."""
    try:
        if isinstance(what, bytes):
            os.write(fd, what)
        else:
            os.killpg(pid, what)
    except OSError:
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--ready", required=True)
    parser.add_argument("--release", required=True)
    parser.add_argument("--limit", type=int, default=120)
    parser.add_argument("line")
    args = parser.parse_args()

    env = case.clean_env(args.home, ["TERM=xterm-256color"])
    shell = env["SHELL"]
    pid, fd = pty.fork()
    if pid == 0:
        try:
            case.as_at_a_terminal()
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
            os.chdir(args.home)
            os.execve(shell, [shell, "-c", args.line], env)
        finally:
            os._exit(127)

    start = time.monotonic()
    said = bytearray()
    last = start
    ready = False
    step = -1
    step_at = None
    status = None
    while True:
        now = time.monotonic()
        readable, _, _ = select.select([fd], [], [], 0.2)
        if readable:
            try:
                data = os.read(fd, 65536)
            except OSError:
                data = b""
            if data:
                said += data
                last = time.monotonic()
        done, code = os.waitpid(pid, os.WNOHANG)
        if done:
            status = code
            break
        if readable and not data:
            _, status = os.waitpid(pid, 0)
            break
        if not ready and said and now - last > QUIET:
            ready = True
            with open(args.ready, "w", encoding="utf-8") as handle:
                handle.write(f"{now - start:.1f}\n")
        if step < 0 and (os.path.exists(args.release) or now - start > args.limit):
            step, step_at = 0, now
            act(fd, pid, LADDER[0][2])
        elif step >= 0 and now - step_at > LADDER[step][0]:
            step += 1
            if step >= len(LADDER):
                break
            step_at = now
            act(fd, pid, LADDER[step][2])
    while True:
        readable, _, _ = select.select([fd], [], [], 0.2)
        if not readable:
            break
        try:
            data = os.read(fd, 65536)
        except OSError:
            break
        if not data:
            break
        said += data
    os.close(fd)
    if status is None:
        exit_is = "still running"
    elif os.WIFSIGNALED(status):
        exit_is = f"killed by {signal.Signals(os.WTERMSIG(status)).name}"
    else:
        exit_is = f"exit {os.WEXITSTATUS(status)}"
    how = LADDER[min(max(step, 0), len(LADDER) - 1)][1] if step >= 0 else "nothing: it ended by itself"
    print(f"\n### {args.label} (at a terminal of the trial's own)")
    print(f"$ {args.line}")
    print("[the terminal showed:]")
    for line in case.shown(case.plain(bytes(said))):
        print(f"  | {line}")
    print(f"[{exit_is} after {time.monotonic() - start:.1f} s; what ended it: {how}]")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
