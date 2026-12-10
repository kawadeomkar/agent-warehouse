"""`just status` inside the VMs: what the probe reads over SSH (playbooks/module_utils/status_probe.py), and that it
changes nothing there.

- The probe's reads, run in this process on fixture trees: the OS, the kernels, the reboot flag, the load, memory and
  uptime, apt's simulation, and the user's own claude processes and each editor's windows.
- tools/status with discovery off against stand-in VMs, as the configure scenario reaches its container: the probe
  runs against the stand-ins of the harness (tests/unit/harness.py), the gh and tailscale fakes (tests/molecule/), and
  a fixture tree. What the report says of each, and that every file of each VM is as it was, but the fakes' own logs.
- The state the engine works out for itself (claude_vm.status.found) against the roles' own: the same stand-ins, read
  and reported by the tasks and vars the roles run, held equal state by state.
- The host key: status's ssh options are ansible.cfg's with StrictHostKeyChecking=yes and UpdateHostKeys=no, they
  reach ssh as given and take effect (ssh -G), and ssh's two refusals of a host key are each said for what they are.
"""

from __future__ import annotations

import ast
import configparser
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import yaml
from harness import (
    FAKES,
    GETENT,
    REPO,
    _env,
    _executable,
    _fail_if_the_desktop_was_reached,
    _local_hosts,
    _pve_vars,
    _pve_vm,
    _run,
    fake_fleet,
    load_module,
)
from test_route import _end, _until_gone
from test_status import PROMISED_KEYS, S, T, _status_run, status_command, status_root
from test_status_work import _commit, _git
from test_tailscale import DPKG_QUERY, KEYS, NODE, _joined

from claude_vm.cli import status_inputs
from claude_vm.editors.model import ProcessMatch
from claude_vm.editors.registry import editor_servers

PROBE = REPO / "playbooks" / "module_utils" / "status_probe.py"
# The editors' rows, as aw status hands them (2.x's inventory defaults' claude_editors, which K27 deleted).
ROWS = dict(status_inputs.EDITORS)
# The probe's editors as the engine hands them over: the rows' matches, from the core.
EDITORS = editor_servers(ROWS)


M = load_module(PROBE, "status_probe_under_test", register=False)


# -------------------------------------------------------------------------------------------- the probe ----


def _tree(root: Path, *, running="6.8.0-85-generic", installed=("6.8.0-85-generic",), reboot=(), processes=()):
    """A VM's files under root, as the probe reads them."""
    (root / "etc").mkdir(parents=True)
    (root / "etc" / "os-release").write_text('NAME="Ubuntu"\nPRETTY_NAME="Ubuntu 24.04.3 LTS"\nVERSION_ID="24.04"\n')
    (root / "proc" / "sys" / "kernel").mkdir(parents=True)
    (root / "proc" / "sys" / "kernel" / "osrelease").write_text(running + "\n")
    (root / "proc" / "loadavg").write_text("0.42 0.31 0.20 1/123 4567\n")
    (root / "proc" / "meminfo").write_text("MemTotal:        4028228 kB\nMemFree: 1 kB\nMemAvailable:    2014114 kB\n")
    (root / "proc" / "uptime").write_text("187200.51 370000.00\n")
    (root / "boot").mkdir()
    for release in installed:
        (root / "boot" / f"vmlinuz-{release}").write_text("")
    if reboot:
        (root / "run").mkdir()
        (root / "run" / "reboot-required").write_text("*** System restart required ***\n")
        (root / "run" / "reboot-required.pkgs").write_text("".join(f"{p}\n" for p in reboot))
    for pid, argv in enumerate(processes, 100):
        (root / "proc" / str(pid)).mkdir()
        (root / "proc" / str(pid) / "cmdline").write_bytes(b"\0".join(arg.encode() for arg in argv) + b"\0")
    return root


def test_the_system_is_read_from_the_files_the_vm_keeps(tmp_path) -> None:
    root = _tree(
        tmp_path / "vm",
        installed=("6.8.0-85-generic", "6.8.0-87-generic", "6.8.0-9-generic"),
        reboot=("linux-image-6.8.0-87-generic", "linux-base", "linux-image-6.8.0-87-generic"),
        processes=(
            ["/home/dev/.local/share/claude/versions/2.1.310"],
            ["claude", "--resume", "x"],
            ["node", "/usr/lib/node_modules/@anthropic-ai/claude-code/cli.js"],
            ["/home/dev/.vscode-server/cli/servers/Stable-abc/server/node", "--type=extensionHost"],
            ["/home/dev/.vscode-server/cli/servers/Stable-abc/server/node", "out/server-main.js"],
            # Zed's remote server: a daemon per project, and the proxy each connection runs, which is not a window.
            ["/home/dev/.zed_server/zed-remote-server-stable-0.230.1", "run", "--log-file", "x"],
            ["/home/dev/.zed_server/zed-remote-server-stable-0.230.1", "proxy", "--identifier", "y"],
            ["bash"],
        ),
    )
    assert M.os_release(str(root)) == "Ubuntu 24.04.3 LTS"
    # By version, not as text: 6.8.0-9 is older than 6.8.0-87.
    assert M.kernels(str(root)) == {"kernel": "6.8.0-85-generic", "kernel_newest": "6.8.0-87-generic"}
    assert M.reboot(str(root)) == {
        "reboot_required": True,
        "reboot_packages": ["linux-image-6.8.0-87-generic", "linux-base"],
    }
    assert M.load_memory_uptime(str(root)) == {
        "load": [0.42, 0.31, 0.2],
        "memory": {"total": 4028228 * 1024, "available": 2014114 * 1024},
        "uptime": 187200,
    }
    # The native install's binary is named by its version; claude itself, and the npm package under node. Each
    # editor's windows in one map, by its key in the editors list; VS Code's and every editor's as 1.0 has them.
    assert M.processes(str(root), EDITORS) == {
        "claude": 2,
        "vscode_windows": 1,
        "editor_windows": 2,
        "editor_windows_by": {"vscode": 1, "zed": 1},
    }


def test_the_windows_are_counted_by_the_editors_lists_keys_and_by_no_key_per_editor(tmp_path) -> None:
    # The map's keys are the editors list's; no editor has a key of its own beside the two 1.0 promised (test_status.py
    # holds the model).
    found = M.processes(str(tmp_path), EDITORS)
    assert list(found["editor_windows_by"]) == list(ROWS)
    assert {key for key in found if key.endswith("_windows")} == {"vscode_windows", "editor_windows"}


def test_a_window_is_the_first_match_s_and_a_match_names_its_program_first(tmp_path) -> None:
    # Each process once, under the first entry it meets; an entry naming no program counts none here, and the core
    # never makes one, since a match on the arguments alone would count any of the user's programs that takes them.
    root = _tree(tmp_path / "vm", processes=(["/opt/ed/bin/ed-server", "run"], ["/usr/bin/make", "run"], ["ed"]))
    entry = {"argv0_contains": "", "argv0_name_prefix": "", "argv1": "", "argv_has": []}
    editors = [
        {**entry, "key": "first", "argv0_name_prefix": "ed-server"},
        {**entry, "key": "second", "argv0_contains": "/opt/ed/", "argv1": "run"},
        {**entry, "key": "any", "argv1": "run"},
    ]
    assert M.processes(str(root), editors)["editor_windows_by"] == {"first": 1, "second": 0, "any": 0}
    assert M.processes(str(root))["editor_windows_by"] == {} and M.processes(str(root))["vscode_windows"] == 0
    with pytest.raises(ValueError, match="matched by its program first"):
        ProcessMatch(argv1="run")


def test_the_probe_takes_the_core_s_match_field_for_field() -> None:
    # The probe cannot import the core: its fields and the core's ProcessMatch are two spellings of one record.
    fields = {name: getattr(ProcessMatch(), name) for name in ProcessMatch.__dataclass_fields__}
    assert M.EDITOR == fields


def test_a_read_that_hangs_is_said_and_the_others_still_land() -> None:
    def hangs():
        import time

        time.sleep(5)

    def fails():
        raise OSError("no such file")

    found, unread = M.run_all({"slow": (hangs, 0.2), "bad": (fails, None), "ok": (lambda: {"os": "x"}, None)}, 1)
    assert found == {"os": "x"}
    assert unread == {"slow": "it took longer than 0.2 s", "bad": "no such file"}


APT = """#!/bin/sh
[ "$*" = "-s -q -o Debug::NoLocking=1 dist-upgrade" ] || { echo "unexpected: $*" >&2; exit 2; }
cat <<'OUT'
NOTE: This is only a simulation!
Inst libssl3t64 [3.0.13-0ubuntu3.5] (3.0.13-0ubuntu3.6 Ubuntu:24.04/noble-updates, Ubuntu:24.04/noble-security [amd64])
Inst curl [8.5.0-2ubuntu10.5] (8.5.0-2ubuntu10.6 Ubuntu:24.04/noble-updates [amd64])
Inst tzdata [2024a-3ubuntu1.1] (2025b-0ubuntu0.24.04 Ubuntu:24.04/noble-updates, Ubuntu:24.04/noble-security [all])
Conf libssl3t64 (3.0.13-0ubuntu3.6 Ubuntu:24.04/noble-updates, Ubuntu:24.04/noble-security [amd64])
OUT
"""


def test_upgrades_are_apts_simulation_counted_by_pocket(tmp_path, monkeypatch) -> None:
    apt = tmp_path / "apt-get"
    apt.write_text(APT)
    apt.chmod(0o755)
    monkeypatch.setattr(M, "APT_GET", str(apt))
    assert M.upgrades(5) == {"upgrades": 3, "security": 2}
    apt.write_text("#!/bin/sh\necho 'E: Could not open lock file' >&2\nexit 100\n")
    with pytest.raises(OSError, match="Could not open lock file"):
        M.upgrades(5)


def _calls(source: str, name: str) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and name in (getattr(node.func, "attr", ""), getattr(node.func, "id", ""))
    ]


def test_every_program_the_probe_runs_is_in_its_fixed_list_of_reads() -> None:
    source = PROBE.read_text()
    # run()'s first argument where it is written out; the two that are not are run's own and Commands', named below.
    literal = []
    built = []
    for node in _calls(source, "run"):
        argv = node.args[0] if node.args else None
        if isinstance(argv, ast.List) and all(isinstance(element, ast.Constant) for element in argv.elts):
            literal.append(tuple(ast.literal_eval(argv)))
        elif argv is not None:
            built.append(ast.unparse(argv))
    allowed = {tuple(one) for one in M.ALLOWED}
    assert literal and set(literal) <= allowed, set(literal) - allowed
    # The one built at run time names a unit: every word but the unit is the list's. The rest are what is handed on:
    # the apt command's own list, and run's and Commands' own arguments.
    assert ("systemctl", "show", None, "-p", ",".join(M.UNIT_KEYS)) in allowed
    assert set(built) == {
        "[APT_GET, '-s', '-q', '-o', 'Debug::NoLocking=1', 'dist-upgrade']",
        "['systemctl', 'show', name, '-p', ','.join(UNIT_KEYS)]",
        "args",
        "argv",
    }, built
    # Nothing that could change anything is in the list, and nothing runs but through it.
    for argv in allowed:
        assert not {"up", "down", "set", "login", "logout", "start", "stop", "restart", "install", "remove"} & set(
            argv
        ), argv
    assert source.count("subprocess.run(") == 3 and "Popen" not in source and "os.system" not in source
    # Nor does what it takes from the modules' shared file: ps is the session modules' read of one pid's argv there.
    assert not re.search(r"\b(process_argv|running_claude)\b", source)
    assert '"-s"' in source and "Debug::NoLocking=1" in source


def test_npm_s_claude_code_is_read_by_its_files_where_the_probe_is_asked_for_it(tmp_path, monkeypatch) -> None:
    # aw status alone asks for it; today's reads the native launcher, whatever the method.
    monkeypatch.setattr(M, "_unit", lambda name: {})
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    asked = {"unit": "claude-remote-control", "npm": True}
    launcher, home = tmp_path / "home" / ".local" / "bin" / "claude", str(tmp_path / "home")
    launcher.parent.mkdir(parents=True)
    launcher.symlink_to("../share/claude/versions/2.1.310")
    read = M.claude(asked, home)
    assert (read["installed"], read["target"]) == (False, "")
    package = tmp_path / "lib" / "node_modules" / "@anthropic-ai" / "claude-code"
    (package / "bin").mkdir(parents=True)
    (package / "package.json").write_text('{"version": "2.1.400"}')
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "claude").symlink_to(package / "bin" / "claude.exe")
    read = M.claude(asked, home)
    assert (read["installed"], read["target"]) == (True, "2.1.400")
    (package / "package.json").write_text("[")
    read = M.claude(asked, home)
    assert (read["installed"], read["target"]) == (True, "")
    assert M.claude({"unit": "claude-remote-control"}, home)["target"].endswith("2.1.310")


def test_the_probe_opens_every_file_to_read() -> None:
    source = PROBE.read_text()
    for node in _calls(source, "open"):
        if getattr(node.func, "attr", "") == "fdopen":
            continue
        modes = [arg.value for arg in node.args[1:2] if isinstance(arg, ast.Constant)] + [
            k.value.value for k in node.keywords if k.arg == "mode"
        ]
        assert all(mode in ("r", "rb") for mode in modes), ast.dump(node)
    assert ".write(" in source  # one kind of write: to its own standard output, or to the pipe from its child
    for line in source.splitlines():
        if ".write(" in line:
            assert line.strip() == 'stream.write(json.dumps(value) + "\\n")', line
    assert not re.search(r"os\.(remove|unlink|rename|replace|mkdir|makedirs|rmdir|chmod|chown)\b", source)


def test_the_probe_runs_no_claude_and_never_says_a_token() -> None:
    # Whether `claude auth status` can refresh a login's token, and so write, is still to be checked on a real VM.
    assert not any("claude" in " ".join(str(word) for word in argv) for argv in M.ALLOWED)
    source = PROBE.read_text()
    tree = ast.parse(source)
    returned = [n for n in ast.walk(tree) if isinstance(n, ast.Dict)]
    assert all("token" not in str(getattr(key, "value", "")).lower() for d in returned for key in d.keys if key)
    assert '"kind"' in source and '"marked"' in source


def test_the_projects_directory_is_the_cores_definition() -> None:
    # The probe cannot import the core: the one line it holds, against the function just code and the roles name it by.
    from claude_vm.sessions import projects_dir

    source = PROBE.read_text()
    assert 'under = (str(asked.get("dir") or "") or f"{home.rstrip(\'/\')}/projects").rstrip("/") or "/"' in source
    for given, home, want in (("", "/home/dev", "/home/dev/projects"), ("/srv/x/", "/h", "/srv/x"), ("/", "/h", "/")):
        assert projects_dir(given, home) == want


# --------------------------------------------------------------------------------- the stand-in VMs ----

SYSTEMCTL = """#!/bin/sh
# Stand-in systemctl: a unit's state from units/<unit> in the host's own directory, as `systemctl show` gives it,
# and every call logged. Nothing else is taken.
echo "$*" >> "$STAND_IN/systemctl.log"
case "$1" in
  show)
    unit=$(printf %s "$2" | tr -d "'")
    if [ -f "$STAND_IN/units/$unit" ]; then cat "$STAND_IN/units/$unit"
    else printf 'Id=%s\\nLoadState=not-found\\nActiveState=inactive\\nSubState=dead\\n' "$unit"; fi ;;
  --version) echo "systemd 255 (255.4-1ubuntu8)" ;;
  *) echo "stand-in systemctl: unexpected arguments: $*" >&2; exit 1 ;;
esac
"""
RUNNING = "LoadState=loaded\nActiveState=active\nSubState=running\nNRestarts=0\nResult=success\n"
FAILED = (
    "LoadState=loaded\nActiveState=failed\nSubState=failed\nNRestarts=5\nResult=exit-code\n"
    "StateChangeTimestamp=Sat 2026-10-24 10:02:11 UTC\n"
)
WAITING = "LoadState=loaded\nActiveState=active\nSubState=waiting\n"
INACTIVE = "LoadState=loaded\nActiveState=inactive\nSubState=dead\nNRestarts=0\n"

# One VM per state status reports. "claude" is the link's version or None for no install, "login" a stored login,
# "units" Remote Control's service and path unit, "gh" the gh stand-in's files, "ts" the tailscale stand-in's.
CASES = {
    "ready": {
        "claude": "2.1.310",
        "login": True,
        "units": {"service": RUNNING},
        # A personal access token: a device-flow one without the workflow scope is a thing to do, rightly.
        "gh": {"fake-token": "ghp_" + "0" * 36, "fake-login": "octocat"},
        "ts": _joined("ready"),
        "marker": NODE,
        "tree": {},
    },
    "fresh": {
        "claude": "2.1.310",
        "login": False,
        "units": {"service": INACTIVE, "path": WAITING},
        "gh": {},
        "ts": {},
        "tree": {},
        "projects": True,
    },
    "down": {
        "claude": "2.1.309",
        "login": True,
        "units": {"service": FAILED},
        "gh": {"fake-token": "ghp_" + "1" * 36, "fake-unchecked": ""},
        "ts": {"daemon-down": ""},
        "tree": {
            "installed": ("6.8.0-85-generic", "6.8.0-87-generic"),
            "reboot": ("linux-image-6.8.0-87-generic",),
            "processes": (
                ["claude"],
                ["claude", "-c"],
                ["/home/dev/.vscode-server/cli/servers/Stable-abc/server/node", "--type=extensionHost"],
                ["/home/dev/.zed_server/zed-remote-server-stable-0.230.1", "run"],
                ["/home/dev/.zed_server/zed-remote-server-stable-0.230.1", "run"],
            ),
        },
    },
}
# What a run is told beyond each host's own: become off, as every harness has it - this machine has no sudo to
# give - and Tailscale outside dpkg looked for in each host's own directory.
EXTRA = {
    "claude_vm_discovery": False,
    "ansible_become": False,
    # Tailscale chosen: off is the default from 2.1, and these VMs are read as a fleet on Tailscale.
    "tailscale_enabled": True,
    "tailscale_foreign_paths": ["~/foreign/tailscaled"],
    "tailscale_login_desktop": False,
}


def _vms(root: Path, cases: dict) -> dict:
    """Inventory hosts, one per case, whose programs run with the stand-ins in their own HOME; returns hostvars."""
    tools = {
        "systemctl": SYSTEMCTL,
        "gh": (FAKES / "fake_gh.sh").read_text(),
        "tailscale": (FAKES / "fake_tailscale.sh").read_text(),
        "dpkg-query": DPKG_QUERY,
        "getent": GETENT,
    }
    hosts = _local_hosts(root, cases, tools)
    for name, case in cases.items():
        home = root / name
        if case["claude"]:
            versions = home / ".local" / "share" / "claude" / "versions"
            versions.mkdir(parents=True)
            (versions / case["claude"]).write_text("")
            (home / ".local" / "bin").mkdir(parents=True)
            (home / ".local" / "bin" / "claude").symlink_to(versions / case["claude"])
        (home / ".claude").mkdir()
        if case["login"]:
            (home / ".claude" / ".credentials.json").write_text('{"claudeAiOauth": {"accessToken": "never-read"}}')
        (home / "units").mkdir()
        for unit, text in case["units"].items():
            (home / "units" / f"claude-remote-control.{unit}").write_text(text)
        gh = home / ".config" / "gh"
        gh.mkdir(parents=True)
        for file_name, content in case["gh"].items():
            (gh / file_name).write_text(content)
        (home / "markers").mkdir()
        (home / "dpkg-status").write_text("installed")
        (home / "markers" / "tailscale-installed").write_text("installed by the role\n")
        if case.get("marker"):
            (home / "markers" / "tailscale-joined").write_text(f"nodekey:{case['marker']}\n")
        (home / ".tailscale-fake").mkdir()
        for file_name, content in case["ts"].items():
            (home / ".tailscale-fake" / file_name).write_text(content)
        _tree(home / "system", **case["tree"])
        if case.get("projects"):
            # A checkout of the VM user's with a commit on no remote: WORK's to say, never to change.
            checkout = home / "projects" / "proj"
            checkout.mkdir(parents=True)
            _git(checkout, "init", "-q", "-b", "main")
            _commit(checkout, "README")
        hosts[name].update(
            claude_code_home=str(home),
            github_projects_home=str(home),
            tailscale_marker_dir=str(home / "markers"),
            status_system_root=str(home / "system"),
        )
    return hosts


def _files(root: Path) -> dict:
    """Every file under root and what it holds, but the stand-ins' own logs and state, which they keep themselves."""
    kept = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if path.is_dir() or {".tailscale-fake", "calls.log", "systemctl.log", "ssh.log"} & set(relative.parts):
            continue
        kept[str(relative)] = path.readlink() if path.is_symlink() else path.read_bytes()
    return kept


@pytest.fixture(scope="module")
def read(tmp_path_factory):
    """tools/status over the stand-in VMs: what it did, the model, the VMs' files before and after, and the root."""
    tmp_path = tmp_path_factory.mktemp("status-vms")
    hosts = _vms(tmp_path / "vms", CASES)
    before = _files(tmp_path / "vms")
    extra = ("-e", json.dumps(EXTRA))
    report, model = _status_run(tmp_path, "https://127.0.0.1:9", *extra, hosts=hosts, timeout=300)
    return report, model, before, _files(tmp_path / "vms"), tmp_path / "vms"


def _by(model, name):
    return next(vm for vm in model["vms"] if vm["name"] == name)


def _items(model, name):
    return [(it["level"], it["source"], it["text"], it["command"]) for it in model["attention"] if it["vm"] == name]


def test_status_reads_inside_every_vm_and_changes_nothing_there(read) -> None:
    report, model, before, after, vms = read
    assert report["rc"] == 0, report["stderr"][-3000:]
    assert [vm["name"] for vm in model["vms"]] == ["down", "fresh", "ready"]
    assert after == before
    # The stand-ins' own logs: the reads asked for, and nothing else.
    for name in CASES:
        gh = (vms / name / ".config" / "gh" / "calls.log").read_text().splitlines()
        assert set(gh) <= {"auth status --hostname github.com --json hosts", "auth token --hostname github.com"}, gh
        tailscale = (vms / name / ".tailscale-fake" / "calls.log").read_text().splitlines()
        assert set(tailscale) <= {"status --json", "debug prefs"}, tailscale
        assert {line.split()[0] for line in (vms / name / "systemctl.log").read_text().splitlines()} <= {
            "show",
            "--version",
        }


def test_a_vm_signed_in_to_everything_has_nothing_to_do(read) -> None:
    _, model, *_ = read
    ssh = _by(model, "ready")["ssh"]
    assert ssh["reached"] and ssh["claude"]["version"] == "2.1.310" and ssh["claude"]["login_stored"]
    assert ssh["github"]["account"] == "octocat" and ssh["github"]["signed_in"]
    assert ssh["tailscale"]["case"] == "Running"
    assert ssh["system"]["os"] == "Ubuntu 24.04.3 LTS" and ssh["system"]["load"] == [0.42, 0.31, 0.2]
    # What --json prints of a VM read inside: every key 1.x promises, down to the system's (test_status.py).
    assert PROMISED_KEYS["ssh"] - set(ssh) == set() and PROMISED_KEYS["system"] - set(ssh["system"]) == set()
    assert _items(model, "ready") == []
    # And no token, no login link, no key reached the report, nor anything the run said.
    report = read[0]
    for case in CASES.values():
        token = case["gh"].get("fake-token")
        if token:
            assert token not in json.dumps(model) and token not in json.dumps(report), token
    assert "never-read" not in json.dumps(model) and "never-read" not in json.dumps(report)


def test_a_vm_just_made_is_told_its_three_sign_ins(read) -> None:
    _, model, *_ = read
    items = _items(model, "fresh")
    sources = [source for _, source, _, _ in items]
    assert sources == ["claude_code", "github_projects", "tailscale"], items
    assert all(level == "todo" for level, *_ in items)
    assert "just login fresh --only claude" in items[0][2]
    # The roles' own lines, as just login says them.
    assert "just login fresh --only github" in items[1][2]
    assert "just login fresh --only tailscale" in items[2][2]
    text = T.status_text(model)
    row = next(line for line in text.splitlines() if line.startswith(" fresh") and "not signed in" in line)
    assert "waits for the login" in row and "needs a login" in row
    # Its checkout's commit is on no remote: shown in WORK, and never counted.
    work = _by(model, "fresh")["ssh"]["work"]
    assert work["checkouts"] == 1 and work["repositories"][0]["commits_on_no_remote"] == 1
    row = next(line for line in text.splitlines() if line.startswith(" fresh") and "1 checkout" in line)
    assert "proj: 1 commit on 1 branch" in row
    assert all("proj" not in it["text"] for it in model["attention"])


def test_what_is_down_and_what_was_not_checked_are_said_for_what_they_are(read) -> None:
    _, model, *_ = read
    items = _items(model, "down")
    levels = {text.split(":")[0]: level for level, _, text, _ in items}
    assert levels["Remote Control is not running"] == "problem"
    assert levels["gh could not check its login with GitHub"] == "unread"
    assert levels["tailscaled is not running"] == "problem"
    reboot = next(text for _, _, text, _ in items if text.startswith("waits for a reboot"))
    # Each editor's windows named as the settings name them from the editors list.
    assert reboot == (
        "waits for a reboot: kernel 6.8.0-87 is installed, 6.8.0-85 runs; 2 claude processes, 1 VS Code window and"
        " 2 Zed windows are open there"
    )
    assert model["exit"] == 2
    row = next(line for line in T.status_text(model).splitlines() if line.startswith(" down") and "restarts" in line)
    assert "5 restarts" in row and "? not checked" in row


# ------------------------------------------------------------------------------ what the roles themselves say ----

# The state just status works out for itself, the roles' own way: a task file put in a copy of each role, which reads
# and reports through the role's own tasks and vars, for the same stand-ins. In check mode, and with no wait, as
# status.
TAILSCALE_AS_STATUS = """---
- ansible.builtin.include_tasks: ownership.yml

- ansible.builtin.include_tasks: state.yml
  vars:
    tailscale_settle_seconds: 0
  when: tailscale_wanted | bool or tailscale_status_unmanaged | bool

- ansible.builtin.include_tasks: report.yml
  vars:
    tailscale_settle_seconds: 0
  when: tailscale_wanted | bool

- vars:
    tailscale_settle_seconds: 0
    read: "{{ tailscale_wanted | bool or tailscale_status_unmanaged | bool }}"
  ansible.builtin.set_fact:
    role_tailscale:
      enabled: "{{ tailscale_wanted | bool }}"
      installed: "{{ tailscale_installed | bool }}"
      ours: "{{ tailscale_ours | bool }}"
      daemon_up: "{{ tailscale_daemon_up | bool if read | bool else false }}"
      backend: "{{ tailscale_backend if read | bool else '' }}"
      case: >-
        {{ tailscale_report_case if tailscale_wanted | bool
           else 'unmanaged' if tailscale_status_unmanaged | bool else 'off' }}
      dns_name: "{{ tailscale_dns_name if read | bool else '' }}"
      ipv4: "{{ tailscale_ipv4 if read | bool else '' }}"
      key_expiry: "{{ tailscale_self.KeyExpiry | default('') if read | bool else '' }}"
      line: "{{ tailscale_report_result.line if tailscale_wanted | bool else '' }}"
      left: "{{ tailscale_report_left | bool if tailscale_wanted | bool else false }}"
"""
GITHUB_AS_STATUS = """---
- ansible.builtin.include_tasks: login_read.yml

- ansible.builtin.include_tasks: login_report.yml

- ansible.builtin.set_fact:
    role_github:
      installed: "{{ github_projects_gh_found | bool }}"
      readable: "{{ github_projects_gh_found | bool and github_projects_auth_status.rc | default(1) == 0 }}"
      signed_in: "{{ github_projects_signed_in | bool }}"
      unchecked: "{{ github_projects_auth_unchecked | bool }}"
      error: "{{ github_projects_auth_account.error | default('') if github_projects_auth_unchecked | bool else '' }}"
      account: "{{ github_projects_auth_account.login | default('') if github_projects_signed_in | bool else '' }}"
      kind: "{{ github_projects_login_kind }}"
      managed: "{{ github_projects_auth | bool }}"
      line: "{{ github_projects_login_report.line }}"
      left: "{{ github_projects_login_left | bool and not (github_projects_auth_unchecked | bool) }}"
"""
ROLES_AS_STATUS = """---
- name: The roles' own reads
  hosts: claude_vms
  gather_facts: false
  tasks:
    - ansible.builtin.include_role:
        name: github_projects
        tasks_from: as_status
    - ansible.builtin.include_role:
        name: tailscale
        tasks_from: as_status
"""
# One VM per state the two roles' lines tell apart.
TOKEN = "ghp_" + "2" * 36
STATES = {
    "ready": {"ts": _joined("ready"), "marker": NODE},
    "ts-renamed": {"ts": _joined("ts-renamed", hostname="other", ssh="true"), "marker": NODE},
    "ts-by-hand": {"ts": _joined("ts-by-hand"), "marker": "9" * 64},
    "ts-taken": {"ts": {**_joined("ts-taken"), "name-taken": ""}, "marker": NODE},
    "ts-tailnet": {"ts": {**_joined("ts-tailnet"), "tailnet": "example.github"}, "marker": NODE},
    "ts-pending-login": {"ts": _joined("ts-pending-login"), "marker": "pending", "raw_marker": True},
    "ts-expired": {"ts": {"expired": NODE}, "marker": NODE},
    "ts-expired-by-hand": {"ts": {"expired": "3" * 64}, "marker": "9" * 64},
    "ts-signed-out": {"ts": {}},
    "ts-signed-out-keyed": {"ts": {}, "key": KEYS["good"]},
    "ts-page": {"ts": {"state": "NeedsLogin", "authurl": "https://login.tailscale.com/a/abc"}},
    "ts-starting": {"ts": {**_joined("ts-starting"), "starting": ""}, "marker": NODE},
    "ts-stopped": {"ts": {**_joined("ts-stopped"), "state": "Stopped"}, "marker": NODE},
    "ts-approval": {"ts": {**_joined("ts-approval"), "state": "NeedsMachineAuth"}, "marker": NODE},
    "ts-daemon-down": {"ts": {"daemon-down": ""}},
    "ts-no-package": {"ts": {}, "no_package": True},
    "ts-not-ours": {"ts": _joined("ts-not-ours"), "no_marker": True},
    "gh-pat-ours": {"gh": {"fake-token": TOKEN, "fake-login": "octocat"}, "gh_marker": True},
    "gh-pat-own": {"gh": {"fake-token": TOKEN, "fake-login": "octocat"}},
    "gh-device": {"gh": {"fake-token": "gho_" + "4" * 36, "fake-login": "octocat"}},
    "gh-env": {"gh": {"fake-token": TOKEN, "fake-source": "GH_TOKEN"}},
    "gh-unchecked": {"gh": {"fake-token": TOKEN, "fake-unchecked": ""}},
    "gh-refused": {"gh": {"fake-token": TOKEN, "fake-refused": ""}},
    "gh-too-old": {"gh": {"fake-old": ""}},
}


def _state_vms(root: Path) -> dict:
    cases = {
        name: {
            "claude": "2.1.310",
            "login": True,
            "units": {"service": RUNNING},
            "gh": {},
            "ts": {},
            "tree": {},
            **state,
        }
        for name, state in STATES.items()
    }
    hosts = _vms(root, cases)
    for name, case in cases.items():
        home = root / name
        if case.get("raw_marker"):
            (home / "markers" / "tailscale-joined").write_text(f"{case['marker']}\n")
        if case.get("no_package"):
            (home / "dpkg-status").unlink()
        if case.get("no_marker"):
            (home / "markers" / "tailscale-installed").unlink()
        if case.get("key"):
            hosts[name]["tailscale_auth_key"] = case["key"]
        if case.get("gh_marker"):
            state = home / ".config" / "agent-warehouse"
            state.mkdir(parents=True)
            (state / "gh-login").write_text(hashlib.sha256(TOKEN.encode()).hexdigest() + "\n")
    return hosts


@pytest.fixture(scope="module")
def said_both_ways(tmp_path_factory):
    """Each state, read by the engine and by the roles' own tasks in check mode: {vm: (engine's, the roles')}."""
    tmp_path = tmp_path_factory.mktemp("status-roles")
    hosts = _state_vms(tmp_path / "vms")
    report, model = _status_run(tmp_path, "https://127.0.0.1:9", "-e", json.dumps(EXTRA), hosts=hosts, timeout=300)
    assert report["rc"] == 0, report["stderr"][-3000:]
    root = tmp_path / "roles"
    for role, tasks in (("tailscale", TAILSCALE_AS_STATUS), ("github_projects", GITHUB_AS_STATUS)):
        shutil.copytree(REPO / "roles" / role, root / "roles" / role)
        (root / "roles" / role / "tasks" / "as_status.yml").write_text(tasks)
    _pve_vars(root, "https://127.0.0.1:9", {"vm_ssh_public_keys": []})
    playbook = root / "as_status.yml"
    playbook.write_text(ROLES_AS_STATUS)
    env = {"ANSIBLE_ROLES_PATH": str(root / "roles")}
    roles = _run(root, playbook, hosts, "--check", "-e", json.dumps(EXTRA), "--forks", "8", timeout=900, env=env)
    failed = [
        (task["task"]["name"], host, result.get("msg", ""))
        for play in roles["plays"]
        for task in play["tasks"]
        for host, result in task["hosts"].items()
        if result.get("failed") or result.get("unreachable")
    ]
    assert roles["rc"] == 0, (failed[:6], roles["stderr"][-3000:])
    facts = {}
    for play in roles["plays"]:
        for task in play["tasks"]:
            for host, result in task["hosts"].items():
                facts.setdefault(host, {}).update(result.get("ansible_facts") or {})
    return {vm["name"]: (vm["ssh"], S.status_clean(facts[vm["name"]])) for vm in model["vms"]}


@pytest.mark.parametrize("state", sorted(STATES))
def test_the_engine_says_of_each_state_what_the_roles_say(said_both_ways, state) -> None:
    engine, roles = said_both_ways[state]
    assert engine["tailscale"] == roles["role_tailscale"]
    assert engine["github"] == roles["role_github"]


def test_a_vm_never_joined_is_told_the_key_joins_it_only_where_one_is_filed(said_both_ways) -> None:
    """Under auto, signed out and never joined: with no key filed the line names the web login alone, never the key;
    with one filed, the key (card G42). Each held equal to the roles' own by the test above."""
    bare, keyed = (said_both_ways[name][0]["tailscale"] for name in ("ts-signed-out", "ts-signed-out-keyed"))
    assert bare["case"] == "NeedsLogin" and bare["left"], bare
    assert bare["line"] == (
        "Tailscale is installed but not signed in. just login ts-signed-out --only tailscale signs it in from your"
        " browser."
    )
    assert keyed["case"] == "would-join" and keyed["line"].startswith(
        "Tailscale would join with tailscale_auth_key; check mode sends nothing."
    ), keyed
    assert KEYS["good"] not in json.dumps(said_both_ways["ts-signed-out-keyed"])


def test_the_states_held_equal_are_as_various_as_the_lines() -> None:
    # A table that stopped covering the lines would still pass: the cases it reaches are named.
    source = Path(__file__).read_text()
    for name in ("ts-page", "ts-expired", "ts-expired-by-hand", "ts-approval", "gh-device", "gh-too-old"):
        assert f'"{name}"' in source


def test_a_vm_s_name_makes_the_dns_label_the_role_makes() -> None:
    from claude_vm.status import inputs as settings

    defaults = (REPO / "roles" / "tailscale" / "defaults" / "main.yml").read_text()
    assert 'tailscale_hostname: "{{ inventory_hostname | tailscale_label }}"' in defaults
    assert settings.dns_label("My_Alpha.lab") == "my-alpha-lab"
    assert settings.dns_label("--a--") == "a"
    assert settings.dns_label("a" * 62 + "-b") == "a" * 62


# ------------------------------------------------------------------------------------------- host keys ----


def test_a_run_never_reaches_this_machines_gh_or_claude() -> None:
    from harness import GUARDED_TOOLS

    # A VM's `which gh` in a stand-in host without one would find this machine's own, signed in as the developer.
    assert {"gh", "claude", "tailscale"} <= set(GUARDED_TOOLS)


def _status_ssh_options() -> str:
    """status_ssh_args as status runs with it: ansible.cfg's ssh_args, the host key held."""
    cfg = configparser.ConfigParser()
    cfg.read(REPO / "ansible.cfg")
    base = cfg["ssh_connection"]["ssh_args"].split()
    kept = [o for o in " ".join(base).split("-o ") if o.strip() and not o.startswith("StrictHostKeyChecking")]
    return " ".join(f"-o {o.strip()}" for o in kept) + " -o StrictHostKeyChecking=yes -o UpdateHostKeys=no"


def test_status_ssh_options_are_ansible_cfgs_with_the_host_key_held() -> None:
    cfg = configparser.ConfigParser()
    cfg.read(REPO / "ansible.cfg")
    base = cfg["ssh_connection"]["ssh_args"].split()
    defaults = (REPO / "inventory" / "group_vars" / "all" / "defaults.yml").read_text()
    expression = yaml.safe_load(defaults)["status_ssh_args"]
    assert "lookup('ansible.builtin.config', 'ssh_args'" in expression
    # The same text the expression makes, as Jinja makes it, worked out the same way here.
    made = re.sub(r"-o\s*StrictHostKeyChecking=\S+", "", " ".join(base))
    made = re.sub(r"\s+", " ", re.sub(r"-o\s*UpdateHostKeys=\S+", "", made)).strip()
    assert made + " -o StrictHostKeyChecking=yes -o UpdateHostKeys=no" == _status_ssh_options()


@pytest.mark.skipif(shutil.which("ssh") is None, reason="needs ssh -G")
def test_the_options_take_effect() -> None:
    # They reach ssh first, whatever Ansible adds after them, as the stand-in ssh records each call:
    # test_status.py's test_status_reads_the_fleet_from_the_api_and_changes_nothing. ssh keeps the first value it is
    # given, so these are what it applies.
    resolved = subprocess.run(
        ["ssh", "-G", "-F", "/dev/null", *_status_ssh_options().split(), "192.0.2.60"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "stricthostkeychecking true" in resolved and "updatehostkeys false" in resolved


REFUSALS = {
    "unknown": (
        "No ED25519 host key is known for 192.0.2.60 and you have requested strict checking.\r\n"
        "Host key verification failed.",
        "holds no SSH host key for alpha (agent-warehouse-",
    ),
    "changed": (
        "@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@\r\n"
        "@    WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!     @\r\n"
        "@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@\r\n"
        "IT IS POSSIBLE THAT SOMEONE IS DOING SOMETHING NASTY!\r\nHost key verification failed.",
        "the SSH host key at 192.0.2.60 is not the one this machine holds for alpha",
    ),
}


@pytest.fixture(scope="module")
def fleet(tmp_path_factory):
    # One fake for the module: status only reads, which test_status holds.
    yield from fake_fleet(tmp_path_factory.mktemp("fleet"))


@pytest.mark.parametrize("refusal", sorted(REFUSALS))
def test_each_host_key_refusal_is_said_for_what_it_is(tmp_path, fleet, refusal) -> None:
    said, expected = REFUSALS[refusal]
    root = status_root(tmp_path, fleet)
    (root / "ssh-says").write_text(said + "\n")
    report, model = _status_run(tmp_path, fleet, "-e", json.dumps({"vm_name": "alpha"}))
    assert report["rc"] == 0, report["stderr"][-2000:]
    item = next(it for it in model["attention"] if it["vm"] == "alpha" and it["text"].startswith("not read"))
    assert item["level"] == "unread" and expected in item["text"], item
    # Its key is filed under its identity, the alias, in the project's own file: that is what a rename's clears.
    assert ("ssh-keygen -R agent-warehouse-" in item["command"]) == (refusal == "changed")
    assert "192.0.2.60" not in item["command"]


# ------------------------------------------------------------------------------- through the Proxmox host ----

HOP_ADDRESS = "100.64.0.7"
CLOSED = "Connection closed by UNKNOWN port 65535"


@pytest.fixture
def through(tmp_path):
    """The route through a Proxmox host in the run's inventory whose ssh is a stand-in (test_route.py's), which logs
    each call: (its folder, the extra arguments that name the host). Its socket is in a short folder of its own."""
    from test_route import STAND_IN

    sockets = tempfile.mkdtemp(prefix="aw-", dir="/tmp")
    hop = tmp_path / "hop"
    hop.mkdir()
    (hop / "ssh").write_text(STAND_IN)
    (hop / "ssh").chmod(0o755)
    (hop / "mode").write_text("open")
    (hop / "forward").write_text("answer")
    pve = {
        "ansible_host": HOP_ADDRESS,
        "ansible_user": "root",
        "ansible_ssh_executable": str(hop / "ssh"),
        "ansible_control_path_dir": sockets,
    }
    (tmp_path / "proxmox.yml").write_text(yaml.safe_dump({"proxmox": {"hosts": {"pve": pve}}}))
    yield hop, ["-i", str(tmp_path / "proxmox.yml")]
    shutil.rmtree(sockets, ignore_errors=True)


def _hop_calls(hop: Path) -> list[str]:
    calls = (hop / "calls").read_text().splitlines() if (hop / "calls").exists() else []
    return [
        line.split(" -O ")[1].split()[0]
        if " -O " in line
        else "open"
        if " -N " in line
        else "forward " + line.split(" -W ")[1].split()[0]
        for line in calls
    ]


def _vm_ssh(tmp_path: Path) -> list[list[str]]:
    log = tmp_path / "run" / "ssh.log"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_through_the_proxmox_host_each_vm_is_read_through_the_hop_and_no_key_is_taken(tmp_path, fleet, through):
    hop, named = through
    extra = ["-e", json.dumps({"vm_name": "alpha"})]
    report, model = _status_run(tmp_path, fleet, *named, *extra, settings={"vm_ssh_route": "host"})
    assert report["rc"] == 0, report["stderr"][-2000:]
    # The login, before the probes: the hop's own ssh holds the host's key to what this machine knows.
    assert _hop_calls(hop) == ["check", "open", "check"], _hop_calls(hop)
    assert all("StrictHostKeyChecking=yes" in line for line in (hop / "calls").read_text().splitlines())
    (argv,) = _vm_ssh(tmp_path)
    (proxy,) = [word for word in argv if word.startswith("ProxyCommand=")]
    assert f"-W 192.0.2.60:%p root@{HOP_ADDRESS}" in proxy and "StrictHostKeyChecking=yes" in proxy
    assert argv.index(proxy) > next(at for at, word in enumerate(argv) if word.startswith("UserKnownHostsFile="))
    alpha = next(vm for vm in model["vms"] if vm["name"] == "alpha")
    assert alpha["ssh"]["via"] == f"-J root@{HOP_ADDRESS}"


def test_a_hop_that_cannot_be_logged_in_to_is_one_line_and_no_vm_is_reached(tmp_path, fleet, through):
    hop, named = through
    (hop / "mode").write_text("refused")
    report, model = _status_run(tmp_path, fleet, *named, settings={"vm_ssh_route": "host"})
    assert report["rc"] == 0, report["stderr"][-2000:]
    (line,) = [it for it in model["attention"] if it["vm"] == "proxmox" and "could not log in" in it["text"]]
    assert line["level"] == "problem" and line["text"].startswith(
        f"ssh could not log in to pve (root@{HOP_ADDRESS}), the VMs' hop: root@pve: Permission denied"
    ), line
    unread = [it["text"] for it in model["attention"] if it["vm"] in ("alpha", "beta") and it["level"] == "unread"]
    assert unread and all("which could not be used as the hop" in text for text in unread), unread
    assert _vm_ssh(tmp_path) == []


@pytest.mark.parametrize(
    ("forward", "said"),
    [
        (
            "closed",
            "through pve (root@100.64.0.7), 192.0.2.60 did not take the connection: Connection refused",
        ),
        ("prohibited", "pve (root@100.64.0.7) refused to forward to 192.0.2.60"),
    ],
)
def test_a_vm_that_does_not_answer_through_the_hop_gets_the_hop_s_words(tmp_path, fleet, through, forward, said):
    hop, named = through
    (hop / "forward").write_text(forward)
    root = status_root(tmp_path, fleet)
    (root / "ssh-says").write_text(CLOSED + "\n")
    extra = ["-e", json.dumps({"vm_name": "alpha"})]
    report, model = _status_run(tmp_path, fleet, *named, *extra, settings={"vm_ssh_route": "host"})
    assert report["rc"] == 0, report["stderr"][-2000:]
    item = next(it for it in model["attention"] if it["vm"] == "alpha" and it["text"].startswith("not read"))
    assert said in item["text"], item
    assert _hop_calls(hop)[-1] == "forward 192.0.2.60:22" and "stop" not in _hop_calls(hop)


def test_a_stale_connection_is_stopped_never_exited_and_the_vms_read_again(tmp_path, fleet, through):
    # The far end answered a forward of its own where the shared read did not: the connection had gone stale. -O stop
    # lets another run's forwards finish; the next connection opens a new one.
    hop, named = through
    root = status_root(tmp_path, fleet)
    (root / "ssh-says").write_text(CLOSED + "\n")
    extra = ["-e", json.dumps({"vm_name": "alpha"})]
    report, model = _status_run(tmp_path, fleet, *named, *extra, settings={"vm_ssh_route": "host"})
    assert report["rc"] == 0, report["stderr"][-2000:]
    assert _hop_calls(hop) == ["check", "open", "check", "forward 192.0.2.60:22", "stop", "check", "open", "check"]
    assert "-O exit" not in (hop / "calls").read_text()
    assert len(_vm_ssh(tmp_path)) == 2
    # Read again, it still did not answer: the hop's words for it, never ssh's bare ones.
    item = next(it for it in model["attention"] if it["vm"] == "alpha" and it["text"].startswith("not read"))
    assert item["text"] == f"not read: it answered a forward through pve (root@{HOP_ADDRESS}), but not the read", item


ROUTED = {"vm_ssh_route": "host"}


def _proxmox_items(model: dict) -> list[dict]:
    return [it for it in model["attention"] if it["vm"] == "proxmox"]


def test_the_hop_s_own_ssh_takes_no_key_asks_nothing_and_says_what_it_says(tmp_path, fleet, through):
    hop, named = through
    report, _ = _status_run(tmp_path, fleet, *named, "-e", json.dumps({"vm_name": "alpha"}), settings=ROUTED)
    assert report["rc"] == 0, report["stderr"][-2000:]
    for line in (hop / "calls").read_text().splitlines():
        for word in ("BatchMode=yes", "StrictHostKeyChecking=yes", "UpdateHostKeys=no", "LogLevel=INFO"):
            assert word in line, (word, line)


def test_a_vm_given_a_jump_of_its_own_is_read_by_it_whatever_the_hop_and_none_logs_in(tmp_path, fleet, through):
    # Every VM brings a jump of its own: the hop is never needed, so never logged in to, refused as it would be.
    hop, named = through
    (hop / "mode").write_text("refused")
    settings = {**ROUTED, "ansible_ssh_common_args": "-o ProxyJump=jump.invalid"}
    report, model = _status_run(tmp_path, fleet, *named, settings=settings)
    assert report["rc"] == 0, report["stderr"][-2000:]
    assert _hop_calls(hop) == []
    assert not [it for it in _proxmox_items(model) if "hop" in it["text"]]
    argvs = _vm_ssh(tmp_path)
    assert len(argvs) == 2 and all("ProxyJump=jump.invalid" in argv for argv in argvs), argvs
    assert not any(word.startswith("ProxyCommand=") for argv in argvs for word in argv)


def test_a_vm_with_a_jump_of_its_own_is_read_beside_a_hop_that_cannot_be_used(tmp_path, fleet, through):
    hop, named = through
    (hop / "mode").write_text("refused")
    root = status_root(tmp_path, fleet, ROUTED)
    (root / "host_vars").mkdir()
    (root / "host_vars" / "alpha.yml").write_text("ansible_ssh_common_args: -o ProxyJump=jump.invalid\n")
    report, model = _status_run(tmp_path, fleet, *named, settings=ROUTED)
    assert report["rc"] == 0, report["stderr"][-2000:]
    (argv,) = _vm_ssh(tmp_path)
    assert "ProxyJump=jump.invalid" in argv and argv[-2] == "192.0.2.60"
    beta = [it["text"] for it in model["attention"] if it["vm"] == "beta" and it["level"] == "unread"]
    assert beta and "which could not be used as the hop" in beta[0], beta
    assert _hop_calls(hop) == ["check", "open", "check"]


@pytest.mark.parametrize("given", ["ansible_ssh_common_args", "ansible_ssh_extra_args"])
def test_a_vm_whose_own_jump_fails_is_said_as_reached_by_it(tmp_path, fleet, through, given):
    # Live, a jump exported for another command (ANSIBLE_SSH_EXTRA_ARGS) took every VM past the hop, and each line
    # read as the VM's own failure: the line says whose route it was, and where such a jump comes from.
    hop, named = through
    root = status_root(tmp_path, fleet)
    (root / "ssh-says").write_text(CLOSED + "\n")
    settings = {**ROUTED, given: "-o ProxyJump=jump.invalid"}
    extra = ["-e", json.dumps({"vm_name": "alpha"})]
    report, model = _status_run(tmp_path, fleet, *named, *extra, settings=settings)
    assert report["rc"] == 0, report["stderr"][-2000:]
    item = next(it for it in model["attention"] if it["vm"] == "alpha" and it["text"].startswith("not read"))
    assert item["text"] == f"not read: SSH to 192.0.2.60 by a jump of its own, ProxyJump jump.invalid, failed: {CLOSED}"
    assert "ANSIBLE_SSH_EXTRA_ARGS" in item["command"] and "never the hop" in item["command"], item
    assert _hop_calls(hop) == []


def test_a_vm_that_answers_too_late_through_the_hop_is_said_so_and_stops_no_connection(tmp_path, fleet, through):
    # Live, over a relayed link, VMs that did answer through the hop were said as not answering SSH at their address.
    # A time-out ssh gives late in the read is no stale connection: nothing is stopped or read again.
    hop, named = through
    root = status_root(tmp_path, fleet)
    (root / "ssh-says").write_text("Timeout, server 192.0.2.60 not responding.\n")
    extra = ["-e", json.dumps({"vm_name": "alpha"})]
    report, model = _status_run(tmp_path, fleet, *named, *extra, settings=ROUTED)
    assert report["rc"] == 0, report["stderr"][-2000:]
    item = next(it for it in model["attention"] if it["vm"] == "alpha" and it["text"].startswith("not read"))
    assert item["text"] == (
        f"not read: through pve (root@{HOP_ADDRESS}), it did not answer in time: Timeout, server 192.0.2.60 not"
        " responding."
    ), item
    assert (
        item["command"].startswith("over a slow link to the Proxmox host")
        and "just status alpha again" in (item["command"])
    )
    assert "stop" not in _hop_calls(hop) and "192.0.2.60" not in item["command"]


@pytest.mark.parametrize(
    ("said", "text"),
    [
        (
            "ssh: connect to host 192.0.2.60 port 22: Operation timed out",
            "not read: it did not answer SSH at 192.0.2.60",
        ),
        (
            "ssh: connect to host 192.0.2.60 port 22: No route to host",
            "not read: SSH to 192.0.2.60 failed: ssh: connect to host 192.0.2.60 port 22: No route to host",
        ),
    ],
)
def test_under_direct_a_vm_not_reached_names_the_route_through_the_host(tmp_path, fleet, through, said, text):
    # Live, under direct from a network without the VMs', status said only to check the console; the playbooks' first
    # contacts name vm_ssh_route: host, and so does status now, where a Proxmox host is there to go through.
    hop, named = through
    root = status_root(tmp_path, fleet)
    (root / "ssh-says").write_text(said + "\n")
    extra = ["-e", json.dumps({"vm_name": "alpha"})]
    report, model = _status_run(tmp_path, fleet, *named, *extra, settings={"vm_ssh_route": "direct"})
    assert report["rc"] == 0, report["stderr"][-2000:]
    item = next(it for it in model["attention"] if it["vm"] == "alpha" and it["text"].startswith("not read"))
    assert item["text"] == text, item
    assert item["command"].endswith(
        "Where this machine reaches the Proxmox host but not its VMs' network, vm_ssh_route: host carries every"
        " connection through the host."
    ), item
    assert _hop_calls(hop) == []


def test_a_run_with_no_vm_to_read_over_ssh_makes_no_login(tmp_path, fleet, through):
    hop, named = through
    (hop / "mode").write_text("refused")
    report, model = _status_run(tmp_path, fleet, *named, "-e", json.dumps({"vm_name": "gamma"}), settings=ROUTED)
    assert report["rc"] == 0, report["stderr"][-2000:]
    assert _hop_calls(hop) == [] and not [it for it in _proxmox_items(model) if "hop" in it["text"]]


def test_a_vm_s_own_refusal_through_the_hop_is_its_own_and_asks_the_hop_nothing(tmp_path, fleet, through):
    # The VM's sshd spoke: its words are the VM's, and the shared connection, which carried them, is left alone.
    hop, named = through
    root = status_root(tmp_path, fleet, ROUTED)
    (root / "ssh-says").write_text(
        "Received disconnect from UNKNOWN port 65535:2: Too many authentication failures\n"
        "Disconnected from UNKNOWN port 65535\n"
    )
    report, model = _status_run(tmp_path, fleet, *named, "-e", json.dumps({"vm_name": "alpha"}), settings=ROUTED)
    assert report["rc"] == 0, report["stderr"][-2000:]
    assert _hop_calls(hop) == ["check", "open", "check"]
    item = next(it for it in model["attention"] if it["vm"] == "alpha" and it["text"].startswith("not read"))
    assert "Too many authentication failures" in item["text"], item


def test_a_vm_that_is_down_first_by_name_hides_no_stale_connection_behind_it(tmp_path, fleet, through):
    # alpha is down (the host's forward to it is refused); beta's answers: the connection was stale.
    hop, named = through
    (hop / "forward-192.0.2.60").write_text("closed")
    root = status_root(tmp_path, fleet, ROUTED)
    (root / "ssh-says").write_text(CLOSED + "\n")
    report, _ = _status_run(tmp_path, fleet, *named, settings=ROUTED)
    assert report["rc"] == 0, report["stderr"][-2000:]
    calls = _hop_calls(hop)
    assert calls[3:] == ["forward 192.0.2.60:22", "forward 192.0.2.61:22", "stop", "check", "open", "check"], calls
    assert len(_vm_ssh(tmp_path)) == 4


def test_vms_that_do_not_answer_get_the_hop_s_words_three_at_most(tmp_path, through):
    hop, named = through
    (tmp_path / "many").mkdir()
    for base in fake_fleet(tmp_path / "many"):
        for vmid, name in ((9013, "delta"), (9014, "eps"), (9015, "zeta")):
            _pve_vm(base, vmid, name, running=True, tags="agent-warehouse", ciuser="dev", onboot="1")
        (hop / "forward").write_text("closed")
        root = status_root(tmp_path, base, ROUTED)
        (root / "ssh-says").write_text(CLOSED + "\n")
        report, model = _status_run(tmp_path, base, *named, settings=ROUTED)
        assert report["rc"] == 0, report["stderr"][-2000:]
        assert [call for call in _hop_calls(hop) if call.startswith("forward")] == [
            "forward 192.0.2.60:22",
            "forward 192.0.2.61:22",
            "forward 192.0.2.63:22",
        ]
        said = {it["vm"]: it["text"] for it in model["attention"] if it["text"].startswith("not read")}
        assert "did not take the connection: Connection refused" in said["delta"], said
        assert said["eps"] == f"not read: it did not answer through pve (root@{HOP_ADDRESS})", said


def test_a_forbidden_forward_s_hint_is_the_host_s_own(tmp_path, fleet, through):
    hop, named = through
    (hop / "forward").write_text("prohibited")
    root = status_root(tmp_path, fleet, ROUTED)
    (root / "ssh-says").write_text(CLOSED + "\n")
    report, model = _status_run(tmp_path, fleet, *named, "-e", json.dumps({"vm_name": "alpha"}), settings=ROUTED)
    item = next(it for it in model["attention"] if it["vm"] == "alpha" and it["text"].startswith("not read"))
    assert item["command"].startswith("allow forwarding to the VMs in the host's sshd"), item
    assert "check alpha" not in item["command"]


def test_a_none_the_vm_is_given_comes_after_the_hop_as_in_a_run_and_is_left_alone(tmp_path, fleet, through):
    hop, named = through
    settings = {**ROUTED, "ansible_ssh_common_args": "-o ProxyCommand=none"}
    report, model = _status_run(tmp_path, fleet, *named, "-e", json.dumps({"vm_name": "alpha"}), settings=settings)
    assert report["rc"] == 0, report["stderr"][-2000:]
    (argv,) = _vm_ssh(tmp_path)
    (proxy,) = [word for word in argv if word.startswith("ProxyCommand=") and word != "ProxyCommand=none"]
    assert argv.index(proxy) < argv.index("ProxyCommand=none")
    # Asked of ssh first, with no config read, by the line the probe is: its options and the VM's address.
    (shown,) = [json.loads(line) for line in (tmp_path / "run" / "ssh-G.log").read_text().splitlines()]
    assert shown[:3] == ["-G", "-F", "/dev/null"] and shown[3:] == argv[:-1], (shown, argv)


def test_a_line_ssh_refuses_is_not_read_and_says_what_ssh_said(tmp_path, fleet, through):
    # -J none after the hop: ssh will not take the line, so no probe is started.
    hop, named = through
    settings = {**ROUTED, "ansible_ssh_common_args": "-J none"}
    report, model = _status_run(tmp_path, fleet, *named, "-e", json.dumps({"vm_name": "alpha"}), settings=settings)
    assert report["rc"] == 0, report["stderr"][-2000:]
    assert _vm_ssh(tmp_path) == []
    item = next(it for it in model["attention"] if it["vm"] == "alpha" and it["text"].startswith("not read"))
    assert "ssh refused its options: Cannot specify -J with ProxyCommand" in item["text"], item


def test_through_the_host_a_vm_s_socket_is_named_with_the_hop(tmp_path, fleet, through):
    hop, named = through
    report, _ = _status_run(tmp_path, fleet, *named, "-e", json.dumps({"vm_name": "alpha"}), settings=ROUTED)
    (through_argv,) = _vm_ssh(tmp_path)
    shutil.rmtree(tmp_path / "run")
    report, _ = _status_run(tmp_path, fleet, "-e", json.dumps({"vm_name": "alpha"}))
    (direct_argv,) = _vm_ssh(tmp_path)

    def socket(argv):
        return next(word for word in argv if word.startswith("ControlPath="))

    assert socket(through_argv) != socket(direct_argv) and len(socket(through_argv)) == len(socket(direct_argv))


@pytest.mark.parametrize("hop_too", [False, True])
def test_the_certificate_note_beside_an_unread_proxmox_and_beside_an_unusable_hop(tmp_path, fleet, through, hop_too):
    # Unread, the API says nothing of its certificate: one PROXMOX item, as before the route. Read, with the hop's
    # login refused: the hop's line and the note both.
    hop, named = through
    if hop_too:
        (hop / "mode").write_text("refused")
        report, model = _status_run(tmp_path, fleet, *named, settings={**ROUTED, "proxmox_validate_certs": False})
        texts = [it["text"] for it in _proxmox_items(model)]
        assert any("could not log in" in text for text in texts), texts
        assert any("certificate is not checked" in text for text in texts), texts
    else:
        report, model = _status_run(tmp_path, "https://127.0.0.1:9", settings={"proxmox_validate_certs": False})
        assert len(_proxmox_items(model)) == 1, _proxmox_items(model)


def test_the_hop_takes_the_key_given_on_the_command_line(tmp_path, fleet, through):
    hop, named = through
    extra = ["-e", json.dumps({"vm_name": "alpha"}), "--private-key", "/keys/run-key"]
    report, _ = _status_run(tmp_path, fleet, *named, *extra, settings=ROUTED)
    assert report["rc"] == 0, report["stderr"][-2000:]
    assert all(" -i /keys/run-key " in line for line in (hop / "calls").read_text().splitlines())


def test_only_the_api_sections_check_no_hop(tmp_path, fleet, through):
    hop, named = through
    report, _ = _status_run(tmp_path, fleet, *named, settings={"vm_ssh_route": "host", "status_only": "vms,storage"})
    assert report["rc"] == 0, report["stderr"][-2000:]
    assert _hop_calls(hop) == []


def test_only_the_api_sections_never_open_ssh(tmp_path, fleet) -> None:
    report, model = _status_run(tmp_path, fleet, settings={"status_only": "vms,storage"})
    assert report["rc"] == 0, report["stderr"][-2000:]
    assert not (tmp_path / "run" / "ssh.log").exists()
    assert all(not vm.get("needs_ssh") for vm in model["vms"])


def test_a_vm_that_closes_each_connection_without_a_word_is_no_stale_connection(tmp_path, fleet, through):
    # Its forward of its own is taken and closed, no SSH server's banner on it: the shared connection is left alone.
    hop, named = through
    (hop / "forward").write_text("wordless")
    root = status_root(tmp_path, fleet, ROUTED)
    (root / "ssh-says").write_text(CLOSED + "\n")
    report, model = _status_run(tmp_path, fleet, *named, "-e", json.dumps({"vm_name": "alpha"}), settings=ROUTED)
    assert report["rc"] == 0, report["stderr"][-2000:]
    assert _hop_calls(hop) == ["check", "open", "check", "forward 192.0.2.60:22"]
    item = next(it for it in model["attention"] if it["vm"] == "alpha" and it["text"].startswith("not read"))
    assert item["text"] == (
        f"not read: through pve (root@{HOP_ADDRESS}), 192.0.2.60 took the connection and closed it without a word"
    ), item
    assert item["command"] == "check alpha in Proxmox's console", item


def test_a_forward_whose_login_never_finished_is_said_as_the_login_s_never_the_vm_s(tmp_path, fleet, through):
    hop, named = through
    (hop / "forward").write_text("stalled")
    root = status_root(tmp_path, fleet, ROUTED)
    (root / "ssh-says").write_text(CLOSED + "\n")
    report, model = _status_run(tmp_path, fleet, *named, "-e", json.dumps({"vm_name": "alpha"}), settings=ROUTED)
    assert report["rc"] == 0, report["stderr"][-2000:]
    item = next(it for it in model["attention"] if it["vm"] == "alpha" and it["text"].startswith("not read"))
    assert item["text"] == (
        f"not read: the login to pve (root@{HOP_ADDRESS}) for a forward of its own to 192.0.2.60 did not finish within"
        " 15 s"
    ), item
    assert item["command"] == f"ssh root@{HOP_ADDRESS} here shows why" and "console" not in item["command"], item
    assert "stop" not in _hop_calls(hop)


# The hop's login fails only after a while, as a real ssh's does: a refused key takes a round trip or two, a host that
# drops packets its ConnectTimeout. The stand-in is put behind a wrapper that waits before an open.
@pytest.mark.parametrize("pinned", [True, False])
def test_a_hop_whose_key_is_not_filed_is_said_by_the_address_in_aw_status_and_as_before_in_just_status(
    monkeypatch, pinned
):
    """Card B19's G (experiment 67): aw status's hop is the pinned one. Neither files a key (policy yes)."""
    from types import SimpleNamespace

    from claude_vm import route
    from claude_vm.status import engine

    hop = route.hop_settings(user="root", host=HOP_ADDRESS, name="pve", pinned=pinned)
    said = f"No ED25519 host key is known for {HOP_ADDRESS} and you have requested strict checking."
    asked = []

    def held(hop, policy, **_):
        asked.append(policy)
        return {"ok": False, "opened": False, "said": f"{said}\nHost key verification failed."}

    monkeypatch.setattr(route, "hop_held", held)
    run = SimpleNamespace(route={"hop": hop, "label": hop["label"]}, settings={})
    assert engine.Run._hop_login(run) is False and asked == ["yes"]
    line = f"ssh root@{HOP_ADDRESS} by hand"
    if pinned:
        assert run.settings == {
            "hop_said": f"no SSH host key is filed under {HOP_ADDRESS}, where ssh looks for the VMs' hop's, pve"
            f" (root@{HOP_ADDRESS})",
            "hop_hint": f"{line} files it, once you have checked its fingerprint, as does any run that configures:"
            " status files none",
        }
    else:
        assert run.settings == {
            "hop_said": f"ssh could not log in to pve (root@{HOP_ADDRESS}), the VMs' hop: Host key verification"
            " failed.",
            "hop_hint": f"{line}, or any run that configures, takes the host's key: status takes none",
        }


SLOW_OPEN = """#!/bin/sh
here=$(dirname "$0")
case " $* " in *" -N "*) sleep {delay} ;; esac
exec "$here/ssh.stand-in" "$@"
"""


@pytest.mark.parametrize("delay", [0, 2])
def test_the_hop_s_line_is_in_the_report_however_late_its_login_fails(tmp_path, fleet, through, delay):
    # The login is made by the first VM that takes the hop, on a thread of the pool, and failed after the fleet was
    # first landed: wherever a VM points at the line said under PROXMOX, PROXMOX holds it.
    hop, named = through
    (hop / "mode").write_text("refused")
    (hop / "ssh").rename(hop / "ssh.stand-in")
    (hop / "ssh").write_text(SLOW_OPEN.format(delay=delay))
    (hop / "ssh").chmod(0o755)
    report, model = _status_run(tmp_path, fleet, *named, settings=ROUTED)
    assert report["rc"] == 0, report["stderr"][-2000:]
    unread = [it["text"] for it in model["attention"] if it["vm"] in ("alpha", "beta") and it["level"] == "unread"]
    assert unread and all("(said under PROXMOX)" in text for text in unread), unread
    (line,) = [it for it in _proxmox_items(model) if "could not log in" in it["text"]]
    assert line["text"].startswith(f"ssh could not log in to pve (root@{HOP_ADDRESS}), the VMs' hop: root@pve:"), line
    assert line["command"] == f"ssh root@{HOP_ADDRESS} here shows why", line


def test_a_vm_whose_ssh_options_cannot_be_split_is_its_own_line_and_the_rest_are_read(tmp_path, fleet, through):
    hop, named = through
    root = status_root(tmp_path, fleet, ROUTED)
    (root / "host_vars").mkdir()
    (root / "host_vars" / "alpha.yml").write_text("ansible_ssh_common_args: -o 'ServerAliveInterval=5\n")
    report, model = _status_run(tmp_path, fleet, *named, settings=ROUTED)
    assert report["rc"] == 0, report["stderr"][-2000:]
    item = next(it for it in model["attention"] if it["vm"] == "alpha" and it["text"].startswith("not read"))
    assert item["text"] == "not read: its ssh options could not be read: No closing quotation", item
    assert item["command"].startswith("fix the ssh options the VM is given"), item
    (argv,) = _vm_ssh(tmp_path)
    assert argv[-2] == "192.0.2.61"


def test_a_vm_ssh_jump_that_is_more_than_an_account_is_said_whole_with_its_way_out(tmp_path, fleet, through):
    hop, named = through
    proxmox = yaml.safe_load((tmp_path / "proxmox.yml").read_text())
    proxmox["proxmox"]["hosts"]["pve"]["vm_ssh_jump"] = "forwarder@other"
    (tmp_path / "proxmox.yml").write_text(yaml.safe_dump(proxmox))
    report, model = _status_run(tmp_path, fleet, *named, settings=ROUTED)
    assert report["rc"] == 0, report["stderr"][-2000:]
    (line,) = [it for it in _proxmox_items(model) if "hop" in it["text"]]
    assert line["text"] == (
        "the VMs' hop through pve cannot be used: vm_ssh_jump 'forwarder@other' names more than an account"
    ), line
    assert line["command"] == (
        "set vm_ssh_jump on the host's entry to one account on that host, or vm_ssh_route: direct (vm_ssh_route: host)"
    ), line
    assert _hop_calls(hop) == []


def test_an_interrupt_ends_every_ssh_of_the_hop_s_before_the_run_ends_at_once(monkeypatch):
    # os._exit runs no thread's finally: the hop's login, on a thread of the pool, is ended first.
    from claude_vm import route
    from claude_vm.status import engine

    ended = []
    monkeypatch.setattr(engine.reach, "end_all", lambda: ended.append("reach"))
    monkeypatch.setattr(route, "end_all", lambda: ended.append("route"))

    def gone(code):
        raise SystemExit(code)

    monkeypatch.setattr(engine.os, "_exit", gone)
    with pytest.raises(SystemExit) as stopped:
        engine._end_for_an_interrupt(None)
    # 130 since the flip (K14; decision 9), as every cancelled run exits.
    assert stopped.value.code == 130 and ended == ["reach", "route"]


# A run's ssh of the hop's, started where a Ctrl-C meets it: the route settled under auto (its ssh -G), or after the
# probes, a forward of a VM's own, the stop of a stale connection and the check that makes sure of it again. The ssh
# the Ctrl-C meets runs on; a forward answers as an SSH server does; every other call ends at once, a check finding
# the shared connection.
MEETS = """#!/bin/sh
meets=$(cat "$(dirname "$0")/meets")
for word in "$@"; do [ "$word" = "$meets" ] && exec sleep 60; done
case " $* " in *" -W "*) echo "SSH-2.0-OpenSSH_9.6" ;; esac
exit 0
"""

# The status engine's run up to that ssh, in a process of its own: the ssh started, then a Ctrl-C at the main thread, as
# a terminal's lands, while its start is still under way (Popen held half a second before it returns, the ssh not yet
# recorded); the run then ends at once, as tools/status ends one at a Ctrl-C.
CTRL_C_AT_A_START = r"""
import os, signal, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
lib, ssh, meets, pid_file, sockets = sys.argv[1:6]
sys.path.insert(0, lib)
from claude_vm import route
from claude_vm.status import engine

signal.signal(signal.SIGINT, signal.default_int_handler)
signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGINT})


class Held(subprocess.Popen):
    def __init__(self, argv, *args, **kwargs):
        super().__init__(argv, *args, **kwargs)
        if argv[:1] == [ssh] and meets in argv:
            with open(pid_file + ".part", "w") as written:
                written.write(str(self.pid))
            os.rename(pid_file + ".part", pid_file)
            signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)
            time.sleep(0.5)


subprocess.Popen = Held
run = engine.Run.__new__(engine.Run)
run.over_ssh, run.settings, run.lock = True, {}, threading.Lock()
run.fleet = {"route": "auto"}
run.config = {"hop": {"ssh_executable": ssh, "host": "100.64.0.7", "user": "root", "control_dir": sockets}}
hop = route.hop_settings(ssh=ssh, user="root", host="100.64.0.7", control_dir=sockets)
run.route = {"route": "host", "setting": "host", "hop": hop, "policy": "yes", "label": hop["label"]}
run.unanswered = {"alpha": ({"host": "192.0.2.60"}, {}, False, "alpha/9010")}
run.probe = lambda *args: None
run.unread_through = lambda *args, **kwargs: None
pool = ThreadPoolExecutor(max_workers=1)
try:
    if meets == "-G":
        run.reach_each([], [], [], [], pool)
    else:
        run.recheck(pool)
except KeyboardInterrupt:
    engine._end_for_an_interrupt(None)
sys.exit("the Ctrl-C never landed")
"""


@pytest.mark.parametrize(
    "meets",
    [
        pytest.param("-G", id="the route's ssh -G"),
        pytest.param("-W", id="a forward of a VM's own"),
        pytest.param("stop", id="the stop of a stale connection"),
        pytest.param("check", id="the check that makes sure of it again"),
    ],
)
def test_a_ctrl_c_as_an_ssh_of_the_hop_s_starts_ends_it_before_the_run_ends_at_once(tmp_path, meets):
    # Python raises a Ctrl-C's KeyboardInterrupt in the main thread alone: an ssh started there could take it between
    # its start and its record, and be left to run on by itself under init after os._exit. Each is started off the main
    # thread, and end_all, waiting for the start, ends it with the rest.
    hop = tmp_path / "hop"
    hop.mkdir()
    ssh = _executable(hop / "ssh", MEETS)
    (hop / "meets").write_text(meets)
    pid_file = tmp_path / "pid"
    sockets = tempfile.mkdtemp(prefix="aw-", dir="/tmp")
    pids: tuple[int, ...] = ()
    try:
        ran = subprocess.run(
            [sys.executable, "-I", "-c", CTRL_C_AT_A_START, str(REPO / "lib"), str(ssh), meets, str(pid_file), sockets],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if pid_file.exists():
            pids = (int(pid_file.read_text()),)
        assert pids, ran.stderr
        # A cancelled status exits 130 since the flip (K14; decision 9), as every cancelled run does.
        assert ran.returncode == 130 and "just status: interrupted" in ran.stderr, ran.stderr
        assert _until_gone(*pids), f"the hop's ssh the Ctrl-C met ({meets}) was left running after the run had ended"
    finally:
        _end(*pids)
        shutil.rmtree(sockets, ignore_errors=True)


# A Ctrl-C that wakes no wait: _thread.interrupt_main sets the interrupt as a signal's handler does and sends no signal,
# as where Python's locks are a mutex and a condition (macOS) a signal wakes no wait without a limit.
WAKES_NO_WAIT = r"""
import _thread, os, signal, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, sys.argv[1])
from claude_vm.status import engine

signal.signal(signal.SIGINT, signal.default_int_handler)
pool = ThreadPoolExecutor(max_workers=1)
threading.Timer(0.3, _thread.interrupt_main).start()
started = time.monotonic()
try:
    engine._off_main(pool, time.sleep, 10)
except KeyboardInterrupt:
    print(f"{time.monotonic() - started:.2f}", flush=True)
    os._exit(0)
sys.exit("the Ctrl-C never landed")
"""


def test_a_ctrl_c_lands_at_once_while_the_main_thread_waits_on_what_it_asked_of_the_pool():
    # Waited for a slice at a time, never once without a limit: the Ctrl-C lands within a slice, not once the call
    # (here ten seconds) has returned.
    ran = subprocess.run(
        [sys.executable, "-I", "-c", WAKES_NO_WAIT, str(REPO / "lib")],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert ran.returncode == 0, ran.stderr
    assert float(ran.stdout) < 3, ran.stdout


# tools/status, each start of route.py's ssh and of a probe recorded with whether the main thread, which a Ctrl-C lands
# in, made it.
THREADS_OF_STARTS = r"""
import runpy, sys, threading
from pathlib import Path
record, status, *rest = sys.argv[1:]
sys.path.insert(0, str(Path(status).resolve().parent.parent / "lib"))
from claude_vm import route
from claude_vm.status import reach

real_started, real_attempt = route._started, reach._attempt


def noted(kind):
    with open(record, "a") as written:
        written.write(f"{kind} {'main' if threading.current_thread() is threading.main_thread() else 'pool'}\n")


def started(argv, **popen):
    noted("route")
    return real_started(argv, **popen)


def attempt(argv, stdin, early):
    noted("reach")
    return real_attempt(argv, stdin, early)


route._started, reach._attempt = started, attempt
sys.argv = [status, *rest]
runpy.run_path(status, run_name="__main__")
"""


def test_no_ssh_of_a_status_run_is_started_on_the_main_thread(tmp_path, fleet, through):
    # Under auto, through the host, with a stale connection: every road a status run's ssh takes - the route's ssh -G,
    # the hop's login, each VM's line asked of its ssh, the probes, a forward of its own, the stop, the login again.
    hop, named = through
    root = status_root(tmp_path, fleet)
    (root / "ssh-says").write_text(CLOSED + "\n")
    root = status_root(tmp_path, fleet, {"vm_ssh_route": "auto"})
    argv = status_command(root, None, "--json", *named, "-e", json.dumps({"vm_name": "alpha"}))
    record = tmp_path / "starts"
    done = subprocess.run(
        [sys.executable, "-c", THREADS_OF_STARTS, str(record), *argv[1:]],
        cwd=root,
        env=_env(root),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    _fail_if_the_desktop_was_reached(root)
    assert done.returncode in (0, 1, 2), done.stderr[-2000:]
    calls = [line.split() for line in (hop / "calls").read_text().splitlines()]
    assert any("-G" in words for words in calls) and any("stop" in words for words in calls), calls
    assert any("-W" in words and "192.0.2.60:22" in words for words in calls), calls
    starts = record.read_text().splitlines()
    assert sorted(set(starts)) == ["reach pool", "route pool"], starts
