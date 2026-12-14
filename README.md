# agent-warehouse

[![CI](https://github.com/kawadeomkar/agent-warehouse/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/kawadeomkar/agent-warehouse/actions/workflows/ci.yml)
[![Docs](https://github.com/kawadeomkar/agent-warehouse/actions/workflows/docs.yml/badge.svg?branch=main)](https://kawadeomkar.github.io/agent-warehouse/)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2Fkawadeomkar%2Fagent-warehouse%2Fmain%2Fpyproject.toml)](pyproject.toml)
[![Proxmox VE 9.x](https://img.shields.io/badge/Proxmox%20VE-9.x-E57000?logo=proxmox&logoColor=white)](docs/getting-started/requirements.md)
[![License: MIT](https://img.shields.io/github/license/kawadeomkar/agent-warehouse)](LICENSE)

One program, `aw`, that turns a Proxmox VE host into [Claude Code](https://code.claude.com/docs) development VMs.
One command, `aw deploy alpha`, where `alpha` is the name you give the VM - any name you like, as a host name would be:

1. **Provision** – builds the base template from Ubuntu's 24.04 cloud image where it is missing, then clones a VM
   named `alpha` from it into the fleet's own pool on the Proxmox host, with your SSH key; your DHCP server gives it
   an address, and the guest agent reports it back.
2. **Configure** – installs a baseline, developer tooling (Node.js, Docker, GitHub CLI, uv, and optionally Rust),
   Claude Code and, if you choose it, Tailscale, and clones every repository of your GitHub account (or the ones you
   list) into `~/projects`. Then it signs the VM in: to Claude, which starts Remote Control so the session is on your
   phone too; `gh` to GitHub, ready to push; and Tailscale, to reach the VM from anywhere. Each sign-in is a page in
   your browser.
3. **Your editor** – opens the VM: VS Code by default, with a terminal running Claude, or [Zed](docs/guides/zed.md),
   where Claude is a task of the window.

It is the command line alone: each `aw` runs on your own computer, macOS or Linux, does its work and ends, and
nothing of it keeps running anywhere. It speaks to Proxmox through its API with one token kept to the fleet's pool,
and to each VM over SSH with your own keys. Every stage converges, so running it again changes only what has drifted,
and everything specific to your setup - the Proxmox address, the settings, the secrets - lives in `.aw/`, which git
ignores, the secrets in one file encrypted whole.

![aw deploy alpha: each stage drawn live as it runs, the sign-in pages above it, then a summary of the run](.github/assets/aw-deploy.svg)

Then `aw status` shows the whole fleet on one screen: each VM's size and use, the storage, each VM's addresses on the
LAN and the tailnet, its sign-ins and Remote Control, its system and updates, and the work in its checkouts that is not
pushed yet. What needs you comes last, ranked, each with the command that deals with it. It only reads, and changes
nothing.

![aw status: the whole fleet on one screen, each section filling in as it is read](.github/assets/aw-status.svg)

And `aw settings claude_code` lists every setting of a role, here `claude_code`, with its value and where it was set.
`aw settings <name> --value <value>` sets one in the file that is its home, held to its type; a secret is only said
to be set or not, and changes with `aw vault`.

![aw settings claude_code: each setting of the role, its value and where it was set](.github/assets/aw-settings.svg)

`aw mcp` lets a Claude Code session in any of your projects ask the same of the fleet, through an MCP server
([Agents in other projects](docs/guides/agents.md)).

**Documentation:** [`docs/`](docs/README.md) covers every feature, setting and design decision, and reads as a site
with search at <https://kawadeomkar.github.io/agent-warehouse/>. This page gets you to a first deploy.

## What you need

- **A Proxmox VE 9 host** that already runs VMs: `apt` working, a bridge with a DHCP server on it, and a storage for
  VM disks ([what the project assumes](docs/getting-started/requirements.md)).
- **On your computer** (macOS or Linux): [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13.4 or
  later (`brew install uv`, or its installer), git, an SSH key at `~/.ssh/id_ed25519.pub` (or another of yours, which
  `aw init` offers), and, optionally, VS Code with the `code` command or Zed with `zed` (`zeditor` on some Linux
  distributions). No Python of your own: uv downloads the one the project runs on. `just` is needed only to work on the
  code ([CONTRIBUTING.md](CONTRIBUTING.md)).
- **Accounts:** a Claude Pro, Max, Team or Enterprise login, which Remote Control needs - on Team and Enterprise an
  Owner turns Remote Control on for the organisation first - or an Anthropic API key, with Remote Control off; GitHub;
  and Tailscale, which is optional: `aw init` asks whether to use it, and `none` keeps it off every VM, reached on the
  LAN as ever.

## Quick start

**1. Give it root SSH to Proxmox.** Install your key on the Proxmox host:

```bash
ssh-copy-id root@<proxmox-host>
```

Your first `aw deploy` uses it to build the Ubuntu image every VM is cloned from, and a later one to rebuild it when
its settings change. `aw init` uses it too, once: it offers to make the fleet's pool and the role, the user and the one
API token the project uses for everything else, with only the rights it needs, shows the commands it would run on the
host, and runs them only if you answer `y`. To make them yourself instead, answer `n` and run what
`aw init --print-commands` prints, as root on the host. [Proxmox access](docs/getting-started/proxmox-access.md) says
how, explains a datacenter setting that can refuse the VMs' label, and how `aw init` has every run check the host's
certificate.

**2. Get the project, and answer `aw init`.**

```bash
git clone https://github.com/kawadeomkar/agent-warehouse.git && cd agent-warehouse
./aw init            # makes this checkout's environment on its first use, asks for your Proxmox host, your GitHub username and a VPN, and offers to make the API token
```

`./aw`, the launcher at the checkout's top, makes the project's Python environment with uv on its first use - a Python
uv downloads, and the versions `uv.lock` pins - in a folder of this checkout's own outside it
(`~/.local/share/agent-warehouse/checkouts/`). To use a virtualenv of your own instead (Python 3.13 or later), activate
it, or name its Python with `PYTHON=`, and run `./aw install` first. The first `./aw` says, as it makes the
environment, how to run `aw` from any folder. To install `aw` as a program of its own instead, a release whose signed
tag you check before it runs, with `aw` on your `PATH` and `aw install` for its updates, follow
[Installing aw](docs/getting-started/install.md), and go on as its last step says: the installed program runs `aw init`
from any folder and keeps the fleet in `~/.config/agent-warehouse/`, where a checkout keeps it in `.aw/`.

Enter at a question leaves it for the next `aw init`. What you answer goes into `.aw/` at the checkout's top, which git
ignores:

| File | Contents |
|------|----------|
| `.aw/fleet/hosts/pve/host.yml` | The Proxmox host, `pve` unless you name another: its address, the token's user and ID, the account root SSH uses, and what `aw init` made there. VMs are **not** listed here |
| `.aw/fleet/hosts/pve/settings.yml` | The host's own settings: the node, the storage for VM disks, the bridge and the pool, as `aw init` settled them |
| `.aw/fleet/hosts/pve/proxmox-trust.pem` | The certificate the host's API is checked against, where nothing else vouches for it, which `aw init` writes and nothing else |
| `.aw/fleet/settings.yml` | The fleet's settings - VM size, which repositories to clone - and what `aw init` writes there: your GitHub username and `vpn` from your answers |
| `.aw/fleet/vault.age` | The vault: every secret, each host's token's among them, and each VM's SSH host keys, encrypted whole. `aw vault` edits it |
| `.aw/fleet/fleet.json` | The fleet's ID, which the pool's mark carries |
| `.aw/client.yml` | This computer's own settings: the current host, the SSH key for a host, where the vault's key comes from |
| `.aw/vault-key` | The key that opens the vault, at mode 0600. Back it up apart from `fleet/` |

Back up `.aw/fleet/` and, apart from it, `.aw/vault-key`: the one without the other opens nothing. Every setting, with
its default, is in the [settings reference](docs/reference/settings.md); `aw settings --all` shows the value each has
now, and `aw vault` changes a secret. [Your first deploy](docs/getting-started/first-deploy.md) has the same setup with
no terminal, every answer an option of `aw init`'s.

**3. Deploy.**

```bash
# alpha is the VM's name: choose your own
aw deploy alpha
```

The run stops for you at most three times, each at a page it opens in your browser:

1. **Claude** - authorise Claude Code; your browser comes back to the VM by itself. Skipped when the vault holds an
   Anthropic API key.
2. **GitHub** - the one-time code is on your clipboard: paste it and authorise. Skipped when the vault holds a GitHub
   token.
3. **Tailscale** - sign in and connect the VM. Skipped when the vault holds a Tailscale auth key, which `aw init` asks
   for once you choose `tailscale` as the VPN, or with `vpn: none`.

Then your editor opens on the VM, in `~/projects`. In VS Code, the default, Claude runs in a terminal; the first time,
VS Code asks you to trust the folder and to allow automatic tasks, both yours to answer. In Zed
(`aw settings editor --value zed`), Claude is a task of the window you start ([Zed](docs/guides/zed.md)). A window on a
VM trusts that VM with your computer
([What a window on a VM trusts](docs/guides/vscode.md#what-a-window-on-a-vm-trusts)).
[Your first deploy](docs/getting-started/first-deploy.md) walks through each stop, and what to do when one is skipped
or fails.

**If a run fails**, it stops and says why, and `aw logs` lists the runs and where each one's log is. Fix the cause and
run the same `aw deploy` again: every stage converges, and a VM a failed run left half-made is taken up from where its
record says it stopped. The usual first-run snags are in
[Your first deploy](docs/getting-started/first-deploy.md#if-a-run-fails).

## Everyday commands

In these commands `alpha` and `beta` are the names of your VMs, `tailscale` and `claude_code` are the names of roles,
`tailscale_ssh` is a setting's, and `repo` a repository's on the VM.

| Command | What it does |
|---|---|
| `aw deploy alpha beta` | Create and configure VMs and sign them in, then open a lone one in your editor. Run it again after changing a setting (a VM's size applies when it is created) |
| `aw code alpha [--project repo] [--session <id>]` | Open a VM, or one repository on it, in your editor - VS Code with a Claude terminal by default, Zed with `--editor zed`; this computer's recent Claude sessions are copied there, and `--session` goes on with one of them |
| `aw login alpha` | Sign the VM in to Claude, GitHub and Tailscale where a sign-in was skipped; `--only claude`, `github` or `tailscale` for one of them |
| `aw status` | The read-only report above, of every VM of the fleet; `--json` for scripts |
| `aw settings tailscale` | A role's settings, each value and where it was set, as above; `aw settings tailscale_ssh --value true` sets one, `--reset` puts it back |
| `aw vault` | The vault's secrets: `--list` names them, `aw vault github_token` puts one, read hidden, and with no name it opens them all in your editor |
| `aw destroy alpha` | Save the Claude sessions only the VM has, sign it out of Claude, GitHub and Tailscale, then delete it |
| `aw logs` | The runs, newest first, and where each one's log is; `aw cancel` stops one |
| `aw host nuc` | With more than one Proxmox host, make one the current host, which every command runs against; `--host nuc` on a command reaches it once ([More than one host](docs/guides/hosts.md)) |
| `ssh alpha` | The alias `aw deploy` and `aw code` keep pointed at the VM's address, in `~/.ssh/agent-warehouse.conf` (one `Include` line added to `~/.ssh/config`) |

`aw deploy` does each of its parts on its own too: `aw deploy alpha --tags claude_code` applies one role to one VM
again, and `aw deploy --only configure` the whole configuration to every VM, creating none. `--set <name>=<value>`
gives a setting a value for one run, `-v` shows what the system layer does, and `--detach` lets a run go on after the
terminal closes. `aw help` lists every verb and `aw help deploy` one verb's options;
[the reference](docs/reference/commands.md) says what each does.

## Help and contributing

Questions and bugs go to [Issues](https://github.com/kawadeomkar/agent-warehouse/issues); security issues through
[SECURITY.md](SECURITY.md) instead. Pull requests are welcome - see [CONTRIBUTING.md](CONTRIBUTING.md) for the setup
and the conventions, and [Testing](docs/development/testing.md) for the test suite.

## License

[MIT](LICENSE)
