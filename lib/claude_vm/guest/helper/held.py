"""The status probe as a reader's key runs it (card L14, X23b): the account and the projects folder from the words its
line or its sudoers rule gives, every path fixed here, and from its input only booleans, a timeout, public keys and
apt's cached answer; anything else refused before anything is read. Python 3.10 and the standard library (§16.10).
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

PROBE = "ansible.module_utils.status_probe"
INPUT_MOST = 1 << 20
REFUSED = 2
TIMEOUT = (1, 20)
LISTED_MOST = 64
COUNT_MOST = 100_000
ACCOUNT = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
FOLDER = re.compile(r"/[A-Za-z0-9._/-]{0,255}")
KEY = re.compile(
    r"(?:ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|sk-ssh-ed25519@openssh\.com"
    r"|sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/]{16,8192}={0,2}"
)
HEX = re.compile(r"[0-9a-f]{64}")
TAKEN = frozenset({"upgrades", "timeout", "npm", "wanted", "listed", "known"})
LIMIT = 25
ROOT = "/"
UNIT = "claude-remote-control"
GH_ON_A_MACHINE = "~/.config/agent-warehouse/gh-login"
GH_MARKER = "./" + GH_ON_A_MACHINE.removeprefix("~/")
TAILSCALE_DIR = "/var/lib/agent-warehouse"
FOREIGN = ("/usr/sbin/tailscaled", "/usr/local/sbin/tailscaled", "/usr/local/bin/tailscaled", "/snap/bin/tailscale")
EDITORS: tuple[dict[str, Any], ...] = (
    {
        "key": "vscode",
        "argv0_contains": ".vscode-server",
        "argv0_name_prefix": "",
        "argv1": "",
        "argv_has": ["--type=extensionHost"],
    },
    {"key": "zed", "argv0_contains": "", "argv0_name_prefix": "zed-remote-server", "argv1": "run", "argv_has": []},
)


class Refused(Exception):
    """What the held probe does not take, in one sentence."""


def _flag(found: dict[str, Any], name: str, default: bool) -> bool:
    value = found.get(name, default)
    if not isinstance(value, bool):
        raise Refused(f"{name} is true or false")
    return value


def _count(value: object, name: str) -> object:
    if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= COUNT_MOST):
        raise Refused(f"{name} is a count")
    return value


def _words(words: list[str]) -> tuple[str, str]:
    if len(words) != 2 or not ACCOUNT.fullmatch(words[0]) or words[0] == "root":
        raise Refused("its words are an account and a projects folder")
    if not FOLDER.fullmatch(words[1]) or ".." in words[1].split("/"):
        raise Refused("its words are an account and a projects folder")
    return words[0], words[1]


def _known(found: dict[str, Any]) -> dict[str, Any] | None:
    known = found.get("known")
    if known is None:
        return None
    if not isinstance(known, dict) or set(known) != {"key", "upgrades", "security"}:
        raise Refused("known is apt's key, upgrades and security")
    if not isinstance(known["key"], str) or not HEX.fullmatch(known["key"]):
        raise Refused("known is apt's key, upgrades and security")
    return {
        "key": known["key"],
        "upgrades": _count(known["upgrades"], "upgrades"),
        "security": _count(known["security"], "security"),
    }


def hold(found: object, words: list[str]) -> dict[str, Any]:
    """What the probe is asked, made here from found, its input, and words, the account and the projects folder:
    Refused for any key of found but TAKEN's, a value off its kind, or words that are not those two."""
    account, folder = _words(words)
    if not isinstance(found, dict):
        raise Refused("its input is a JSON object")
    extra = sorted(str(name) for name in set(found) - TAKEN)
    if extra:
        raise Refused(f"it takes no {', '.join(extra)[:200]}")
    timeout = found.get("timeout", 5)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not TIMEOUT[0] <= timeout <= TIMEOUT[1]:
        raise Refused(f"timeout is {TIMEOUT[0]} to {TIMEOUT[1]} seconds")
    listed = found.get("listed", [])
    if not isinstance(listed, list) or len(listed) > LISTED_MOST:
        raise Refused(f"listed is at most {LISTED_MOST} public keys")
    if not all(isinstance(key, str) and KEY.fullmatch(key) for key in listed):
        raise Refused(f"listed is at most {LISTED_MOST} public keys")
    system: dict[str, Any] = {
        "root": ROOT,
        "upgrades": _flag(found, "upgrades", True),
        "timeout": timeout,
        "editors": [dict(editor) for editor in EDITORS],
    }
    known = _known(found)
    if known is not None:
        system["known"] = known
    claude: dict[str, Any] = {"unit": UNIT, **({"npm": True} if _flag(found, "npm", False) else {})}
    return {
        "user": account,
        "limit": LIMIT,
        "system": system,
        "claude": claude,
        "github": {"marker": GH_MARKER},
        "work": {"dir": folder},
        "keys": {"listed": list(listed)},
        "tailscale": {
            "wanted": _flag(found, "wanted", False),
            "foreign": list(FOREIGN),
            "marker": f"{TAILSCALE_DIR}/tailscale-installed",
            "joined": f"{TAILSCALE_DIR}/tailscale-joined",
        },
    }


def given() -> object:
    """The one JSON document on standard input after the script, at most INPUT_MOST bytes: Refused for any other."""
    data = sys.stdin.buffer.read(INPUT_MOST + 1)
    if len(data) > INPUT_MOST:
        raise Refused("its input is larger than the bound")
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        raise Refused("its input is not one JSON document") from None


def main(words: list[str], found: object) -> int:
    """The probe run with what hold makes of found and words; one line on standard error and REFUSED where hold
    refuses, nothing read."""
    try:
        asked = hold(found, words)
    except Refused as refused:
        sys.stderr.write(f"helper: probe: refused: {refused}\n")
        sys.stderr.flush()
        return REFUSED
    sys.modules[PROBE].main(asked)
    return 0
