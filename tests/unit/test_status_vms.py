"""`aw status` inside the VMs: what the probe reads over SSH (playbooks/module_utils/status_probe.py), in this process.

- The probe's reads, run in this process on fixture trees: the OS, the kernels, the reboot flag, the load, memory and
  uptime, apt's simulation, and the user's own claude processes and each editor's windows; the programs it runs and
  the files it opens held to reads.
- The stand-in VMs' states (CASES, STATES) and their homes (_vms), which tests/unit/aw_machine.py makes its machines
  from: tests/unit/test_aw_status_read.py has aw status read them and change nothing there, and
  tests/unit/test_aw_status_roles.py holds what it says of each state to what the roles' own tasks say.
- The host key: status's own ssh options (status_inputs.OWN_SSH) take effect (ssh -G).
- A Ctrl-C as an ssh of the hop's starts, or while the main thread waits on the pool, ends the run at once.
"""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from harness import (
    FAKES,
    GETENT,
    REPO,
    _executable,
    _local_hosts,
    load_module,
)
from test_route import _end, _until_gone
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


@pytest.mark.skipif(shutil.which("ssh") is None, reason="needs ssh -G")
def test_the_options_take_effect() -> None:
    # They reach ssh first, before the person's own, as the stand-in ssh records each call (tests/unit/
    # test_aw_status_read.py's test_status_reads_inside_every_vm_changes_nothing_there_and_says_what_is_to_do). ssh
    # keeps the first value it is given, so these are what it applies.
    resolved = subprocess.run(
        ["ssh", "-G", "-F", "/dev/null", *status_inputs.OWN_SSH.split(), "192.0.2.60"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "stricthostkeychecking true" in resolved and "updatehostkeys false" in resolved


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
# recorded); the run then ends at once, as aw status ends one at a Ctrl-C.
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
        assert ran.returncode == 130 and "aw status: interrupted" in ran.stderr, ran.stderr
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
