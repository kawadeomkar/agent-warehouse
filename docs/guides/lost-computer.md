# A lost computer

A computer of the fleet's that is lost, stolen or retired holds what the fleet's own computers hold, and this page
takes each part of it back. What it could reach:

- **Every VM, as root.** Your SSH key is on each VM's account, which has passwordless sudo by default
  ([What the VM trusts](what-the-vm-trusts.md)).
- **Proxmox, through the token.** Its secret is in the vault, which the computer opens with the key it held. The token
  changes the fleet's VMs, and can write a VM's cloud-init SSH keys, which its next start puts on it.
- **The Proxmox host, as root**, where its key is in root's authorized keys there, for the base template or
  `aw init`'s offer ([Proxmox access](../getting-started/proxmox-access.md)).
- **Every other secret of the vault**: the Anthropic API key, GitHub's and Tailscale's, the VMs' password.

Making the token again ends the second; the key stays on every VM until it is taken off. Do the steps below in their
order, from one computer of the fleet's: another one you already have, whose key the VMs accept, or a new one set up
from your backup ([A second computer, and the backup](second-computer.md#backing-up)), which first needs
[its key on each VM](#a-new-computers-key-on-each-vm). With no copy of the fleet's folder at all, see
[With nothing left](#with-nothing-left).

Your own accounts the computer was signed in to (Claude, GitHub, Tailscale, your password manager) are yours to sign
out of at each of them: this page is what the fleet needs.

## A new computer's key on each VM

Only where no computer you still have holds a key the VMs accept. Proxmox puts a key on a VM through its cloud-init
settings, at a start Proxmox makes. In Proxmox's page, for each VM:

1. Open the VM's **Cloud-Init** tab, select **SSH public key** and **Edit**.
2. Take out the lost computer's line, paste the new computer's (`cat ~/.ssh/id_ed25519.pub` there), and keep every other
   line as it is. Where you will change the VMs' password (below), change **Password** here too, now.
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

### 1. The Proxmox host's root

Where the lost computer's key reached root on the Proxmox host, take its line out of root's authorized keys there:
`/root/.ssh/authorized_keys`, which on Proxmox VE is `/etc/pve/priv/authorized_keys`.

### 2. A new key for the vault

The lost computer opens the vault with the key it held. Seal it to a new one before anything new goes into it:

```bash
aw vault --rotate
```

The new key is in the key file, and the old one beside it, `.aw/vault-key.old`, to delete once no copy of the vault
needs it. Back the new key up where you kept the old. A key from a command (`vault_key_command`) is rotated by way of
the key file ([Keeping the vault's key in your keychain](../getting-started/first-deploy.md#keeping-the-vaults-key-in-your-keychain)).

### 3. The token, made again

Make the token's secret again on each host of the fleet: the old secret, which the lost computer holds, then stops
working. The access script does it with `--regenerate`, and prints the new secret alone on its standard output, as
in [Setting it up yourself](../getting-started/proxmox-access.md#setting-it-up-yourself):

```bash
aw init --print-commands | ssh root@<proxmox-host> sh -s -- --regenerate --dry-run          # what it would run
(umask 077; aw init --print-commands | ssh root@<proxmox-host> sh -s -- --regenerate > ~/.config/aw-token)
aw vault token --file ~/.config/aw-token
rm ~/.config/aw-token
```

For another host, give `--host <name>` to both `aw` commands. `aw init` at a terminal does the same where the vault
holds no secret of the token (`aw vault token --remove`, then `aw init`): it asks whether to make the token's secret
again or use another pool, and on the first runs the script over root SSH and puts the secret into the vault.

### 4. The lost key off every VM

Take the lost computer's key out of the list first, since every configure puts each listed key on each VM again, and
note its fingerprint:

```bash
aw settings vm_ssh_public_keys                     # its line is among these
echo "<the lost computer's line>" > lost.pub
ssh-keygen -lf lost.pub                            # 256 SHA256:... : the fingerprint is the SHA256: word
aw settings vm_ssh_public_keys --value "<every other line, comma-separated>"
aw deploy --only configure --remove-key <fingerprint>
```

The configure takes each line of that key off the account's `~/.ssh/authorized_keys` on every running VM, before
anything else, and says how many lines it took off each; every other line stays. It refuses, before it starts, a key
the list still holds, and one this computer's own ssh offers the VMs (run it from a computer that never held the lost
key). A stopped VM is left with the line that takes the key off once it is started. A VM that never had the key
fails, the run saying that no line holds it, with nothing changed there.

### 5. The lost key out of Proxmox's copy

Proxmox keeps its own copy of the list in each VM's cloud-init settings, and a later cloud-init instance (a repair, a
rename, a change on that page) adds every key of it to the account again. Where you did not already take the lost
key out of a VM's **Cloud-Init** tab above, `aw status` now says that VM's cloud-init SSH keys differ from the
settings. Take it out there by hand, or write the settings' list into Proxmox with the repair, VM by VM:

```bash
aw deploy alpha --only provision --set proxmox_vm_force_update=true
```

The repair applies the VM's other settings again too, and starts it where it is stopped
([Re-running](vms.md#re-running)); its next start by Proxmox is a new cloud-init instance, as above.

### 6. The vault's other secrets

`aw vault --list` names each secret the vault holds. For each one set, make a new one where it was made, revoke the old
there, and put the new one in the vault:

- `anthropic_api_key`, at Anthropic's console: `aw vault anthropic_api_key`.
- `github_token`, on GitHub: `aw vault github_token`.
- `tailscale_auth_key`, and `tailscale_api_token` or the OAuth client, in Tailscale's admin console: each by its name.
- `vm_password`, the VMs' console password and, where `common_user_passwordless_sudo` is off, the one sudo asks for:
  change it on each VM first (`passwd`, as its user), then in the vault (`aw vault vm_password`), and in each VM's
  **Cloud-Init** tab in Proxmox, whose password a later cloud-init instance puts back.

Each asks for the value hidden, or takes it from a file with `--file`. Then `aw deploy --only configure` puts the new
API key and GitHub token on every VM.

### 7. The other computers

Every other computer of the fleet's still holds the old vault and its old key, which open the old secrets alone. Set
each one up again from this one, as [A second computer](second-computer.md#setting-one-up) says from the copy on: the
folder and the new key in place of the old. Do the same for your backup.

A run the lost computer had under way leaves its line on the VMs it was changing, which `aw status` says as a run
from that computer. With `machine_claims: refuse`, give the next run on such a VM `--take-over`, which clears it.

## With nothing left

With no copy of the fleet's folder, set up a new computer with `aw init`, at a terminal, with root SSH to the Proxmox
host ([Your first deploy](../getting-started/first-deploy.md)), giving `--pool <name>` where the fleet's pool is not
`aw-fleet`. It finds the pool carrying the fleet's mark, with no
secret of its token here, and asks whether to take the fleet over or use another pool: taking it over makes the
token's secret again, keeps the fleet's ID, and starts a new vault with a new key. Then:

- **Each secret** is entered again with `aw vault <name>`, and each setting you had changed is set again: the
  folder that held them is gone. Each VM's record in Proxmox still holds its stage, its size and its repositories.
- **This computer's key** goes on each VM by [A new computer's key on each VM](#a-new-computers-key-on-each-vm).
- **Each VM's host key** is in no vault any more, and the product takes none at first use for a VM whose key was
  filed before: a run refuses each one, naming its identity and the file. Read the key on the VM itself, on its
  console in Proxmox, or as root on the host with `qm guest exec <vmid> -- cat /etc/ssh/ssh_host_ed25519_key.pub`
  (its `out-data`), and add it to `~/.ssh/agent-warehouse.known_hosts` as one line: the identity, then the key.
- **The lost key** comes off every VM by steps 4 and 5, and off the Proxmox host by step 1.
