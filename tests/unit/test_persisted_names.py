"""The names agent-warehouse leaves on VMs, on the Proxmox host and on this machine, as 3.0's code spells them.

Each is data a run finds again on a later run: a tag on a VM, a marker file, a drop-in it owns, a block in the managed
SSH config, a path inside a workspace file VS Code reopens, a file in aw code's own directory on a VM. Renamed in the
code, every VM and machine it deployed would be stranded - a VM no longer found as this project's, a drop-in written
twice under two names, a marker read where none was ever written. So each is listed here as the code spells it, and a
change to one fails this test. It holds the names 3.0 leaves: where the new engine writes them (aw code's directory and
what is in it, its sessions' mirror and manifest, the notes, the helpers), and where the roles and the files 3.0 still
runs spell them. A 1.x or 2.x name goes out with the code that reads it, in the changes before 3.0.0 that remove that
code: K24 took those of the 2.x code play and its session tasks, K25 those of the Proxmox roles, K27 the inventory
defaults', K28 the guest roles' 1.x names and github_projects' and claude_code's own. 2.0, which named the project
agent-warehouse, moved the names with a migration: each by its new name, and the 1.x name still read beside it, while
the code that reads it is there, so that neither half can go unseen.

A name is held whole, by the value it is, never by how its line is laid out: a variable's value as YAML reads it, a
line of Python as its statement or constants (ast), a task's key and value as YAML parses them, and only a shell
line, a template's or an f-string as its exact text. A substring would pass a new name that contains the old one
(gh-login-v2 for gh-login), which strands as surely as any other rename.
"""

from __future__ import annotations

import ast
import functools
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]

# (file, variable, its value): a variable of a vars, defaults or inventory file, compared as YAML reads it.
VALUES = [
    # On a VM: the tailscale role's markers and drop-in, by their names from 2.0.
    ("roles/tailscale/defaults/main.yml", "tailscale_marker_dir", "/var/lib/agent-warehouse"),
    (
        "roles/tailscale/vars/main.yml",
        "tailscale_installed_marker_path",
        "{{ tailscale_marker_dir }}/tailscale-installed",
    ),
    ("roles/tailscale/vars/main.yml", "tailscale_joined_marker_path", "{{ tailscale_marker_dir }}/tailscale-joined"),
    (
        "roles/tailscale/vars/main.yml",
        "tailscale_dropin_path",
        "/etc/systemd/system/tailscaled.service.d/10-agent-warehouse.conf",
    ),
    # common's drop-ins and files, by their names from 2.0: the cloud-init file among them, written with passwordless
    # sudo off and removed when it is turned on - under a new name the old one would stay, and take the sudo rule away
    # again at the VM's next cloud-init instance.
    ("roles/common/vars/main.yml", "common_ssh_path_dropin", "/etc/ssh/sshd_config.d/15-agent-warehouse-path.conf"),
    ("roles/common/vars/main.yml", "common_cloud_init_user_cfg", "/etc/cloud/cloud.cfg.d/99-agent-warehouse-user.cfg"),
    ("roles/common/vars/main.yml", "common_sshd_hardening", "/etc/ssh/sshd_config.d/10-agent-warehouse.conf"),
    ("roles/common/vars/main.yml", "common_apt_downloads", "/etc/apt/apt.conf.d/90agent-warehouse-downloads"),
]

# (file, the line as it is there, stripped): where the name is a task's argument, a play's variable, code or text,
# each found again as the value it is (_found).
LINES = [
    # On a VM: the sign-ins' state directory and GitHub's markers in it, as layer 2 and aw status read them.
    ("lib/claude_vm/fleet/paths.py", 'ON_A_MACHINE = "~/.config/agent-warehouse"'),
    ("lib/claude_vm/guest/states.py", 'GITHUB_MARKER = paths.ON_A_MACHINE + "/gh-login"'),
    ("lib/claude_vm/guest/states.py", 'GITHUB_DEVICE_MARKER = paths.ON_A_MACHINE + "/gh-device-login"'),
    # On a VM: common's and vscode_server's files, the latter VS Code's name on any editor's VM through 1.x.
    ("roles/common/tasks/sshd.yml", 'dest: "{{ common_sshd_hardening }}"'),
    ("roles/common/tasks/apt.yml", 'dest: "{{ common_apt_downloads }}"'),
    ("roles/vscode_server/tasks/main.yml", "dest: /etc/ssh/sshd_config.d/20-vscode-server.conf"),
    ("roles/vscode_server/tasks/main.yml", "dest: /etc/sysctl.d/60-vscode-server.conf"),
    # The settings' block in /etc/tmux.conf, written and taken out by its marker: under a new one, blockinfile would
    # add a second block and never take the first out.
    ("roles/common/tasks/tmux.yml", 'marker: "# {mark} agent-warehouse: common_tmux_settings"'),
    # aw code's own directory on a VM, and what is in it: the sessions' mirror and manifest, written by aw code and
    # read by destroy's save; the notes; the workspace files.
    ("lib/claude_vm/sessions.py", 'path = str(given or "") or f"{str(projects).rstrip(\'/\')}/.agent-warehouse"'),
    ("lib/claude_vm/engine/handoff.py", 'SUBDIR = "claude-sessions"'),
    ("lib/claude_vm/engine/handoff.py", '"mirror": f"{self.dir}/mirror",'),
    ("lib/claude_vm/engine/handoff.py", '"manifest": f"{self.dir}/manifest.json",'),
    (
        "lib/claude_vm/guest/export.py",
        "return f\"{sessions.just_code_dir(sessions.projects_dir(projects, '~'), editor_files)}"
        '/claude-sessions/manifest.json"',
    ),
    ("lib/claude_vm/editors/common.py", 'KEPT: Final = ("claude-sessions", "session")'),
    ("lib/claude_vm/engine/code.py", '"notes_file": f"{files_dir}/session/{name}-session.md",'),
    # VS Code's workspace files, one project's in project/, and the helpers its tasks run, by path.
    ("lib/claude_vm/editors/vscode.py", 'WORKSPACE_SUFFIX = ".code-workspace"'),
    ("lib/claude_vm/editors/vscode.py", 'return f"project/{inputs.project}{WORKSPACE_SUFFIX}"'),
    (
        "lib/claude_vm/editors/vscode.py",
        "return f\"{posixpath.basename(inputs.root) or 'projects'}{WORKSPACE_SUFFIX}\"",
    ),
    ("lib/claude_vm/editors/vscode.py", 'f"{helpers}/claude-terminal.sh",'),
    ("lib/claude_vm/editors/vscode.py", 'notes_helper = f"{helpers}/session-notes.sh"'),
    ("lib/claude_vm/editors/vscode.py", 'HELPERS = ("claude-terminal.sh", "session-notes.sh", "session_notes.py")'),
    # Zed's tasks file in aw code's directory, which Zed reads from the window's tree.
    ("lib/claude_vm/editors/zed.py", 'TASKS: Final = ".zed/tasks.json"'),
    # The helpers' directory, which every editor's helpers are in, and the shared helper, whose path is in the tasks
    # file aw code writes and in a task of the user's own (docs/guides/zed.md): <projects>/.agent-warehouse/helpers/
    # claude-start.sh by default. As the engine and the editors' plans write them: the helpers aw code copies, the
    # directory they make, and the helper Zed's task runs.
    ("lib/claude_vm/engine/code.py", 'SHARED_HELPERS = ("claude-start.sh",)'),
    ("lib/claude_vm/editors/common.py", 'HELPERS: Final = "helpers"'),
    ("lib/claude_vm/editors/zed.py", 'HELPER: Final = "claude-start.sh"'),
    # The first line of every file in JSON with comments aw code writes for an editor to read from 1.1 on
    # (.zed/tasks.json today), by which a later run tells its own from a file that is someone else's.
    (
        "lib/claude_vm/editors/common.py",
        'MARKER: Final = "// Written by aw code (agent-warehouse); edits here are overwritten."',
    ),
    ("lib/claude_vm/editors/zed.py", "foreign = head is not None and head != common.MARKER"),
    # The note aw code writes beside a carried memory folder's notes on the VM, which a later copy writes again while it
    # is as written and leaves otherwise.
    ("lib/claude_vm/claude_config.py", 'NOTE = "carried-by-aw-code.md"'),
    # The notes' live section, as the template writes it and the helper finds it, and as 1.x wrote it, which the helper
    # reads and writes again with 2.0's.
    ("lib/claude_vm/guest/helper/vm_session.md.j2", "<!-- agent-warehouse:live -->"),
    ("lib/claude_vm/guest/helper/vm_session.md.j2", "<!-- /agent-warehouse:live -->"),
    (
        "playbooks/files/session_notes.py",
        'START, END = "<!-- agent-warehouse:live -->", "<!-- /agent-warehouse:live -->"',
    ),
    (
        "playbooks/files/session_notes.py",
        'START_1X, END_1X = "<!-- claude-on-proxmox:live -->", "<!-- /claude-on-proxmox:live -->"',
    ),
    # The name the record's joined keeps for a Tailscale that held a login.
    ("lib/claude_vm/vpn/common.py", 'TAILSCALE: Final = "tailscale"'),
    # On the Proxmox host: where the engine keeps the image it builds a template from.
    ("lib/claude_vm/engine/template.py", 'IMAGE_DIR = "/var/lib/vz/aw-images"'),
    # On the Proxmox host: the record of the template's build in its notes.
    ("lib/claude_vm/proxmox.py", 'TEMPLATE_RECORD = "Built by agent-warehouse:"'),
    # On every VM, in Proxmox: the label the fleet's VMs carry and the default name (2.x's inventory defaults spelt
    # them until K27 deleted the file).
    ("lib/claude_vm/engine/configure.py", 'TAG = "agent-warehouse"'),
    ("lib/claude_vm/fleet/registry.py", '"agent-warehouse-default",'),
    # The name the record's joined keeps for a Tailscale that held a login (vpn/common.py).
    ("lib/claude_vm/vpn/common.py", 'TAILSCALE: Final = "tailscale"'),
    # On this machine: the managed SSH config, by its name from 2.0, where each VM's alias records its host.
    ("lib/claude_vm/fleet/hosts.py", 'ALIASES = (".ssh", "agent-warehouse.conf")'),
    # On this machine: the managed SSH config's blocks, written and read with 2.0's markers by the engine's aliases;
    # the checkout's own folder by both names; the git hook's text, both known.
    ("lib/claude_vm/engine/aliases.py", 'MARK = "agent-warehouse"'),
    ("lib/claude_vm/engine/aliases.py", 'block = f"# BEGIN {MARK}: {name}\\n{body}# END {MARK}: {name}\\n"'),
    (
        "lib/claude_vm/proxmox.py",
        'r"^# BEGIN agent-warehouse: (?P<name>\\S+)$\\n(?P<body>.*?)^# END agent-warehouse: (?P=name)$", re.M | re.S',
    ),
    # And the host each block records its VM was found on (2.5), which the prune, destroy and the next write go by:
    # written as a comment line of the block, read by one pattern.
    ("lib/claude_vm/engine/aliases.py", 'lines = [f"# origin: {rules.origin}"] if rules.origin else []'),
    # A listed machine's block records the fleet whose machines.yml lists it (card J12), which its prune goes by.
    ("lib/claude_vm/engine/aliases.py", 'lines += [f"# fleet: {rules.fleet_id}"] if alias.listed else []'),
    ("lib/claude_vm/engine/aliases.py", 'FLEET = re.compile(r"^# fleet: (?P<fleet>\\S+)$", re.M)'),
    ("lib/claude_vm/proxmox.py", 'ORIGIN_RE = re.compile(r"^# origin: (?P<origin>\\S+)$", re.M)'),
    ("tools/env-run", 'checkout=$(basename "$here")-$(printf %s "$here" | cksum | cut -d \' \' -f 1)'),
    ("tools/env-run", "data=${XDG_DATA_HOME:-$HOME/.local/share}/agent-warehouse/checkouts/$checkout"),
    ("tools/env-run", "legacy=${XDG_DATA_HOME:-$HOME/.local/share}/claude-on-proxmox/checkouts/$checkout"),
    # The git hook 2.x's init copied into a clone's hooks folder, and the launcher's install does since the flip (K14),
    # which a later install knows as its own by its text, 2.0's or 1.x's: by neither, it would take an installed hook
    # for someone else's, keep it as pre-commit.legacy, and pre-commit would run that one too. Its reader moved from
    # the justfile's init to the launcher, the line unchanged (rewritten in place).
    ("tools/git-hook", "# agent-warehouse's pre-commit hook, which just init copies into git's hooks"),
    (
        "aw",
        "if grep -q -e 'File generated by pre-commit' -e \"agent-warehouse's pre-commit hook\""
        ' -e "claude-on-proxmox\'s pre-commit hook" "$hook" 2>/dev/null; then',
    ),
]


def _value(where: str, name: str):
    data = yaml.safe_load((REPO / where).read_text())
    assert isinstance(data, dict) and name in data, f"{where} no longer sets {name}"
    return data[name]


def _spells(where: str, line: str) -> bool:
    return line in {each.strip() for each in (REPO / where).read_text().splitlines()}


@functools.cache
def _parsed(path: Path) -> tuple[str, object]:
    """The file at path as its reader takes it: Python's tree, YAML's data, or its text."""
    text = path.read_text()
    if path.suffix == ".py":
        return "python", ast.parse(text)
    if path.suffix in (".yml", ".yaml"):
        return "yaml", yaml.safe_load(text)
    return "text", text


def _nodes(line: str) -> list[ast.AST] | None:
    """A line of Python as ast reads it: its statement, or each element of a fragment of one (a constant in a tuple,
    the arguments of a call); None for an f-string, or a fragment that is no Python of its own, held by its text."""
    try:
        tree = ast.parse(line.removesuffix(","))
    except SyntaxError:
        return None
    if any(isinstance(node, ast.JoinedStr) for node in ast.walk(tree)):
        return None
    (statement,) = tree.body
    if not isinstance(statement, ast.Expr):
        return [statement]
    value = statement.value
    return list(value.elts) if isinstance(value, ast.Tuple) else [value]


def _mappings(data: object):
    """Every mapping in YAML's data, at any depth."""
    if isinstance(data, dict):
        yield data
        data = list(data.values())
    if isinstance(data, list):
        for item in data:
            yield from _mappings(item)


def _found(where: str, line: str) -> bool:
    """Whether the file at where holds the name the line spells, as the same value: each of the line's nodes in the
    file's tree, its key and value in a mapping of the file's YAML, or else its exact text."""
    kind, parsed = _parsed(REPO / where)
    if kind == "python" and (wanted := _nodes(line)) is not None:
        dumps = {ast.dump(node) for node in ast.walk(parsed) if type(node) in {type(each) for each in wanted}}
        return all(ast.dump(each) in dumps for each in wanted)
    if kind == "yaml":
        wanted = yaml.safe_load(line)
        return isinstance(wanted, dict) and any(wanted.items() <= each.items() for each in _mappings(parsed))
    return _spells(where, line)


@pytest.mark.parametrize(("where", "name", "value"), VALUES, ids=[f"{w}: {n}" for w, n, _ in VALUES])
def test_a_name_a_run_left_somewhere_is_the_value_it_was(where: str, name: str, value) -> None:
    assert _value(where, name) == value, f"{where}: {name} changed, and deployed VMs and machines have the old one"


@pytest.mark.parametrize(("where", "line"), LINES, ids=[f"{w}: {line[:48]}" for w, line in LINES])
def test_a_name_a_run_left_somewhere_is_spelled_on_its_line_as_it_was(where: str, line: str) -> None:
    assert _found(where, line), f"{where} no longer has {line!r} as it was: deployed VMs and machines have it"


def test_a_name_kept_inside_a_longer_one_is_a_rename_too(tmp_path, monkeypatch) -> None:
    # What a substring would pass: the old name still inside the new, in each kind of file the names are read from.
    (tmp_path / "vars.yml").write_text('marker: "{{ home }}/.config/claude-on-proxmox/gh-login-v2"\n')
    (tmp_path / "tasks.yml").write_text(
        "- name: Write it\n  ansible.builtin.copy:\n    dest: /etc/ssh/sshd_config.d/10-claude-on-proxmox.conf.d\n"
    )
    (tmp_path / "paths.py").write_text('MARK = "claude-on-proxmox-v2"\nNAMES = ("claude-on-proxmox-default-v2",)\n')
    (tmp_path / "hook").write_text("# claude-on-proxmox's pre-commit hook, which init copies, v2\n")
    monkeypatch.setattr(sys.modules[__name__], "REPO", tmp_path)
    assert _value("vars.yml", "marker") != "{{ home }}/.config/claude-on-proxmox/gh-login"
    assert not _found("tasks.yml", "dest: /etc/ssh/sshd_config.d/10-claude-on-proxmox.conf")
    assert not _found("paths.py", 'MARK = "claude-on-proxmox"')
    assert not _found("paths.py", '"claude-on-proxmox-default",')
    assert not _found("hook", "# claude-on-proxmox's pre-commit hook, which init copies")
    # And laid out anew, the same value is the same name.
    assert _found("tasks.yml", "dest: '/etc/ssh/sshd_config.d/10-claude-on-proxmox.conf.d'")
    assert _found("paths.py", "MARK = 'claude-on-proxmox-v2'")
