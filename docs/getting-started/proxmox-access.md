# Proxmox access

The project reaches the host two ways: over SSH as root, for the base template's build and for `aw init`'s offer to
set up the API access, and through the API, with one token kept to the fleet's pool, for everything else. Where your
computer reaches the host but not its VMs' network - the host on your tailnet - every connection to a VM also goes
through the host's sshd ([Reaching your VMs from away](../guides/remote-access.md)).

## Root SSH for the template build

`aw deploy --only template` connects to the host over SSH as root, because building the base template needs `qm`
and the host's image tools. `aw init` uses the same root SSH to offer to make the API access, to read the host's own
certificates, and to find its node's name. Install your key so the SSH steps are not password-prompted:

```bash
ssh-copy-id root@<proxmox-host>
```

`ssh` offers the key it picks itself, from `~/.ssh/config` or its defaults; to name one for a host, set
`ssh_identity_file` for it in `.aw/client.yml`, under `hosts:` and the host's name. Everything after the template
uses the API token instead - but the connections to the VMs, where they are reached through the host
(`vm_ssh_route`).

## The API token

`aw init` makes the token for one host, with the host's administrator's authority: over root SSH on your `y`, or by
a script it prints for the host's root to run. What it makes is one list, in this order, and nothing else:

- the pool, `aw-fleet` unless `--pool` or `proxmox_pool` names another, its comment the fleet's mark
  ([A pool of the project's own](#a-pool-of-the-projects-own));
- the role `AgentWarehouse`, with what the engine calls need and nothing more;
- the role `AgentWarehouseAudit`, `VM.Audit` alone, while `proxmox_audit_scope` is `node`, its default;
- the role `AgentWarehouseClone`, `VM.Audit` and `VM.Clone`, only where `proxmox_template_custom` names a template
  of yours outside the pool ([Your own base image](../guides/base-image.md));
- the user `agent-warehouse@pve`, with no password: it signs in by its token alone;
- the user's grants: `AgentWarehouse` on the pool, on the storage for VM disks, on each bridge the VMs are on and on
  the node; `AgentWarehouseAudit` on `/vms`; `AgentWarehouseClone` on your template alone;
- the token `agent-warehouse@pve!aw`, with privilege separation, its comment the fleet's mark as the pool's;
- the token's grants, the same as the user's: a token with privilege separation holds only what both hold.

So the token changes nothing outside the pool. Every VM `aw deploy` creates, the base template and every golden
template are members of the pool, and what is the fleet's is a member of its pool that carries the engine's record in
its notes, never a name or a tag. `VM.Audit` on `/vms` lets it read, and only read, every VM of the node, so that
`aw status` shows the node's other VMs and a capacity made from all of them. `proxmox_audit_scope: pool` is the
stricter opt-in: no grant on `/vms`, the token's reads of single VMs stay within the pool and your template, and
`aw status` says the other VMs are not read. Under both, `Sys.Audit` on the node, which `aw status` needs for the
node's capacity, also reads the node's report, and that report holds every guest's configuration.

What exists already is left as it is but for the roles: a role of the engine's that lacks a privilege is given it,
and none it holds is taken away. A role that holds more than its own is said with the `pveum role modify` line that
keeps it to its own, and the audit and clone roles, which reach VMs outside the pool, are not granted while they hold
more. A grant of the engine's roles that the settings no longer make - `/vms` after `proxmox_audit_scope` went to
`pool`, a template no longer named, a storage or bridge given before - is left, and said with the `pveum acl delete`
line that removes it. A token of the list's ID made without privilege separation, which would hold every privilege
of its user, is refused with the line that deletes it. Nothing else on the host is touched.

### Letting `aw init` set it up

At a terminal, once the host's address and the token's ID are known and the API's certificate is settled, `aw init`
reaches the host over root SSH and asks the access script, rendered for the host's values and the fleet, what is
there: it reads the node's name, lists the storages and bridges where none is given or set (taking the only one the
node lists, and saying so, or asking which of several, the default first), and runs the script's dry run. Where something is missing it shows each object of the list,
with its privileges and whether it is there, then the commands the script would run, and asks:

```text
Set it up now? y or n
```

No is marked first. On `y` alone the script runs there as root (`/bin/sh -s`, reading itself from standard input,
so no copy is left on the host), and the token's secret goes straight into the vault: it is never on the screen or
on a command line. What it made is recorded in the host's `host.yml`, by ID, as the engine's. This is the one change
`aw init` makes on Proxmox, and it makes it only on that `y`. No, Esc, Enter, a root SSH that does not answer, and a
run with nobody there leave the host as it was, and `aw init` asks for the token's secret instead.

### Setting it up yourself

`aw init --print-commands` prints the access script, rendered for the host's values and the fleet, for the host's
root to run; it never writes the script into the checkout. Pipe it to the host over root SSH: first with
`--dry-run`, which prints each command it would run and runs none, then without it, once:

```bash
aw init --print-commands | ssh root@<proxmox-host> sh -s -- --dry-run          # what it would run
(umask 077; aw init --print-commands | ssh root@<proxmox-host> sh -s > ~/.config/aw-token)   # run it
```

Where neither the command line nor the host's settings name the storage for VM disks or the bridge, the script never
takes a default: on the host it takes the only one the node lists, and says so, and otherwise stops, saying what the
node lists, for `--storage` or `--bridge` to give the one to use (to `aw init --print-commands`, or to the script itself
after `sh -s --`).

The script prints the token's secret last, the one line on its standard output, and everything it says to you on
standard error; the second line keeps the secret in a file only you can read. Give the file to `aw init`
(`aw init --token-secret-file ~/.config/aw-token`, [Your first deploy](first-deploy.md#without-a-terminal-or-scripted)),
or type the secret at `aw init`'s question, then delete the file. A run again makes nothing that is there, and prints
no secret. Where your computer has no root SSH to the host, keep the printed script in a file outside the checkout,
copy it to the host and run it there as root, `sh -s -- --dry-run < <file>`, then `sh -s < <file>`.

The first print writes the fleet's ID into `.aw/fleet/fleet.json`, where there is none, so that every later print and
`aw init` render the same ID, which the script marks the pool and the token with. Give `aw init --print-commands` the
values you would give `aw init`, and give them to both:

| Option | For |
|---|---|
| `--storage <id>` | The storage for VM disks, where none is set and the node lists several (with one, the script takes it); to `aw init` too where that one is not `local-lvm`, as `local-zfs` on an install on ZFS |
| `--bridge <name>` | The bridge the VMs are on, where none is set and the node lists several (with one, the script takes it); to `aw init` too where that one is not `vmbr0` |
| `--pool <name>` | Another pool than `aw-fleet`: made where missing, or one of yours ([A pool of the project's own](#a-pool-of-the-projects-own)) |
| `--token-user <user@realm>`, `--token-id <name>` | Another user or token name than `agent-warehouse@pve` and `aw`, never `root@pam` |
| `--set proxmox_node=<node>` | The node, when the host is not named `pve` (`hostname -s` on the host): the script grants on that node and lists its storages and bridges |

The script itself takes a few options of its own, after `sh -s --`:

| Option | For |
|---|---|
| `--dry-run` | Print the commands it would run, each token ID quoted, and run none. The token's own line asks for JSON, whose `value` is the secret Proxmox shows once |
| `--list` | Print the node's storages for VM disks and its bridges |
| `--audit-scope node` or `pool` | Make the access for that `proxmox_audit_scope` in place of the host's |
| `--no-token` | Make everything but the token, and change nothing where the token is not there |

Then `aw init` with the token's secret records in `host.yml` what you made by hand, by ID, as the administrator's:
the pool, the user and the token, each only where its name is the engine's own default, never one you named, which
may be an object of yours.

### A pool of the project's own

Every fleet has a pool of its own on each host: `aw-fleet` by default, or the name `--pool` or `proxmox_pool` gives
before the first `aw init`. Its comment carries the fleet's mark, `agent-warehouse fleet=<its ID> controller=none`,
which says whose it is: `aw init` and every run read it, and refuse a pool another fleet marked, or one marked for a
control VM. `aw deploy` makes each VM it creates a member as it clones it, builds the base template into the pool,
and clones a golden template's build VM into it, so the golden is one too.

A pool of yours that carries no mark is taken only where you name it: `--pool <name>` (or `proxmox_pool`), and then
`aw init`'s question shows its comment and its members, and its `y` adds the mark at the end of the comment, keeping
the rest; by hand, the script's run with `--pool <name> --take-unmarked`. Where `aw init` finds a pool that carries a
mark and this computer holds no secret of its token, as on a second computer of the fleet, it asks whether to take
the fleet over (the token's secret made again, every other copy of it then failing) or to use another pool, and does
neither unasked.

A template of your own (`proxmox_template_custom`, [Your own base image](../guides/base-image.md)) outside the pool
is cloned through the clone role on its own path, and never changed.

### Sharing the host

Two fleets on one host - two people, or two checkouts of one person - share the user `agent-warehouse@pve` and never
a token: each has a pool and a token of its own, its token holding the role on its own pool alone, so each fleet's
runs change only its own VMs. Give the second fleet its own pool and token ID (`--pool`, `--token-id`): `aw init`
refuses a token whose comment carries another fleet's mark, naming `--token-id`. What they still share:

- under `proxmox_audit_scope: node`, each token reads every VM of the node, the other fleet's among them;
- `Sys.Audit` on the node reads every guest's configuration, under either scope;
- the roles are one for every user and token they are granted to: a privilege one person's `aw init` adds to
  `AgentWarehouse`, as a newer version needs, on their `y`, is every holder's, on every path it is granted on.

Anyone with root on the host, or an administrator's token, can do anything to any pool: share a host only with
people you would trust with your VMs
([SECURITY.md's known trade-offs](https://github.com/kawadeomkar/agent-warehouse/blob/main/SECURITY.md#known-trade-offs-not-vulnerabilities)).

### The guest agent's privilege

`VM.GuestAgent.Audit` is what lets the token read the address DHCP gave the VM; without it a VM is created but
cannot report where it is, and the API answers every address query with 403. The engine's role holds it. Do not
substitute `VM.GuestAgent.Unrestricted`: it also works, but lets the token run arbitrary commands inside the VM.

### User Tag Access

The engine gives each VM it makes one label in Proxmox's list, the tag `vm_label` names (`agent-warehouse` by
default), and a golden template's build VM the tag `<label>-build`, so that you see the product's VMs there. Nothing
is decided from them. One datacenter setting can refuse them: if **Datacenter → Options → User Tag Access** (a
separate option from Tag Style) is `list` or `existing` rather than the default `free`, a token that is not root's
cannot apply a tag outside the list, and a run that creates a VM fails when it writes the label. So, before the
first `aw deploy`, either leave the setting at `free`, or add `agent-warehouse` and `agent-warehouse-build` (or your
`vm_label`'s two) to the allowed list. A VM whose label was refused is finished by the next `aw deploy` once the tag
is allowed, but that run writes no label: the VM carries none until you add it in its *Tags* in Proxmox.

### What `aw init` checks

Once it has written, at a terminal or with nobody there, `aw init` checks, read-only, what a first `aw deploy` needs
of the host, one line a check, `ok`, `!!`, `--` or `note`, with the fix after a colon:

- the API answers, is Proxmox VE 9 or later, and takes the token;
- the pool is there and its mark names this fleet;
- the node, the one online, or the one root SSH reaches;
- the base template, against what its settings would build;
- the storage and, before the template is built, the bridge, as the node lists them, the default taken where none
  is set only when it is the one listed; where the fleet sets `proxmox_template_bridge`, the bridge is that one, and
  nothing is written for it;
- the token's privileges on the pool, the storage, each bridge and the node, each missing one named with its path,
  but never on a default the line above did not take; under `proxmox_audit_scope: node`, `VM.Audit` on `/vms` (a `--`
  line where it is not held), and a `!!` line where the token holds more there, which would let it change every VM of
  the node;
- a template of yours, against its clone grant;
- root SSH, while the template is missing or is to be built again;
- the route to the VMs, and the host's login where it goes through the host;
- that the VMs get an SSH key.

`aw init` exits 1 when it said a `!!` line: fix what it names and run it again. `aw init --check` runs the same
checks again and writes nothing.

Before any of it, before anything that carries the token leaves your computer, it works out the certificate that
makes the API's verify ([Trusting the Proxmox certificate](#trusting-the-proxmox-certificate)).

## The VMs on a network of their own

By default the VMs share the host's bridge (`proxmox_bridge`, `vmbr0`), the network the host's own address
and your other machines are usually on, and each runs an agent with passwordless sudo. A VM there can answer
for another machine's address, and reach whatever that network reaches. Two things narrow it:

- **The host's certificate is checked** ([below](#trusting-the-proxmox-certificate)): a VM that answers for the
  host's address fails the handshake, and the API token is never sent to it.
- **A bridge or VLAN of the VMs' own**, which cannot reach the host's management address or the machines you
  care about: it is made on the host, as your network's design, and `proxmox_bridge` names it before the
  template is built, since every clone takes the template's network device. Your computer still needs to
  reach the VMs over SSH, and the VMs the internet for their packages. Naming it changes only what is made
  from then on: the next `aw deploy` builds the template again on it, and a VM made before stays on the old
  bridge until it is destroyed and made again. The token needs its role on the new bridge as on the old, for
  `SDN.Use`, or Proxmox refuses a network device on it: the next `aw init` at a terminal offers the grant, or the
  printed script makes it.

Proxmox's own firewall does not do it per VM by itself: a VM's firewall (`firewall=1` on its network device)
acts only while the datacenter's firewall is on, a host setting this project never changes; its IP filter drops
a DHCP VM's traffic until the VM's address is in an IP set, the address the VM itself reports; and nothing on
the network device stops a VM answering ARP for another address. Where you run Proxmox's firewall, its MAC
filter (`macfilter`, on with it by default) keeps a VM from sending as another network device, which is worth
having; the rest is the network's design.

## Trusting the Proxmox certificate

Proxmox ships a certificate of its own CA, which nothing on your computer trusts. The token goes only on a connection
whose certificate verified against what the host keeps, so before `aw init` sends the host anything that carries a
credential, it works out what that is, with requests that carry none:

1. What checking uses now: the host's own anchor where it keeps one, else this computer's certificates (certifi's
   list, and the file `tls_ca_file` names, a company's root, say). Where that verifies - a certificate from a public
   CA, Proxmox's ACME support or Let's Encrypt - nothing is kept, and a renewal by that CA verifies still.
2. Otherwise the host's own certificate files, read over root SSH: Proxmox's CA, `/etc/pve/pve-root-ca.pem`, where
   what the host presents chains to it with its name checked, so that the CA's renewals verify; else the node's own
   certificate (`/etc/pve/local/pveproxy-ssl.pem` where you installed one, else `/etc/pve/local/pve-ssl.pem`),
   without its chain, its SHA-256 fingerprint recorded with it. Root SSH vouches for either, so no `--certificate` is
   needed; one given is held to it: where the CA is kept, the CA's fingerprint or the node's own certificate's that
   it presents, which chains to it, both match.
3. Where what the address presents is none of the host's own, or nothing, as root SSH read them: a refusal, and
   nothing that carries the token is sent, since something else answers at that address.
4. Where root SSH does not answer, nothing on the host vouches for what the address presents: `aw init` shows its
   SHA-256 fingerprint and asks whether to trust it, no being the safe answer, or keeps it only for
   `aw init --certificate <fingerprint>`, its fingerprint the one given. Compare it with the one the host prints,
   `openssl x509 -noout -fingerprint -sha256 -in /etc/pve/local/pve-ssl.pem`, before you say yes.

What it keeps is the host's anchor, `.aw/fleet/hosts/<host>/proxmox-trust.pem`, with its kind and fingerprint in the
host's `host.yml`, and every run is checked against it. It is tried rather than assumed because no one file works
everywhere: Python 3.13 and later check certificates strictly, and refuse Proxmox's CA as an anchor where it has no
`keyUsage`, as every Proxmox VE 9 host's made before pve-cluster 9.1.2 and not issued again by 9.1.8 has none; the
node's own certificate is then the anchor.

**When the certificate changes.** Proxmox renews the node's certificate within two years, and a reinstalled host has
a new CA. A run then fails, saying the host presents a certificate that does not verify. Run `aw init`: it reads the
host's certificates again, and shows the one kept and the one that verifies now, each by its SHA-256 fingerprint; it
puts the new one in place on a `y`, or for `aw init --certificate <the new fingerprint>` - for a new CA, its own or
the node's certificate it presents and verifies - and otherwise keeps the old one and sends no token. A certificate that stopped verifying is also what someone answering in the host's place
presents, so compare the fingerprint with what the host prints before you say yes. Nothing ever retries without
checking, and nothing turns checking off.
