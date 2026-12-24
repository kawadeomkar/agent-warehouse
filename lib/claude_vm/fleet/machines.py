"""machines.yml: the machines the owner lists by hand in the fleet's folder, held to their shape and never written
(docs/architecture/engine/9-fleet.md §16.9). `load(home, vms=...)` returns them in the file's order, or refuses the file
with its path, the line and the reason, never a value back. `EXAMPLE` is the block a person copies into it. Standard
library, the overrides' reader of literals and the hosts' folders at import; YAML in the functions that read.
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
OPTIONAL = ("port", "repos", "automation")
KEY_FILE_WORDS = ("key", "identity")
AUTOMATION = "aw-auto"

IPV4 = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,3}){3}\Z")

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
    """One machine as the owner listed it: port and repos None where the file gives none; automation, whether the
    product works on it through its own account, aw-auto (card L20d), False where the file gives none."""

    name: str
    address: str
    user: str
    port: int | None = None
    repos: tuple[str, ...] | None = None
    automation: bool = False


def _address(value: object) -> str:
    if isinstance(value, str) and IPV4.match(value):
        try:
            ip = ipaddress.IPv4Address(value)
        except ValueError:
            raise ValueError("takes an IPv4 address of four numbers from 0 to 255, with no leading 0") from None
        if ip.is_unspecified or ip.is_multicast or ip.is_reserved:
            raise ValueError("takes an address a machine is reached at: never all zeros, a multicast or a reserved one")
        return value
    if (
        not isinstance(value, str)
        or not patterns.full("machine_address", value)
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


def _automation(value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError("takes true or false: true works on the machine through an account of the product's, aw-auto")
    return value


TAKES = "a machine takes address and user, and optionally port, repos and automation"
NAME_MOST = 63


def _apart(home: paths.Home, path: Path) -> tuple[set[str], set[str]]:
    """The names no machine may take, and every name this computer reaches a host by, in lower case (Layout's)."""
    try:
        named, reached_by = hosts.Layout(home).named_hosts()
    except hosts.Refused as error:
        raise Refused(f"{path}: no machine's name can be held apart from the fleet's hosts: {error}") from None
    return {each.lower() for each in named}, {each.lower() for each in reached_by}


def finishing(names: Iterable[object]) -> bool:
    """Whether names may stand as a retire's machines still to finish (§16.9): each a name of vm_name's pattern without
    a comma, a listed machine's or a VM's, each once in any case."""
    listed = list(names)
    if not all(isinstance(name, str) and "," not in name and patterns.full("vm_name", name) for name in listed):
        return False
    return len({str(name).casefold() for name in listed}) == len(listed)


def name_refusal(name: str) -> str:
    """Why name is no machine's name, whatever else the fleet holds; "" where it is one."""
    if "," in name or len(name) > NAME_MOST or not patterns.full("vm_name", name):
        return (
            f"a machine's name is letters, digits and hyphens, starting with a letter or a digit, at most"
            f" {NAME_MOST} characters"
        )
    if "_" in name:
        return (
            "a machine's name has no underscore, as a VM's has none: the command line reads each _ in a name as -, so"
            " this one could never be named there; write it with a hyphen"
        )
    if checks.ADDRESS_LIKE_RE.fullmatch(name):
        return "a machine's name is its SSH alias, and ssh reads this one as an address: give the machine a name"
    if "." in name:
        return (
            "a machine's name is its SSH alias and has no dot, so that ssh never takes it for a real host's name: give"
            " the machine a name of its own, and its host name as its address"
        )
    return ""


def _name_refusal(name: str, vms: set[str], named: set[str], reached_by: set[str]) -> str:
    refusal = name_refusal(name)
    if refusal:
        return refusal
    if name.lower() in named:
        return f"{name} is a name no machine may take (localhost, or a host of the fleet's): give the machine another"
    if name.lower() in reached_by:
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
        automation=held("automation", _automation) if "automation" in entry else False,
    )


def _key_line(path: Path, index: int) -> int | None:
    """The line the file's index-th top-level key is on, from its composed node; None where it no longer reads so."""
    import yaml

    try:
        data = overrides._bytes(path, WHAT)
        if data is None:
            return None
        loader = yaml.SafeLoader(data.decode("utf-8"))
        try:
            root = loader.get_single_node()
        finally:
            loader.dispose()
    except (overrides.Refused, yaml.YAMLError, UnicodeDecodeError, RecursionError):
        return None
    if not isinstance(root, yaml.MappingNode) or index >= len(root.value):
        return None
    return root.value[index][0].start_mark.line + 1


def named(home: paths.Home, text: str) -> tuple[str, ...]:
    """The machines text, a machines.yml's as an export carries it, names, in its order, each in a machine name's form
    (name_refusal: one read as no text, or not in that form, left out); Refused, by the file and why, where it is not
    read (card L99a)."""
    path = paths.fleet_dir(home) / FILE
    try:
        raw, _ = overrides.literals(path, WHAT, text=text)
    except overrides.Refused as error:
        raise Refused(str(error)) from None
    return tuple(name for name in raw if isinstance(name, str) and not name_refusal(name))


def load(home: paths.Home, *, vms: Iterable[str]) -> list[Machine]:
    """The machines home's machines.yml lists, in its order; none where it is not there. vms is the fleet's VMs'
    names (never one string: TypeError), which no machine may carry, nor localhost, a host's name or address, or another
    machine's address. Refused, by the file, the line and why."""
    if isinstance(vms, str):
        raise TypeError("vms is the fleet's VMs' names, never one string")
    path = paths.fleet_dir(home) / FILE
    handed = home.handed
    if handed is not None and handed.unlisted:
        raise Refused(handed.unlisted)
    try:
        raw, lines = overrides.literals(path, WHAT, text=None if handed is None else handed.machines)
    except overrides.Refused as error:
        raise Refused(str(error)) from None
    taken = {vm.lower() for vm in vms}
    named, reached_by = _apart(home, path) if raw else (set(), set())
    found: list[tuple[Machine, int]] = []
    seen: dict[str, int] = {}
    for index, (name, entry) in enumerate(raw.items()):
        if not isinstance(name, str):
            line = _key_line(path, index)
            raise Refused(
                f"{path}{'' if line is None else f' line {line}'}: a machine's name is text, and YAML reads this one as"
                " a number, a boolean or a null: put it in quotes"
            )
        at = lines.get((name,), 1)
        refusal = _name_refusal(name, taken, named, reached_by)
        if refusal:
            raise Refused(f"{path} line {at}: {refusal}")
        if name.lower() in seen:
            raise Refused(
                f"{path} line {at}: machine {name} is named on line {seen[name.lower()]} too, in other letters' case:"
                " the two would take one identity, whose host key ssh files in lower case"
            )
        seen[name.lower()] = at
        found.append((_machine(name, entry, lines, path), at))
    for machine, at in found:
        if any(other.address.lower() == machine.name.lower() for other, _ in found if other is not machine):
            raise Refused(
                f"{path} line {at}: machine {machine.name} is another machine's address, which ssh would then reach at"
                " this machine's address"
            )
    return [machine for machine, _ in found]
