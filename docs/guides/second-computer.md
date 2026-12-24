# A second computer, and the backup

The fleet is its folder. A second computer drives the same fleet once it holds a copy of that folder and, apart from
it, the vault's key: nothing else is needed, and nothing on Proxmox or on a VM has to be told of it. A run's line
on a VM's record names the computer it came from, to say whose run it is (below). The same two things,
kept somewhere safe, are the backup, and a computer set up again from them is the fleet's again.

## What travels and what stays

[Your first deploy](../getting-started/first-deploy.md#the-fleets-files-and-where-they-are) lists each file of
`.aw/`, at the checkout's top. Of them:

| What | Travels | Why |
|---|---|---|
| `.aw/fleet/` | Yes: copy it whole | The fleet: each host's folder (its address, token ID, settings and the certificate its API is checked against), the fleet's settings, the vault and `fleet.json`, the fleet's ID that the pool's mark carries |
| `.aw/vault-key` | Yes, apart from the folder | The key that opens the vault. Never put it in `fleet/`, which you copy and may publish; no cleanup removes it |
| `.aw/client.yml` | No | This computer's own settings: the current host, the editor, the SSH options and route it reaches the VMs by, where the vault's key comes from |
| `.aw/state/` | No | This computer's runs, logs, locks and status cache, and its own ID, which every run's line on a VM names |

The vault holds every secret of the fleet and each VM's and adopted machine's SSH host key, so a second computer
checks a VM the first one made strictly from its first connection, with nothing taken at first use. Copy `state/` and the two computers share
one ID, and each reads the other's runs as its own: leave it, and the second makes its own at its first run.

For an installed program the folder is `~/.config/agent-warehouse/fleet/` and the key
`~/.local/share/agent-warehouse/vault-key`, in its data folder; everything else on this page is the same.

## Setting one up

**On the second computer.** Clone the repository as for your first deploy
([Requirements](../getting-started/requirements.md)), and print the public half of the SSH key it will reach the VMs
with:

```bash
cat ~/.ssh/id_ed25519.pub
```

**On the first.** Add that line to the keys the VMs accept, and put it on them. `--value` sets the whole list, so
give it every key the VMs should take, comma-separated; `aw settings vm_ssh_public_keys` shows the list as it is:

```bash
aw settings vm_ssh_public_keys
aw settings vm_ssh_public_keys --value "<the first computer's line>,<the second computer's line>"
aw deploy --only configure
```

The configure adds the new key to the account of every running VM, and leaves every key already there. A stopped VM
takes it at the next configure that reaches it. Proxmox's own copy of the list, its cloud-init SSH keys, is not
touched, since a changed copy makes the VM's next start a new cloud-init instance: a VM made from now on gets both keys
there, and `aw status` says of each VM made before that its cloud-init SSH keys differ from the settings, with the
repair that writes them ([Re-running](vms.md#re-running)). The key works without it. A configure that names nothing
reaches the VMs alone: put the key on each adopted machine by naming it, `aw deploy pi --only configure`.

**Copy the folder, then the key.** After that configure, so that the copy holds the new list. Any way that keeps them
private serves: over SSH, run in the second computer's checkout,

```bash
mkdir -m 700 .aw
rsync -a <first-computer>:<its checkout>/.aw/fleet/ .aw/fleet/
scp -p <first-computer>:<its checkout>/.aw/vault-key .aw/vault-key
chmod 600 .aw/vault-key
```

The key file must be the second computer's alone to read: a run refuses one that other accounts may read, saying
`chmod 600` and the file. Where the first computer keeps the key in its keychain
([Keeping the vault's key in your keychain](../getting-started/first-deploy.md#keeping-the-vaults-key-in-your-keychain)),
copy the one line its command prints into the second's key file, or into the second's keychain with
`vault_key_command` set in its own `.aw/client.yml`.

**On the second computer, then:**

```bash
aw vault --list                # opens the vault: the key is the right one
aw host                        # the fleet's hosts; with more than one, aw host <name> makes one current here
aw deploy --only ssh-config    # each VM's SSH alias, and its host key from the vault
```

The ssh-config run reads the fleet's VMs from Proxmox, files each one's host key from the vault into this computer's
`~/.ssh/agent-warehouse.known_hosts` under the VM's identity, and writes the aliases; `ssh alpha`, `aw code alpha`
and every run from here are then held to that key. With `claude_ssh_config: false` this computer keeps no aliases,
and the ssh-config run ends there with nothing filed: `aw deploy --only configure` files the keys instead.

Set what is this computer's own again, where it differs from the defaults (`aw settings` lists every setting and
where it was set): the editor, the SSH options, the route.
[Proxmox access](../getting-started/proxmox-access.md) uses root SSH to the host for the base template and for
`aw init`'s offer to set the access up; where this computer will do either, give root there its key too. Where the
VMs are reached through the host (`vm_ssh_route`, and [Reaching your VMs from away](remote-access.md)), every
connection to a VM logs in to the host first, as the account `host.yml`'s `jump` names, else as its `ssh_user`: put
this computer's key in that account's file too, or its runs and aliases stop at the host.

## Adopted machines

[Machines of your own](machines.md) travel with the folder: `machines.yml` is in it, and a machine's adoption marker
names the fleet, not a computer, so the second computer runs each one as the first does, with no adoption question.
The folder holds no known-hosts file; the vault keeps each adopted machine's SSH host key instead. The ssh-config run
above files each one here from the vault, under the machine's identity, and writes its alias, and a deploy or
`aw code` of the machine does the same before it connects: nothing is asked.

Only where the vault holds no key of a machine, as in a copy of the folder made before the machine was adopted, does
its first `aw deploy pi` at a terminal show the host key's fingerprint, as an adoption does, and file it on your `y`,
asking nothing else of it; with no terminal the run refuses it and files nothing. A machine that answers with a key
other than the one kept (installed again, or something else answering at its address) is never taken unasked: a run
at a terminal shows both fingerprints, and only a `y` puts the new key in place of the old, here and in the vault.
The other computer, which still holds the old key, asks the same at its next run of the machine.

## Two computers on one fleet

Each computer reads the fleet from Proxmox at every run, so either one's `aw status` shows every VM, wherever it was
made. What they do not share:

- **Their runs.** The locks that keep two runs off one VM are each computer's own. A run that changes a VM leaves a
  line on its record in Proxmox, which `aw status` on the other computer shows as a run from that computer since it
  began. By default (`machine_claims: inform`) a run there goes on and says so; with `machine_claims: refuse` it
  stands back. Under either, `--take-over` on that one command clears a line a computer left behind. An adopted
  machine has no record, so a run on it leaves no line, and the other computer is not told of it.
- **Their copies of the folder.** A setting or a secret changed on one computer is not on the other, and nothing
  merges two copies. A VM made on one computer has its host key in that computer's vault alone: until the other holds
  a copy of the folder made after it, a run there refuses that VM, and says to copy the folder from the computer that
  made it. The simple way is to change the fleet on one computer, and copy its folder to the other after each change.

The two copies are also two copies of every secret. A computer that is lost, stolen or retired is taken out of the
fleet by [A lost computer](lost-computer.md).

## Backing up

What to back up is the same two things, kept apart: the fleet's folder, and the key. The one without the other opens
nothing, and the two together open every secret of the fleet. Keep the key where the folder's copies are not: a
password manager, or a drive kept elsewhere.

Copy the folder again after anything that changes it: a VM made (its host key), a machine listed or adopted (its
entry in `machines.yml` and its host key), a setting or a secret changed, a host added, `aw vault --rotate`. A backup
older than that lacks a VM's or a machine's host key, or a machine's entry, or holds a token's secret Proxmox no
longer takes. After `aw vault --rotate` the old key opens the vault no more, and the backup's vault opens with the old
key alone: back up the new key, as the command says, and the folder with it.

A computer is set up from the backup as above, from the copy on: the folder and the key into its `.aw/`, then
`aw vault --list` and `aw deploy --only ssh-config`. Where the VMs do not accept that computer's SSH key yet,
[A lost computer](lost-computer.md#a-new-computers-key-on-each-vm) says how to put it on them. An adopted machine
takes it only by hand, at its console, in its account's `~/.ssh/authorized_keys`, where no computer you still have
reaches it; then, where `vm_ssh_public_keys` is set to a list, add the line there too (a list at its default is this
computer's own key), or `aw status` names it as a key no list names.
