"""Power the VM off once nobody has used it for a while: `agent-warehouse-idle <minutes> <Remote Control's unit>`, run
as root every five minutes by agent-warehouse-idle.timer, both installed by roles/common/tasks/idle.yml.

In use is a login session, a login since the VM was last seen in use, Remote Control running, or a load average over
BUSY. In use, or where any of these cannot be read, the time is written down in STATE, which a boot empties; once that
time is <minutes> old the VM powers off. Standard library only, Python 3.10."""

import os
import subprocess
import sys
import time

STATE = "/run/agent-warehouse-idle"
# logind's sessions: an ended login's stays for as long as work it left runs (tmux, nohup).
SESSIONS = "/run/systemd/sessions"
# The journal's ID of logind's message for a new session.
OPENED = "8d45620c1a4348dbb17410da57c60c66"
# The account a control VM's status read logs in as, which is nobody's use.
READER = "aw-reader"
LOAD = "/proc/loadavg"
BUSY = 0.2


def _said(*command: str) -> str:
    return subprocess.run(command, capture_output=True, text=True, timeout=20, check=True).stdout


def in_use(idle: float, unit: str) -> str:
    """What uses the VM, or "" for nothing; idle is how many seconds ago it was last seen in use."""
    for name in filter(str.isalnum, os.listdir(SESSIONS)):
        with open(f"{SESSIONS}/{name}") as file:
            session = dict(line.rstrip("\n").split("=", 1) for line in file if "=" in line)
        # Not logind's own classes, such as a user manager's.
        if session.get("CLASS", "user").startswith("user") and session.get("USER") != READER:
            return "a login session"
    journal = ("journalctl", "--quiet", "--output=cat", "--output-fields=USER_ID", f"--since=-{int(idle) + 1}s")
    if set(_said(*journal, "_COMM=systemd-logind", f"MESSAGE_ID={OPENED}").split()) - {READER}:
        return "a login since the last check"
    if _said("systemctl", "show", "--property=ActiveState", "--value", "--", unit).strip() == "active":
        return "Remote Control"
    with open(LOAD) as file:
        return "the CPU" if float(file.read().split()[1]) > BUSY else ""


def main(minutes: int, unit: str) -> None:
    now = time.monotonic()
    try:
        with open(STATE) as file:
            idle = now - float(file.read())
        used = in_use(idle, unit)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        # The first check since the boot among them, which finds no STATE.
        idle, used = 0.0, f"not known: {error}"
    if used:
        with open(STATE, "w") as file:
            file.write(str(now))
    print(f"in use: {used}" if used else f"idle for {int(idle // 60)} of {minutes} minutes", flush=True)
    if not used and idle >= minutes * 60:
        subprocess.run(["systemctl", "poweroff"], check=True)


if __name__ == "__main__":
    main(int(sys.argv[1]), sys.argv[2])
