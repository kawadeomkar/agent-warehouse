# More than one Proxmox host

One fleet can span more than one Proxmox host - a homelab and a NUC, say. Every command runs against one host at a
time: the current one, which `aw host` lists and switches, or the one `--host` names for a single run. A fleet of one
host needs none of this.

## Where each host's settings are

Every host is a folder of the fleet's files, `.aw/fleet/hosts/<name>/`, the first one `aw init` set up included:

```
.aw/
  client.yml                this computer's own: the current host, how it reaches each host and its VMs, its editor
  fleet/
    settings.yml            the fleet's settings, every host's: the VMs' size and user, the GitHub account, the VPN
    vault.age               the one vault: every secret, each host's API token among them, under the host's name
    hosts/
      pve/                  the first host
        host.yml            its fields: its address, the token's user and ID, the account and port root SSH uses
        settings.yml        its own settings: its node, storage, bridge and pool
        proxmox-trust.pem   the certificate its API is checked against, where it keeps one
      nuc/
        host.yml
        settings.yml
```

A host's name is lowercase letters, digits and `-`, at most 31, starting with a letter or a digit, and none of
`current`, `machines`, `localhost`, `check` or a stage of `aw deploy` (`template`, `provision`, `configure`,
`ssh-config`).

**`host.yml`** holds what the host is, and travels with the fleet's folder: `address`, as this computer and every
other one reaches its API (a name its certificate names, or any address once `aw init` has kept the node's own
certificate: [Remote access](remote-access.md#your-proxmox-host-on-your-tailnet-and-no-subnet-router));
`api_port` (8006); the token's `token_user` and `token_id`; `ssh_user` (`root`) and `ssh_port` (22), the account and
port root SSH and the hop to its VMs use; `jump`, another account on the host for the hop, where it is one; and what
`aw init` recorded of the certificate and of what it made on the host. `aw init` writes it. You may change an address,
a port or an account by hand there: any other key is refused by name, and `aw settings` refuses a field of it, naming
the file:

```console
$ aw settings ssh_port --value 2222
error: ssh_port is a field of the host's own host.yml: change it in fleet/hosts/pve/host.yml
```

**The settings** are kept in three places, each setting in one of them, which `aw settings <name>` shows and
`aw settings <name> --value <value>` writes ([Settings](../reference/settings.md)):

- **The fleet's**, `.aw/fleet/settings.yml`: one value for every host - the VMs' size and user, the GitHub account,
  the VPN, `vm_default_name`. `--host` does not change where one is written, and the write says so.
- **Each host's own**, `.aw/fleet/hosts/<name>/settings.yml`, which no other host reads: `proxmox_node`,
  `proxmox_storage`, `proxmox_bridge`, `proxmox_pool`, `proxmox_template_vmid`, `proxmox_template_custom`,
  `proxmox_audit_scope`, and the settings of one network, `vm_ipconfig`, `vm_nameservers` and `vm_searchdomain`.
  `aw settings proxmox_storage --value local-zfs --host nuc` writes the NUC's. The fleet's file may not hold one of
  them: it is refused by name, with its line and where it belongs, so a static address of the homelab's network is
  never given to the NUC's VMs. A host whose file lacks its node, storage or bridge is refused until
  `aw init --host <name>` has passed its checks.
- **This computer's own**, `.aw/client.yml`: the current host; for each host by its name, how this computer
  reaches it and its VMs - `vm_ssh_route`, `claude_ssh_host_domain` and `ssh_identity_file`
  ([Remote access](remote-access.md#your-own-ssh-settings)); and this computer's own settings for every host (the
  editor, the aliases' key and options, `vm_ssh_options`, and one VM's own under `machines`). Another computer with a
  copy of the fleet's folder sets its own. `aw settings vm_ssh_route --value host` writes the current host's, and
  `--host nuc` the NUC's.

Each host's API token is its own, a secret of the one vault kept under the host's name:
`aw vault token --host nuc` changes the NUC's. No host is ever sent another's.

## Setting up another host

```console
$ aw init --host nuc --address 192.0.2.20
```

makes `.aw/fleet/hosts/nuc/` and asks only what is that host's own: its address, where `--address` does not give it,
and its API access, in the same two ways as for the first host - over root SSH on `y`, or the commands
`--print-commands` prints for you to run there - or the secret of a token made already
([Proxmox access](../getting-started/proxmox-access.md)). Nothing of the fleet's is asked again: the GitHub account,
the VPN, the VMs' SSH key and Tailscale's auth key are every host's, and `--github-user` and `--tailscale` are refused
beside `--host`. The host's pool carries the fleet's own mark, as the first host's does. Then its checks settle its
node, storage and bridge, and write them, with its pool (`aw-fleet` unless `--pool` names another), into its own
`settings.yml`, only once every check has passed: until then, a run against it is refused. At a terminal its offer
asks its storage and bridge as the first host's does, where the node lists several; with nobody there its checks say
which, and `aw init --host nuc --storage <storage>` (or `--bridge <bridge>`) gives the one to use.

Its token's secret is typed at the question, or given in a file, `--token-secret-file`: an exported
`AGENT_WAREHOUSE_TOKEN_SECRET`, as [the first deploy](../getting-started/first-deploy.md) may use for the first host,
is refused, since left in the shell it would be the first host's. Scripted, with no terminal, `--address` is needed.
The current host stays as it was: `aw host nuc` makes the new one current, and `aw init` alone works on the current
host, as every command does.

## Switching

```
$ aw host
  HOST  ADDRESS     NODE  FOLDER
  nuc   192.0.2.20  nuc   fleet/hosts/nuc/
▸ pve   192.0.2.10  pve   fleet/hosts/pve/  the current host

aw host <name> switches; --host <name> on a command reaches another host once.
$ aw host nuc
$ aw deploy alpha --host pve
```

The current host is this computer's own, in `client.yml`. With one host and none current, a run reaches that host;
with several and none current, a run that names neither a host nor a VM is refused, since which one is yours to
choose. `aw host <name>` makes a host the current one; it is refused while any run is under way, so a run never ends
on another host than the one it started on. `--host` on `deploy`, `code`, `login`, `destroy` and `status`, and on
`settings`, `vault` and `init`, reaches another host for that command alone. `aw host <name> --remove` deletes a
host's folder after you type its name at the terminal: never the current host's or the fleet's one host's, and never
its VMs, which stay on it with their SSH aliases here. Its token stays in the vault, which the line it prints names.

`aw host --json` is the list for a script or an agent, one JSON document: `format_version` and `kind` (`host_list`)
first, then `current_host`, the current host's name; `hosts`, a row per host with its `name`, `address`, `folder`,
`settings`, `host_kind` (`proxmox`), `current` (whether it is the current host) and `problem`; `problem`, why
the hosts' files cannot be read; and `where`, below. A `problem` is `""` where there is none, at the top as in a row.
Only these can be `null`: `current_host` where there is no current host, a row's `host_kind` for a folder not set
up, and `where` where the list was not asked about a run.

`--for <vm,...>` and `--host <name>` beside `--json` ask which host a run given those names and that `--host` would
reach, as `where`: its `host`, whether the VMs' aliases `routed` it there, the names no alias places (`unplaced`),
what the run would warn of (`notes`), and the `refusal` it would meet before anything starts, said here rather than
refused. It reads the files alone and switches nothing; the run still decides for itself when it starts, so give the
host you mean as `--host` to the run.

## The VMs and their aliases

Each VM's SSH alias records the host it was found on (`# origin: nuc` in the managed SSH config), and a run against
one host prunes, re-points and removes only that host's aliases: a fleet-wide `aw deploy --only ssh-config` against
the homelab leaves the NUC's alone. A VM is never named after one of your hosts, nor given an alias of a name or an
address this computer reaches a host by.

A VM name belongs to one host, so a VM you name is found wherever it is:

| You type | Runs against |
|---|---|
| `aw code alpha`, `aw login alpha`, `aw destroy alpha`, `aw deploy alpha` (it exists) | the host `alpha`'s alias records |
| `aw deploy newvm` (no alias) | the current host |
| `aw deploy --only configure`, `aw login` (no names) | the current host |
| `aw login alpha beta`, on two hosts | refused: one host per run |
| anything with `--host` | that host, even for a name another host's alias records: a warning, and the VM of the name on that host |

A run an alias sends to another host than the current one says so, before anything starts.

The lookup is the managed SSH config on this computer, so it needs no host to answer; with `claude_ssh_config: false`
nothing records where a VM is, and every run is the current host's. `aw deploy newvm`, about to make a VM no alias
records, first asks every other host whether its pool has a VM of that name, and refuses one that does; a host that
does not answer is said, and the run goes on. The default VM, `vm_default_name`, is one name for the whole fleet, so
on a second host give each VM you make a name of its own. Two VMs of one name, made while the aliases were off, still
answer `aw status`, `aw login` and `aw destroy` with `--host`, though at a controller's computers `aw login --host`
reaches Claude's sign-in alone, and GitHub's renewal and Tailscale's web login refuse that name
([The control VM](control-vm.md)); the alias stays with the host that recorded it, and an `aw deploy` or `aw code`
that would point it at the other is refused until one of them has another name.

## Status

```
$ aw status
agent-warehouse  2026-11-11 10:02 · 2 hosts · 4 VMs

▸ pve · pve, Proxmox VE 9.2.21 · 3 VMs
VMS
  ...

nuc · not read
...
```

`aw status` reads every host at once, each in a block of its own under its name, `▸` marking the current one; a host
that does not answer costs only its own block, and fails the run only when it is the current host. Under ATTENTION
each host says, beside its own, an alias recorded for it whose VM it no longer lists - deleted in Proxmox's own page,
say - with `aw deploy --only ssh-config --host <name>`, which prunes it, and a VM name two hosts each have. `--host`
reads one host, and a VM named is read where it is. `--json` keeps every key it has for one host, and adds `hosts`,
a row per host - its `name`, as `aw host --json` names a host's row, `current`, `exit`, `failed` and its own
`report`; the rows of `vms`, `storages`, `capacity` and `attention` are every host's, each with a `host` naming its
host. Each host's read is kept apart, in a
folder of its own under the state folder.

## What hosts do not do

- **A VM stays on the host it was made on.** To move one, `aw destroy` it, which saves what of its Claude Code
  sessions exists only there, then `aw deploy <name> --host <other>`, with its `--repos`, `--cores`, `--memory` and
  `--disk` again: they were kept in its record, on the old host. The sessions saved go on on this computer
  ([Its Claude Code sessions](destroy.md#its-claude-code-sessions)); the new VM starts without them.
- **The fleet's settings are every host's.** `aw init --host` asks for neither the GitHub account nor the VPN again,
  and Tailscale's auth key joins each host's VMs to the same tailnet. Only the settings each host sets for itself, above,
  differ from host to host.
- **Runs on two hosts go on side by side**, each VM under its own lock, wherever it is; a bare `aw deploy`,
  `aw destroy` or `aw code` locks the default VM. Of the deploys, only `--only template`, and `--only configure` or
  `--only ssh-config` naming no VM, hold the fleet's lock, every host's, as `aw init`, `aw install`, a switch or a
  removal of a host and `aw vault --rotate` do: such a run is refused while any other run is under way, and every
  other run while it holds it. `run_lock: fleet` makes every run that changes something take it
  ([One run at a time](runs.md#one-run-at-a-time)).
- **The hosts are separate Proxmox hosts.** The nodes of one Proxmox cluster are one host, `proxmox_node` picking the
  node.

## Where the host is said

With more than one host, every run says which host it is against, where a mistake would hurt:

- the live view's header, which names the host beside the run's title;
- `aw destroy`'s question, which names the host beside the VMs it deletes;
- a run that a VM's alias sends to another host than the current one, before anything starts;
- every line a run prints that tells you what to run - NEXT STEPS, a retry, the session notes' commands, `aw status`'s
  ATTENTION - ends with `--host <name>`, so a line pasted later reaches that VM whichever host is current; at a
  controller's computers, `aw status`'s GitHub and Tailscale sign-in lines, whose jobs take no host, carry none, and a
  VM of a name two hosts hold gets none, its line saying why ([The control VM](control-vm.md));
- through [MCP](agents.md), the `hosts` tool lists the hosts and every run tool takes `host`; no tool changes the
  current host, a deploy that may create a VM on one of several hosts must name one, and `destroy`'s dialog names the
  host, which its code holds.
