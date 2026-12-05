"""machines.yml: the machines the owner lists by hand in the fleet's folder, held to their shape and never written
(docs/architecture/engine.md §16.9). `load(home, vms=...)` returns them in the file's order, or refuses the file with
its path, the line and the reason, never a value back. `EXAMPLE` is the block a person copies into it.
Standard library, the overrides' reader of literals and the hosts' folders at import; YAML in the functions that read.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from claude_vm import checks
from claude_vm.fleet import hosts, overrides, paths
from claude_vm.schema import patterns

FILE = "machines.yml"
WHAT = ("machine", "machines")
REQUIRED = ("address", "user")
OPTIONAL = ("port", "repos")
KEY_FILE_WORDS = ("key", "identity")

IPV4 = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,3}){3}\Z")
HOST_NAME = re.compile(r"(?=.{1,253}\Z)[A-Za-z0-9_][A-Za-z0-9_-]{0,62}(?:\.[A-Za-z0-9_][A-Za-z0-9_-]{0,62})*\.?\Z")

EXAMPLE = """\
pi:
  address: 192.0.2.40
  user: me
build-box:
  address: build.example.net
  user: dev
  port: 2222
  repos: [my-app, my-lib]
"""


class Refused(ValueError):
    """machines.yml cannot be held to its shape: the sentence names the file, the line and why, never a value."""


@dataclass(frozen=True, slots=True)
class Machine:
    """One machine as the owner listed it: port and repos None where the file gives none."""

    name: str
    address: str
    user: str
    port: int | None = None
    repos: tuple[str, ...] | None = None


def _address(value: object) -> str:
    if isinstance(value, str) and IPV4.match(value):
        try:
            ipaddress.IPv4Address(value)
        except ValueError:
            raise ValueError("takes an IPv4 address of four numbers from 0 to 255, with no leading 0") from None
        return value
    if (
        not isinstance(value, str)
        or HOST_NAME.match(value) is None
        or checks.ADDRESS_LIKE_RE.fullmatch(value.rstrip(".")) is not None
    ):
        raise ValueError(
            "takes one IPv4 address or one host name: letters, digits, hyphens and underscores between dots, starting"
            " with a letter, a digit or an underscore"
        )
    return value


def _user(value: object) -> str:
    if not isinstance(value, str) or hosts.ACCOUNT.fullmatch(value) is None:
        raise ValueError("takes the machine's own account, alone: no @ and no host")
    return value


def _port(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 65536:
        raise ValueError("takes a port: a whole number from 1 to 65535")
    return value


def _repos(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(
        isinstance(each, str) and each and "," not in each and patterns.full("repos", each) for each in value
    ):
        raise ValueError(
            "takes a list of GitHub repositories' names: letters, digits, dots, underscores and hyphens, none starting"
            " with a dot or a hyphen, at most 100 characters each"
        )
    return tuple(value)


TAKES = "a machine takes address and user, and optionally port and repos"


def _apart(home: paths.Home) -> tuple[set[str], set[str]]:
    """The fleet's hosts' names, and the addresses of those whose host.yml can be read, each in lower case."""
    layout = hosts.Layout(home)
    folders = layout.folders()
    addresses = set()
    for folder in folders:
        try:
            addresses.add(layout.fields(folder).address.lower())
        except hosts.Refused:
            continue
    return {folder.lower() for folder in folders}, addresses


def _name_refusal(name: str, vms: set[str], names: set[str], addresses: set[str]) -> str:
    if "," in name or not patterns.full("vm_name", name):
        return "a machine's name is letters, digits, dots, underscores and hyphens, starting with a letter or a digit"
    said = checks.ssh_alias_refusal(name, (), (name,))
    if said:
        return f"a machine's name is its SSH alias, and this one cannot be: {said}"
    if name.lower() in names:
        return f"{name} is the name of a host of the fleet's: give the machine another"
    if name.lower() in addresses:
        return f"{name} is the address of a host of the fleet's, which ssh would then reach at the machine's address"
    if name.lower() in vms:
        return f"{name} is the name of a VM of the fleet's: give the machine another"
    return ""


def _machine(name: str, entry: object, lines: Mapping[tuple[str, ...], int], path: Path) -> Machine:
    at = lines.get((name,), 1)
    if not isinstance(entry, dict) or not entry:
        raise Refused(f"{path} line {at}: machine {name} is no mapping: {TAKES}")
    for key in entry:
        line = f"{path} line {lines.get((name, str(key)), at)}: machine {name}"
        if isinstance(key, str) and any(word in key.lower() for word in KEY_FILE_WORDS):
            raise Refused(f"{line}: a key file is this computer's own: keep it in client.yml, never in {FILE}")
        if key not in (*REQUIRED, *OPTIONAL):
            raise Refused(f"{line}: that key is none it takes: {TAKES}")
    missing = [key for key in REQUIRED if key not in entry]
    if missing:
        raise Refused(f"{path} line {at}: machine {name} gives no {' and no '.join(missing)}: {TAKES}")

    def held[T](key: str, hold: Callable[[object], T]) -> T:
        try:
            return hold(entry[key])
        except ValueError as error:
            raise Refused(f"{path} line {lines.get((name, key), at)}: machine {name}: {key} {error}") from None

    return Machine(
        name=name,
        address=held("address", _address),
        user=held("user", _user),
        port=held("port", _port) if "port" in entry else None,
        repos=held("repos", _repos) if "repos" in entry else None,
    )


def load(home: paths.Home, *, vms: Iterable[str]) -> list[Machine]:
    """The machines home's machines.yml lists, in its order; none where it is not there. vms is the fleet's VMs'
    names, which no machine may carry, nor a host's name or address. Refused, by the file, the line and why."""
    path = paths.fleet_dir(home) / FILE
    try:
        raw, lines = overrides.literals(path, WHAT)
    except overrides.Refused as error:
        raise Refused(str(error)) from None
    taken = {vm.lower() for vm in vms}
    names, addresses = _apart(home) if raw else (set(), set())
    found: list[Machine] = []
    seen: dict[str, int] = {}
    for name, entry in raw.items():
        if not isinstance(name, str):
            raise Refused(f"{path} line {lines.get((str(name),), 1)}: a machine's name is text, not a number or a null")
        at = lines.get((name,), 1)
        refusal = _name_refusal(name, taken, names, addresses)
        if refusal:
            raise Refused(f"{path} line {at}: {refusal}")
        if name.lower() in seen:
            raise Refused(
                f"{path} line {at}: machine {name} is named on line {seen[name.lower()]} too, in other letters' case:"
                " ssh takes the two for one alias"
            )
        seen[name.lower()] = at
        found.append(_machine(name, entry, lines, path))
    return found
