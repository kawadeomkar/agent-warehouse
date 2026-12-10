# 15. Design decisions

Questions that were open, the answer each was given, and the facts that decided it, so that none has to
be worked out again. A question that comes up and is not settled yet goes here too, under a heading of
its own marked open, until it is.

## 15.1 Discovery stays a playbook, not the inventory plugin

> **Superseded in 3.0.** There is no discovery play and no inventory: the engine reads the fleet's pool and each
> member's record over the API, in code ([§15.12](#1512-a-vm-is-the-fleets-by-its-pool-and-its-record)).

*Decided October 2026, against `community.proxmox` 2.0.0, the pinned version, and 2.1.0, the latest, with
ansible-core 2.21: both read in their source and run against a fake Proxmox API.*

`community.proxmox` ships an inventory plugin, `community.proxmox.proxmox`, that could do the job of 2.x's
`discover.yml` (deleted with K25, as the collection was). It lists the cluster and reads each VM's guest agent; its
`compose` can take the address on `net0`'s MAC, as 2.x's `vm_addresses.yml` did, and a filter can keep the VMs tagged
`agent-warehouse` as a whole tag. It never sees `group_vars`, but its URL and token take lookups, so it
could read the address from `inventory/hosts.yml` and the token from the vault rather than have them
declared a second time. It is not used, because:

- **Little would go.** `tasks/cluster_vms.yml` and `tasks/vm_addresses.yml` stay whatever discovery
  does: `provision.yml`, `ssh_config.yml`, `destroy.yml` and `code.yml` read the cluster at
  moments an inventory parsed as a run starts cannot see, such as a VM provisioning has just cloned or
  one `destroy` has just started. The plugin would replace `discover.yml` alone, and its checks would
  come back as a play after it: a VM named on the command line that was not found, two VMs with one name, a
  refused token, an empty fleet. Two ways of finding a VM's address would then have to agree.
- **A failure is a warning.** ansible-core turns any error in an inventory plugin, Proxmox not
  answering or the token refused among them, into "Unable to parse ... as an inventory source", keeps
  what was parsed before it, and the run goes on, its plays matching no hosts, to exit 0.
  `[inventory] unparsed_is_failed` fires only when no source parsed at all, and the controller's own
  inventory file always did. `any_unparsed_is_failed` makes the error fatal, but for every command, whenever Proxmox
  cannot be reached.
- **Some losses say nothing.** The VMs of a node that is offline are left out without a word. Two VMs
  with one name become one host, the later one's variables over the earlier one's, and on 2.1.0 one VM's
  ID can end up beside the other's address; `discover.yml` refuses to go on
  ([§9](failure-modes.md)).
- **Every command would call Proxmox.** Each `ansible-playbook` parses the inventory before anything
  else: `just lint syntax` would call the API once for each playbook it checks, ansible-lint would
  too, and so would CI, which has neither Proxmox nor the vault password. So would the commands that only
  need SSH to a VM. 2.0.0 sets no timeout on its requests; 2.1.0's `api_timeout` is 5 s.
- **It makes four API calls per VM** (its status, its configuration, its snapshots and its agent's
  interfaces), where `tasks/vm_addresses.yml` makes two.

Its one gain, a `--limit` that works, is not one here: the names after a recipe select the VMs, and are
checked before anything runs.

## 15.2 The guest agent starts where its port is

*Decided October 2026, against Ubuntu 24.04's `qemu-guest-agent` 8.2.2 and ansible-core 2.21.*

`common` used to start the services in `common_enabled_services` only where `virtualization_type` was
`kvm`, which was meant to say "a VM with a guest agent", and does not:

- **The agent needs its port, not KVM.** Proxmox gives a VM the virtio-serial port
  `org.qemu.guest_agent.0` while its agent is enabled, as the default `virtio` type, and the VM's udev
  links it as `/dev/virtio-ports/org.qemu.guest_agent.0`. The package's unit is static and bound to
  that device (`BindsTo=`): udev starts the agent when the port appears, and `systemctl start` without
  the port waits for the device, 90 s by systemd's `DefaultDeviceTimeoutSec`, then fails.
- **`kvm` is not the port.** ansible-core reports `kvm` on any guest whose firmware says QEMU, port or
  none, such as a Proxmox VM with its agent off or a cloud VM, and `kvm` with the role `host` on bare
  metal with the `kvm` module loaded, as it is on most machines with hardware virtualisation. Each of
  those failed the run after the wait. VirtualBox reports `virtualbox`, so the Vagrant VM started
  nothing from the list, a service a user added included.

So the agent starts only where its port exists, and every other listed service wherever systemd runs
([§5.3](roles.md#53-common--os-baseline)). The VMs this project creates always have the port:
`proxmox_vm` enables the agent.

## 15.3 The command line is just, not make

> **Superseded in 3.0.** The product's command line is `aw`, and `just` runs the repository's own tasks alone
> ([§15.11](#1511-the-command-line-alone-is-the-whole-product)).

`make` takes no options of a target's own: `make init --host x` fails, and `make init -- --storage
test` runs the `test` target. So the `Makefile` grew an argument language of its own on make
variables - `TYPE=`, `VM_NAME=`, `TAGS=`, `ROLE=`, `PROJECT=`, eleven of `init`'s - and about two hundred
lines of parse-time guards against a stray word becoming a target, a VM name or an expansion. [`just`](https://github.com/casey/just)
recipes take options and words of their own (`just deploy alpha --tags claude_code`, `just init --address
pve.lan --no-prompt`), each held to a pattern before anything runs, with help that `just help <recipe>`
and the [Commands](../reference/commands.md) page read from the recipe itself. What each command does
did not change.

How the justfile is built, and why (each tried on just 1.59.0, on macOS and in `ubuntu:24.04`):

- **No recipe has a dependency.** `JUST_NO_DEPS` in the environment, or `--no-deps`, skips every one,
  so a check written as one could be switched off, and its refusal would come after just had evaluated
  what the recipe uses. Every check is a line of the recipe's own script instead: the checkout guard,
  then the recipe's rules, then `tools/env-run --bin`, `tools/check vault` and `tools/check collections` (which
  `status`'s engine runs instead, only when it asks Ansible, [§4.6](lifecycle.md#46-aw-status-read-only-drawn-live)) -
  and `tools/check settings` where the recipe reads the settings - then the work. A recipe that includes another's work (`test` lints, `init` installs) runs it as `{{ self
  }}`, which passes on every setting, since a recursive just starts without the command line's `BIN=`.
- **No assignment starts a program.** just evaluates every assignment a recipe uses, and the recipe's
  own `{{ }}`, before its first line runs: a `shell()` there would start before any refusal, and a
  `path_exists()` there reads the file as it was before the recipe ran - `init`'s checks would miss the
  `.vault_pass` its questions had just made. So those are decided by the shell, when the line runs.
- **Patterns for characters, the script for rules.** A pattern is checked against every value of a
  variadic parameter, and against its default, anchored at both ends; it is literal, since one naming an
  assignment could be loosened by overriding that assignment on the command line. A pattern refusal
  quotes the regex, so the rules between options - `--tags` beside names, `--check` with `--only` - and
  their messages are the script's. A value reaches the script as a positional argument, never as its
  text, and what goes into JSON is checked again there.
- **Bash, keeping to 3.2.** Ubuntu's `sh` is `dash`, which dies of a Ctrl-C that the playbook it waits on
  has caught and survived - Ansible's `pause`, Ctrl-C then C - so the run would end with exit 130 even
  under `[continue]`; bash waits for the playbook and carries on. macOS's `/bin/bash` is 3.2, under which
  `"${a[@]}"` of an empty array is fatal with `-u`, so the scripts build argument lists with `set --`.
- **The checkout guard.** just looks for a justfile upward and does not stop at a checkout's `.git`, so
  started in a worktree of a branch without one - under `.claude/worktrees/` - it would run this checkout's
  recipes, with its inventory and vault. That can only happen from inside this checkout's folder: a start
  outside it reached this justfile by name (`--justfile`, an alias), which is deliberate, and is allowed from
  2.8, so `just deploy --project` can be run from the project's own folder. `tools/check checkout` refuses
  a start in this checkout's folder or below it whose git top level is another, and one that cannot be read.
  "Below it" is decided by the folders' identity (`-ef`, the same device and inode), walking up from where
  just was started, never by their names: the shell's `pwd` keeps a directory in the case it was typed in,
  while macOS's file system takes any case, so a nested worktree typed in another case read as outside, and
  a link from outside reaches it by another name. This checkout is git's top level, compared by identity too.
  The same rule, as one word (`tools/check started`: this, none, elsewhere or inside), is what the Python
  environment's choice reads ([§13](toolchain.md)).
- **A catch-all on `init`.** A word after a recipe that takes none becomes the name of a recipe to run,
  and just prints it when there is none: `just init TOKEN_SECRET=...`, make's spelling, would print the
  secret. `init` takes the words after its options as `EXTRA`, which it refuses without saying them.
- **Every word is a variadic parameter.** A parameter with a default lists as `help RECIPE=''` - make's
  spelling, which just refuses after the recipe - and leaves the word after it to run as a second
  recipe: `just help deploy test` showed `deploy`'s options and then ran every test. So a recipe's words
  are a `*` parameter, named in the plural where it takes several and in the singular where it takes one
  (`help`, `code`, `docs`, `vagrant`, `clean`), whose script refuses a second; the listing reads
  `docs *PART`, and [Commands](../reference/commands.md) `just docs [<part>]`.
- **VM names start with a letter or a digit.** A recipe without options takes `--project` as a word, so a
  name may not start with `-`.
- **just is the user's, from its own releases.** PyPI's `rust-just` would have let `uv.lock` pin it, but
  it is a third party's own build of just: its binaries are not upstream's, and every bump would bring a
  new one onto the machine that holds the vault password. So just, like uv, is installed by the user, at
  least the version the justfile's `minimum-version` names, and CI installs upstream's archive checked
  against a pinned SHA256 ([§13](toolchain.md)).
- **What was dropped.** The `Makefile`, with its refusal of a target's name among VM names (just takes
  every word after a recipe with a variadic parameter as one of its values, and runs no second recipe),
  of names given both ways (there is no `VM_NAME`), of `$(...)` that make would expand (just expands
  nothing it is given), and the table of the targets an earlier version had: the project had one user, and
  2.x's upgrade guide mapped every old command.
- **What just does not do.** Shell completion completes recipe names, not their options, and
  `just deploy --help` is an unknown option: `just help deploy` is the way in.

## 15.4 More than one editor and hypervisor, one of each at a time

*Decided November 2026, after 1.0, for 1.x releases: each step only adds, as the promise in `CONTRIBUTING.md`
asks of a minor version.*

The project is to open more than VS Code (Zed first) and to run on more than Proxmox VE (Unraid later), each the
user's choice. What was decided, and why:

- **One editor at a time**, VS Code by default: the `editor` setting, or `just code <vm> --editor <editor>` for one
  run. Each editor's work on this machine is a check of `code.yml`'s own (`tasks/vscode_check.yml`, before anything
  is written on the VM), imported statically for that editor alone, with its variables in a vars file
  (the VS Code vars file, gone with K24), and its family's plan of the window in the core (`lib/claude_vm/editors/vscode.py`),
  which `tasks/editor_open.yml` applies for every editor
  ([§7.10](custom-code.md#710-libclaude_vm--the-package-its-rules-and-the-modules-at-its-top)). Static, so `--tags` reaches
  them and the allowlist in
  `test_code_session.py` (gone with K24) followed them; every name an editor's file registers starts with `code_<editor>_`,
  since a skipped task still overwrites its register. The editors are one internal list, `claude_editors` in the
  inventory defaults - each one's name, whether its window runs just code's tasks as it opens, and how it gets its
  Claude terminal (`claude_terminal`: `started` as the window opens, `listed` for the user to pick, or `none`), every
  value a literal - which `code.yml`, the deploy playbook (until K25) and the notes read, and a test holds to the editors' files and to
  `--editor`'s pattern. VS Code's helpers (`playbooks/files/`) are VS Code's: they take what only its tasks carry.
  Making them any editor's would need a notes refresh `just code` runs on the VM, a new command there, worth it once
  a second editor can run them. One helper is every editor's: `claude-start.sh`, the Claude terminal of a task the
  user starts, which never starts a second `claude` on a conversation one already has open.
- **Zed opens the folder, and Claude is a task the user starts** (decided 3 November 2026, D11). `just code` runs
  `zed ssh://<alias><folder>` and writes two files for Zed, in its own directory on the VM, only where that
  directory is inside the projects directory: `.zed/tasks.json`, a **Claude (just code)** task that Zed lists in a
  window whose folder holds the directory, the projects directory's by default, and the shared helper it runs. A
  spawn opens a terminal of its own, so it never replaces a running Claude. Zed runs no task when a window opens
  (its one hook is a Git worktree's creation), and its other tasks live in a repository's `.zed/` or in the user's
  own settings, where the project writes nothing. Two costs, both disclosed in the guide: the projects window no
  longer lists the repositories' `.vscode/tasks.json`, which Zed leaves out of a window with a `.zed` tasks file
  (a `--project` window still lists them); and once Zed holds a folder's tasks back until it is trusted (its change
  #66284, seen on Nightly 1.28.0), the task needs the projects folder trusted, which trusts every checkout in it -
  so the guide offers a task of the user's own, which needs no trust, and never advises trusting the projects
  window for the task alone. Zed's Agent Panel can host Claude (Claude Agent, over ACP).
  Run on this machine, that agent would have this machine's files and logins in reach rather than the VM's, so the
  panel was to be named only once it was seen to run on the VM, and it was (Zed 1.26.2): Zed's remote server installs
  the agent there and starts it with the VM's `~/.claude` and claude.ai login. The terminal still comes first, since
  the agent's Claude Code is its npm package's own, at the version Zed's registry installs.
- **No key and no tag of the project's** (D12). Zed's `task::Spawn` with a `task_tag` starts every task that
  carries the tag, from the user's own tasks file and from every `.zed/tasks.json` in the window, and Zed 1.26.2
  lists a folder's tasks in Restricted Mode: a tag the project published would be a trigger any cloned repository,
  or a Claude talked into it, could plant beside the project's task, run by one key outside Claude Code's
  permission prompts. So the generated task has no tag, the project binds no key, and the guide shows a task, a tag
  and a key the user keeps in their own Zed files, the tag a name of their own.
- **A window trusts its VM, and the guides say so** (November 2026, after the independent security review of
  2026-11-10). VS Code's Remote - SSH, and Zed's remote development, put the server on the VM inside the window's
  trust boundary: a VM whose root is hostile can run commands on this machine through an open window, and no
  setting or profile prevents it ([In the editor](security-model.md#in-the-editor)). The windows stay, and
  `deploy_code` stays on: at the end of a first deploy the VM is new and has run nothing untrusted, the exposure
  is in keeping a window open while the agent works, and that is the workflow the editor step exists for. The
  answer if the trade-off is ever judged too much is an editor whose workbench runs in a browser tab, which the VM
  cannot leave - VS Code's `code serve-web`, or a tunnel to vscode.dev - as a third editor in
  `lib/claude_vm/editors/`. Not built.
- **No timed second `zed` call for the notes** (D13). Zed's command takes one `ssh://` path, so the notes are
  opened by hand once, and Zed reopens the tab with the window. A second call once Zed's server runs on the VM
  has no signal to wait for - another window of the VM satisfies any check at once - and a lost race leaves a
  window of the notes alone, which Zed restores for good. The fix is Zed's: one command taking two `ssh://` paths of
  one host, an issue drafted for the user to file.
- **What any editor's code does, from 1.1 on**, so nothing written before the editors become a package of their
  own goes the other way: an editor's code returns data and the playbook's tasks perform every effect - no Python
  writes a file or starts a program around the allowlist `test_code_session.py` walked (gone with K24); no editor gets a
  key of its own in `just status --json`, every editor's windows one map by the editors list's keys beside the
  `vscode_windows` 1.0 promised; and the shared helper (`claude-start.sh`) and the ownership marker - the first
  line of every file in JSON with comments that `just code` writes for an editor to read from 1.1 on, a tasks or
  settings file (`.zed/tasks.json` today, any other editor's later), which 1.1 wrote as
  `// Written by just code (claude-on-proxmox); edits here are overwritten.` (`MARKER_1X`; the product writes
  `MARKER` of `lib/claude_vm/editors/common.py` now), without which such a file there is someone else's and left
  as it is - are any editor's, never one editor's names. The helpers and the notes, a
  script and a page, carry no marker: they are `just code`'s by where they live, its helpers' and its notes'
  directories.
- **Every VM is made ready for any editor alike.** What `vscode_server` sets up is not VS Code's alone: Claude's
  sign-in in the browser forwards its callback to the VM over `ssh -L` whichever editor is chosen, and the role's
  `sshd -T` check is what says when forwarding is off; Zed's port forwards are `ssh -L` too. It keeps its name and its
  files' names through 1.x.
- **What `just code` does for any editor is named so**: `editor_claude_terminal`, `editor_files_dir`,
  `editor_session_notes`, `claude_sessions_sync`. 1.0's `vscode_*` names stay read through 1.x, the new names fed from
  them, and `tools/check settings` names the new name while one is set.
  The new name wins wherever both are set, `-e` of the old one included; `just settings` writes the new name and
  takes the old one out, so the two are never left side by side, one of them doing nothing.
- **One provider per run** (one hypervisor per checkout until 2.5, [§15.8](#158-a-host-is-an-inventory-source-not-a-variable)).
  A second hypervisor is a provider of its own, its VMs found and listed through entry points of its role, read by
  static imports as the editors' files are; the `just status --json` keys 1.0 promises, some of them Proxmox's
  (`vmid`, `node`, `proxmox`), stay for every provider. Every run reaches exactly one host, so one kind of host:
  one provider's plays, imported statically, still hold, and a checkout may hold hosts of more than one kind.
- **The names runs left behind move only with a migration** (decided November 2026, for 2.0, when the project
  became agent-warehouse): the tag, the markers and drop-ins on each VM, just code's helpers there - the shared one's
  path is in a task of the user's own - and its ownership marker, the managed SSH config's file and blocks, the
  checkout's folder. Each is read under its old name and written under its new one, the old one still read through
  2.x, so no deployed VM or machine is stranded. `tests/unit/test_persisted_names.py` lists them: a change to one
  fails it, and is the place to write that name's migration.
  In 3.0 nothing is migrated ([§15.18](#1518-a-clean-slate-no-migration-from-1x-or-2x)): the names 3.0 writes
  are the only ones it reads. `tests/unit/test_persisted_names.py` still holds 2.x's, and goes with the 2.x carry-over
  (K24 to K29).
- **Coupling only shrinks.** `tests/unit/test_editor_conformance.py` holds how many lines name VS Code, and Zed,
  outside its own files, file by file, to what they are, and fails when one grows. Its table of the lines that read
  Proxmox's API outside its own roles went with those roles (K25): the engine reads Proxmox through `pve/` alone.

## 15.5 The VPN as a choice, beside the editor

*Decided 5 November 2026, for 1.x releases: each step only adds.*

The VPN each VM joins becomes the user's choice the way the editor did, and in the long term the project has three
such choices: the host's OS (Proxmox VE, and Unraid later), the VPN and the editor
([§7.11](custom-code.md#711-the-choices-the-editor-and-the-vpn)).

- **One VPN at a time**, the `vpn` setting: Tailscale or none. Unset, it follows `tailscale_enabled`, which 1.0
  promised and which stays read through 1.x; `vpn: none` is a value, not a member, since there is nothing to plan for
  it.
- **The pattern is the editor's, in two halves.** What a VPN decides on this machine is a plan of who is on the
  network, made by a family module and held by a registry to the ownership rules; what it does on a VM stays its
  role, imported statically per member. Rejected: a class hierarchy per choice (a module cannot inherit a default,
  so a new member of the seam fails every family at once, which is the check wanted); finding members at run time,
  by an entry point or a templated role name (the static walks of the tests need literal names, and a templated
  `include_role`'s tasks never run under `--tags`); one engine for every choice (a window, a service and a fleet
  share a shape, not a lifecycle); and the Tailscale role's VM-side decisions moved into Python, which read the VM's
  live state and keep the auth key from ever reaching a node that joined.
- **What a VM must not change about itself is kept by the host's OS**: on Proxmox a tag beside the ownership tag
  (`<tag>-tailscale` today), on Unraid later in the domain's metadata. A VPN says which marks to keep; it never
  calls the hypervisor's API itself.
- **The host's OS will be the setting `os`**, the third choice, `proxmox` by default.
- **No VPN unless one is chosen, and choosing one never removes another** (decided 9 November 2026, 2.1). A VPN
  the user runs that routes the LAN reaches the VMs with nothing here, so `none` is the default, which `just init`
  says before it asks, and `tools/check` warns of while unset. Taking Tailscale off a VM is by hand: through 2.0,
  `tailscale_enabled: false` logged each VM out and removed the package, and with the default turned to none every
  VM of a user who relied on the old default would have lost Tailscale at the next run - and the auth key is never
  sent to such a VM again, so each would have needed the web login. `just destroy` still releases a VM's
  Tailscale: the VM itself is going.
- **WireGuard was built in 2.0 and removed in 2.1** (decided 9 November 2026): each VM a peer of a WireGuard server
  the user ran, its peer added by hand or written through an OPNsense router's API. A VPN that already routes the
  user's LAN - WireGuard on the router, a Tailscale subnet router, any other - reaches every VM at its LAN address
  with `vpn: none`, at home and away, and every `just` command needs that route anyway, since Proxmox's API and
  Ansible use LAN addresses. WireGuard has no control plane: joining and removing peers without the user takes an
  adapter per server, each asking setup of the user, and by hand a peer added for every VM. Tailscale stays, since its
  per-VM join gives what a subnet route does not - a name per VM, reach where nothing routes the LAN, the VM a device
  of its own - for one auth key. Not to be built again unless a VM must be reached where no route to the LAN can be
  had.

## 15.6 Agents run the recipes through MCP

The question: how an agent in another project - "use agent-warehouse to deploy a VM for this repository" - runs this
project's commands, with every command behaving as it does at a terminal.

**Decided: a stdio MCP server that is a thin adapter over the justfile** (`tools/mcp`,
[§7.12](custom-code.md#712-libclaude_vmmcp--the-agents-servers-parts)).

In 3.0 the same server is a thin layer over `aw`: a read runs `aw` and returns what it prints, a run starts
`aw <verb> --detach`, and the schemas come from the command line's one table
([§4.20](lifecycle.md#420-aw-mcp-the-agents-server)). The rest of this section holds as it stands.

- **Over the justfile, not beside it.** Each tool runs one recipe as `just` would, its schema made from the recipe's
  own parameters, so every check, refusal and message stays in one place and a tool cannot drift from its command; a
  test fails on a recipe or an option added with no decision. Re-implementing the recipes in Python would be a second
  copy of every rule, and driving them at a pseudo-terminal, answering their prompts by scraping, would put a
  model's guess where the person's answer was.
- **Stdio, one server per session.** No socket another process, a browser page or a DNS-rebinding trick could reach,
  and nothing to run or keep up between sessions.
- **Registered once, for every project.** `claude mcp add --scope user` (local scope for one project with
  `--project-dir`), every value an argument of the recorded command, since a project's settings reach a server's
  environment. The entry in `~/.claude.json` is the one write it adds on this machine, made by Claude Code's own CLI,
  as VS Code's CLI writes its extension.
- **No tool for the vault, nor any secret.** The vault, the token secret, the Tailscale auth key and Claude's pasted
  code stay at the terminal, so no secret passes through the model.
- **The person confirms a deletion and a setting, in Claude Code's own prompt.** A dialog alone could be answered by
  a hook of the project the agent works in; `requiresUserInteraction`'s prompt cannot be, so it is the gate, and the
  dialog shows what is at stake. A client whose prompt was never seen gets the terminal command instead.
- **An allow list of settings, not a deny list.** 2.x's settings tool could set any role variable; a deny list drawn from
  the example files missed the URLs the vault's tokens are sent to and the installer every VM runs as root. What an
  agent may change is listed, and every other setting of the example is refused by name.

## 15.7 `just status` runs no playbook

Decided on measurements, in 190 runs of 19 versions on a homelab runner against a real Proxmox and two VMs, over a LAN
and a 28 ms tunnel, cold SSH each time. Today's playbook drew its first VM rows after 5.0 s and finished at 21 s, using
14.6 s of CPU; the proposal that replaced it draws rows at 0.23 s and finishes at 2.2 s, using 0.4.

- **Why not a faster playbook.** Ansible spends 0.3 to 0.6 s on every task of every host, whatever the task does, and
  the report is a few dozen small reads: at its best, one module per VM reading everything, with the fleet read in
  parallel, a playbook ended at 7.8 s. `async` made quick reads 2.6 times slower and writes on the VM; Mitogen gained
  nothing once the reads were one module, and third-party strategy plugins are deprecated in ansible-core; several
  Ansible processes gave worse rows than one. The floor is `ansible-playbook`'s own start plus 25 tasks per VM.
- **What it costs.** The roles' state is worked out a second way in `lib/claude_vm/status/found.py`, held equal to
  the roles' own by `test_aw_status_roles.py`, state by state, in check mode (since K28, which removed the roles'
  tasks, to their answers frozen in `tests/unit/status_roles.json`); the lines the roles say became one function
  both call (`lib/claude_vm/status/lines.py`). The report's reads no longer pass through Ansible's `no_log`, so what
  guards a secret is what it never reads: the probe holds a token only to say its kind, inside the VM.
- **What was kept of Ansible.** The settings, asked of its own `VariableManager` and templar in the process, so no
  precedence is written again, and every other recipe.
- **Not to be built again** unless a report grows reads that need a module's guarantees (an idempotent write, a
  `become` with a fresh password prompt); `just status` is read-only by rule, so it should not.

## 15.8 A host is an inventory source, not a variable

> **Superseded in 3.0.** A host is a folder of the fleet's, with its own `host.yml`, which `aw host` lists and adds
> ([§15.12](#1512-a-vm-is-the-fleets-by-its-pool-and-its-record)).

*Decided 11 November 2026, for 2.5: each step only adds, and a checkout with one host sees no change.*

One checkout drives more than one Proxmox host - a homelab and a NUC - and moving between them was swapping
`inventory/hosts.yml` and the vault's token by hand, while a prune against one deleted the other's SSH aliases.

- **A host is a folder of its own settings, laid over the shared ones** ([§7.14](custom-code.md#714-libclaude_vmhosts--the-kinds-of-host-and-which-host-a-run-is-against)):
  `hosts/<name>/`, a second inventory source after the controller's own. With it, `groups['proxmox']` holds
  that host alone, so no playbook or role changes: Ansible's own precedence does the rest. Rejected: a variable
  naming the host in every playbook, which every read of the API, every `hosts: proxmox` play and every guard would
  have had to learn; and one run over several hosts, which every interlock - the name refusals, the ownership tag's
  checks, the token - would have had to learn per host.
- **The first host stays where it is**, in `inventory/`: no migration, and a checkout of one host sees nothing new.
  Moving every host under `hosts/` is a change to the resolver alone, should it be wanted.
- **One core knows the layout, behind the host tool; front ends ask the command line**
  ([§7.14](custom-code.md#714-libclaude_vmhosts--the-kinds-of-host-and-which-host-a-run-is-against)): every recipe asks
  `tools/check host` for its run's host and the files and sources that host is read from, never a path of its own.
  The rules are records and functions in `lib/claude_vm/hosts/` that read and decide and never write, and the host tool
  is their one adapter, which prints and performs the writes. No front end imports them: the MCP server asks
  `just host --json` which host a run would reach, since its long-lived process would go on deciding by the code it
  loaded after a pull, and a UI gets a contract over `just`. Rejected (11 November 2026): a second copy of the choosing
  order in the MCP server, which drifted once (names not hyphenated).
- **Nothing of the first host's falls through to another.** Its token's secret by a committed rule keyed on where
  Ansible recorded the host, with no variable to switch it off - run on fake values against two fake APIs before it
  was written - and every setting that describes one machine or one network required in, or refused missing from,
  the host's own files.
- **The current host is the terminal's**: `just host <name>` switches it, under the run lock, and no agent changes it;
  `--host` on a command reaches another once.
- **Each alias records its host** (`# origin: <host>`), and a run prunes, re-points and removes only its own host's,
  so a listing of one host never takes another's VMs for gone.

## 15.9 A VM's host key is filed under its identity, not its address

*Decided November 2026, after the independent security review of 2026-11-10, for 2.6.*

Through 2.4 a VM's SSH host key went into the user's `~/.ssh/known_hosts` under the address its guest agent
reported, and `just destroy` forgot it by that address. The address is the VM's own report, so a VM could have this
machine forget another host's key (a NAS's, by reporting its address just before its deletion), and could send a
run - destroy's release, a configure - to a sibling VM, whose key was pinned for that address and which takes the
fleet's SSH key. Both had one cause: the key was filed under something the VM chose.

- **Each key is filed under the VM's SMBIOS UUID** (`HostKeyAlias agent-warehouse-<uuid>`), which Proxmox holds,
  makes anew for every VM and clone, and the VM cannot change. The VMID was the other candidate: it is on every host
  variable already, but Proxmox hands the lowest free one to the next VM, so a VM deleted outside the project leaves a
  key the next one fails on, and two Proxmox hosts driven from one checkout share VMIDs.
- **In a file of the project's own**, `~/.ssh/agent-warehouse.known_hosts` beside the managed config, which every
  connection names (`UserKnownHostsFile`): `~/.ssh/known_hosts` is never written for a VM, and a non-default file
  also turns OpenSSH's `UpdateHostKeys` off, which the project sets explicitly too.
- **A key kept by address before 2.6 is copied in once per identity**, never removed from the user's file: removing
  by an address would be the very thing this ends. A comment in the project's file marks each copy made, so a key
  removed by hand is never put back, and a VM a run created gets the mark alone.
- **A deleted VM's key is kept**, under an identity no VM made later has: forgotten, a VM given that identity by
  hand - or a backup restored without `--unique` - would be taken on first use, and the other of two VMs restored
  with one identity would lose its key.
- **A shared connection is kept per identity**, never per address alone: a session over an open master does no key
  exchange, so a VM that reports a sibling's address would otherwise ride the sibling's.

In 3.0 nothing kept before 2.6 is copied in ([§15.18](#1518-a-clean-slate-no-migration-from-1x-or-2x)), and the
rest holds, with the key kept in the fleet's vault besides.

**Later, not built.** First contact with a new VM is still trust on first use. The key could be read through the
guest agent over the API right after the clone (`agent/file-read` of `/etc/ssh/ssh_host_ed25519_key.pub`), before
anything untrusted has run there, and the first connection made with `StrictHostKeyChecking=yes`. It needs the API's
certificate validated, or the API is no better a channel than the LAN, and on Proxmox VE 9 a privilege the token does
not have (`VM.GuestAgent.FileRead`).
The owner dropped it on 2026-11-19: the key is taken at first use and pinned
([§15.14](#1514-the-persons-keys-are-the-only-keys-and-a-new-vms-host-key-is-taken-at-first-use)).

## 15.10 The VMs are reached through the Proxmox host where it is on a tailnet

*Decided November 2026, for 2.7.*

A person off the LAN often reaches only the Proxmox host - over Tailscale, with no subnet router - and `just deploy`
then created the VM and died at configure's first connection, so Tailscale, the one thing that would have made the VM
reachable, was never installed. Four ways in were weighed:

- **A forward through the host's sshd** (`ssh -W`, as a `ProxyCommand`): what the host already runs, every connection
  the project makes takes it with the VM's own options, and the VM's key is still checked end to end, under its
  identity, in the project's file. Chosen.
- **The guest agent**, bootstrapping Tailscale through `agent/exec`: it needs `VM.GuestAgent.Unrestricted`, root in
  every VM on the host, helps only a VM that joins a tailnet, and does again what the role does.
- **The `community.proxmox` `proxmox_qemu_api` connection**: no pipelining, no standard input, root on the VM.
- **A subnet router**, which is the person's to set up, and is what `direct` already uses.

**`auto` with no fallback.** The route is a rule, not a probe: through the host where ssh dials it at a tailnet
address, direct otherwise, checked before anything starts - and a hop that cannot be used stops the run, naming
`vm_ssh_route: direct`, rather than dialling a VM's address from wherever a laptop is.

**The hop is always the hypervisor.** `vm_ssh_jump` names an account on it, never another machine: a hop elsewhere
could answer for a VM at its first contact. The guide recommends a forwarding-only account, with no shell, to owners
too, since the shared connection's socket otherwise runs commands as root for any process of the user while it lives.

**Every ssh the project runs for the hop has a hard limit**, run by the core, never a command task: an open that loses
a race to another never returns, and a forward to an address that drops packets says nothing for minutes. The forward
check reads ssh's exit status and standard error only, and stops a run only for a refusal to forward: one VM that
drops packets must not stop a fleet-wide run, or its own `just destroy`.

**The alias carries it** as one `ProxyJump` line, with no socket of the project's, wherever the rule says `host`, so a
`just code` or `--only ssh-config` writes the same line a deploy does.

**Later, its own change.** The alias preferring a VM's tailnet address once it has joined (the roaming rebuild).

## 15.11 The command line alone is the whole product

*Decided by the owner on 2026-11-18, and on 2026-11-19 in the trims ("Lets keep `aw` alone"), for 3.0. It replaces
[§15.3](#153-the-command-line-is-just-not-make).*

The question: what a person runs, and whether anything must run beside it.

- **The command line alone is complete.** Everything the product does is done by a command the person runs: each
  `aw` runs the engine in a process of its own on the person's computer and ends with its run, and nothing of the
  product is resident there or anywhere else. A control VM, with its services, its page and runs that go on while the
  computer is closed, is an add-on a person may add later and never needs
  ([§16.11](engine/11-control.md#1611-control--what-exists-only-with-a-control-vm)).
- **`aw` is the product's command line.** Every verb and option is `aw <verb>`: `aw deploy alpha`, `aw status`,
  `aw destroy`. One table of verbs and options gives the parsing, the help, the reference page and the agents' schemas,
  with nothing generated from it into a tracked file ([§16.3](engine/3-cli.md#163-cli--the-aw-program)). There is no
  shim that keeps `just` in front of a verb, which would be a second way to run each.
- **`just` runs the repository's own tasks.** In a checkout, `just` installs the development environment, lints,
  tests, builds this site, runs the Vagrant trials and cleans; it runs none of the product's verbs. 15.3's reasons
  for `just` over `make` still hold for those tasks.
- **The agents' server is a layer over `aw`**, not a second product: each tool runs `aw` as a child, as a terminal
  would ([§4.20](lifecycle.md#420-aw-mcp-the-agents-server)).

## 15.12 A VM is the fleet's by its pool and its record

*Decided by the owner on 2026-11-18, for 3.0. It replaces [§15.1](#151-discovery-stays-a-playbook-not-the-inventory-plugin)
and [§15.8](#158-a-host-is-an-inventory-source-not-a-variable).*

In 2.x a VM was the project's by a tag, found by a discovery play and kept in an inventory. A tag is a word any user
with the right privilege writes on any VM, and the inventory a copy of the host that lagged it.

- **Ownership by pool and record.** A VM is this fleet's when it is a member of the fleet's Proxmox pool, whose
  comment carries the fleet's mark (`agent-warehouse fleet=<id> controller=none`), and its notes hold a record of the
  engine's that names the VM's own SMBIOS UUID, its stage and what it was made with
  ([§3](README.md#3-the-identity-model)). Nothing
  else makes a VM the fleet's: no tag, no name, no VMID. A VM without such a record is not the fleet's, and a guest
  outside the pool is refused.
- **One token per host, kept to the pool.** Each host has one token, `agent-warehouse@pve!aw`, made with privilege
  separation, whose writes reach the pool's members, the storage, the bridges and the node, never another guest.
- **No discovery and no inventory.** Every run reads the pool and each member's own configuration as it starts
  ([§4.3](lifecycle.md#43-the-fleet-read-back-the-pool-and-the-records)), and a write is held to the SMBIOS UUID and
  the configuration's digest it read; a removal is by the recorded ID alone, but that
  `destroy_allow_unrecorded`, off by default, lets `aw destroy` delete a member with no record.
- **A host is a folder of the fleet's**, with its `host.yml`: its address, its node, its storage and its token's ID.
  `aw host` lists and adds them ([§4.18](lifecycle.md#418-aw-host-the-fleets-hosts)), and `--host` names the one a run
  reaches. A pool whose comment carries no mark is taken only when it is named and the person confirms it; one that
  carries another fleet's mark is never taken unasked.

## 15.13 The vault: one file, and its key in a file or from a command

*Decided by the owner on 2026-11-18 (the key in a file by default), and on 2026-11-19 in the trims (a file or a
command only; export, import and a new kind of key with the add-on), for 3.0.*

- **One file, encrypted whole.** The fleet's secrets are `vault.age` in the fleet's folder, encrypted with age to one
  key, so no value can be read or swapped inside it without the key
  ([§16.9](engine/9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)).
- **The key in a file by default.** `aw init` makes a random key once, in a file at 0600 that is in neither the
  fleet's folder, which a person copies, nor the state folder, which a cleanup may remove; no cleanup ever removes it.
  What a person backs up is the fleet's folder and, apart from it, the key.
- **Or a command the person names.** `vault_key_command` is a list of words run with no shell, whose output is the
  key: it covers a keychain, a password manager and a question at the terminal, so none of them is a way of its own.
  A script or the agents' server names a key file with `AGENT_WAREHOUSE_VAULT_KEY_FILE`.
- **Export, import and a new kind of key are the add-on's.** The base has no `--export` or `--import`: a second
  computer is set up by copying the fleet's folder and the key. The base keeps one change of key,
  `aw vault --rotate`, which seals the vault to a new key and keeps the old one beside it for the person to delete.

How the key is held while a run uses it is [Secrets](security-model.md#secrets).

## 15.14 The person's keys are the only keys, and a new VM's host key is taken at first use

*Decided by the owner on 2026-11-18 (the person's keys), and on 2026-11-19 in the trims (the host key at first use,
"I agree with dropping it"), for 3.0.*

- **The person's keys are the only keys.** A VM's account accepts the public keys `vm_ssh_public_keys` lists, given to
  cloud-init at the clone and added by the system play alone, and no other: the product makes no SSH key of its own,
  and every connection it makes, like every `ssh` the person types, is the person's own key through their own agent.
  The list only adds; a key comes off by its fingerprint with `aw deploy --only configure --remove-key <fingerprint>`, never as the
  side effect of two lists that differ.
- **The host key at first use.** A new VM's SSH host key is taken at its first connection and pinned under the VM's
  identity ([§15.9](#159-a-vms-host-key-is-filed-under-its-identity-not-its-address)), in the product's known-hosts
  file and in the fleet's vault, so another computer of the fleet checks it strictly from its first connection
  ([§4.2](lifecycle.md#42-a-vm-made-the-clone-its-record-its-start-and-its-host-key)). Reading the key through the
  guest agent before the first connection was dropped: the privilege it needs is never granted.

## 15.15 A lock for each machine, and nothing refuses a second computer

*Decided by the owner on 2026-11-18, for 3.0; the locks are the kernel's file locks (the trims of 2026-11-19).*

- **A lock for each machine by default.** A run that changes something holds a lock for each machine it changes, so
  runs on different machines go side by side and one machine is changed by one run at a time; `run_lock: fleet` makes
  it one such run for the whole fleet. The locks are the kernel's file locks in the state folder, which the kernel
  frees when the process ends however it ends, with no record of a process ID and no takeover
  ([§4.16](lifecycle.md#416-a-run-one-process-its-job-its-locks-and-its-end)).
- **Nothing refuses a second computer.** A file lock binds one computer. A run writes its job's line in each VM's
  record while it changes it, and `aw status` on any computer shows that run; under `machine_claims: inform`, the
  default, a run of another computer goes on and is said, and under `refuse` it stands back, with `--take-over` to
  clear a line a computer left behind. Proxmox's own digest and task locks hold two writes to one VM apart.

## 15.16 Proxmox VE 9 only

*Decided by the owner on 2026-11-18, for 3.0.*

The engine speaks to Proxmox VE 9 and later alone: a host whose `GET /version` answers an earlier release is refused
before anything else is asked, and `aw init --check` says so. One version's API, privileges and behaviour are what the
one table of privileges and the client are written against
([§16.5](engine/5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges)), and every fact of
[Failure modes](failure-modes.md) was found on VE 9.

## 15.17 What the base leaves to the add-on

*Decided on 2026-11-19, in the trims.*

The base is kept simple on purpose: the owner's rule is that the design is simple unless one of their requirements makes
it complex. So what only a control VM needs is the add-on's: a second account on each VM, a second token, the vault's
export, import and a new kind of key, the template built through the API, approvals by passkey. The base keeps three
hooks for it: the pool's mark carries `fleet=` and `controller=none` from the start, the base refuses a fleet whose mark
names a controller, and every stored format has a number, so an older program refuses a newer one by name.

## 15.18 A clean slate: no migration from 1.x or 2.x

*Decided by the owner on 2026-11-21: "We do not need to focus or include any code for a migration - we can assume
that there are no users of this project, and that the work that we are doing is from a clean slate."*

3.0 starts from a clean slate. It reads nothing 1.x or 2.x left - no vault, inventory, tag, template, role, user,
token or record of theirs - and carries no step that moves one, no `init --migrate`, and no guard that names 2.x's
objects: a host is wiped of the earlier product before 3.0 is used. Pointed by mistake at a host that still holds
them, the engine finds no record of its own and changes nothing: what keeps a host safe is the engine's own names,
removal only by recorded ID, and a VM with no record of this fleet's taken for no VM of its own.
