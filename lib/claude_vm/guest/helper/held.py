"""The status probe as a reader's key runs it (card L14, X23b): the account and the projects folder from the words its
line or its sudoers rule gives, every path fixed here, and from its input only booleans, a timeout, public keys (the
listed's, the controllers'), apt's cached answer, Remote Control's unit and the read job's keys and IDs (card L84);
anything else refused before it reads; its read and its run each under an alarm. Python 3.10's library (§16.10).
"""

from __future__ import annotations

import json
import re
import signal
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
KEY_TYPE = r"(?:ssh|ecdsa|sk)-[!-~]+|rsa-sha2-(?:256|512)"
KEY_DATA = r"AAAA[0-9A-Za-z+/]+={0,2}"
KEY = re.compile(rf"(?:{KEY_TYPE}) {KEY_DATA}\Z")
KIND = re.compile(r"[a-z0-9@.-]{1,64}\Z")
UNIT_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9:_.-]{0,127}\Z")
HEX = re.compile(r"[0-9a-f]{64}")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
TAKEN = frozenset({"upgrades", "timeout", "npm", "wanted", "listed", "controllers", "known", "unit", "read"})
SECONDS = 20
RUN_MOST = 90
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


def _keys(given: object, name: str) -> list[str]:
    """given as name's public keys, "<type> <base64>" each, LISTED_MOST at most: Refused otherwise."""
    if not isinstance(given, list) or len(given) > LISTED_MOST:
        raise Refused(f"{name} is at most {LISTED_MOST} public keys")
    for key in given:
        if not isinstance(key, str) or not KEY.match(key):
            kind = key.split(" ", 1)[0] if isinstance(key, str) else ""
            raise Refused(f"a {name} key is no public key" + (f": {kind}" if KIND.match(kind) else ""))
    return list(given)


def _read(found: dict[str, Any]) -> dict[str, Any] | None:
    read = found.get("read")
    if read is None:
        return None
    shaped = isinstance(read, dict) and set(read) == {"fleet", "controllers", "keys"}
    ids = read.get("controllers") if shaped else None
    every = [read["fleet"], *ids] if isinstance(ids, list) and len(ids) <= LISTED_MOST else [None]
    if not all(isinstance(one, str) and UUID.fullmatch(one) for one in every):
        raise Refused("read is the fleet's ID, its controllers' and their probe keys")
    return {"fleet": every[0], "controllers": every[1:], "keys": _keys(read["keys"], "read")}


def hold(found: object, words: list[str]) -> dict[str, Any]:
    """What the probe is asked, made here from found, its input, and words, the account and the projects folder:
    Refused for any key of found but TAKEN's, a value off its kind, or words that are not those two; the keys read only
    where listed is given (card L84), as status asks them."""
    account, folder = _words(words)
    if not isinstance(found, dict):
        raise Refused("its input is a JSON object")
    extra = sorted(str(name) for name in set(found) - TAKEN)
    if extra:
        raise Refused(f"it takes no {', '.join(extra)[:200]}")
    timeout = found.get("timeout", 5)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not TIMEOUT[0] <= timeout <= TIMEOUT[1]:
        raise Refused(f"timeout is {TIMEOUT[0]} to {TIMEOUT[1]} seconds")
    listed, controllers = _keys(found.get("listed", []), "listed"), _keys(found.get("controllers", []), "controllers")
    unit = found.get("unit", UNIT)
    if not isinstance(unit, str) or not UNIT_NAME.match(unit):
        raise Refused("unit is a systemd unit's name")
    system: dict[str, Any] = {
        "root": ROOT,
        "upgrades": _flag(found, "upgrades", True),
        "timeout": timeout,
        "editors": [dict(editor) for editor in EDITORS],
    }
    known, read = _known(found), _read(found)
    keys: dict[str, Any] = {"listed": listed, **({"controllers": controllers} if controllers else {})}
    keys.update({"read": read} if read is not None else {})
    if known is not None:
        system["known"] = known
    claude: dict[str, Any] = {"unit": unit, **({"npm": True} if _flag(found, "npm", False) else {})}
    return {
        "user": account,
        "limit": LIMIT,
        "system": system,
        "claude": claude,
        "github": {"marker": GH_MARKER},
        "work": {"dir": folder},
        **({"keys": keys} if "listed" in found else {}),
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


def _refused(refused: Refused) -> int:
    sys.stderr.write(f"helper: probe: refused: {refused}\n")
    sys.stderr.flush()
    return REFUSED


def main(words: list[str], found: object, most: int = RUN_MOST) -> int:
    """The probe run with what hold makes of found and words, within most seconds; one line on standard error and
    REFUSED where hold refuses, nothing read."""
    try:
        asked = hold(found, words)
    except Refused as refused:
        return _refused(refused)
    signal.alarm(most)
    sys.modules[PROBE].main(asked)
    signal.alarm(0)
    return 0


def run(words: list[str], seconds: int = SECONDS, most: int = RUN_MOST) -> int:
    """The pinned script's road: its input read within seconds, a refusal of it one line and REFUSED, then main."""
    signal.alarm(seconds)
    try:
        found = given()
    except Refused as refused:
        return _refused(refused)
    signal.alarm(0)
    return main(words, found, most)
