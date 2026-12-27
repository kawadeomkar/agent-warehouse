"""The read job's key on a machine (card L14, X23b): on an adopted machine the gate in its account's own line, which
runs the release's pinned probe (bundle.pinned) alone; on a VM the installed helper's held probe through `sudo -n` by a
rule of plain words, the line's shell refusing a command after the host. What a read sends to either, and the gate's
refusals (§16.10).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Final

from claude_vm.guest import bundle

BOUND: Final = 1 << 20
SECONDS: Final = 20
REFUSED: Final = 3
PREFIX: Final = "aw-gate: refused: "
NOT_PINNED: Final = "not the pinned script"
AFTER_HOST: Final = "a command was given after the host"
ACCOUNT: Final = "aw-reader"
SUDO: Final = "/usr/bin/sudo"
TAKEN: Final = ("upgrades", "timeout", "npm", "wanted", "listed", "controllers", "known", "unit", "read")
WORD: Final = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
FOLDER: Final = re.compile(r"/[A-Za-z0-9._/-]{0,255}")
DIGEST: Final = re.compile(r"[0-9a-f]{64}")
KEY: Final = re.compile(r"[a-z0-9@.-]{1,64} [A-Za-z0-9+/]{16,8192}={0,2}")
COMMENT: Final = re.compile(r"[A-Za-z0-9:=._@-]{1,200}")
_CODE: Final = (
    'hashlib,os,re,signal,sys=map(__import__,("hashlib","os","re","signal","sys"));'
    "signal.alarm({seconds});"
    'no=lambda*w:(os.write(2,b"aw-gate:\\x20refused:\\x20"+w[0]+b"\\n"),os._exit({refused}));'
    "{command_check}"
    'os.isatty(0)and(no(b"standard\\x20input\\x20is\\x20a\\x20terminal"));'
    "b=sys.stdin.buffer;"
    'm=re.fullmatch(rb"([1-9][0-9]{{0,8}})\\n",b.readline(11));'
    '(m)or(no(b"no\\x20length\\x20line"));'
    "n=int(m.group(1));"
    '(n<={bound})or(no(b"the\\x20script\\x20is\\x20larger\\x20than\\x20the\\x20bound"));'
    "s=b.read(n);"
    '(len(s)==n)or(no(b"standard\\x20input\\x20ended\\x20before\\x20the\\x20script\\x20did"));'
    '(hashlib.sha256(s).hexdigest()in{pins})or(no(b"not\\x20the\\x20pinned\\x20script"));'
    "signal.alarm(0);"
    'exec(compile(s,"<pinned>","exec"),{{"__name__":"__main__"}})'
)
_COMMAND_CHECK: Final = (
    '"SSH_ORIGINAL_COMMAND"in(os.environ)and(no(b"a\\x20command\\x20was\\x20given\\x20after\\x20the\\x20host"));'
)
SHELL_CHECK: Final = (
    '[ -z "${SSH_ORIGINAL_COMMAND+x}" ] || { echo "' + PREFIX + AFTER_HOST + '" >&2; exit ' + str(REFUSED) + "; }; "
)


def _words(account: str, folder: str) -> tuple[str, str]:
    if not WORD.fullmatch(account) or account == "root":
        raise ValueError("a reader's account is one plain word, never root")
    if not FOLDER.fullmatch(folder) or ".." in folder.split("/"):
        raise ValueError("a reader's projects folder is an absolute path of plain words")
    return account, folder


def unreadable(account: str, folder: str) -> str:
    """Why a gate cannot be given account and folder as its words (root, a word not plain, a folder not absolute and
    plain), in one clause; "" where it can (card L84: such a machine is handed over unread)."""
    try:
        _words(account, folder)
    except ValueError as error:
        return str(error)
    return ""


def code(pins: Sequence[str], seconds: int = SECONDS, bound: int = BOUND) -> str:
    """The gate's Python: one shell word, with no space and no single quote, that runs a script framed on standard input
    only where its SHA-256 is one of pins; ValueError for a pin that is no digest."""
    if not pins or not all(isinstance(pin, str) and DIGEST.fullmatch(pin) for pin in pins):
        raise ValueError("a gate's pins are SHA-256 digests")
    text = _CODE.format(
        seconds=int(seconds),
        bound=int(bound),
        refused=REFUSED,
        pins=json.dumps(sorted(set(pins)), separators=(",", ":")),
        command_check=_COMMAND_CHECK,
    )
    compile(text, "gate", "exec")
    return text


def argv(account: str, folder: str, pins: Sequence[str], seconds: int = SECONDS) -> list[str]:
    """What an adopted machine's line runs, as argv: the machine's python3, isolated, given the gate and the words."""
    return [bundle.PYTHON, "-I", "-B", "-c", code(pins, seconds), *_words(account, folder)]


def _option(text: str) -> str:
    return '"' + text.replace('"', '\\"') + '"'


def _key(public_key: str) -> str:
    key = public_key.strip()
    if not KEY.fullmatch(" ".join(key.split()[:2])) or "\n" in key or '"' in key:
        raise ValueError("a reader's key is one public key's line")
    return key


def adopted_line(public_key: str, account: str, folder: str, pins: Sequence[str] = (), comment: str = "") -> str:
    """The reader's line in an adopted machine's account: restrict, and the gate forced, pinning pins (this release's
    probe where none are given); both of two digests where the next release's is known when it is written; comment,
    one plain word (COMMENT), after the key's type and base64 in place of its own."""
    if comment and not COMMENT.fullmatch(comment):
        raise ValueError("a reader's line's comment is one plain word")
    run = argv(account, folder, list(pins) or [bundle.pinned_digest()])
    command = f"exec {run[0]} {run[1]} {run[2]} {run[3]} '{run[4]}' {run[5]} {run[6]}"
    key = " ".join([*_key(public_key).split()[:2], comment]) if comment else _key(public_key)
    return f"restrict,command={_option(command)} {key}"


def installed_run(account: str, folder: str) -> list[str]:
    """The command a VM's sudoers rule names for the reader: the installed helper's held probe, words and all."""
    return [bundle.PYTHON, "-I", "-B", bundle.INSTALLED, "probe", *_words(account, folder)]


def vm_line(public_key: str, account: str, folder: str) -> str:
    """The reader's line on a VM: restrict, a command after the host refused by the line's shell, then installed_run
    through sudo -n, which sudoers(...) allows."""
    command = SHELL_CHECK + f"exec {SUDO} -n " + " ".join(installed_run(account, folder))
    return f"restrict,command={_option(command)} {_key(public_key)}"


def sudoers(account: str, folder: str, reader: str = ACCOUNT) -> str:
    """The one rule that lets reader run installed_run as root with no password: plain words, no digest."""
    _words(reader, "/")
    return f"{reader} ALL=(root) NOPASSWD: " + " ".join(installed_run(account, folder)) + "\n"


def _part(asked: Mapping[str, object], name: str) -> Mapping[str, object]:
    part = asked.get(name)
    return part if isinstance(part, Mapping) else {}


def held(asked: Mapping[str, object]) -> dict[str, object]:
    """Of status's ask of a VM (the probe's asked, apt's known in its system), what a held probe takes: TAKEN alone,
    the keys' (listed, controllers, read) only where it asks them (card L84)."""
    system, listed, claude = _part(asked, "system"), _part(asked, "keys").get("listed"), _part(asked, "claude")
    found: dict[str, object] = {
        "upgrades": system.get("upgrades", True) is True,
        "timeout": system.get("timeout", 5),
        "npm": claude.get("npm") is True,
        "wanted": _part(asked, "tailscale").get("wanted") is True,
        **({"listed": list(listed) if isinstance(listed, list) else []} if "keys" in asked else {}),
    }
    known, unit, read = system.get("known"), claude.get("unit"), _part(asked, "keys").get("read")
    controllers = _part(asked, "keys").get("controllers")
    if "keys" in asked and isinstance(controllers, list) and controllers:
        found["controllers"] = list(controllers)
    if isinstance(known, Mapping) and set(known) == {"key", "upgrades", "security"}:
        found["known"] = dict(known)
    if isinstance(read, Mapping):
        found["read"] = dict(read)
    if isinstance(unit, str):
        found["unit"] = unit
    return found


def sent(found: Mapping[str, object], gate: bool) -> str:
    """What a read sends on standard input: to a gate, the pinned script framed by its length and found after it; to a
    VM's installed helper, its frame (bundle.entry) of no words and found."""
    if not gate:
        return bundle.entry([], dict(found))  # noqa: TID251
    script = bundle.pinned()
    return f"{len(script.encode('utf-8'))}\n{script}{json.dumps(dict(found), separators=(',', ':'))}"


def unpinned(said: object) -> bool:
    """Whether what a machine said on standard error is its gate's refusal of a script not pinned there."""
    return f"{PREFIX}{NOT_PINNED}" in str(said or "")
