# Roles

The roles are the system layer of a VM, layer 1: a configure runs the system play, `playbooks/system.yml`, over the VM
as Ansible, and the play runs `common`, `vscode_server` and `dev_tools` whole, then, where Tailscale is the VPN,
`tailscale`'s entry `system`, which installs its package. What the roles do not do (Claude Code's install, its settings
and Remote Control, GitHub's sign-in and the clones, Tailscale's join) the engine does itself, as plain code over SSH,
layer 2. Each role's page is generated from the role's files: every variable it takes, from its
`meta/argument_specs.yml`; its internal values, from `vars/main.yml`; and every task, with a flowchart of each task file.
A role's variable is set through a setting of the [settings reference](../settings.md) where one reaches it, and
otherwise under its own name in the fleet's `settings.yml`, held to its specification (`aw settings <name> --value
<value>`).

| Role | In a configure | Key variables |
|------|----------------|---------------|
| [`common`](common.md) | Layer 1, first: apt upgrade, baseline packages, the login user with its sudo rule and SSH keys, sshd hardening (key-only login), timezone, qemu-guest-agent, `~/.local/bin` on PATH | `common_packages`, `common_extra_packages`, `common_timezone`, `common_harden_ssh` |
| [`vscode_server`](vscode_server.md) | Layer 1: an sshd drop-in that keeps port forwarding enabled - VS Code's server is reached through it, and an editor's port forwards and Claude's sign-in in the browser use it - plus keepalives, checked against what sshd actually runs with; and a higher inotify limit for the editor's file watcher. Off removes both files | `vscode_remote`, `vscode_server_client_alive_interval`, `vscode_server_inotify_watches` |
| [`dev_tools`](dev_tools.md) | Layer 1: Node.js (NodeSource), Docker Engine, GitHub CLI, uv/uvx (release pinned by version and SHA256), pipx, build tools. Apt signing keys are vendored in `roles/dev_tools/files` | `dev_tools_install_*`, `dev_tools_node_major`, `dev_tools_uv_version`, `dev_tools_npm_global_packages` |
| [`claude_code`](claude_code.md) | No task runs: its options are typed by its specification, and layer 2 installs Claude Code, writes `~/.claude/settings.json` and runs Remote Control from its unit templates | `claude_code_version`, `claude_code_install_method`, `claude_code_settings`, `claude_code_global_instructions`, `claude_code_remote_control` |
| [`tailscale`](tailscale.md) | Layer 1, last, its entry `system` alone: Tailscale from its apt repository (signing key vendored in `roles/tailscale/files`), only where Tailscale is the VPN and none is there or the one there is the product's. Layer 2 joins the tailnet | `vpn`, `tailscale_upload_logs` |

Every role documents its full interface in `roles/<name>/meta/argument_specs.yml`, and Ansible validates role
arguments against it at runtime. How the two layers split a VM's configuration is
[Architecture § 5](../../architecture/roles.md).

## Until 3.0.0: the 2.x engine's roles

These roles are still in the tree, reached by nothing but their own tests, until the changes before 3.0.0 remove them
with their pages: [`github_projects`](github_projects.md), whose work is layer 2's
([§5.6](../../architecture/roles.md#56-github_projects--sign-in-to-github-clone-an-accounts-repositories)). The Proxmox
roles, `proxmox_vm` and `proxmox_template`, went with K25: their work is the engine's over the Proxmox API and root SSH
([§5.1](../../architecture/roles.md#51-proxmox_template--build-the-golden-image),
[§5.2](../../architecture/roles.md#52-proxmox_vm--the-core-role)), and the options of theirs the engine reads are
settings ([Settings](../settings.md#proxmox_template)).
