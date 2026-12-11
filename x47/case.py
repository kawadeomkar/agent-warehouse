"""X47's one case: a line run as the person types it, in a clean environment, from their home, stdin /dev/null; its
words, its exit status and its time, and any aw process left.

    python3 -I x47/case.py --home <home> --label <label> [--env K=V ...] [--sandbox <profile>] [--shell <shell>]
        [--limit <seconds>] [--quiet] -- <line>

The clean environment is the one a new terminal of the person's has on a computer with only uv on it: HOME, USER,
LOGNAME, SHELL, LANG, TMPDIR and a PATH of ~/.local/bin and the system's own folders (no /usr/local/bin, no Homebrew),
plus what --env adds. The line runs under the shell given (zsh on macOS, the person's), in a session of its own, so a
case that runs past its limit is ended whole. --sandbox runs it under macOS's sandbox-exec with that profile. Each case
adds "<label> TAB <exit> TAB <seconds>" to the file X47_CASES names. Python 3.9 or later, the standard library alone.
"""

import argparse
import os
import pwd
import re
import signal
import subprocess
import sys
import tempfile
import time

CONTROL = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-_]")
OTHER = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
SYSTEM = "/usr/bin:/bin:/usr/sbin:/sbin"
SHOWN, HEAD, TAIL = 80, 50, 25


def clean_env(home, extra):
    user = os.environ.get("USER") or pwd.getpwuid(os.getuid()).pw_name
    shell = "/bin/zsh" if os.path.exists("/bin/zsh") else "/bin/bash"
    env = {
        "HOME": home,
        "USER": user,
        "LOGNAME": user,
        "SHELL": shell,
        "LANG": "en_US.UTF-8",
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        "PATH": f"{home}/.local/bin:{SYSTEM}",
    }
    for pair in extra:
        key, _, value = pair.partition("=")
        if value.startswith("+"):
            env[key] = value[1:] + ":" + env.get(key, "")
        else:
            env[key] = value
    return env


def plain(data):
    text = data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    return OTHER.sub("?", CONTROL.sub("", text))


def shown(text):
    lines = text.splitlines()
    if len(lines) <= SHOWN:
        return lines
    return lines[:HEAD] + [f"[... {len(lines)} lines in all; the last {TAIL}:]"] + lines[-TAIL:]


def left(home):
    """The aw processes still running from this home's programs, other than this script."""
    try:
        listed = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, check=False).stdout
    except OSError:
        return "ps did not run"
    found = []
    for row in listed.splitlines():
        pid, _, command = row.strip().partition(" ")
        if int(pid) == os.getpid() or "case.py" in command or "pty_hold.py" in command:
            continue
        if home in command and ("/tools/aw" in command or "/.local/bin/aw" in command or "tools/mcp" in command):
            found.append(f"{pid} {command[:160]}")
    return "; ".join(found) or "none"


def ended(proc, limit):
    """Wait for the case within limit; past it, its session is ended (TERM, then KILL). The exit status, and why."""
    try:
        return proc.wait(timeout=limit), ""
    except subprocess.TimeoutExpired:
        pass
    for sig, grace in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, sig)
        except OSError:
            pass
        try:
            return proc.wait(timeout=grace), f" [x47: past its limit of {limit} s, ended by {sig.name}]"
        except subprocess.TimeoutExpired:
            continue
    return None, f" [x47: past its limit of {limit} s and still running]"


def as_at_a_terminal():
    """Give the program the signals a person's terminal gives it: the default for each, where the driver's background
    job (bash's & with no job control) and Python would hand it SIGINT and SIGQUIT, or SIGPIPE, ignored."""
    for sig in (signal.SIGINT, signal.SIGQUIT, signal.SIGHUP, signal.SIGPIPE, signal.SIGTERM):
        signal.signal(sig, signal.SIG_DFL)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--env", action="append", default=[])
    parser.add_argument("--sandbox")
    parser.add_argument("--shell")
    parser.add_argument("--limit", type=int, default=300)
    parser.add_argument("--quiet", action="store_true", help="say only the label, the exit and the time")
    parser.add_argument("line")
    args = parser.parse_args()

    env = clean_env(args.home, args.env)
    shell = args.shell or env["SHELL"]
    argv = [shell, "-c", f"cd ~ && {args.line}"]
    if args.sandbox:
        argv = ["/usr/bin/sandbox-exec", "-f", args.sandbox] + argv
    print(f"\n### {args.label}")
    print(f"$ {args.line}")
    if args.env or args.sandbox:
        extra = " ".join(args.env)
        print(f"[with {extra}{' and ' if extra and args.sandbox else ''}{'the network denied by sandbox-exec' if args.sandbox else ''}]")
    sys.stdout.flush()
    with tempfile.TemporaryFile() as said:
        start = time.monotonic()
        try:
            proc = subprocess.Popen(
                argv, env=env, cwd=args.home, stdin=subprocess.DEVNULL, stdout=said, stderr=subprocess.STDOUT,
                start_new_session=True, preexec_fn=as_at_a_terminal,
            )
            status, why = ended(proc, args.limit)
        except OSError as error:
            status, why = None, f" [x47: did not start: {error}]"
        seconds = time.monotonic() - start
        said.seek(0)
        text = plain(said.read())
    if not args.quiet:
        for line in shown(text):
            print(line)
    print(f"[exit {status}, {seconds:.1f} s]{why}")
    print(f"[aw processes left: {left(args.home)}]")
    cases = os.environ.get("X47_CASES")
    if cases:
        with open(cases, "a", encoding="utf-8") as handle:
            handle.write(f"{args.label}\t{status}\t{seconds:.1f}\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
