# agent-warehouse

One program, `aw`, that makes Ubuntu VMs on a Proxmox VE host and sets each up as a
[Claude Code](https://code.claude.com/docs) development machine: one `aw deploy` builds the base template,
creates the VM, sets up its account, its tools and Claude Code, signs it in to Claude, GitHub and Tailscale, and
opens it in your editor: VS Code with a Claude terminal by default, or Zed.

It is the command line alone. Each command starts the engine on your own computer, macOS or Linux, does its work
and ends: nothing of it keeps running. The engine speaks to Proxmox through its API with one token kept to a pool of
the fleet's own, to each VM over SSH, and runs Ansible only for the system inside a VM. A control VM, an always-on
machine that runs the same engine for you, is a later add-on, and nothing here needs one.

This wiki is the project's documentation, and the source of truth for it. It reads the same in the repository and
as a site with search, at <https://kawadeomkar.github.io/agent-warehouse/>.

## Getting started

- [Requirements](getting-started/requirements.md) - your computer, and what the project assumes of the
  Proxmox host: Proxmox VE 9, storage, DHCP, more than one node.
- [Installing aw](getting-started/install.md) - the program installed from a signed release, with `aw` on your
  `PATH`: the tag cloned and checked against the signers line the page gives, `./aw install --from .`, and the
  updates `aw install` brings.
- [Proxmox access](getting-started/proxmox-access.md) - root SSH for the base template, and the one API
  token, kept to the fleet's pool, which `aw init` offers to make (or `aw init --print-commands` prints, for the
  host's root to run).
- [Your first deploy](getting-started/first-deploy.md) - `./aw init` and its questions (or its command line),
  the fleet's files and where they are, the vault's key, what `aw deploy` asks of you, and what to do when a run
  fails.

## Guides

- [VMs and fleets](guides/vms.md) - naming, several VMs at once, re-running, one role at a time.
- [Your own base image](guides/base-image.md) - an Ubuntu or Debian image or a Proxmox template of yours, already holding your toolchain.
- [GitHub](guides/github.md) - which repositories are cloned, private ones, pushing from the VM.
- [Remote Control](guides/remote-control.md) - the VM's Claude session on claude.ai and your phone, or
  an API key instead.
- [Reaching your VMs from away](guides/remote-access.md) - a VPN of yours that routes the LAN, or Tailscale
  on each VM.
- [Tailscale](guides/tailscale.md) - each VM on your tailnet, and keeping it off your other devices.
- [VS Code](guides/vscode.md) - the default editor, and what every editor shares: the SSH alias, `aw code`,
  this machine's sessions on the VM, the session notes.
- [Zed](guides/zed.md) - `aw code` in Zed instead, and Claude in its terminal on the VM.
- [During a run](guides/runs.md) - what a run shows and asks, its job and log, `aw logs` and `aw cancel`, `--detach`,
  and the locks that let runs on different VMs go side by side.
- [Agents in other projects](guides/agents.md) - `aw mcp`: Claude Code sessions anywhere read and run the fleet
  through an MCP server.
- [Tearing down](guides/destroy.md) - `aw destroy`, and what it releases first.
- [More than one Proxmox host](guides/hosts.md) - each host's settings in a folder of its own, `aw host` to switch,
  `--host` for one run.
- [Machines of your own](guides/machines.md) - a server or a Raspberry Pi listed in `machines.yml`, adopted on your
  yes to its host key, `aw code`, `aw release`, and a fleet with no Proxmox host.
- [What the VM trusts](guides/what-the-vm-trusts.md) - the defaults a development box runs with.
- [A second computer, and the backup](guides/second-computer.md) - the fleet's folder and, apart from it, the
  vault's key: copied to another computer, or kept as the backup.
- [A lost computer](guides/lost-computer.md) - the token made again, its key taken off every VM, the secrets
  replaced, and a new computer's key put on a VM through Proxmox.
- [A control VM](guides/control-vm.md) - what an always-on VM of the fleet's adds, `aw control` to make one and hand
  the fleet over, and `aw control sync`.

## Reference

Generated from the tables they describe, with notes written around them ([This wiki](development/docs.md) says how):

- [Commands](reference/commands.md) - every verb of `aw` and its options, from the one table of verbs
  (`lib/claude_vm/schema/words.py`); `aw help <verb>` prints one verb's in the terminal.
- [Settings](reference/settings.md) - every setting, its type, its default and the file it is kept in, from the
  settings table (`lib/claude_vm/fleet/registry.py`); `aw settings` shows the value each has now.
- [Roles](reference/roles/README.md) - each role's variables, internal values and tasks, from its files: the
  system inside a VM.

Where things are in the repository is the [file map](architecture/file-map.md).

## Architecture

[How it is built, and why](architecture/README.md): the identity model, each verb's workflow, the settings table
with its scopes and the three files that keep its values, convergence, failure modes, the security model and the tests.
Read it before changing behaviour. The package, part by part, is [§7](architecture/custom-code.md), and each part of
the engine has a page of §16.

## Development

- [Testing](development/testing.md) - the test suite, the fakes it runs against, and CI.
- [This wiki](development/docs.md) - how these pages are organised, generated and checked.
- [Comments](development/comments.md) - the kinds a comment of the engine's may be, the check and its count.
- [CONTRIBUTING.md](https://github.com/kawadeomkar/agent-warehouse/blob/main/CONTRIBUTING.md) - setup,
  conventions and pull requests.
- [SECURITY.md](https://github.com/kawadeomkar/agent-warehouse/blob/main/SECURITY.md) - reporting a
  vulnerability, and the known trade-offs.
