# Requirements

| Where | What |
|-------|------|
| Your computer (macOS or Linux) | [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13.4 or later (earlier ones trust a root certificate whose intermediates' keys are compromised), which makes the checkout's own Python environment with a Python it downloads (3.14), or a virtualenv of your own of Python 3.13 or later (`PYTHON=`); `git`; an SSH key at `~/.ssh/id_ed25519.pub`, or another of yours that `aw init` offers or `vm_ssh_public_keys` lists; VS Code with the `code` command on `PATH`, or Zed with `zed` (`zeditor` on some Linux distributions), for `aw code` (optional); and `rsync` for the Claude Code sessions it copies to the VM (macOS has it; Linux may need `apt install rsync`) |
| Proxmox VE 9 | Root SSH access (the base template's build, `aw init`'s offer to set up the API access, and every connection to a VM where the VMs are reached through the host) and the API token, see [Proxmox access](proxmox-access.md) |
| Working on the code (optional) | [just](https://github.com/casey/just) 1.59 or later (from its own releases: `brew install just`, `cargo install just`, or the release archive, checked against its `SHA256SUMS`) for the repository's own tasks, `just lint`, `just test` and `just docs`; Docker Engine for Molecule; Vagrant and VirtualBox for a full VM test |

The project is a checkout of its repository, run by `aw` at the checkout's top: you need no Python of your own, and
no `just`. Its first use makes the checkout's environment with uv ([Your first deploy](first-deploy.md#set-up-the-project)).

Proxmox VE 9 is the only version the engine speaks to: `aw init` refuses an API that answers as an older one, and so
does every run. Proxmox VE 8 reached its end of life in August 2026; upgrade such a host first
([Upgrade from 8 to 9](https://pve.proxmox.com/wiki/Upgrade_from_8_to_9)).

## What this project assumes of your Proxmox host

This project inherits your infrastructure. It creates VMs and reads back the addresses they were
given; it does not manage networking, storage, or address allocation, and it changes nothing on the host
outside the base template it builds, the VMs it creates and the pool that holds them - with one exception, made
once and only if you say so: `aw init` offers to create the pool, the roles, the user and the token the project
uses ([Proxmox access](proxmox-access.md#the-api-token)). A host that already runs
VMs usually has everything it needs; check the first and third rows in particular, since a host can run
VMs with a repository that fails `apt update`, or with static addresses and no DHCP server:

| Assumption | Why |
|---|---|
| `apt` works on the host | `aw deploy --only template` installs `libguestfs-tools` there |
| The host can run VMs | hardware virtualization is on |
| A bridge exists, and something on it hands out DHCP leases | every VM takes its address from DHCP |
| A storage for VM disks, named in `proxmox_storage` | the base template and every clone go there |
| Root SSH, and the API token, whose role reads the guest agent (`VM.GuestAgent.Audit`) | [Proxmox access](proxmox-access.md) |
| VMs may be created, labelled, started and deleted in the fleet's pool | the token's role there |

A freshly installed host needs the ordinary post-install setup first; the
[Proxmox VE documentation](https://pve.proxmox.com/wiki/Main_Page) covers it. The sections below are
the parts of it this project depends on.

## Package repositories

`aw deploy --only template` installs `libguestfs-tools` on the host to bake the QEMU guest agent into the image,
and it refreshes the package lists first. That refresh fails if *any* repository does. A fresh install
enables two enterprise repositories, Proxmox VE's and Ceph's (Ceph's even if you never use Ceph), and
without a subscription both return `401 Unauthorized`, so one left enabled is enough to stop the build.
In *Node → Updates → Repositories*, disable every entry whose URI is on `enterprise.proxmox.com`, and add
the No-Subscription repository so the host keeps getting updates - see
[Package Repositories](https://pve.proxmox.com/wiki/Package_Repositories).

## Networking: a bridge, and a DHCP server with room in it

The installer creates `vmbr0`, bridged to your physical NIC. VMs attached to it sit on your LAN and
get their addresses from whatever already serves it — normally your router. That is the arrangement
this project expects, and it is the Proxmox default. The base template's NIC is attached to `proxmox_bridge`
(`vmbr0` unless set), or to `proxmox_template_bridge` where the fleet sets it, when it is built, and every clone
inherits it - change the setting, and the next `aw deploy` builds the template again on the new one. Before the
template exists, `aw init` lists the node's bridges and never takes `vmbr0` unasked. At a terminal its offer takes
the only one there, and says so, and of several asks which, `vmbr0` first and marked as the default. With nobody there
its checks take `vmbr0` only where it is the one listed, and otherwise stop, saying what the node lists: give it as
`aw init --bridge <name>`, which writes it into the host's settings. Where the fleet sets `proxmox_template_bridge`,
that is the bridge, never asked nor written. Its checks hold the token to `SDN.Use` on it.

Two things are worth checking before you create a fleet, and both live in your router, not in
Proxmox:

- **The DHCP pool has enough free addresses** for the VMs you intend to run. Five VMs need five
  leases.
- **The pool does not overlap the static addresses** you gave the Proxmox node(s) at install time.

On your computer's side, a run works on up to `run_forks` VMs at a time - 20 by default - so a fleet larger than
that is cloned, booted and configured in waves. Raise it with `--set run_forks=30` on the run that names the VMs
(`aw deploy <name>... --set run_forks=30`), for that run alone; the hypervisor is the real limit.

Expect a VM's address to change when you rebuild it. A DHCP reservation in your router pins an
address to a MAC, and that only lasts as long as the VM: Proxmox gives every clone a new random MAC
and this project cannot choose one, so a destroyed and re-provisioned VM is a new MAC and a new
lease. You never need to know the address in advance anyway — `aw status` shows it.

`vm_ipconfig` skips DHCP and assigns an address directly, for example `ip=192.0.2.50/24,gw=192.0.2.1`. It is one
value applied to **every VM a run provisions**, so with more than one VM they would all be given the same address.
Use it only for a single VM, or provision one VM per run and change the value in between.

See [Network Configuration](https://pve.proxmox.com/wiki/Network_Configuration).

## Storage

A default LVM install gives you two: `local` for ISOs and templates, and `local-lvm` for VM disks.
**An install on ZFS has no `local-lvm`** — it has `local-zfs` instead. `aw init` lists the node's storages for
VM disks and never takes the default unasked. At a terminal its offer takes the only one there, and says so, and of
several asks which, `local-lvm` first and marked as the default. With nobody there its checks take `local-lvm` only
where it is the one listed, and otherwise stop, saying what the node lists, `local-zfs` alone among them too: give it
as `aw init --storage local-zfs`, which writes it into the host's settings.

The same setting is how a storage of the project's own is handed to it: an admin who provisions a
dedicated pool for these VMs (on a NAS, say) gives you its id, you give it to `aw init --storage <id>`, and the
access script grants the token's role on it when it makes the token
([Setting it up yourself](proxmox-access.md#setting-it-up-yourself)). The id is the whole
interface. This project only ever names a storage and puts the base template and every clone on it; it
never creates or changes one, needs nothing more on that one path than `Datastore.AllocateSpace` and
`Datastore.Audit`, and needs the `images` content type and nothing else.

See [Storage](https://pve.proxmox.com/wiki/Storage).

## If you have more than one node

Give `aw init` **one** node's address; the API proxies requests to whichever node owns a VM.
`proxmox_node` (default `pve`) decides where VMs are created, and it **must be the node that holds the base
template**. The clone request goes to `proxmox_node`, and Proxmox reads the template's configuration on the node it
is sent to, so a template on any other node fails to clone. Shared storage does not change that: it only matters to
Proxmox's *target node* clone option, which this project does not use.

`aw deploy --only template` builds the template over root SSH on the host at that address, so point it at the node
you create VMs on and have `proxmox_node` name that same node. `aw init` settles `proxmox_node` for you where the
host's settings name none: the one node online, else the one root SSH reaches (`hostname -s`), or the one you choose
from the node's list at a terminal. The fleet's VMs are the members of its pool, read on whichever node each is, so a
VM you later migrate to another node is still found, and every re-run - `aw deploy --only configure`, a repair,
`proxmox_vm_force_update` - addresses the node it is on.

See [Cluster Manager](https://pve.proxmox.com/wiki/Cluster_Manager).
