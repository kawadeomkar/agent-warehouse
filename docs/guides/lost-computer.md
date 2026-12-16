# A lost computer

A computer of the fleet's that is lost, stolen or retired holds what the fleet's own computers hold, and this page
takes back each thing it held. What someone did with it meanwhile is not undone by that: the steps below say where
to look. What it could reach:

- **Every VM, as root.** Your SSH key is on each VM's account, which has passwordless sudo by default
  ([What the VM trusts](what-the-vm-trusts.md)).
- **Proxmox, through the token.** Its secret is in the vault, which the computer opens with the key it held. The token
  changes the fleet's VMs, and can write a VM's cloud-init SSH keys, which its next start puts on it.
- **The Proxmox host, as root**, where its key is in root's authorized keys there, for the base template or
  `aw init`'s offer ([Proxmox access](../getting-started/proxmox-access.md)), and as any other account of the host
  that takes it.
- **Every other secret of the vault**: the Anthropic API key, GitHub's and Tailscale's, the VMs' password.
- **Your tailnet**, where it is a device of yours there. Where the VMs run Tailscale SSH (`tailscale_ssh: true`), port
  22 on a VM's tailnet address is Tailscale's SSH server, which your tailnet's policy authorises, not a key
  ([Tailscale](tailscale.md)): taking the key off a VM does not close that ([step 1](#1-your-tailnet)).
- **Every VM, through your Claude account.** Remote Control (`claude_code_remote_control`, on by default) puts each VM
  signed in to claude.ai in that account's list, where a session opened from claude.ai or the Claude app is a shell
  on the VM as its account ([Remote Control](remote-control.md#how-much-of-the-vm-a-remote-session-can-reach)). The
  lost computer was most likely signed in to the same account: it opens one with no key, no password and no tailnet
  ([step 8](#8-claude-code-signed-out-on-each-vm)).

Making the token again ends the second; the key stays on every VM until it is taken off. The steps shut each way in
before anything on the VMs is read: the tailnet, the host, the vault's key and the token, then on each VM the key, the
password, Claude Code's login and the sessions already open, so that nothing the lost computer still holds can put a
line back after [step 10](#10-every-key-line-left-read-on-each-vm) reads them; step 12 says how Remote Control stays
shut after. Do the steps below in their order, from one computer of the fleet's: another one you already have, whose
key the VMs accept, or a new one set up from your backup
([A second computer, and the backup](second-computer.md#backing-up)), which first needs
[its key on each VM](#a-new-computers-key-on-each-vm). With no copy of the fleet's folder at all, see
[With nothing left](#with-nothing-left). Another computer, or a backup, holds the host keys of the VMs made before its
copy of the folder was taken: a run refuses one the lost computer made since, and its key is read and filed as
[With nothing left](#with-nothing-left) says.

Your own accounts the computer was signed in to (Claude, GitHub, Tailscale, your password manager) are yours to sign
out of at each of them: this page is what the fleet needs. Claude Code's own login on the lost computer is one nothing
here ends: [step 12](#12-claude-code-signed-in-again) says what that leaves.

## A new computer's key on each VM

Only where no computer you still have holds a key the VMs accept. Proxmox puts a key on a VM through its cloud-init
settings, at a start Proxmox makes. In Proxmox's page, for each VM:

1. Open the VM's **Cloud-Init** tab, select **SSH public key** and **Edit**.
2. Copy the lost computer's line into a file on the new computer, `lost.pub`, before you take it out: step 5 needs
   it. Then take it out, paste the new computer's (`cat ~/.ssh/id_ed25519.pub` there), and keep every other line as it
   is.
3. Restart the VM from Proxmox: **Reboot**, or **Shutdown** and then **Start**. A reboot from inside the VM is not
   enough: the VM reads its new cloud-init settings only at a start Proxmox makes.

That start is a new cloud-init instance. It ends whatever runs on the VM, Claude's sessions among them, and cloud-init
adds the keys Proxmox lists to the account, removing none. A VM whose first deploy finished keeps its SSH host keys
and its password over it, as the system play has cloud-init do, so the key your known-hosts file pins still holds;
only a VM that never finished its first deploy may come back with new host keys, which the product refuses
([What the VM trusts](what-the-vm-trusts.md)). The password is put back to Proxmox's own, where Proxmox holds one. The
instance runs cloud-init's package step again, which may fail on a configured VM: the next configure says so and goes
on past it.

Then, on the new computer, make the setting the same list, so that `aw status` finds nothing to repair:

```bash
aw settings vm_ssh_public_keys --value "<each line you left in Proxmox's field, comma-separated>"
```

## The steps, in order

### 1. Your tailnet

Where the lost computer was a device of your tailnet, remove it there, in Tailscale's admin console, on its Machines
page. Where the VMs run Tailscale SSH (`tailscale_ssh: true`), this is what shuts their port 22 on the tailnet to it,
since your tailnet's policy, not a key, lets a device in there.

### 2. The Proxmox host's accounts

Where the lost computer's key reached the Proxmox host, take its line out of the authorized keys of each account
there that takes it: root's, `/root/.ssh/authorized_keys`, which on Proxmox VE is `/etc/pve/priv/authorized_keys`;
the account root SSH and the hop use, `ssh_user` in each host's `.aw/fleet/hosts/<name>/host.yml` (`root` unless it
names another); and the account the hop logs in as where it is another, that file's `jump`. A forwarding account
still reaches the VMs' network. With nothing left, `host.yml` is gone: read the authorized keys of every account on
the host, root's and each one's under `/home`. While you are there, read every key left in those files and take out
any you do not know: the lost computer's root could have added one. Those files are where this product and
`ssh-copy-id` put keys, not all that lets someone in (sshd reads `~/.ssh/authorized_keys2` too, by default), so where
you cannot tell what else was changed on the host, treat it as changed.

Where this computer has no root SSH to the host yet, the node's **Shell** in Proxmox's page is root there. Put this
computer's key in root's file at the same time, for step 4, or run step 4's script on the host as
[Setting it up yourself](../getting-started/proxmox-access.md#setting-it-up-yourself) says for a computer without
root SSH. Where the VMs are reached through the host (`vm_ssh_route`, and
[Reaching your VMs from away](remote-access.md)), every connection to a VM logs in to the host first, as the account
`host.yml`'s `jump` names, else as its `ssh_user`: put this computer's key in that account's file too, or step 5's
runs and aliases stop at the host.

### 3. A new key for the vault

The lost computer opens the vault with the key it held. Seal it to a new one before anything new goes into it:

```bash
aw vault --rotate
```

The new key is in the key file, and the old one beside it, `.aw/vault-key.old`, to delete once no copy of the vault
needs it. Back the new key up where you kept the old. A key from a command (`vault_key_command`) is rotated by way of
the key file ([Keeping the vault's key in your keychain](../getting-started/first-deploy.md#keeping-the-vaults-key-in-your-keychain)).

### 4. The token, made again

Make the token's secret again on each host of the fleet: the old secret, which the lost computer holds, then stops
working. The access script does it with `--regenerate`, and prints the new secret alone on its standard output, as
in [Setting it up yourself](../getting-started/proxmox-access.md#setting-it-up-yourself):

```bash
aw init --print-commands | ssh root@<proxmox-host> sh -s -- --regenerate --dry-run          # what it would run
mkdir -p ~/.config
(umask 077; aw init --print-commands | ssh root@<proxmox-host> sh -s -- --regenerate > ~/.config/aw-token)
aw vault token --file ~/.config/aw-token
rm ~/.config/aw-token
```

For another host, give `--host <name>` to both `aw` commands. `aw init` at a terminal does the same where the vault
holds no secret of the token (`aw vault token --remove`, then `aw init`): it asks whether to make the token's secret
again or use another pool, and on the first runs the script over root SSH and puts the secret into the vault.

### 5. The lost key off every VM

First its fingerprint. Every VM the lost computer reached holds its key, so a VM this computer reaches lists it,
each key's fingerprint and then its comment, which is most often the account and the computer that made it:

```bash
ssh alpha ssh-keygen -lf .ssh/authorized_keys      # 256 SHA256:... comment (ED25519): the SHA256: word
ssh-keygen -lf lost.pub                            # the same, from the line you copied, where you copied one
```

Then the list: where `aw settings vm_ssh_public_keys` shows the lost computer's line in it, set it without that line,
since every configure puts each listed key on each VM again. A list that is still its default is this computer's own
key, and holds no other. Then take the key off:

```bash
aw settings vm_ssh_public_keys
aw settings vm_ssh_public_keys --value "<every other line, comma-separated>"
aw deploy --only configure --remove-key <fingerprint>
```

The configure takes each line of that key off the account's `~/.ssh/authorized_keys` on every running VM, before
anything else, and says how many lines it took off each; every other line stays. It refuses, before it starts, a key
the list still holds, and one this computer's own ssh offers the VMs (run it from a computer that never held the lost
key). A VM that never had the key is passed over, the run saying that no line there holds it, with nothing changed there
and nothing else run for it. A stopped
VM keeps the key, and the run names it with its line: start it in Proxmox, then run that line,
`aw deploy beta --only configure --remove-key <fingerprint>` for a VM named beta. A session that logged in with the
key before keeps working until it ends: step 9 ends it, and step 10 reads what is left.

### 6. The lost key out of Proxmox's copy

Proxmox keeps its own copy of the list in each VM's cloud-init settings, and a later cloud-init instance (a repair, a
rename, a change on that page) adds every key of it to the account again. Where you did not already take the lost
key out of a VM's **Cloud-Init** tab above, `aw status` now says that VM's cloud-init SSH keys differ from the
settings. Take it out there by hand, or write the settings' list into Proxmox with the repair, VM by VM:

```bash
aw deploy alpha --only provision --set proxmox_vm_force_update=true
```

The repair applies the VM's other settings again too, and starts it where it is stopped
([Re-running](vms.md#re-running)); its next start by Proxmox is a new cloud-init instance, as above.

### 7. A new password, on each VM

The vault's `vm_password`, which the lost computer's copy holds, is the VMs' console password, the one sudo asks for
where `common_user_passwordless_sudo` is off, and a login wherever sshd takes passwords, which the product's own sshd
settings turn off (`common_harden_ssh`, on by default). Change it right after the key: on each VM first (`passwd`, as
its user), then in the vault, sealed to step 3's new key already, and in each VM's **Cloud-Init** tab in Proxmox,
whose password a later cloud-init instance puts back:

```bash
aw vault vm_password
```

Every VM takes the same new one, since the vault holds one for the fleet. The vault asks for it hidden, or takes it
from a file with `--file`.

### 8. Claude Code signed out on each VM

Sign Claude Code out on each VM, the sign-out `aw destroy` makes before it deletes one
([Releasing a VM](destroy.md#releasing-a-vm)):

```bash
ssh alpha .local/bin/claude auth logout      # where the native installer puts it, the default
ssh alpha claude auth logout                 # under claude_code_install_method: npm
```

Remote Control (`claude_code_remote_control`, on by default) puts a VM signed in to claude.ai in that account's list,
where a session opened from claude.ai or the Claude app is a shell on the VM as its account: the lost computer, signed
in to the same account, opens one with no key, no password and no tailnet. Signed out, the VM's Remote Control server
has no login to start from, so step 9's reboot brings none back. Where the vault holds an Anthropic API key, Remote
Control is off on every VM already, and the step is harmless. The VM's `~/.claude/.credentials.json` was readable with
the lost key: step 12 says what that leaves.

### 9. Every session ended on each VM

Taking a key off, changing a password or signing out ends no session already open, and restarting sshd ends none
either: a session, or a shared connection that opens new ones through it, can put the key back in a file sshd reads.
A Tailscale SSH session is tailscaled's, and a Remote Control session the server's, not sshd's. Rebooting the VM ends
them all, Claude's own sessions on it among them:

```bash
ssh -t alpha sudo reboot      # -t: a terminal for a sudo that asks the password
```

Or **Reboot** in Proxmox's page. Where step 7 changed the VM's **Cloud-Init** tab, that start is a new cloud-init
instance, which adds every key of Proxmox's copy to the account: step 6 took the lost key out of that copy first.

### 10. Every key line left, read on each VM

```bash
ssh alpha ssh-keygen -lf .ssh/authorized_keys      # every key of the file where this product puts them
ssh alpha ssh-keygen -lf .ssh/authorized_keys2     # says the file is not there where none is
```

A key in the first that is none of yours was added from the lost computer, or by someone with it: take it off as in
step 5, one fingerprint a run. sshd also reads `~/.ssh/authorized_keys2` by default, which nothing of the product
writes: take a line off there by hand. The lost computer was root on the VM, so other accounts' files and more could
have been changed: where you cannot tell, build the VM again ([Tearing down](destroy.md)).

### 11. The vault's other secrets

`aw vault --list` names each secret the vault holds. For each one set but `vm_password`, step 7's, make a new one where
it was made, revoke the old there, and put the new one in the vault:

- `anthropic_api_key`, at Anthropic's console: `aw vault anthropic_api_key`.
- `github_token`, on GitHub: `aw vault github_token`.
- `tailscale_auth_key`, and `tailscale_api_token` or the OAuth client, in Tailscale's admin console: each by its name.

Each asks for the value hidden, or takes it from a file with `--file`. Then `aw deploy --only configure` puts the new
API key and GitHub token on every VM.

### 12. Claude Code signed in again

Nothing on the VMs ends the lost computer's own Claude Code login, nor the one in the `~/.claude/.credentials.json` it
could read: Anthropic has no way to revoke a Claude Code login from outside
([Releasing a VM](destroy.md#releasing-a-vm)). A VM signed in again to that account with Remote Control on is back in
the account's list, and the lost computer reaches it there for as long as that login lasts. Until you know it has
ended:

- leave the VM's Claude Code signed out;
- or put the vault's Anthropic API key in (`aw vault anthropic_api_key`, then `aw deploy --only configure`): Claude
  Code uses the key, and Remote Control is off wherever the vault holds one, though `claude_code_remote_control` stays
  true;
- or sign it in with Remote Control off for the fleet, `aw settings claude_code_remote_control --value false`, then
  `aw deploy --only configure`.
- Then, where you sign it in, `aw login alpha --only claude` signs Claude Code in where it says it is signed out and
  the vault holds no API key; with one, the run says no sign-in is wanted. A whole `aw deploy` at a terminal asks for
  the same sign-in (`deploy_sign_in`, on by default), so give it `--only` meanwhile. This road has not been tried.

### 13. The other computers

Every other computer of the fleet's still holds the old vault and its old key, which open the old secrets alone. Set
each one up again from this one, as [A second computer](second-computer.md#setting-one-up) says from the copy on: the
folder and the new key in place of the old. Do the same for your backup.

A run the lost computer had under way leaves its line on the VMs it was changing, which `aw status` says as a run
from that computer until a run clears it. Give the next run on such a VM `--take-over`, which clears it: under the
default `machine_claims: inform` the run goes on past it anyway, and under `refuse` it stands back without it.

## With nothing left

With no copy of the fleet's folder, set up a new computer with `aw init`, at a terminal, with root SSH to the Proxmox
host (step 2 first: the node's **Shell** puts this computer's key there and takes the lost one's out;
[Your first deploy](../getting-started/first-deploy.md)), giving `--pool <name>` where the fleet's pool is not
`aw-fleet`. It finds the pool carrying the fleet's mark, with no
secret of its token here, and asks whether to take the fleet over or use another pool: taking it over makes the
token's secret again, keeps the fleet's ID, and starts a new vault with a new key. Then:

- **Each secret** is made new at its vendor and the old one revoked, as [step 11](#11-the-vaults-other-secrets) says,
  then put with `aw vault <name>`: the lost computer still opens its own copy of the old vault. Each setting you had
  changed is set again: the folder that held them is gone. Each VM's record in Proxmox still holds its stage, its size
  and its repositories.
- **This computer's key** goes on each VM by [A new computer's key on each VM](#a-new-computers-key-on-each-vm).
- **Each VM's host key** is in no vault any more, and the product takes none at first use for a VM whose key was
  filed before: a run refuses each one, naming its identity and the file. Read the key on the VM itself, on its
  console in Proxmox, or as root on the host with `qm guest exec <vmid> -- cat /etc/ssh/ssh_host_ed25519_key.pub`
  (its `out-data`), and add it to `~/.ssh/agent-warehouse.known_hosts` as one line: the identity, then the key.
  That file is this computer's alone: `aw deploy alpha beta --only provision`, with each VM's name, then checks each
  key and keeps it in the new vault, so that a backup or a second computer made from this folder holds it too, and
  `aw deploy --only ssh-config` writes the aliases `ssh alpha` uses.
- **The rest** is steps 1, 2 and 5 to 12, in their order: the lost computer off your tailnet, the lost key off the
  Proxmox host and every VM, the new password, Claude Code signed out and every session ended on each VM before step
  10 reads what is left, then the vault's other secrets and Claude Code's login.
