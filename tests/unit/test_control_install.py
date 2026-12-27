"""The controller's install, lib/claude_vm/control/install.py, which the controller's role applies through its lookup
(docs/architecture/engine/11-control.md §16.11): every unit of names.UNITS written, each socket at its path and named
for the program that takes it, the accounts in the groups names.py gives them, the folders' owners and modes, the tree
the updater reads its check from, sshd's drop-in and the files; the kick's call and the key holder's entry; the role
reading each part of the plan, and the updater its part after a switch. The real systemd and sshd are the controller
scenario's (molecule/controller/)."""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import operator
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import sysconfig
import tempfile
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml
from harness import REPO, load_module, placed

from claude_vm.control import install, names, upkeep
from claude_vm.control.job import units as job_units
from claude_vm.control.keys import main as keys_main
from claude_vm.control.keys import slots
from claude_vm.control.service import jobs, kick, starter
from claude_vm.control.service import main as service_main
from claude_vm.control.updater import updater
from claude_vm.fleet import passthrough

RELEASE = "1.2.3"
NAME = "control.tailnet.ts.net"
UNITS = install.units(RELEASE, NAME, 255)
TASKS = REPO / "roles" / "controller" / "tasks" / "main.yml"
# where a call of os's, or a Path's method, that makes or sets a mode takes it (X30's B0)
OS_MODE = {"chmod": 1, "fchmod": 1, "lchmod": 1, "mkdir": 1, "makedirs": 1, "mknod": 1, "mkfifo": 1, "open": 2}
PATH_MODE = {"chmod": 0, "lchmod": 0, "mkdir": 0, "touch": 0}
FOLDS = {ast.BitOr: operator.or_, ast.BitAnd: operator.and_, ast.BitXor: operator.xor}
SET_ID = stat.S_ISUID | stat.S_ISGID
Named = dict[str, list[ast.expr]]


def _lines(text: str) -> list[str]:
    return text.splitlines()


def test_every_unit_of_names_is_written_in_its_order() -> None:
    assert list(UNITS) == list(names.UNITS)
    assert all(text.endswith("\n") and "[Unit]\n" in text for text in UNITS.values())


@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("systemd-analyze"), reason="systemd reads the units")
def test_systemd_reads_every_unit_of_the_install(tmp_path: Path) -> None:
    """Every unit install.units writes, as written for the systemd that reads them, its release's interpreter this
    one's, which the lane has."""
    said = subprocess.run(["systemd-analyze", "--version"], capture_output=True, text=True, timeout=60, check=True)
    every = install.units(RELEASE, NAME, int(said.stdout.split()[1]))
    for name, text in every.items():
        (tmp_path / name).write_text(text.replace(install.python(RELEASE), sys.executable))
    done = subprocess.run(
        ["systemd-analyze", "verify", "--man=no", *(str(tmp_path / name) for name in every)],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert (done.returncode, done.stderr) == (0, ""), done.stderr


def test_each_socket_listens_at_its_path_and_hands_its_program_the_name_it_takes() -> None:
    """The service takes aw-api.socket and aw-page.socket by LISTEN_FDNAMES, the key holder its two, and nothing reads
    a descriptor's position (X31)."""
    for unit, path in names.SOCKET_UNITS.items():
        assert f"ListenStream={names.in_unit(path)}" in _lines(UNITS[unit]), unit
    taken = {service_main.API, service_main.PAGE, keys_main.KEYS, keys_main.AGENT}
    for unit in taken:
        assert f"FileDescriptorName={unit}" in _lines(UNITS[unit])
    assert f"Sockets={service_main.API} {service_main.PAGE}" in _lines(UNITS[names.SERVICE_UNIT])
    assert f"Sockets={keys_main.KEYS} {keys_main.AGENT}" in _lines(UNITS[names.KEYS_UNIT])


def test_each_socket_is_open_to_the_accounts_of_its_group_alone() -> None:
    wanted = {
        names.API_SOCKET_UNIT: names.API_CLIENTS,
        names.KEYS_SOCKET_UNIT: names.KEY_CLIENTS,
        names.AGENT_SOCKET_UNIT: names.JOB,
        names.UPDATER_SOCKET_UNIT: names.SERVICE,
    }
    for unit, group in wanted.items():
        assert {f"SocketGroup={group}", "SocketMode=0660"} <= set(_lines(UNITS[unit])), unit
    assert "SocketMode=0600" in _lines(UNITS[names.PAGE_SOCKET_UNIT])
    assert not any(line.startswith("SocketGroup=") for line in _lines(UNITS[names.PAGE_SOCKET_UNIT]))


def test_the_service_is_started_with_its_name_and_release_from_the_release_s_environment() -> None:
    service = _lines(UNITS[names.SERVICE_UNIT])
    python = f"{names.RELEASES}/{RELEASE}/{updater.ENVIRONMENT}/bin/python"
    assert f"ExecStart={python} -I -m claude_vm.control.service.main --name {NAME} --release {RELEASE}" in service
    assert {"Type=notify", f"User={names.SERVICE}", f"ReadWritePaths={names.in_unit(names.JOBS_STATE)}"} <= set(service)
    assert f"ImportCredential={names.PUSH_CREDENTIAL_NAME}" in service
    assert not any(line.startswith("LoadCredential") for line in service)
    with pytest.raises(install.Refused):
        install.units(RELEASE, "control", 255)
    with pytest.raises(install.Refused):
        install.units("../1.2.3", NAME, 255)


def test_the_kick_resets_the_service_and_its_sockets_then_starts_the_sockets_then_asks() -> None:
    """X31: past its start limit the service leaves both sockets failed, and neither the timer nor the kick's call
    alone brings them back. X5: the service and its scheduler start on a connection alone, so the timer kicks a minute
    after a boot, never only at the next full hour."""
    starts = [line for line in _lines(UNITS[names.KICK_UNIT]) if line.startswith("Exec")]
    sockets = f"{names.API_SOCKET_UNIT} {names.PAGE_SOCKET_UNIT}"
    assert starts == [
        f"ExecStartPre=-/usr/bin/systemctl reset-failed {names.SERVICE_UNIT} {sockets}",
        f"ExecStartPre=/usr/bin/systemctl start {sockets}",
        f"ExecStart={install.python(RELEASE)} -I -m claude_vm.control.service.kick",
    ]
    assert {"OnBootSec=1min", "OnCalendar=hourly", "Persistent=true"} <= set(_lines(UNITS[names.KICK_TIMER]))


def test_the_key_holder_keeps_its_identity_across_a_crash_and_its_memory_for_scrypt() -> None:
    """Review 466 and X13: Restart=on-failure keeps the descriptor store, which FileDescriptorStorePreserve= at its
    default drops once the unit fails for good; scrypt at 2^20 takes 1 GiB; ProtectProc=invisible, as L11 reads the
    jobs slice's cgroup and never /proc."""
    keys = _lines(UNITS[names.KEYS_UNIT])
    assert {"Restart=on-failure", "FileDescriptorStoreMax=1", "ProtectProc=invisible"} <= set(keys)
    assert not any(line.startswith("FileDescriptorStorePreserve=") for line in keys)
    memory = next(line.removeprefix("MemoryMax=") for line in keys if line.startswith("MemoryMax="))
    assert int(memory.removesuffix("M")) * 2**20 >= 1.1 * 2**30
    assert any(line.startswith("StartLimitBurst=") for line in keys)
    assert f"Wants={names.SSH_AGENT_UNIT}" in keys


def test_the_jobs_slice_holds_twenty_deploy_jobs_peaks_and_leaves_the_rest_of_a_4_gib_vm_to_the_others() -> None:
    """X17 (card L21f): each deploy job peaked at 119 to 125 MiB by systemd's count; a 4 GiB control VM's kernel gives
    3,915 MiB, and X17 leaves the service, the key holder and the system 768 MiB of it beside a bound jobs' slice."""
    assert f"MemoryMax={job_units.SLICE_MEMORY_MIB}M" in _lines(UNITS[names.JOBS_SLICE])
    assert jobs.DEPLOYS_MOST * 125 <= job_units.SLICE_MEMORY_MIB <= 3915 - 768


def test_no_unit_sets_what_systemd_259_ignores_or_names_an_instance_s_spelling() -> None:
    """X1: CPUAccounting= is ignored on 259, and an Accept=yes instance is 0-<pid>-0 on 255 but not on 259."""
    every = "".join(UNITS.values())
    assert "CPUAccounting=" not in every
    assert re.search(r"@0-", every) is None


def _named(tree: ast.AST) -> Named:
    """What each name of tree's is given: assigned, imported from a module, or a parameter's default."""
    named: Named = {}
    for node in tree.body if isinstance(tree, ast.Module) else ast.walk(tree):
        if isinstance(node, ast.Assign | ast.AnnAssign | ast.AugAssign | ast.NamedExpr) and node.value is not None:
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    named.setdefault(target.id, []).append(node.value)
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                imported = ast.Attribute(ast.Name(node.module.rsplit(".", 1)[-1]), alias.name)
                named.setdefault(alias.asname or alias.name, []).append(imported)
    if isinstance(tree, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
        given = tree.args
        positional = [*given.posonlyargs, *given.args]
        positional = positional[len(positional) - len(given.defaults) :]
        pairs: list[tuple[ast.arg, ast.expr | None]] = [*zip(positional, given.defaults, strict=True)]
        pairs += zip(given.kwonlyargs, given.kw_defaults, strict=True)
        for arg, default in pairs:
            if default is not None:
                named.setdefault(arg.arg, []).append(default)
    return named


def _folded(node: ast.AST, named: Named, modules: Mapping[str, list[Named]], seen: frozenset[object]) -> int | None:
    """node's value where it is an int of constants, stat's names and | & ^ ~ of them; else None."""
    match node:
        case ast.Constant(value=int() as value) if type(value) is int:
            return value
        case ast.Attribute(value=ast.Name(id="stat"), attr=attr) if type(getattr(stat, attr, None)) is int:
            return getattr(stat, attr)
        case ast.Attribute(value=ast.Name(id=module), attr=attr) if (module, attr) not in seen:
            there = [each for each in modules.get(module, ()) if len(each.get(attr, ())) == 1]
            return _folded(there[0][attr][0], there[0], modules, seen | {(module, attr)}) if len(there) == 1 else None
        case ast.Name(id=name) if name not in seen and len(named.get(name, ())) == 1:
            return _folded(named[name][0], named, modules, seen | {name})
        case ast.UnaryOp(op=ast.Invert(), operand=operand):
            value = _folded(operand, named, modules, seen)
            return None if value is None else ~value
        case ast.BinOp(left=left, op=op, right=right) if type(op) in FOLDS:
            one, other = _folded(left, named, modules, seen), _folded(right, named, modules, seen)
            return None if one is None or other is None else FOLDS[type(op)](one, other)
    return None


def _asks(
    node: ast.AST, named: Named, modules: Mapping[str, list[Named]], seen: frozenset[object] = frozenset()
) -> bool:
    """Whether a mode written as node may hold a setuid or setgid bit: by its value where it folds, else by any st_mode
    read and not masked, and a name by every value it is given."""
    value = _folded(node, named, modules, seen)
    if value is not None:
        return bool(value & SET_ID)
    match node:
        case ast.Attribute(attr="st_mode") | ast.UnaryOp(op=ast.Invert()):
            return True
        case ast.Attribute(value=ast.Name(id=module), attr=attr) if (module, attr) not in seen:
            given = [(each, value) for each in modules.get(module, ()) for value in each.get(attr, ())]
            return any(_asks(value, each, modules, seen | {(module, attr)}) for each, value in given)
        case ast.Name(id=name) if name not in seen:
            return any(_asks(value, named, modules, seen | {name}) for value in named.get(name, ()))
        case ast.BinOp(left=left, op=ast.BitAnd(), right=right):
            return _asks(left, named, modules, seen) and _asks(right, named, modules, seen)
    children = [child for child in ast.iter_child_nodes(node) if isinstance(child, ast.expr)]
    return any(_asks(child, named, modules, seen) for child in children)


def _mode(call: ast.Call) -> ast.expr | None:
    func = call.func
    if not isinstance(func, ast.Attribute):
        return None
    at = (OS_MODE if isinstance(func.value, ast.Name) and func.value.id == "os" else PATH_MODE).get(func.attr)
    named = {keyword.arg: keyword.value for keyword in call.keywords}
    return None if at is None else named.get("mode", call.args[at] if len(call.args) > at else None)


def _asked(trees: Mapping[str, ast.Module]) -> list[str]:
    """Each call in trees, each a module's by its path, whose mode may hold a setuid or setgid bit, as path:line."""
    modules: dict[str, list[Named]] = {}
    for path, tree in trees.items():
        modules.setdefault(Path(path).stem, []).append(_named(tree))
    asked: list[str] = []

    def walked(node: ast.AST, named: Named, path: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
                inner = _named(child)
                walked(child, {name: [*named.get(name, ()), *inner.get(name, ())] for name in named | inner}, path)
                continue
            mode = _mode(child) if isinstance(child, ast.Call) else None
            if mode is not None and _asks(mode, named, modules):
                asked.append(f"{path}:{child.lineno}")
            walked(child, named, path)

    for path, tree in trees.items():
        walked(tree, _named(tree), path)
    return asked


def test_no_write_of_the_controller_s_programs_asks_a_setuid_or_setgid_mode() -> None:
    """The service's and the jobs' units take RestrictSUIDSGID=yes, whose filter refuses with EPERM any make or set of
    a setuid or setgid mode (X30's B0, card L17c). No call in control/ asks one, its mode folded, any st_mode in it
    masked; the engine's modules a job loads are not read here, and test_control_jobs.py's _restricted refuses such a
    call of the service's and the job's own writes the tests run."""
    assert {"RestrictSUIDSGID=yes"} <= set(_lines(UNITS[names.SERVICE_UNIT])) & set(_lines(UNITS[names.JOB_UNIT]))
    paths = sorted((REPO / "lib" / "claude_vm" / "control").rglob("*.py"))
    assert _asked({str(path.relative_to(REPO)): ast.parse(path.read_text(), str(path)) for path in paths}) == []


@pytest.mark.parametrize(
    ("body", "asked"),
    [
        ("kept = 0o770 | os.fstat(handle).st_mode & stat.S_ISGID\n    os.fchmod(handle, kept)", ["jobs.py:7"]),
        ("os.fchmod(handle, os.fstat(handle).st_mode | stat.S_ISVTX)", ["jobs.py:6"]),
        ("os.fchmod(handle, stat.S_IMODE(os.fstat(handle).st_mode))", ["jobs.py:6"]),
        ("os.fchmod(handle, ASKED)", ["jobs.py:6"]),
        ("os.fchmod(handle, jobs.ASKED)", ["jobs.py:6"]),
        ("Path(path).touch(mode=0o2640)", ["jobs.py:6"]),
        ("path.mkdir(0o2750, parents=True)", ["jobs.py:6"]),
        ("os.mkdir(path, mode)", ["jobs.py:6"]),
        ("mode |= stat.S_ISUID\n    os.chmod(path, mode & 0o4777)", ["jobs.py:7"]),
        ("os.fchmod(handle, os.fstat(handle).st_mode & 0o777)", []),
        ("os.fchmod(handle, 0o2770 & ~stat.S_ISGID & ~stat.S_ISUID)", []),
        ("os.fchmod(handle, KEPT)", []),
        ("os.mkdir(path, mode & 0o777)", []),
        ("open(path, 'rb', 1024).close()", []),
        ("os.open(path, os.O_RDONLY | os.O_DIRECTORY, dir_fd=handle)", []),
    ],
)
def test_the_scan_finds_a_setid_mode_however_it_is_spelled(body: str, asked: list[str]) -> None:
    """Review 556's M1: a local name, a copied st_mode, a constant of | or another module's, touch; never a buffer."""
    header = "import os, stat\nfrom pathlib import Path\nASKED = 0o770 | stat.S_ISGID\nKEPT = ASKED & 0o777\n"
    assert _asked({"jobs.py": ast.parse(f"{header}def made(handle, path, mode=0o2700):\n    {body}\n")}) == asked


def test_a_job_s_unit_hides_the_other_jobs_processes_from_systemd_257_on() -> None:
    assert job_units.PRIVATE_PIDS_FROM == 257
    assert "PrivatePIDs=yes" in _lines(install.units(RELEASE, NAME, 259)[names.JOB_UNIT])
    assert "PrivatePIDs=yes" not in _lines(UNITS[names.JOB_UNIT])
    assert install.units(RELEASE, NAME, 255)[names.JOB_UNIT] == job_units.units(install.python(RELEASE))[names.JOB_UNIT]


def test_the_updater_and_the_upkeep_run_from_the_tree() -> None:
    assert f"ExecStart={install.PYTHON} -I -S {install.UPDATER}" in _lines(UNITS[names.UPDATER_UNIT])
    assert {"Accept=yes", "StandardInput=socket"} <= {
        *_lines(UNITS[names.UPDATER_SOCKET_UNIT]),
        *_lines(UNITS[names.UPDATER_UNIT]),
    }
    for unit, text in upkeep.units(install.UPDATER).items():
        assert UNITS[unit] == text


def test_the_accounts_are_in_the_groups_names_gives_them_with_a_home_none_can_write() -> None:
    """X10's (5) and review 474's (G): / for a home, which no job can write and ssh never reads a file of; the bridge's
    shell runs its forced command; the bridge's and the jump's groups their own, each key file's group."""
    made = {account["name"]: account for account in install.accounts()}
    assert set(made) == set(names.ACCOUNTS)
    for group, members in (*names.GROUPS.items(), *names.OWN_GROUPS.items()):
        assert {name for name, account in made.items() if group in account["groups"]} == set(members), group
    assert {account["home"] for account in made.values()} == {"/"}
    assert {name for name, account in made.items() if account["shell"] != install.NOLOGIN} == {names.BRIDGE}
    assert all(account["group"] == name for name, account in made.items())
    assert set(install.groups()) == {*names.ACCOUNTS, *names.GROUPS}


def test_every_folder_is_root_s_alone_but_the_jobs_folder_at_the_starter_s_mode() -> None:
    folders = {folder["path"]: folder for folder in install.folders()}
    jobs = folders.pop(names.JOBS_STATE)
    assert (jobs["owner"], jobs["group"], int(jobs["mode"], 8)) == (names.SERVICE, names.JOB, starter.JOBS_MODE)
    assert {(folder["owner"], folder["group"]) for folder in folders.values()} == {(names.ROOT, names.ROOT)}
    assert all(int(folder["mode"], 8) & 0o022 == 0 for folder in folders.values())
    assert set(names.INSTALLED_DIRECTORIES) <= {*folders, names.JOBS_STATE}
    order = [folder["path"] for folder in install.folders()]
    parents = [(os.path.dirname(path), path) for path in order if os.path.dirname(path) in order]
    assert all(order.index(parent) < order.index(path) for parent, path in parents)


def test_the_tree_holds_what_the_updater_s_check_reads_each_folder_down_to_it() -> None:
    """The updater reads its check only from a tree root's alone: every folder from the one holding claude_vm/ down to
    control/service/, and the four files the check loads (L34a's rework)."""
    relative = set(install.TREE_FILES)
    assert {*updater.CHECK_IMPORTS, str(updater.CHECK_IN_TREE)} <= relative
    check = updater.CHECK_IN_TREE.parts
    wanted = {"/".join((names.TREE, *check[:depth])) for depth in range(len(check))}
    assert wanted <= set(install.tree_folders())
    assert install.UPDATER == f"{names.TREE}/claude_vm/control/updater/updater.py"
    for each in install.tree(RELEASE):
        assert (REPO / "lib" / each["src"].split("/lib/", 1)[1]).is_file()
        assert each["path"].startswith(f"{names.TREE}/") and each["mode"] == "0644"
    assert install.bridge_command() == f'#!/bin/sh\nexec /usr/bin/python3 -I -S {install.FORCED} "$@"\n'


def test_sshd_reads_each_account_s_key_file_and_runs_no_look_up_program() -> None:
    lines = _lines(install.drop_in(["100.64.0.1"]))
    assert "AuthorizedKeysCommand" not in "".join(lines)
    assert lines[-1] == "Match all"
    bridge, jump = lines.index(f"Match User {names.BRIDGE}"), lines.index(f"Match User {names.JUMP}")
    # X10's F lists (review 517's M1, 523's L2), line by line: no password and a dead connection dropped in 45 s; the
    # bridge forwards nothing and opens no terminal; the jump forwards local TCP alone and opens no session.
    assert lines[:bridge] == [
        "ListenAddress 100.64.0.1",
        "PasswordAuthentication no",
        "KbdInteractiveAuthentication no",
        "ClientAliveInterval 15",
        "ClientAliveCountMax 3",
    ]
    assert [line.strip() for line in lines[bridge + 1 : jump]] == [
        f"AuthorizedKeysFile {names.AUTHORIZED_KEYS}",
        "AuthenticationMethods publickey",
        "DisableForwarding yes",
        "PermitTTY no",
        "PermitUserRC no",
        "ExposeAuthInfo yes",
        "MaxSessions 10",
    ]
    assert [line.strip() for line in lines[jump + 1 : -1]] == [
        f"AuthorizedKeysFile {names.JUMP_AUTHORIZED_KEYS}",
        "AuthenticationMethods publickey",
        "AllowTcpForwarding local",
        "AllowStreamLocalForwarding no",
        "AllowAgentForwarding no",
        "X11Forwarding no",
        "PermitTTY no",
        "PermitUserRC no",
        "MaxSessions 0",
    ]


def test_a_machine_of_the_person_s_own_keeps_sshd_s_settings_but_for_the_add_on_s_two_accounts() -> None:
    """Review 687's H6: under control --on the drop-in sets nothing outside the bridge's and the jump's Match blocks,
    each of which holds the password and keepalive lines; there is no firewall, no apt policy, nor nftables or
    unattended-upgrades to install (review 692's H3, M2), and the plan keeps own among its inputs, which the updater
    makes it again from."""
    lines = _lines(install.drop_in((), own=True))
    bridge, jump = lines.index(f"Match User {names.BRIDGE}"), lines.index(f"Match User {names.JUMP}")
    sshd = ["PasswordAuthentication no", "KbdInteractiveAuthentication no", "ClientAliveInterval 15"]
    assert bridge == 0 and lines[-1] == "Match all"
    for block in (lines[bridge + 1 : jump], lines[jump + 1 : -1]):
        assert [line.strip() for line in block][:3] == sshd
    files = {each["path"]: each for each in install.files("agents0", "eth0", own=True)}
    assert names.FIREWALL not in files and names.UNATTENDED not in files
    assert files[names.SSHD_DROP_IN]["content"] == install.drop_in((), own=True)
    plan = install.plan(RELEASE, NAME, "agents0", "eth0", systemd=255, own=True)
    vm = install.plan(RELEASE, NAME, "agents0", "eth0", systemd=255)
    assert _given(plan)["own"] is True and install.plan(RELEASE, systemd=255, **_given(plan)) == plan
    assert plan["firewall"] is None and names.FIREWALL_UNIT not in plan["started"]
    assert names.FIREWALL_UNIT not in {each["name"] for each in plan["units"]}
    assert set(vm["packages"]) - set(plan["packages"]) == set(install.MACHINE_WIDE)
    assert {each["path"] for each in vm["files"]} - {each["path"] for each in plan["files"]} == {
        names.FIREWALL,
        names.UNATTENDED,
    }


def test_the_files_are_the_upkeep_s_and_an_interface_out_of_form_is_refused() -> None:
    files = {each["path"]: each for each in install.files("vmbr1", "eth0")}
    assert files[names.FIREWALL]["content"] == upkeep.table("vmbr1", "eth0")
    assert files[names.NEEDRESTART]["content"] == upkeep.needrestart()
    assert files[names.SYSCTL]["content"] == "net/ipv4/conf/vmbr1/arp_ignore = 1\n"
    assert install.sysctl("vmbr1.20") == "net/ipv4/conf/vmbr1.20/arp_ignore = 1\n"
    assert install.plan(RELEASE, NAME, "vmbr1.20")["sysctl"] == {
        "path": names.SYSCTL,
        "key": "net/ipv4/conf/vmbr1.20/arp_ignore",
        "value": "1",
    }
    assert files[names.BRIDGE_COMMAND]["mode"] == "0755"
    assert files[names.SSHD_DROP_IN]["validate"].endswith(" -t -f %s")
    with pytest.raises(install.Refused):
        install.files("vmbr1; drop")


def test_the_role_reads_every_part_of_the_plan_through_its_lookup() -> None:
    """The plan is plain data, the lookup's return; a part the role never reads is an install nobody applies. The
    lookup takes every input the role gives it, own among them (review 692's controller scenario)."""
    plan = install.plan(RELEASE, NAME, "vmbr1", systemd=255)
    assert json.loads(json.dumps(plan)) == plan
    lookup = load_module("roles/controller/lookup_plugins/controller_install.py", "controller_install", register=False)
    given = {"release": RELEASE, "name": NAME, "agents": "vmbr1", "owner": "", "listen": [], "systemd": 255}
    assert lookup.LookupModule().run([], **given, run="tmpfs") == [plan]
    own = install.plan(RELEASE, NAME, "vmbr1", systemd=255, own=True)
    assert lookup.LookupModule().run([], **given, run="tmpfs", own=True) == [own]
    call = TASKS.read_text().partition("lookup('controller_install', ")[2].partition("}}")[0]
    passed = re.findall(r"\b([a-z]+)=", call)
    assert set(passed) == lookup.TAKES and lookup.TAKES <= set(inspect.signature(install.plan).parameters)
    tasks = TASKS.read_text()
    unread = [key for key in plan if f"controller_plan.{key}" not in tasks]
    assert unread == []
    spec = yaml.safe_load((REPO / "roles" / "controller" / "meta" / "argument_specs.yml").read_text())
    given = ("release", "name", "bridge", "owner_interface", "listen", "own")
    assert set(spec["argument_specs"]["main"]["options"]) == {f"controller_{each}" for each in given}


def test_the_role_makes_the_push_s_signing_key_where_none_is_by_the_release_s_python_before_any_unit() -> None:
    """Open point 17 (L43's round 5): the push's signing key is made by root with the release's own Python, only where
    its credential is not, so a run never replaces it, and before any unit is written, so the service starts with it."""
    plan = install.plan(RELEASE, NAME, "vmbr1", systemd=255)
    module = "claude_vm.control.service.push"
    assert plan["push"] == {"path": names.PUSH_CREDENTIAL, "argv": [install.python(RELEASE), "-I", "-m", module]}
    tasks = list(_tasks().items())
    order = [name for name, _ in tasks]
    made = "Make the push's signing key where none is, never replacing one"
    asked = {"argv": "{{ controller_plan.push.argv }}", "creates": "{{ controller_plan.push.path }}"}
    assert dict(tasks)[made] == {"name": made, "ansible.builtin.command": asked}
    assert order.index("Put the release's lib/ on its environment's path") < order.index(made)
    assert order.index(made) < order.index("Write the add-on's units")


def test_the_install_is_refused_where_run_is_no_tmpfs_naming_what_it_is(tmp_path: Path) -> None:
    """L45: a job's short-lived files are in its unit's runtime directory under /run, which must never be a disk; the
    role reads the file system /run lies on before its plan, which names it in its refusal, a /run that is no mount
    point of its own included (review 533's 1: findmnt without --target prints nothing there and fails)."""
    assert install.plan(RELEASE, NAME, "vmbr1", run="tmpfs") == install.plan(RELEASE, NAME, "vmbr1")
    with pytest.raises(install.Refused, match="/run on this machine lies on ext4, not a tmpfs"):
        install.plan(RELEASE, NAME, "vmbr1", run="ext4")
    read = _tasks()["Read the file system /run is on"]
    argv = read["ansible.builtin.command"]["argv"]
    assert argv == ["findmnt", "-n", "-o", "FSTYPE", "--target", "/run"]
    if sys.platform == "linux" and shutil.which("findmnt"):
        plain = tmp_path / "run"
        plain.mkdir()
        done = subprocess.run([*argv[:-1], str(plain)], capture_output=True, text=True, timeout=30, check=False)
        found = done.stdout.strip()
        assert (done.returncode, bool(found)) == (0, True)
        if found != install.RUN_FILESYSTEM:
            with pytest.raises(install.Refused, match=f"lies on {found}, not a tmpfs"):
                install.plan(RELEASE, NAME, "vmbr1", run=found)
    assert (read["register"], read["changed_when"], read["check_mode"]) == ("controller_run_said", False, False)
    made = _tasks()["Make the install's plan from the release's names"]["ansible.builtin.set_fact"]["controller_plan"]
    assert "run=controller_run_said.stdout)" in made
    assert list(_tasks()).index("Read the file system /run is on") < list(_tasks()).index(
        "Make the install's plan from the release's names"
    )


def test_the_polkit_rule_lets_the_service_s_account_stop_a_job_s_unit_and_nothing_else() -> None:
    """Review 470's M4: each condition of the one YES; the controller scenario asks the five stops live (517's M2)."""
    rule = _lines(install.polkit())
    yes = rule.index("        return polkit.Result.YES;")
    assert rule[1] == (
        f'    if (action.id !== "org.freedesktop.systemd1.manage-units" || subject.user !== "{names.SERVICE}") {{'
    )
    assert rule[yes - 2 : yes] == [
        f'    if (template === "{names.JOB_UNIT}" && /^[A-Za-z0-9_-]+$/.test(instance)',
        '        && action.lookup("verb") === "stop") {',
    ]
    assert sum("polkit.Result.YES" in line for line in rule) == 1


ADDING = "Add Tailscale's and GitHub CLI's apt repositories where the machine has no source of its own for one"


def _tasks() -> dict[str, dict[str, Any]]:
    """The role's tasks by name, each of a block's and its rescue's among them."""
    found: dict[str, dict[str, Any]] = {}
    for task in yaml.safe_load(TASKS.read_text()):
        found[task["name"]] = task
        found |= {each["name"]: each for each in (*task.get("block", ()), *task.get("rescue", ()))}
    return found


def test_the_updater_applies_the_role_s_units_tree_and_restarts_read_by_the_release_s_own_python(
    tmp_path: Path,
) -> None:
    """L17a: what the updater applies after its switch is the plan's units, tree and restarts, for the name the role
    keeps for it, read through updater.PLANS from the whole plan alone (538's L4); every unit that runs from the release
    is restarted onto it but a job's template, which a job's start takes as it is, and the kick's one-shot, whose next
    start does."""
    plan = install.plan(RELEASE, NAME, "vmbr1", systemd=255)
    running = {unit for unit, text in UNITS.items() if f"{install.release_folder(RELEASE)}/" in text}
    assert running - set(install.RESTARTED) == {names.JOB_UNIT, names.KICK_UNIT}
    assert "Type=oneshot" in _lines(UNITS[names.KICK_UNIT])
    given = json.dumps(_given(plan))
    argv = [sys.executable, "-I", "-B", "-c", updater.PLANS, str(REPO / "lib"), RELEASE, given, "255", "tmpfs"]
    said = json.loads(subprocess.run(argv, capture_output=True, text=True, timeout=60, check=True, cwd=tmp_path).stdout)
    assert said == {"whole": plan, "purelib": sysconfig.get_path("purelib")}
    refused = subprocess.run([*argv[:-1], "ext4"], capture_output=True, text=True, timeout=60, cwd=tmp_path)
    assert refused.returncode != 0 and "/run on this machine lies on ext4" in refused.stderr
    found = updater.plan_of(json.dumps({**said, "purelib": f"{tmp_path}/.venv/lib"}), tmp_path, RELEASE)
    assert found.units == {unit["name"]: unit["content"] for unit in plan["units"]}
    assert [f"{names.TREE}/{each}" for each in found.tree] == [each["path"] for each in plan["tree"]]
    assert list(found.restarted) == plan["restarted"] and found.whole == plan


def _given(plan: Any) -> dict[str, Any]:
    (found,) = (each for each in plan["files"] if each["path"] == names.INPUTS)
    return json.loads(found["content"])


GIVEN = {"name": NAME, "agents": "vmbr1.20", "owner": "eno1", "listen": ["100.64.0.1"], "codename": "resolute"}
COMPARED = (
    *("repositories", "packages", "groups", "accounts", "folders", "files", "started"),
    *("key_files", "admin", "drop_in", "firewall", "sysctl", "current", "repository_packages", "lib", "signers"),
    *("release", "push"),
)


def test_the_inputs_file_makes_the_plan_again_and_two_releases_differ_in_what_an_update_applies_alone() -> None:
    """L17b: the role writes every input of plan but the release, systemd's version and /run's file system, which the
    updater reads itself (538's H1), into names.INPUTS, so the updater makes from it the plan the role applied; the
    plans of two releases for the same inputs differ only in what an update applies, or every update would be refused.
    """
    plan = install.plan(RELEASE, systemd=255, **GIVEN)
    assert set(install.INPUTS) | {"release", "systemd", "run"} == set(inspect.signature(install.plan).parameters)
    assert _given(plan) == {**GIVEN, "distribution": "ubuntu", "machine": "x86_64", "own": False}
    assert install.plan(RELEASE, systemd=255, **_given(plan)) == plan
    later = install.plan("1.3.0", systemd=255, **_given(plan))
    assert later != plan and updater.differs(install.plan("1.3.0", systemd=255, **GIVEN), later) == []
    assert set(plan) == {*COMPARED, *updater.APPLIED}


PLAN = install.plan(RELEASE, systemd=255, **GIVEN)
UNIT = {"name": "aw-later.service", "path": f"{install.SYSTEM_UNITS}/aw-later.service", "content": ""}
ROTATED = [{**PLAN["repositories"][0], "sha256": "0" * 64}, *PLAN["repositories"][1:]]
MOVED = [{**PLAN["units"][0], "path": f"/run/systemd/system/{PLAN['units'][0]['name']}"}, *PLAN["units"][1:]]


@pytest.mark.parametrize(
    ("changed", "parts"),
    [
        *(({key: "changed"}, [key]) for key in COMPARED),
        ({"started": [*PLAN["started"], UNIT["name"]], "units": [*PLAN["units"], UNIT]}, ["started"]),
        ({"files": PLAN["files"][1:], "folders": PLAN["folders"][:-1]}, ["files", "folders"]),
        ({"units": PLAN["units"][1:]}, [f"the units it drops ({PLAN['units'][0]['name']})"]),
        ({"units": [*PLAN["units"], UNIT]}, []),
        ({"restarted": PLAN["restarted"][1:], "tree": PLAN["tree"][1:]}, []),
        ({"units": [{**each, "content": ""} for each in PLAN["units"]]}, []),
        ({"repositories": ROTATED}, ["repositories"]),
        ({"lib": {**PLAN["lib"], "name": "aw-lib.pth"}}, ["lib"]),
        ({"signers": {**PLAN["signers"], "path": "/etc/signers"}}, ["signers"]),
        ({"tree": [{**PLAN["tree"][0], "mode": "0600"}, *PLAN["tree"][1:]]}, ["the forms of its tree"]),
        ({"tree": [{**PLAN["tree"][0], "src": "/tmp/x.py"}, *PLAN["tree"][1:]]}, ["the forms of its tree"]),
        ({"units": MOVED}, ["the forms of its units"]),
    ],
)
def test_a_part_of_the_plan_an_update_does_not_apply_is_named_where_it_differs(
    changed: dict[str, Any], parts: list[str]
) -> None:
    """L17b: every part of the plan the running release's Python makes for the same release, but the units' texts and
    the tree's and the restarts' lists, is the role's (538's L1), so a release whose plan differs in one, in the form of
    a unit or a tree file, or starts or drops a unit, is refused by its parts' names; so is one that drops a part."""
    assert updater.differs(PLAN, {**PLAN, **changed}) == parts
    if parts and parts[0] in PLAN:
        assert updater.differs(PLAN, {key: value for key, value in PLAN.items() if key != parts[0]}) == parts[:1]


def test_the_role_writes_each_repository_from_the_plan_and_its_key_by_the_sha_256_the_plan_names() -> None:
    """538's M2: what the role's apt tasks write is the plan's, each repository's key by the SHA-256 the plan names,
    which the role checks before it writes it, so a release that rotates a key differs in repositories."""
    tasks = _tasks()
    plan = install.plan(RELEASE, NAME, "vmbr1", machine="aarch64")
    assert {each["architectures"] for each in plan["repositories"]} == {"arm64"}
    assert {(each["architectures"], each["components"]) for each in PLAN["repositories"]} == {("amd64", "main")}
    for each in plan["repositories"]:
        held = REPO / "roles" / "controller" / "files" / each["key"]
        assert hashlib.sha256(held.read_bytes()).hexdigest() == each["sha256"] == install.KEYS[each["key"]]
    assert tasks["Install what managing an apt repository needs"]["ansible.builtin.apt"]["name"] == (
        "{{ controller_plan.repository_packages }}"
    )
    adding = tasks[ADDING]
    written = adding["ansible.builtin.deb822_repository"]
    read = {key for key, value in written.items() if str(value).startswith("{{ item.0.")}
    assert read == {"name", "uris", "suites", "components", "architectures"}
    assert set(written) - read == {"types", "signed_by", "state"} and written["signed_by"].endswith("item.0.key) }}")
    checked = tasks["Assert each vendored key is the one the plan names"]
    assert "hash('sha256') == item.sha256" in checked["ansible.builtin.assert"]["that"][0]


def test_a_source_the_machine_has_for_a_repository_s_uri_is_used_and_none_left_by_a_role_that_fails() -> None:
    """Review 692's H2: the role reads each repository's URI in the machine's apt sources but its own file, adds the
    repository only where none names it (apt refuses one URI two sources sign apart), and a run that fails removes the
    repositories it added, then fails as the step did."""
    tasks = _tasks()
    plan = install.plan(RELEASE, NAME, "vmbr1")
    tailscale, github = plan["repositories"]
    assert tailscale["held"] == "^[^#]*https://pkgs[.]tailscale[.]com/stable/ubuntu"
    assert github["held"] == "^[^#]*https://cli[.]github[.]com/packages"
    assert tailscale["file"] == "/etc/apt/sources.list.d/tailscale.sources"
    read = tasks["Read the apt sources of each repository's URI the machine has but the role's own"]
    sources = ["--include=*.list", "--include=*.sources", "{{ item.held }}", "/etc/apt"]
    assert read["ansible.builtin.command"]["argv"] == ["grep", "-rlsE", *sources]
    assert read["failed_when"] == "controller_sources.rc > 1" and read["changed_when"] is False
    adding = tasks[ADDING]
    assert adding["when"] == "item.1.stdout_lines | reject('equalto', item.0.file) | list | length == 0"
    assert adding["loop"] == "{{ controller_plan.repositories | zip(controller_sources.results) | list }}"
    removing = tasks["Remove each apt repository this run added"]
    assert removing["ansible.builtin.deb822_repository"] == {"name": "{{ item.item.0.name }}", "state": "absent"}
    assert "selectattr('changed')" in removing["loop"]
    assert "ansible.builtin.fail" in tasks["Fail as the repositories or the packages did"]


def test_a_machine_of_the_person_s_own_takes_no_firewall_and_no_ssh_socket_check() -> None:
    """Review 692's M1 and M2: under own the FreeBind and nftables.service asserts are skipped, and the firewall's
    reads and its load run only where the plan has a firewall."""
    tasks = _tasks()
    asserts = (
        "Assert ssh.socket binds the tailnet's address before it exists",
        "Assert nftables.service is not enabled",
    )
    for name in asserts:
        assert tasks[name]["when"] == "not controller_own | bool"
    for name in (
        "Read the firewall's table as loaded",
        "Load the firewall's file into its running table",
        "Read the firewall's table as loaded now, changed where the load changed it",
    ):
        assert tasks[name]["when"] == "controller_plan.firewall is not none"


def test_a_run_stopped_part_way_is_finished_by_the_next() -> None:
    """Review 523's M1: no apply reads what this run wrote, so a run stopped after a write leaves it to the next; the
    firewall and sshd reloaded every run, systemd where it holds an older text, the setting where the bridge does."""
    tasks = _tasks()
    assert not [name for name, task in tasks.items() if "register" in task and "ansible.builtin.copy" in task]
    sshd = tasks["Reload sshd, changed where it last read its configuration before its drop-in was written"]
    load = tasks["Load the firewall's file into its running table"]
    argv = ["systemctl", "try-reload-or-restart", "{{ controller_plan.firewall.unit }}"]
    assert load["ansible.builtin.command"]["argv"] == argv and load["when"] == "controller_plan.firewall is not none"
    assert sshd["ansible.builtin.command"]["argv"] == ["systemctl", "try-reload-or-restart", "ssh.service"]
    assert "when" not in sshd and "controller_drop_in_stat.stat.mtime" in sshd["changed_when"]
    after = tasks["Read the firewall's table as loaded now, changed where the load changed it"]
    assert after["changed_when"] == "controller_table_after.stdout != controller_table_before.stdout"
    reload = tasks["Reload systemd's units where it holds an older text of one"]
    assert reload["when"] == "'yes' in controller_units_read.stdout_lines"
    read = tasks["Read whether systemd holds an older text of any of the add-on's units"]
    asked = read["ansible.builtin.command"]
    assert asked["argv"] == ["xargs", "systemctl", "show", "--property=NeedDaemonReload", "--value"]
    assert asked["stdin"] == "{{ controller_loaded_units | join(' ') }}"
    arp = tasks["Apply the agents' bridge's ARP setting where the bridge holds another"]
    assert arp["when"] == "controller_arp.stdout not in ['', controller_plan.sysctl.value]"
    plan = install.plan(RELEASE, NAME, "vmbr1")
    firewall = {"path": names.FIREWALL, "unit": names.FIREWALL_UNIT, "family": "inet", "table": names.TABLE}
    assert plan["firewall"] == firewall
    assert names.FIREWALL_UNIT in plan["started"]


def test_a_service_older_than_its_unit_is_restarted_never_stopped_the_agent_first() -> None:
    """Review 466 and 517's L1 and L13: a stop empties the key holder's descriptor store; the agent restarted after the
    key holder would empty the key it loaded at its start. 523's M1: a process started before its unit's write."""
    assert set(install.RESTARTED) == {names.SSH_AGENT_UNIT, names.SERVICE_UNIT, names.KEYS_UNIT}
    assert install.RESTARTED.index(names.SSH_AGENT_UNIT) < install.RESTARTED.index(names.KEYS_UNIT)
    tasks = _tasks()
    restart = tasks["Restart each running service whose process is older than its unit"]
    assert restart["ansible.builtin.command"]["argv"] == ["xargs", "systemctl", "try-restart"]
    assert restart["ansible.builtin.command"]["stdin"] == "{{ controller_stale | join(' ') }}"
    named = tasks["Name each running service whose process started before its unit was written"]
    active, older = named["when"]
    assert active == "item.0.stdout is search('^ActiveState=active$', multiline=True)"
    assert older.startswith("item.1.stat.mtime | int > item.0.stdout | regex_search('^ExecMainStartTimestamp=@[0-9]+$'")
    read = tasks["Read each release service's state and its process's start"]["ansible.builtin.command"]["argv"]
    assert "--timestamp=unix" in read and "--property=ExecMainStartTimestamp" in read


def test_the_key_holder_starts_after_the_agent_s_socket_is_there_and_restarts_with_it() -> None:
    """Review 517's L2: ssh-agent tells systemd nothing, so its unit is started only once its socket exists. 523's L6:
    the agent restarted alone comes back empty; the key holder, PartOf it, restarts and loads it again."""
    keys = _lines(UNITS[names.KEYS_UNIT])
    assert {f"After={names.SSH_AGENT_UNIT}", f"PartOf={names.SSH_AGENT_UNIT}"} <= set(keys)


def test_the_agent_s_start_waits_for_its_socket_and_fails_without_it() -> None:
    """Review 523's L1: the agent's ExecStartPost=, run as systemd runs it, ends 0 once the socket is there and 1 where
    it never comes, its sleep made instant."""
    post = next(line for line in _lines(UNITS[names.SSH_AGENT_UNIT]) if line.startswith("ExecStartPost="))
    argv = shlex.split(post.removeprefix("ExecStartPost=").replace("$$", "$"))
    assert argv[:2] == [install.SHELL, "-c"] and argv[-1] == names.in_unit(names.SSH_AGENT_SOCKET)
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        (Path(folder) / "sleep").write_text("#!/bin/sh\n")
        (Path(folder) / "sleep").chmod(0o755)
        path = str(Path(folder) / "agent.sock")
        env = {"PATH": f"{folder}:/usr/bin:/bin"}
        missing = subprocess.run([*argv[:-1], path], env=env, capture_output=True, timeout=30, check=False)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            server.bind(path)
            there = subprocess.run([*argv[:-1], path], env=env, capture_output=True, timeout=30, check=False)
    assert (there.returncode, missing.returncode) == (0, 1)


def test_every_assert_of_the_role_says_why_and_what_to_do() -> None:
    """Review 517's L6 and 523's L4: each assert's message names its own causes alone."""
    tasks = _tasks().items()
    asserts = {name: task["ansible.builtin.assert"] for name, task in tasks if "ansible.builtin.assert" in task}
    assert asserts and all(len(each.get("fail_msg", "")) > 80 for each in asserts.values())
    bind = asserts["Assert ssh.socket binds the tailnet's address before it exists"]
    nftables = asserts["Assert nftables.service is not enabled"]
    assert bind["that"] == "controller_free_bind.stdout == 'yes'" and "nftables" not in bind["fail_msg"]
    assert nftables["that"] == "controller_nftables.stdout != 'enabled'" and "FreeBind" not in nftables["fail_msg"]
    sshd = asserts["Assert each account reads its own key file and none runs a look-up program"]
    assert "/etc/ssh/sshd_config itself" in sshd["fail_msg"]


def test_the_lookup_refuses_a_claude_vm_of_another_checkout(monkeypatch, tmp_path: Path) -> None:
    from ansible.errors import AnsibleLookupError

    import claude_vm

    lookup = load_module("roles/controller/lookup_plugins/controller_install.py", "controller_install", register=False)
    monkeypatch.setattr(claude_vm, "LIB", str(tmp_path))
    monkeypatch.setattr(claude_vm, "_OWN", set())
    with pytest.raises(AnsibleLookupError, match="not this checkout's"):
        lookup.LookupModule().run([], release=RELEASE, name=NAME, agents="vmbr1")


def test_the_role_s_variables_are_no_fleet_setting_yet_its_page_is_generated() -> None:
    """The role runs on a control VM alone, from control and the updater: a fleet's settings.yml never reaches it."""
    assert "controller" not in passthrough.roles() and "controller" in passthrough.roles(add_on=True)
    assert not any(var.startswith("controller_") for var in passthrough.role_defaults())
    assert "controller" not in passthrough.specs()


def test_the_kick_is_answered_by_a_result_alone() -> None:
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        path = str(Path(folder) / "api.sock")
        for answer, kicked in ((b'{"jsonrpc":"2.0","id":1,"result":{}}\n', True), (b'{"error":{}}\n', False)):
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.bind(path)
                server.listen(1)
                heard: list[bytes] = []

                def serve(server: socket.socket = server, answer: bytes = answer, heard: list[bytes] = heard) -> None:
                    connection, _ = server.accept()
                    with connection:
                        heard.append(connection.makefile("rb").readline())
                        connection.sendall(answer)

                thread = threading.Thread(target=serve)
                thread.start()
                assert kick.kick(path, 5) is kicked
                thread.join(5)
            os.unlink(path)
            assert json.loads(heard[0])["method"] == kick.KICK


def test_the_key_holder_takes_its_two_sockets_by_name_beside_the_kept_identity() -> None:
    # The middle descriptor stands for the store's identity, which take passes by: any descriptor would do.
    made = [socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) for _ in range(3)]
    try:
        with placed(each.fileno() for each in made) as first:
            environ = {"LISTEN_PID": "7", "LISTEN_FDS": "3"}
            named = {"LISTEN_FDNAMES": f"{keys_main.KEYS}:{slots.FDNAME}:{keys_main.AGENT}"}
            taken = keys_main.take(environ | named, 7, first)
            # Detached before any assert: a socket object left to the collector would close its number again later.
            seen = {name: each.detach() for name, each in taken.items()}
            assert seen == {keys_main.KEYS: first, keys_main.AGENT: first + 2}
            with pytest.raises(keys_main.Refused):
                keys_main.take(environ | {"LISTEN_FDNAMES": f"{keys_main.KEYS}:{slots.FDNAME}:other"}, 7, first)
            with pytest.raises(keys_main.Refused):
                keys_main.take(environ | named, 8, first)
    finally:
        for each in made:
            each.close()


# what a scenario's files may name of a .pth: the job scenario's, which puts its lib/ on the path and runs no code, and
# the glob of the controller scenario's check of a release's site-packages; a name of any other spelling shows as its
# ".pth" alone
PTH = re.compile(r"[\w*-]*[\w.*-]*\.pth\b")
CHECKS = "molecule/controller/driver.py"
PATH_ALONE = {("molecule/job/driver.py", "agent-warehouse-job.pth"), (CHECKS, "*.pth")}
SCENARIOS = ("molecule", "roles/*/molecule", "tests/molecule")
# what runs a module in the place of another, or a file of the interpreter's own start; the controller scenario names
# the two its check looks for
STANDS_IN = ("runpy", "__import__", "sitecustomize", "usercustomize")
LOOKED_FOR = {(CHECKS, "sitecustomize"), (CHECKS, "usercustomize")}


def test_no_scenario_installs_a_pth_that_stands_a_module_in() -> None:
    """L46l, folded into L18k: the controller scenario's service runs on the fleet's record the hand-over's import
    writes, never on a .pth hook that swaps a module in (L17c's FLEET_HOOK, gone): in every file git holds under a
    scenario's folder, whatever its suffix, the one .pth named is the job scenario's line of its lib/ (and the
    controller scenario's glob, which checks a release's environment for any other), and nothing names runpy,
    __import__ or a customize module. The controller scenario's job case holds the rule where it matters, in the
    release's site-packages."""
    listed = subprocess.run(["git", "ls-files", "-z", "--", *SCENARIOS], cwd=REPO, capture_output=True, check=True)
    files = sorted(name for name in listed.stdout.decode().split("\0") if name)
    assert any(name.startswith("molecule/controller/") for name in files)
    named, wrapped = set(), set()
    for where in files:
        text = (REPO / where).read_bytes().decode("utf-8", errors="replace")
        named |= {(where, each) for each in PTH.findall(text)}
        wrapped |= {(where, word) for word in STANDS_IN if word in text}
    assert named == PATH_ALONE and wrapped == LOOKED_FOR
