"""The helper's verb `present`: layer 1's states read on a machine, as root, for guest/desired.py's table, changing
nothing; asked {user, parts: {part: {paths, needs, packages, units, npm, account, accounts}}, due: {...} or None}, ~
the account's home and ~name/ another's, it prints one JSON document, {found: {part: ...}, due: [why layer 1 is
due]}, or {error}. Python 3.10 and the standard library, with the probe's `run` (§16.10).
"""

from __future__ import annotations

import glob
import grp
import hashlib
import json
import os
import pwd
import re
import stat
import sys
import time
from typing import Any

APT = ("/usr/bin/apt-get", "-s", "-q", "-o", "Debug::NoLocking=1", "--with-new-pkgs", "upgrade")
APT_ENV = {"LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}
ALLOWED = (
    APT,
    ("dpkg-query", "--show", "--showformat=${Package}\\t${db:Status-Status}\\n", "--", None),
    ("systemctl", "show", "--property=Id,LoadState,UnitFileState,ActiveState", "--", None),
    ("cloud-init", "status"),
)
PROBE = "ansible.module_utils.status_probe"
LISTS = ("/var/lib/apt/periodic/update-success-stamp", "/var/lib/apt/lists")
ARCHIVES = "/var/cache/apt/archives"
SYSTEMD = "/run/systemd/system"
NPM = "/usr/lib/node_modules"
PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.-]*(?::[a-z0-9]+)?")
CHUNK = 1 << 20
TIMEOUT = 20


def run(argv: list[str], env: dict[str, str] | None = None, timeout: int = TIMEOUT) -> dict[str, Any]:
    """The probe's run of argv, as the script defines the probe: rc, stdout and stderr."""
    return sys.modules[PROBE].run(argv, env=env, timeout=timeout)


def upgrades() -> int:
    """How many packages apt.yml's `upgrade: safe` would install, simulated: no lock taken, nothing changed."""
    done = run(list(APT), env=APT_ENV)
    if done["rc"] != 0:
        raise OSError((done["stderr"].splitlines() or [f"exit {done['rc']}"])[-1])
    return sum(1 for line in done["stdout"].splitlines() if line.startswith("Inst "))


def _home(user: str) -> str:
    try:
        return pwd.getpwnam(user).pw_dir
    except KeyError:
        return ""


def _expanded(pattern: str, home: str) -> str:
    if pattern == "~" or pattern.startswith("~/"):
        return (home + pattern[1:]) if home else ""
    if pattern.startswith("~"):
        name, slash, rest = pattern[1:].partition("/")
        other = _home(name)
        return (other + slash + rest) if other else ""
    return pattern


def _digest(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def _one(path: str) -> dict[str, Any] | None:
    try:
        info = os.lstat(path)
    except OSError:
        return None
    kind = "link" if stat.S_ISLNK(info.st_mode) else "dir" if stat.S_ISDIR(info.st_mode) else "file"
    found: dict[str, Any] = {"kind": kind, "owner": [info.st_uid, info.st_gid]}
    if kind == "link":
        found["to"] = os.readlink(path)
        return found
    found["mode"] = stat.S_IMODE(info.st_mode)
    if kind == "file" and stat.S_ISREG(info.st_mode):
        try:
            found["sha256"] = _digest(path)
        except OSError as error:
            found["unread"] = error.strerror or type(error).__name__
    return found


def paths(patterns: list[str], home: str) -> dict[str, dict[str, Any]]:
    """{pattern: {path: what it is}} for each glob, ~ the account's home; one that matches nothing, {}."""
    found: dict[str, dict[str, Any]] = {}
    for pattern in patterns:
        expanded = _expanded(pattern, home)
        matched = sorted(glob.glob(expanded)) if expanded else []
        found[pattern] = {path: _one(path) for path in matched}
    return found


def packages(names: list[str]) -> list[str]:
    """The names of names dpkg does not hold installed, or whose name is none it reads."""
    unread = [name for name in names if not PACKAGE.fullmatch(name)]
    asked = [name for name in names if PACKAGE.fullmatch(name)]
    if not asked:
        return unread
    done = run(["dpkg-query", "--show", "--showformat=${Package}\\t${db:Status-Status}\\n", "--", *asked])
    installed: set[str] = set()
    for line in done["stdout"].splitlines():
        name, _, status = line.partition("\t")
        if status == "installed":
            installed.add(name)
    return unread + [name for name in asked if name.split(":")[0] not in installed]


def units(names: list[str]) -> dict[str, Any] | None:
    """{unit: its load, file and active states}, or None where systemd is not what runs the machine."""
    if not names:
        return {}
    if not os.path.isdir(SYSTEMD):
        return None
    done = run(["systemctl", "show", "--property=Id,LoadState,UnitFileState,ActiveState", "--", *names])
    found: dict[str, dict[str, str]] = {}
    for block in done["stdout"].split("\n\n"):
        fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if "Id" in fields:
            found[fields.pop("Id")] = fields
    return {"status": done["rc"], "units": found}


def npm(asked: list[list[str]]) -> tuple[dict[str, str | None], list[str]]:
    """{name: the version npm holds installed, or None} for each [name, version], and why layer 1 is due for them: one
    not installed, or asked at a version it is not at."""
    found: dict[str, str | None] = {}
    due: list[str] = []
    for name, version in asked:
        try:
            with open(os.path.join(NPM, name, "package.json"), encoding="utf-8") as handle:
                held = json.load(handle).get("version")
        except (OSError, ValueError, AttributeError):
            held = None
        found[name] = held
        if held is None:
            due.append(f"npm's package {name} is not installed")
        elif version and held != version:
            due.append(f"npm's package {name} is at {held}, asked at {version}")
    return found, due


def account(user: str) -> dict[str, Any] | None:
    try:
        entry = pwd.getpwnam(user)
    except KeyError:
        return None
    groups = sorted(group.gr_name for group in grp.getgrall() if user in group.gr_mem)
    return {"uid": entry.pw_uid, "gid": entry.pw_gid, "home": entry.pw_dir, "shell": entry.pw_shell, "groups": groups}


def part(asked: dict[str, Any], user: str, home: str) -> tuple[dict[str, Any], list[str]]:
    """What one part's ask reads (found) and why layer 1 is due for it."""
    due: list[str] = []
    found: dict[str, Any] = {"paths": paths(asked.get("paths") or [], home)}
    needs = paths(asked.get("needs") or [], home)
    due += [f"{pattern} is not there" for pattern, matched in needs.items() if not matched]
    found["needs"] = needs
    missing = packages(asked.get("packages") or [])
    due += [f"the package {name} is not installed" for name in missing]
    found["units"] = units(asked.get("units") or [])
    if asked.get("npm"):
        found["npm"], more = npm(asked["npm"])
        due += more
    if asked.get("account"):
        found["account"] = account(user)
        found["hostname"] = os.uname().nodename
    if asked.get("accounts"):
        found["accounts"] = {name: account(name) for name in asked["accounts"]}
    return found, due


def _age() -> float | None:
    for path in LISTS:
        try:
            return time.time() - os.stat(path).st_mtime
        except OSError:
            continue
    return None


def due(asked: dict[str, Any]) -> list[str]:
    """Why layer 1 is due whatever it found: apt's lists past their age, upgrades, downloads left, cloud-init."""
    said: list[str] = []
    most = asked.get("lists")
    if most:
        age = _age()
        if age is None or age > most:
            said.append(f"apt's lists are older than {most} s")
    if asked.get("upgrades"):
        try:
            if upgrades():
                said.append("apt has upgrades to install")
        except Exception as error:
            said.append(f"apt's upgrades were not read: {error}")
    if asked.get("downloads") and glob.glob(os.path.join(ARCHIVES, "*.deb")):
        said.append("apt's download cache holds packages")
    if asked.get("cloud_init"):
        done = run(["cloud-init", "status"])
        if done["rc"] not in (0, 2) or "running" in done["stdout"]:
            said.append(f"cloud-init has not finished well: {done['stdout'] or done['stderr']}")
    return said


def read(asked: dict[str, Any]) -> dict[str, Any]:
    """The document for asked, as main prints it."""
    user = str(asked.get("user") or "")
    home = _home(user)
    found: dict[str, Any] = {}
    said: list[str] = []
    for name, one in sorted((asked.get("parts") or {}).items()):
        found[name], more = part(one, user, home)
        said += more
    if isinstance(asked.get("due"), dict):
        said += due(asked["due"])
    return {"found": found, "due": said}


def main(asked: dict[str, Any]) -> None:
    try:
        document = read(asked)
    except Exception as error:
        document = {"error": f"{type(error).__name__}: {error}"}
    print(json.dumps(document, sort_keys=True), flush=True)
