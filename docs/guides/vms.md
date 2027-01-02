# VMs and fleets

## Naming and multiple VMs

The names after a command are the names the VMs get in Proxmox, and what you see in the Proxmox UI. Give
several to build a fleet in one run:

```bash
aw deploy alpha beta gamma
aw deploy alpha --only configure   # later, just one of them
aw destroy beta
```

`deploy`, `login`, `status` and `destroy` take any number of names, `code` exactly one; comma-separated in
one word (`alpha,beta`) is the same. A name is 1-63 letters, digits, dots and hyphens, starting and ending with a
letter or a digit, as a host name is. Proxmox refuses an underscore in a name, so one is taken as a hyphen, with a
warning: `aw deploy my_vm` makes `my-vm`, and `aw code my_vm` opens it. A word holding anything but letters,
digits and `. _ - ,`, or not starting with a letter or a digit, is refused before anything runs. `deploy` also asks
about a name that is one of its stages, as in `aw deploy configure`, which could mean the stage or a VM
to create: it runs whichever you say, and without a terminal to ask at runs nothing. A stage
is given as `--only configure`, and beside `--only` or `--check` such a word is a VM's name
(`aw deploy --only provision configure` creates a VM named `configure`). Options go after the command's name, before
or after the names.

A VM's name is also its SSH alias on this machine ([where the alias lives](vscode.md#where-the-alias-lives)), in a file ssh reads
ahead of your own config, so `deploy` and `code` refuse a name ssh would take for another host: one it reads as an
address (`192.0.2.10`, and a bare number such as `42` or `0xbeef`), or a name this machine reaches a host of the fleet
by. A name with a dot, `alpha.lab`, is fine when you give it; a VM of such a name gets no alias from a run that does
not name it.

Given, the names narrow every command to those VMs. Left out, what it means depends on what the
command does - what creates or deletes VMs acts on the default one, and what reads them or applies the
configuration again reaches them all:

| Command | Without names |
|--------|-------------------|
| `aw deploy`, `aw deploy --only provision`, `aw destroy` | `agent-warehouse-default` (the setting `vm_default_name`) |
| `aw deploy --only configure`, `--check` and `--only ssh-config` (and `--tags` with them), `aw login`, `aw status` | every VM of the fleet |
| `aw deploy --only template` | no VM: it builds the template, and refuses names |
| `aw code` | refused: it opens one VM, so it needs one name; `--project` optionally narrows it to one project |

So a bare `aw deploy` creates and configures `agent-warehouse-default` and leaves any other VMs
alone, while a bare `aw deploy --only configure` re-applies the configuration to all of them.

`aw deploy <name> --project <repo>` ends at a window on that one project folder of the VM, as `aw code <name>
--project <repo>` does, rather than on the whole projects directory. One VM only, or none for the default one, since a
deploy for several opens no window; and not beside `--only`, `--check` or `--tags`, which open none either, nor where
`deploy_code` is false. The lines a deploy says when its window could not open keep `--project`.

### Which VMs are the fleet's

The fleet's VMs are the members of its pool in Proxmox that carry its record: one block in the VM's notes, which
`deploy` writes when it clones the VM and keeps up to date as it goes on. The record names the VM's SMBIOS UUID, which
Proxmox holds and the VM cannot change, its stage (a first deploy that did not finish is resumed from it), and what
was chosen for it: its size and its own list of repositories, below. It reads, in the VM's Notes:

```text
agent-warehouse record (format 1)
kind: vm
uuid: 5b0c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c3
stage: unfinished
repositories: my-app,my-lib
end of agent-warehouse record
```

The rest of the notes are yours, and kept as they are. A VM outside the pool is never changed, nor a member with no
record ([Tearing down](destroy.md) says how one is deleted), nor one whose record names another VM's UUID, as a clone
made by hand from one of the fleet's carries. Each VM also carries one Proxmox tag, `vm_label`
(`agent-warehouse` by default), so that you see the product's VMs in Proxmox's list; nothing is decided from it.

### From a project's own folder

`aw` can be run from any folder: put the checkout's `aw` on your `PATH` once, as `aw install` says,

```bash
mkdir -p ~/.local/bin && ln -s ~/agent-warehouse/aw ~/.local/bin/aw
cd ~/code/my-app && aw deploy app --project my-app
```

The fleet is the checkout's own wherever you start it. There, the virtualenv `python3` is on `PATH` is that project's,
not this one's, so it is never taken: the run uses `PYTHON` when it is set, and otherwise this checkout's own
environment, which `aw install` makes.

You never assign a VMID or an IP address. Proxmox picks the next free VMID; the DHCP server that
already serves your network assigns the address, exactly as it would for a laptop; and the QEMU
guest agent - baked into the template by `aw deploy --only template` - reports that address back so the run can
reach the VM and print it for you. The only address you ever type is your Proxmox host's.

## Size

Every VM is made the size the settings say - `vm_cores`, `vm_memory_mb` and `vm_disk_size`, 2 cores, 4 GiB and 32
GiB unless you change them (`aw settings vm_cores --value 4`) - or the size you give it when it is created:

```bash
aw deploy big --cores 8 --memory 16G --disk 128G
```

`--memory` is MiB, or takes `M` or `G`; `--disk` takes `G` or `T`. Each sizes every VM that run creates, and
only one it creates: `aw deploy` and `aw deploy --only provision` take them, and a stage that creates nothing
refuses them. A VM made that way has the size it was given written into its record once it is provisioned (started, its address
read), and its size is its own from then on: `aw status` does not call it a difference from your settings, and a repair keeps it - each part
of it the repair does not give. A run that stopped before the VM was provisioned - a disk Proxmox refused, a start
the node had no memory for, Ctrl-C - recorded no size of its own: run `aw deploy` for it again with its size, or without one for your
settings' cores and memory (a disk already grown stays as it is).

A VM that exists is not resized by a run that has nothing to repair on it. Given a size it does not have, the run
refuses it, before anything about it changes, and goes on with the others; given the size it has, or none, it is left
as it is. A repair - `proxmox_vm_force_update`, or a VM whose cloud-init user was taken out, which the run repairs
unasked - sends the cores and memory the run gives it, and your settings' for the rest only where the VM was created
with no size of its own: one made with any part of a size of its own keeps every part the run does not give. It never
changes the disk. To resize one otherwise, change it in Proxmox (the VM's Hardware, then a restart), or destroy it
and deploy it again.

A size larger than the node it is created on - more cores than the node has CPU threads, or more memory than it
has, by the size you give or your settings' - is refused before anything is created, naming the VM's size and the
node's, and the run goes on with the others. So is that size given to a VM whose create a run finishes, and the
cores or memory a repair sends; a VM a run sends no size is never held to its node, nor is its node read.
`aw deploy --check` says each such refusal too. The disk is not compared. Whether the node has that much free
beside the VMs it runs is yours to weigh: `aw status --only capacity` says each node's threads and memory, how much
is in use and free, and what its VMs and containers hold. Where the node's threads and memory cannot be read, the run
says so and creates the VM all the same.

## Repositories

Every VM clones the same repositories by default: the `github_projects` setting, or all of yours while it is empty
([Choosing repositories](github.md#choosing-repositories)). One VM can have a list of its own instead:

```sh
aw deploy app --repos my-app,my-lib
```

`--repos` names repositories of `github_username`, comma-separated. `aw deploy` and `aw deploy --only provision`
take it, and a stage that does not provision refuses it. The list is kept in the VM's record in Proxmox, its line
`repositories: my-app,my-lib`, where the VM cannot change it, so every later run of that VM clones that list and not
the setting's: `--only configure`, `aw login`, a repair.

- **Another `--repos` adds to the list**, and the run clones what is new. The same names again change nothing.
- **Nothing removes a checkout.** To stop a repository being cloned again, take its name off the record's
  `repositories:` line in the VM's Notes in Proxmox; delete the whole line to have the VM follow `github_projects`
  again. Leave the rest of the record as it is: a record the engine cannot read is refused, and never rewritten.
- **A VM without a list follows the setting,** and is refused `--repos`, since a list would quietly stop it getting
  your new repositories. Add the repository to `github_projects` instead, or destroy the VM and deploy it again with
  `--repos`.
- **A name GitHub does not list** is named in the run and in NEXT STEPS, and the run goes on. A private repository is
  listed only once `gh` is signed in on the VM, which `aw deploy` does before it clones again.
- **Only your account's repositories.** A name is compared with what GitHub lists for `github_username`, so another
  owner's cannot be on a list. A fork or an archived repository you name is cloned; `github_projects_exclude` still wins.

It narrows what is cloned, not what the VM can reach: `gh` on the VM holds the same login as on any other.

## Memory

Proxmox counts a VM's memory as used unless the VM reports it free, so the disk cache Linux keeps in idle
memory reads as used: a VM just deployed shows close to its whole allocation in the Proxmox UI while its
programs use about half a gigabyte. The cache gives way the moment a program needs the memory.

What the host can take back depends on the VM's minimum memory. By default a VM keeps all of
`vm_memory_mb`. With `vm_memory_min_mb` below it, Proxmox's ballooning takes the difference
back - the VM's cache first - once the host's memory use passes its ballooning target, 80% unless whoever
runs the host changed it, and gives it back as that use falls. The target is a setting of the host, which
this project never changes. Keep the minimum above what the VM runs at its busiest: past it, a VM with no
swap has programs killed. Like the rest of a VM's hardware, it is applied when the VM is created
([Re-running](#re-running)); with `--memory`, the minimum is `vm_memory_min_mb` where it is below the VM's memory,
else all of it.

Each VM also has less to hold. Its template is built from Ubuntu's minimal cloud image, or [your own](base-image.md), `common` masks the
services a headless VM has no use for (`common_masked_units`: fwupd, multipathd, ModemManager, udisks2,
and snapd while no snap is installed), and apt deletes each package it downloads once it is installed
(`common_apt_keep_downloads`).

## What aw status shows

`aw status` reads every VM of the fleet, or the ones you name, and changes nothing: not the
VMs, not Proxmox, not this machine. At a terminal the whole report is on screen within a second and fills
in as each value is read; piped, only the finished report appears.

- **VMS** - each VM with its uptime, vCPUs, CPU now and over the last 24 hours (since it was made: a VMID
  used again keeps the old VM's history in Proxmox, which is left out), memory in use (as the VM counts
  it where it was read over SSH; Proxmox's own figure counts the disk cache as used, so without SSH it
  reads higher), with the minimum the host may take it down to (`vm_memory_min_mb`), its root disk as the
  guest agent reports it, and when it was made - its disk's age, since a clone keeps the template's
  creation time; the other VMs on the cluster as one line of totals, never by name.
- **STORAGE** - the storage your VMs' disks are on, how full it is and this project's share of it, and
  the template and when it was built, or that the next `aw deploy` rebuilds it: it differs from what its
  settings would build, each difference said under ATTENTION.
- **CAPACITY** - each node's CPU threads, how busy it is, and its memory in use and free; then what the VMs on it
  hold, every VM's and not only this project's: the running ones' vCPUs and memory, and what the stopped ones would
  take started. What a new VM's size is weighed against ([Size](#size)). With `proxmox_audit_scope: pool`, the token
  reads no VM outside the pool, and status says the others are not read. A node whose figures the token cannot read
  is said with how it comes to: on a host of one node, `aw init` at a terminal offers to grant it; in a cluster, the
  two `pveum` commands to run as root that give the engine's role `Sys.Audit` and grant it on that node to the
  token's user and to the token. A command too long for the report's width goes on over lines that end in ` \`,
  which paste as the one command; `--json` gives each whole.
- **ACCESS** - each VM's LAN address, whether it has its SSH alias, and its tailnet name and address, then the
  `aw code` line, named for the editor you set (`editor`).
- **SIGN-INS** - Claude Code's version and whether it is signed in, Remote Control, gh's GitHub account (or that
  GitHub refused its token, or that gh could not check it), and Tailscale.
- **SYSTEM** - the OS, the kernel running and a newer one waiting for a reboot, the load, and the
  upgrades waiting, security ones counted.
- **WORK** - in the projects directory (`vm_projects_dir`, else `~/projects`), how many checkouts and
  extra worktrees, and what of each is on no remote or not committed - commits on branches no remote has,
  commits on a detached HEAD, stashes, changes in a worktree - as of each checkout's last fetch, with the
  claude processes and every editor's windows open. It is shown, never counted: a branch kept local is often on
  purpose. A VM with a [list of its own](#repositories) shows the list here, and what on it has no checkout yet.
- **ATTENTION** - what needs you, most pressing first, each with the command that deals with it: what
  could not be read (Proxmox did not answer or refused the token, a name that matches no VM, a node that
  is down, a running VM whose agent gives no address, a VM that did not answer SSH or whose host key this
  machine does not hold), then problems (two VMs of one name, a disk 90% full, Remote Control down,
  `tailscaled` not running), then things to do (settings that differ from the VM, a change
  in Proxmox waiting for a restart, a first deploy that did not finish, a missing alias, a disk 80% full,
  a reboot waiting, security upgrades, a sign-in to make - in the words `aw login` uses - and a member of the pool with
  no record of the fleet's, with the line that deletes it).

A VM's name too long for its column is cut to fit, and ends in "…".

It reads each VM over one SSH connection, as the VM user and, for what only root may read, through its sudo, with the
host key filed for it at its first boot, under its identity, in `~/.ssh/agent-warehouse.known_hosts`. Status never
takes or replaces a key. It never runs `claude` there, so a stored login shows as signed in, without its plan.

It exits 0 when nothing is wrong (things to do included), 1 for a problem, 2 when something could not be
read, 3 when the read itself failed, and 130 when you stopped it. `--only` takes `vms`, `storage`, `capacity`,
`access`, `sign-ins`, `system` and `work`, comma-separated; `vms`, `storage` and `capacity` ask Proxmox alone and never
connect to a VM, the quick form for a scheduled check. `--json` prints the report as JSON, with the same values the
text shows, for a script.

## Re-running

Every run converges: `aw deploy --only configure` can be re-run at any time to pick up setting changes, and
`aw deploy --check` shows what a run would change without touching the VM. Existing checkouts are never pulled
unless `github_projects_update_existing: true`. Hardware and cloud-init settings are applied when the VM is
created; to apply them again, repair the VMs for one run with `--set proxmox_vm_force_update=true`, a value no file
keeps. That re-applies the settings to every VM the run covers, keeps each one's size as it was created, and starts
each one, shut down or not - so narrow it with names (`aw deploy alpha --set proxmox_vm_force_update=true`). A repair
keeps the SSH host keys of a VM whose first deploy finished: the system play, which a whole configure runs, has
cloud-init keep them over a later cloud-init instance (`ssh_deletekeys: false`), so a new one its changed settings start makes no new keys. Only a VM
that never finished its first deploy may come back from a repair with new keys, which the product then refuses
([What the VM trusts](what-the-vm-trusts.md)).

Otherwise a VM you have shut down stays shut down when you re-run `aw deploy` or `aw deploy --only provision`: it is
reported as stopped and left, and the other VMs carry on. Start it in the Proxmox UI first, or give `--start` to have
the run start it (`aw deploy alpha --start`). Two things are deliberately not reconciled on every run: `apt upgrade`
(new distro packages show up as changes) and the Claude Code binary, which updates itself on the `stable`/`latest`
channels.

## Re-running one part of it

`aw deploy` runs each of its stages on its own with `--only`: `template`, `provision`, `configure` or
`ssh-config` (the SSH aliases alone), and `--check` is a dry run of configure (the system layer with `--check --diff`,
and each later step's difference where it can read one). The ones that create nothing - `configure`, `--check` and
`ssh-config` - never prompt and, without a name, reach every VM.

`--tags` narrows configuration to one role, or several comma-separated, which is much faster than the
whole thing when you have changed a single setting. The tags are `common`, `vscode_server`, `dev_tools`,
`claude_code`, `github_projects` and `tailscale`, and anything else is refused. Beside VM
names `--tags` means `--only configure`, and `--check` takes it too; without names it is refused, since a
bare `aw deploy` means the default VM and configuration without names means every VM, so the fleet
takes `--only configure` said out loud. The other stages carry no tags, so `--only template` or
`--only provision` with `--tags` is refused rather than run doing nothing.

```bash
aw deploy alpha --tags claude_code                  # one role, on alpha
aw deploy --only configure --tags claude_code       # the same role, on every VM
aw deploy --check --tags tailscale                  # what that role would change, on every VM
```

Pushing an API key to a VM that was built without one is the common case: see
[An API key instead of a claude.ai login](remote-control.md#an-api-key-instead-of-a-claudeai-login).

## Several runs at once

A run that changes a VM holds that VM's lock while it runs, so two deploys of different VMs go side by side, in two
terminals, and a second run on a VM another run is changing is refused at once, naming the run that holds it and the
`aw cancel` line that stops it. Nothing waits for a lock. A run that names no VM - `aw deploy --only template` - holds
the whole fleet, and is refused while any other run that changes something is under way. `--check`, a bare
`aw login` and `aw status` change nothing and take no lock. `run_lock: fleet` makes the stricter choice: one changing
run at a time, whatever it names.

```bash
aw deploy alpha                     # in one terminal
aw deploy beta --only configure     # in another, side by side
```

`deploy`, `code`, `login`, `destroy` and `init` each take three more options (`aw install` takes `--detach` alone):

- **`--detach`** starts the run in a session of its own and says its job's ID once it is under way, with the
  `aw logs <job> --follow` and `aw cancel <job>` lines; the run goes on after the terminal closes, for at most
  `run_detached_limit` minutes (120). On Linux, where logind ends a session's processes when the session ends, it says
  so: the run then ends when you log out.
- **`--set <name>=<value>`** gives one setting a value for this run alone, held to its type as
  `aw settings <name> --value` holds it, once for each setting and never a secret:
  `aw deploy alpha --set run_forks=4`. A deploy is the exception for the
  [switch-off list](agents.md#a-vm-with-nothing-of-yours-on-it): a person's deploy keeps one of it given `false` on the
  VM for its later runs, and given `true` turns it back on, and with no control VM keeps `vpn=none` on a VM it creates
  until given `vpn=tailscale`; an agent's gives only those off, kept only on a VM an agent made, and `vpn=none` only
  for a VM it creates.
- **`-v`**, up to `-vvvvv`, says more of what the system layer does on each machine, its stream in place of the run
  drawn live.

[During a run](runs.md) says what a run keeps and how to follow one.

## See also

- Settings: [VMs](../reference/settings.md#proxmox_vm) and [the template](../reference/settings.md#proxmox_template)
- How it works: the identity model in [§3](../architecture/README.md#3-the-identity-model); the record, the pool and each verb's run in
  [§16.4](../architecture/engine/4-engine.md#164-engine--the-workflows-one-module-a-verb), the locks and a detached run
  in [§16.8](../architecture/engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)
