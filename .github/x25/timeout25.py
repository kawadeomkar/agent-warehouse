"""X25's macOS half: GNU coreutils' `timeout SECONDS COMMAND...`, which a Proxmox host and a Debian or Ubuntu machine
have and macOS has not, for the host's and the machine's stand-ins (the engine bounds each root and machine command at
its far end with it: ssh/runner.py). The command keeps the standard input and terminal it was given; TERM, HUP and INT
are passed on to it; at the limit it is sent TERM and the status is 124, else its own (128 + the signal that ended
it). SECONDS 0 is no limit, as in GNU's."""

import signal
import subprocess
import sys


def main(argv):
    if len(argv) < 2:
        print("timeout25: usage: timeout SECONDS COMMAND...", file=sys.stderr)
        return 125
    seconds = float(argv[0])
    try:
        child = subprocess.Popen(argv[1:])
    except FileNotFoundError:
        return 127
    except PermissionError:
        return 126
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, lambda number, _frame: child.send_signal(number))
    try:
        code = child.wait(timeout=seconds or None)
    except subprocess.TimeoutExpired:
        child.send_signal(signal.SIGTERM)
        child.wait()
        return 124
    return 128 - code if code < 0 else code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
