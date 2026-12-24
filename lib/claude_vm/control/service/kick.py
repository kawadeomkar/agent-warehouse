"""The kick's one call: scheduler.kick asked on the API's socket, as root, whose role admits it, so that a service
systemd left stopped is started by its socket and its scheduler ticks at once (docs/architecture/engine/11-control.md
§16.11)."""

from __future__ import annotations

import json
import socket
import sys
from typing import Final

from claude_vm.control import names
from claude_vm.control.service.schedule import KICK

ASKED: Final = 60.0
MOST: Final = 65_536


def kick(path: str = names.API_SOCKET, seconds: float = ASKED) -> bool:
    """Whether the service at path answered the kick with a result."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as asking:
        asking.settimeout(seconds)
        asking.connect(path)
        asking.sendall(json.dumps({"jsonrpc": "2.0", "id": 1, "method": KICK, "params": {}}).encode() + b"\n")
        with asking.makefile("rb") as answers:
            line = answers.readline(MOST)
    try:
        said = json.loads(line)
    except ValueError:
        return False
    return isinstance(said, dict) and "result" in said


def main() -> int:
    """0 where the service answered; 1, said on standard error, where it did not."""
    try:
        if kick():
            return 0
        print(f"{KICK}: the service answered no result", file=sys.stderr)
    except OSError as error:
        print(f"{KICK}: {type(error).__name__}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
