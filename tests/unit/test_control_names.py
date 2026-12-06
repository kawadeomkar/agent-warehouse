"""The add-on's names, spelled once in lib/claude_vm/control/names.py (docs/architecture/engine.md §16.11).

Every account, group, unit, socket, directory, file, peer role and job kind the add-on gives a controller is a constant
of names.py, and no other file under lib/claude_vm/control/ or roles/controller/ spells one, in its text or its own
name: not whole, not in the form a unit's line takes (a directory relative to /run, /var/lib or /var/cache, a socket
after %t), not as a socket's or a file's own name joined to a constant, not as anything that begins with aw-, and not
built from names.PREFIX or names.DIRECTORY. A later card that needs a name takes it from there, so that the unit files,
the controller's role and the code can never name two sockets for one. names.py imports the standard library alone,
since the bridge's programs and the updater read it where no package of the release is installed.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from harness import REPO, repo_files

from claude_vm.control import names

LIB = REPO / "lib"
NAMES = LIB / "claude_vm" / "control" / "names.py"
# Where a name could be spelled again: the add-on's code, and the controller's role once it exists.
SCANNED = ("lib/claude_vm/control", "roles/controller")
# sun_path is 108 bytes on Linux and 104 on macOS, where the add-on's tests run too; the card asks for under 100.
SOCKET_BYTES = 100
# A Linux account's or group's name as useradd takes it, at most 32 bytes.
ACCOUNT = re.compile(r"[a-z][a-z0-9-]{0,31}\Z")
# A unit's name as systemd takes it, a template's included.
UNIT = re.compile(r"[a-z0-9-]+@?\.(?:service|socket|timer|slice)\Z")
# needrestart's override for the product's units, which L16 writes into names.NEEDRESTART: a library's update must
# never restart a running job's unit (which would end the job) or the key holder (which would seal the store).
NEEDRESTART_OVERRIDE = re.compile(r"\Aaw-")
# The roots names.py builds its names from: read nowhere else, since a name built from one is a name spelled again.
# Neither is looked for as text: every account, group and unit begins with aw- (AW finds those), and agent-warehouse
# alone is the product's name, which a pool's mark or a VM's label says too.
ROOTS = {"PREFIX", "DIRECTORY"}
AW = re.compile(r"\baw-")
# Where a unit's line or a task places a path: a name found after one of these is found in the form the line writes.
BASES = ("/run/", "/var/lib/", "/var/cache/", "/etc/", "/opt/", "/usr/lib/")
# A name with one of these in it is found anywhere in a file's text; one without, a word, as a whole Python string.
DISTINCT = frozenset("/-._")
# A socket's or file's own name that is a word, found after a / as well, but these two, which other paths end in
# (Proxmox's status/current, which a status read asks for; any socket of another program's).
COMMON = {"current", "socket"}
# A name glued to a template's variable, as {{ controller_prefix }}api.
GLUED = re.compile(r"\}\}[\w-]")


def _constants() -> dict[str, str]:
    """Every module-level string of names.py, by its constant's name, a Role's value among them."""
    found = {key: value for key, value in vars(names).items() if key.isupper() and isinstance(value, str)}
    found.update({f"Role.{role.name}": role.value for role in names.Role})
    return found


def _spellings() -> tuple[set[str], set[str], set[str]]:
    """What the scan looks for: texts, found anywhere in a file's text or name (a name with a /, -, . or _, and each
    path's form relative to a base); words, found as a whole Python string; and leaves, the word that ends a socket's or
    a file's path, found after a / too."""
    texts, words = set(), set()
    for key, value in _constants().items():
        if key in ROOTS:
            continue
        (texts if DISTINCT & set(value) else words).add(value)
        for base in BASES:
            if value.startswith(base) and "/" in value.removeprefix(base):
                texts.add(value.removeprefix(base))
    leaves = {path.rsplit("/", 1)[1] for path in (*names.SOCKETS, *names.FILES)}
    return texts, words, {leaf for leaf in leaves if not DISTINCT & set(leaf)} - COMMON


def _text(path: Path) -> str | None:
    """A scanned file's text, or None where it is no UTF-8 text (an image, a packed archive)."""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None


def _spelled_in(name: str, text: str | None) -> set[str]:
    """What a scanned file spells of names.py, by its path from the checkout's top and its text (None where it is no
    UTF-8 text): each name, or the form it was found in."""
    texts, words, leaves = _spellings()
    found = set()
    for where in (name, text or ""):
        found |= {spelled for spelled in texts if spelled in where}
        found |= {f"/{leaf}" for leaf in leaves if re.search(rf"/{re.escape(leaf)}(?![\w./-])", where)}
        found |= {match.group() for match in AW.finditer(where)}
    if text is not None and name.endswith(".py"):
        tree = ast.parse(text)
        strings = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)}
        found |= words & strings
        found |= {
            f"names.{node.attr}" for node in ast.walk(tree) if isinstance(node, ast.Attribute) and node.attr in ROOTS
        }
        imported = [alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for alias in node.names]
        found |= {f"names.{alias}" for alias in imported if alias in ROOTS}
    elif text is not None:
        found |= {match.group() for match in GLUED.finditer(text)}
    return found


def test_no_name_is_spelled_anywhere_else_under_control_or_the_controller_s_role() -> None:
    """A name written a second time drifts from the first: the unit file listens on one path and the code connects to
    another. Each must be read from names.py. The files are git's, so what it ignores is never read; a file that is no
    UTF-8 text is held by its name alone."""
    scanned = [path for path in repo_files(*SCANNED, untracked=True) if path != NAMES]
    assert LIB / "claude_vm" / "control" / "__init__.py" in scanned
    spelled = {}
    for path in scanned:
        if found := _spelled_in(str(path.relative_to(REPO)), _text(path)):
            spelled[str(path.relative_to(REPO))] = sorted(found)
    assert spelled == {}


SPELLED = [
    # Review 321's probes: a unit file in systemd's own forms, named by its unit.
    (
        "roles/controller/files/aw-job@.service",
        "RuntimeDirectory=agent-warehouse/jobs/%i\nStateDirectory=agent-warehouse/jobs\nCacheDirectory=agent-warehouse/uv\n",
        {"aw-", names.JOBS_RUNTIME, names.UV_CACHE_DIRECTORY},
    ),
    ("roles/controller/files/aw-broker.socket", "ListenStream=%t/agent-warehouse/api.sock\n", {"aw-", "api.sock"}),
    ("roles/controller/files/one.socket", "ListenStream=%t/agent-warehouse/api.sock\n", {"agent-warehouse/api.sock"}),
    ("roles/controller/files/one.socket", f"ListenStream={names.API_SOCKET}\n", {names.API_SOCKET}),
    # A leaf joined to a constant, in code and in a template.
    (
        "lib/claude_vm/control/r321_probe.py",
        "from pathlib import Path\nfrom claude_vm.control import names\nAPI = Path(names.RUN) / 'api.sock'\n"
        "PAGE = f'{names.RUN}/page.sock'\nSIGNERS = names.CONFIG + '/release_signers'\n",
        {"api.sock", "page.sock", "release_signers"},
    ),
    (
        "roles/controller/templates/web.socket.j2",
        "ListenStream={{ controller_run }}/page.sock\nSocketGroup={{ controller_prefix }}api\n",
        {"page.sock", "}}a"},
    ),
    # A unit or an account by the prefix or a glob, in code and in a task.
    (
        "lib/claude_vm/control/r321_probe.py",
        "from claude_vm.control import names\nGLOB = 'aw-job@*.service'\nKICK = f'{names.PREFIX}kick.timer'\n"
        "USER = names.PREFIX + 'engine'\n",
        {"aw-", "names.PREFIX"},
    ),
    ("roles/controller/tasks/main.yml", "- command: systemctl list-units 'aw-job@*.service'\n", {"aw-"}),
    ("lib/claude_vm/control/probe.py", "from claude_vm.control.names import DIRECTORY\n", {"names.DIRECTORY"}),
    # A word: a role, root and a program's own name, as a whole Python string; the program's after a / anywhere.
    ("lib/claude_vm/control/probe.py", f"ROLE = '{names.Role.JUMP}'\nWHO = 'root'\n", {"jump", "root"}),
    (
        "lib/claude_vm/control/probe.py",
        "import os\nfrom claude_vm.control import names\nBRIDGE = os.path.join(names.PROGRAMS, 'bridge')\n",
        {"bridge"},
    ),
    ("roles/controller/files/one.conf", "ForceCommand {{ controller_programs }}/bridge\n", {"/bridge"}),
    ("lib/claude_vm/control/probe.py", f"KIND = '{names.READ_STATUS}'\n", {names.READ_STATUS}),
]
NOT_SPELLED = [
    # Words inside prose or other names, a package named like a program, Proxmox's status/current, and names read.
    (
        "lib/claude_vm/control/bridge/forced.py",
        '"""The web server and the bridge, as root; see control/bridge/."""\nimport webbrowser\n'
        "from claude_vm.control import names\nREAD = 'nodes/n/qemu/1/status/current'\nSOCKET = names.API_SOCKET\n",
    ),
    ("roles/controller/tasks/main.yml", "- name: the service's jobs\n  vars:\n    role: job\n"),
    ("roles/controller/.DS_Store", None),
]


@pytest.mark.parametrize(("name", "text", "spelled"), SPELLED)
def test_the_scan_finds_a_name_however_it_is_written(name: str, text: str, spelled: set[str]) -> None:
    """Each road through the scan: the whole name, the form a unit's line takes, a socket's or file's own name joined
    to a constant, aw- in a glob or a file's name, a root read, a name glued to a variable, and a word."""
    found = _spelled_in(name, text)
    assert spelled <= found, found


def test_a_file_that_is_no_text_is_held_by_its_name(tmp_path: Path) -> None:
    (tmp_path / "aw-mark.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe")
    assert _text(tmp_path / "aw-mark.png") is None
    assert _spelled_in("roles/controller/files/aw-mark.png", None) == {"aw-"}


@pytest.mark.parametrize(("name", "text"), NOT_SPELLED)
def test_the_scan_leaves_a_word_that_is_no_name(name: str, text: str | None) -> None:
    assert _spelled_in(name, text) == set()


def test_every_socket_is_absolute_and_under_100_bytes() -> None:
    assert set(names.SOCKETS) >= set(names.SOCKET_UNITS.values())
    long = {path: len(os.fsencode(path)) for path in names.SOCKETS if len(os.fsencode(path)) >= SOCKET_BYTES}
    assert long == {}
    assert [path for path in names.SOCKETS if not os.path.isabs(path)] == []


def test_every_path_is_absolute_and_normal() -> None:
    paths = [*names.DIRECTORIES, *names.SOCKETS, *names.FILES]
    assert [path for path in paths if not (os.path.isabs(path) and os.path.normpath(path) == path)] == []


def test_a_directory_a_unit_makes_has_the_form_its_line_takes_and_a_socket_or_file_its_own_name() -> None:
    """RuntimeDirectory=, StateDirectory= and CacheDirectory= take a path relative to /run, /var/lib and /var/cache;
    what an install makes (INSTALLED_DIRECTORIES) is no unit's."""
    relative = {
        "/run/": names.RUNTIME_DIRECTORIES,
        "/var/lib/": names.STATE_DIRECTORIES,
        "/var/cache/": names.CACHE_DIRECTORIES,
    }
    made = {base + directory for base, directories in relative.items() for directory in directories}
    assert made == set(names.UNIT_DIRECTORIES) - {names.RUN, names.STATE, names.CACHE}
    assert set(names.DIRECTORIES) == {*names.UNIT_DIRECTORIES, *names.INSTALLED_DIRECTORIES}
    assert not set(names.UNIT_DIRECTORIES) & set(names.INSTALLED_DIRECTORIES)
    own = {value for key, value in vars(names).items() if key.endswith("_NAME") and isinstance(value, str)}
    assert own == {path.rsplit("/", 1)[1] for path in (*names.SOCKETS, *names.FILES) if path != names.JOURNAL_SOCKET}
    assert names.in_unit(names.API_SOCKET) == "%t/" + names.API_SOCKET.removeprefix("/run/")
    assert names.in_unit(names.JOBS_STATE) == f"%S/{names.JOBS_STATE_DIRECTORY}"
    assert names.in_unit(names.UV_CACHE) == f"%C/{names.UV_CACHE_DIRECTORY}"
    assert names.in_unit(names.SIGNERS) == names.SIGNERS


def test_every_name_is_in_the_collection_a_reader_walks() -> None:
    """A socket, unit, directory or file left out of its tuple would escape the checks here and every loop of a later
    card over the tuple (the role makes each account of ACCOUNTS, each directory of INSTALLED_DIRECTORIES)."""
    constants = {key: value for key, value in vars(names).items() if key.isupper() and isinstance(value, str)}
    sockets = {value for key, value in constants.items() if key.endswith("_SOCKET")}
    units = {value for value in constants.values() if UNIT.fullmatch(value)}
    prefixed = {value for key, value in constants.items() if value.startswith(names.PREFIX) and key != "PREFIX"}
    assert sockets == set(names.SOCKETS)
    assert units == set(names.UNITS)
    assert prefixed - units == {*names.ACCOUNTS, *names.GROUPS}
    relative = {*names.RUNTIME_DIRECTORIES, *names.STATE_DIRECTORIES, *names.CACHE_DIRECTORIES}
    listed = {*names.SOCKETS, *names.UNITS, *names.ACCOUNTS, *names.GROUPS, *names.DIRECTORIES, *names.FILES, *relative}
    listed |= set(names.JOB_KINDS)
    left = {key for key, value in constants.items() if value not in listed and not key.endswith("_NAME")}
    assert left == {"PREFIX", "DIRECTORY", "ROOT"}


def test_no_two_names_are_one() -> None:
    """Two constants of one value would be one socket, account or directory under two names."""
    values = [
        *names.ACCOUNTS,
        *names.GROUPS,
        *names.UNITS,
        *names.SOCKETS,
        *names.DIRECTORIES,
        *names.FILES,
        *names.JOB_KINDS,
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
