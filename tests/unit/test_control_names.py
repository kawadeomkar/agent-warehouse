"""The add-on's names, spelled once in lib/claude_vm/control/names.py (docs/architecture/engine.md §16.11).

Every account, group, unit, socket, directory, file, peer role and job kind the add-on gives a controller is a constant
of names.py, and no other file under lib/claude_vm/control/ or roles/controller/ spells one: a later card that needs a
name takes it from there, so that the unit files, the controller's role and the code can never name two sockets for
one. names.py imports the standard library alone, since the bridge's programs and the updater read it where no package
of the release is installed.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from claude_vm.control import names

REPO = Path(__file__).resolve().parents[2]
LIB = REPO / "lib"
NAMES = LIB / "claude_vm" / "control" / "names.py"
# Where a name could be spelled again: the add-on's code, and the controller's role once it exists.
SCANNED = (LIB / "claude_vm" / "control", REPO / "roles" / "controller")
# sun_path is 108 bytes on Linux and 104 on macOS, where the add-on's tests run too; the card asks for under 100.
SOCKET_BYTES = 100
# A Linux account's or group's name as useradd takes it, at most 32 bytes.
ACCOUNT = re.compile(r"[a-z][a-z0-9-]{0,31}\Z")
# A unit's name as systemd takes it, a template's included.
UNIT = re.compile(r"[a-z0-9-]+@?\.(?:service|socket|timer|slice)\Z")
# needrestart's override for the product's units, which L16 writes into names.NEEDRESTART: a library's update must
# never restart a running job's unit (which would end the job) or the key holder (which would seal the store).
NEEDRESTART_OVERRIDE = re.compile(r"\Aaw-")


def _constants() -> dict[str, str]:
    """Every module-level string of names.py, by its constant's name, a Role's value among them."""
    found = {key: value for key, value in vars(names).items() if key.isupper() and isinstance(value, str)}
    found.update({f"Role.{role.name}": role.value for role in names.Role})
    return found


def _spellings() -> tuple[set[str], set[str]]:
    """The names a scan looks for: those that read as a name anywhere (a path, a prefixed name, a dotted kind), found as
    text; and the bare words (a peer's role, root), found as a whole string of Python's."""
    distinct, words = set(), set()
    for key, value in _constants().items():
        if key == "PREFIX":
            continue
        (distinct if ("/" in value or "-" in value or "." in value) else words).add(value)
    return distinct, words


def _scanned() -> list[Path]:
    """Every file under SCANNED but names.py itself and what Python caches."""
    return sorted(
        path
        for folder in SCANNED
        if folder.is_dir()
        for path in folder.rglob("*")
        if path.is_file() and path != NAMES and "__pycache__" not in path.parts
    )


def _spelled_in(path: Path, text: str) -> set[str]:
    """The names of names.py that a file's text spells."""
    distinct, words = _spellings()
    found = {name for name in distinct if name in text}
    if path.suffix == ".py":
        strings = {node.value for node in ast.walk(ast.parse(text)) if isinstance(node, ast.Constant)}
        found |= words & strings
    return found


def test_no_name_is_spelled_anywhere_else_under_control_or_the_controller_s_role() -> None:
    """A name written a second time drifts from the first: the unit file listens on one path and the code connects to
    another. Each must be read from names.py."""
    scanned = _scanned()
    assert LIB / "claude_vm" / "control" / "__init__.py" in scanned
    spelled = {str(path.relative_to(REPO)): sorted(_spelled_in(path, path.read_text())) for path in scanned}
    assert {path: found for path, found in spelled.items() if found} == {}


def test_the_scan_finds_a_name_however_it_is_written() -> None:
    """Each road through the scan: a path, a prefixed name and a dotted kind as text in any file, and a bare word only
    as a whole Python string, never as a part of a word."""
    code = Path("probe.py")
    yaml = Path("probe.yml")
    assert _spelled_in(yaml, f"listen: {names.API_SOCKET}\n") == {names.API_SOCKET, names.RUN}
    assert _spelled_in(yaml, f"user: {names.ENGINE}\n") == {names.ENGINE}
    assert _spelled_in(code, f'KIND = "{names.RENEW_GITHUB}"\n') == {names.RENEW_GITHUB}
    assert _spelled_in(code, f'socket = f"{names.RUN}/{{name}}"\n') == {names.RUN}
    assert _spelled_in(code, f'ROLE = "{names.Role.LOOKUP}"\n') == {names.Role.LOOKUP.value}
    assert _spelled_in(code, 'ROLE = "root"\n') == {names.ROOT}
    assert _spelled_in(code, '"""The web server and the bridge, as root."""\nimport webbrowser\n') == set()
    assert _spelled_in(yaml, "role: lookup\n") == set()


def test_every_socket_is_absolute_and_under_100_bytes() -> None:
    assert set(names.SOCKETS) >= set(names.SOCKET_UNITS.values())
    long = {path: len(os.fsencode(path)) for path in names.SOCKETS if len(os.fsencode(path)) >= SOCKET_BYTES}
    assert long == {}
    assert [path for path in names.SOCKETS if not os.path.isabs(path)] == []


def test_every_path_is_absolute_and_normal() -> None:
    paths = [*names.DIRECTORIES, *names.SOCKETS, *names.FILES]
    assert [path for path in paths if not (os.path.isabs(path) and os.path.normpath(path) == path)] == []


def test_every_name_is_in_the_collection_a_reader_walks() -> None:
    """A socket, unit, directory or file left out of its tuple would escape the checks here and every loop of a later
    card over the tuple (the role makes each account of ACCOUNTS, each directory of DIRECTORIES)."""
    constants = {key: value for key, value in vars(names).items() if key.isupper() and isinstance(value, str)}
    sockets = {value for key, value in constants.items() if key.endswith("_SOCKET")}
    units = {value for value in constants.values() if UNIT.fullmatch(value)}
    prefixed = {value for key, value in constants.items() if value.startswith(names.PREFIX) and key != "PREFIX"}
    assert sockets == set(names.SOCKETS)
    assert units == set(names.UNITS)
    assert prefixed - units == {*names.ACCOUNTS, *names.GROUPS}
    listed = {*names.SOCKETS, *names.UNITS, *names.ACCOUNTS, *names.GROUPS, *names.DIRECTORIES, *names.FILES}
    assert set(constants) - {key for key, value in constants.items() if value in listed} == {
        "PREFIX",
        "ROOT",
        "RENEW_GITHUB",
    }


def test_no_two_names_are_one() -> None:
    """Two constants of one value would be one socket, account or directory under two names."""
    values = [
        *names.ACCOUNTS,
        *names.GROUPS,
        *names.UNITS,
        *names.SOCKETS,
        *names.DIRECTORIES,
        *names.FILES,
        names.RENEW_GITHUB,
    ]
    assert sorted(value for value in set(values) if values.count(value) > 1) == []


def test_every_account_group_and_unit_is_the_product_s_by_its_prefix() -> None:
    """useradd takes each account and group, systemd each unit, and needrestart's one override (^aw-) leaves every unit
    of the product alone."""
    assert [name for name in (*names.ACCOUNTS, *names.GROUPS) if not ACCOUNT.fullmatch(name)] == []
    assert [unit for unit in names.UNITS if not UNIT.fullmatch(unit)] == []
    every = (*names.ACCOUNTS, *names.GROUPS, *names.UNITS)
    assert [name for name in every if not NEEDRESTART_OVERRIDE.match(name)] == []
    assert NEEDRESTART_OVERRIDE.pattern == rf"\A{names.PREFIX}"


def test_each_group_s_members_and_each_role_s_account_are_the_add_on_s() -> None:
    assert {member for members in names.GROUPS.values() for member in members} <= set(names.ACCOUNTS)
    assert set(names.ROLE_ACCOUNTS) == set(names.Role)
    assert set(names.ROLE_ACCOUNTS.values()) <= {*names.ACCOUNTS, names.ROOT}


def test_names_imports_the_standard_library_alone() -> None:
    """Run as the bridge's programs and the updater run it: isolated, with no site-packages, so that a package of the
    release imported here fails the import."""
    script = (
        f"import json, sys; sys.path.insert(0, {str(LIB)!r}); before = set(sys.modules); "
        "import claude_vm.control.names; "
        "print(json.dumps(sorted({key.split('.')[0] for key in set(sys.modules) - before}"
        " - set(sys.stdlib_module_names))))"
    )
    done = subprocess.run([sys.executable, "-I", "-S", "-c", script], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == ["claude_vm"]
