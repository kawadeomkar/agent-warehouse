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
- **Every adopted machine**, as its account, and as root where its sudo asks no password or takes the vault's
  ([Machines of your own](machines.md)): its steps are [Adopted machines](#adopted-machines).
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
before anything on the VMs is read: the tailnet and its credentials, the host, the vault's key and the token, then on
each VM the key, the password, Claude Code's login, the VM's own place on the tailnet and the sessions already open, so
that nothing the lost computer still holds can put a line back after
[step 11](#11-what-is-left-read-on-each-vm) reads them; step 13 says how Remote Control stays shut after. Do the
steps below in their order (an adopted machine's are [their own](#adopted-machines)), from one computer of the
fleet's: another one you already have, whose key the VMs accept, or a new one set up from your backup
([A second computer, and the backup](second-computer.md#backing-up)), which first needs
[its key on each VM](#a-new-computers-key-on-each-vm), and on each adopted machine, as
[Adopted machines](#adopted-machines) says. With no copy of the fleet's folder at all, see
[With nothing left](#with-nothing-left). Another computer, or a backup, holds the host keys of the VMs made before its
copy of the folder was taken: a run refuses one the lost computer made since, and its key is read and filed as
[With nothing left](#with-nothing-left) says.

Your own accounts the computer was signed in to (Claude, GitHub, Tailscale, your password manager) are yours to sign
out of at each of them: this page is what the fleet needs. Its sign-ins to your Claude account are ones nothing here
ends: [step 13](#13-claude-code-signed-in-again) says what that leaves.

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
page. Where the VMs run Tailscale SSH (`tailscale_ssh: true`), your tailnet's policy, not a key, lets a device in on
their port 22 (the `autogroup:member` rule of [Tailscale](tailscale.md#keeping-an-agent-vm-off-your-other-devices)),
so this is what shuts it to the lost computer, with the two that follow, in the same console:

- **The vault's Tailscale credentials, revoked now**, each one `aw vault --list` names: `tailscale_auth_key` and
  `tailscale_api_token` under Settings, Keys, and the OAuth client of `tailscale_oauth_client_id` under Settings, OAuth
  clients. The lost computer's copy of the vault holds them. A reusable auth key joins a device of its own, a member
  of the tailnet where the key has no tag, and by Tailscale's API an API access token makes a new key and changes the
  policy where its user may: none of that tried here. Step 12 puts new ones in the vault; until then a configure fails
  the Tailscale step of a VM that has never joined, the one VM the key is sent to.
- **The Machines page and the policy, read:** delete each device you do not know, and undo each change to the policy
  file (Access controls) you did not make.

Each VM's own node key is [step 9](#9-each-vm-off-your-tailnet)'s.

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

### 5. The lost key off every VM and machine

First its fingerprint. Every VM and adopted machine the lost computer reached holds its key, so `aw status` names it:
each key line of the account that `vm_ssh_public_keys` does not list, by its fingerprint and the file it is in, one
line for each VM and machine. A VM this computer reaches lists them too, each key's fingerprint and then its comment,
which is most often the account and the computer that made it:

```bash
aw status                                          # ... no list names log in (SHA256:... in .ssh/authorized_keys)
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
aw deploy pi --only configure --remove-key <fingerprint>
```

The first configure, which names no machine, reaches every running VM; an adopted machine is configured only when it
is named, so run the second line once for each adopted machine, `pi` here, or name them all in one line. Each takes
every line of that key out of every file sshd reads for the account, `~/.ssh/authorized_keys2` and a file
`sshd_config` names elsewhere among them, before anything else, and says how many lines it took out of each file;
every other line stays, byte for byte. It asks sshd, as root, which files it reads, and reads and changes each of
them as the account, never as root. Where sshd cannot be asked (sudo asks a password the run does not have), it reads
`~/.ssh/authorized_keys` and `~/.ssh/authorized_keys2`, and says so: a file named elsewhere may still hold the key.
Where sshd also takes keys from a program (`AuthorizedKeysCommand`), the run says so: that program may still give the
key, and is yours to change. A file it cannot read or change, one root owns among them, fails that VM or machine,
named, and its line to run again keeps `--remove-key`. It refuses, before it starts, a key
the list still holds, and one this computer's own ssh offers the VMs, a certificate authority whose certificate it
offers among them, named (run it from a computer that never held the lost key). A VM that never had the key is passed over, the run saying that no line there holds it, with nothing changed there
and nothing else run for it. A stopped
VM keeps the key, and the run names it with its line: start it in Proxmox, then run that line,
`aw deploy beta --only configure --remove-key <fingerprint>` for a VM named beta. A session that logged in with the
key before keeps working until it ends: step 10 ends it, and step 11 reads what is left.

A key `aw status` names that is none of yours was added from the lost computer, or by someone with it: take it off the
same way, one fingerprint a run; one that is yours, add to `vm_ssh_public_keys`. Status reads every file sshd reads for
the account, asking sshd as root which; on a machine whose sudo asks a password, which status never gives, it reads
the two files sshd reads by default alone, and its line says so: a file `sshd_config` names elsewhere there, the
configure reads, as the account, when it takes a key off. Where sshd cannot say which files it reads, status reads
those two alone too and says why in a line of its own. An `sshd_config` with a `Match LocalPort` block is one: there
the configure, which asks sshd for the connection it came in on, reads the block's files when it takes a key off.
Where sshd rejects the `sshd_config` itself, the configure reads the two files alone too: look in the files
`sshd_config` names yourself.
Status reads no `Match` block for an address or `RDomain`, no `AuthorizedKeysCommand`, and a file whose name holds a
blank as two other files.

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

Sign Claude Code out on each VM as `aw destroy` does before it deletes one
([Releasing a VM](destroy.md#releasing-a-vm)): Remote Control's path unit and its server stopped first, so that
neither starts the server again nor leaves it running with the login, then the sign-out:

```bash
ssh -t alpha sudo systemctl stop claude-remote-control.path
ssh -t alpha sudo systemctl stop claude-remote-control.service
ssh alpha .local/bin/claude auth logout      # where the native installer puts it, the default
ssh alpha claude auth logout                 # under claude_code_install_method: npm
```

The units are named by `claude_code_remote_control_service`, `claude-remote-control` unless you set it; where a VM
has no such unit, systemctl says it is not loaded, and there is nothing to stop.

Remote Control (`claude_code_remote_control`, on by default) puts a VM signed in to claude.ai in that account's list,
where a session opened from claude.ai or the Claude app is a shell on the VM as its account: the lost computer, signed
in to the same account, opens one with no key, no password and no tailnet. Signed out, the VM's Remote Control
server has no login to start from, so step 10's reboot brings none back. Where the vault holds an Anthropic API key,
Remote Control is off on every VM already, and the step is harmless. The VM's `~/.claude/.credentials.json` was
readable with the lost key: step 13 says what that leaves.

### 9. Each VM off your tailnet

Where a VM is on your tailnet, the lost computer was root there and could read its node key, in
`/var/lib/tailscale` ([Tailscale](tailscale.md#keeping-an-agent-vm-off-your-other-devices)): with it, it joins the
tailnet as that VM, from anywhere, and is let in wherever the VM is, through Tailscale SSH into every tagged VM under
the rule step 1 names. Log each VM out, as `aw destroy` does, then delete its device in the admin console's Machines
page:

```bash
ssh -t alpha sudo tailscale logout
```

Step 12 signs it in again. Where `claude_ssh_host_domain` names your tailnet, `ssh alpha` goes over it, and the logout
cuts that alias, and the session that ran it, until then: for steps 10 and 11, reach the VM at its LAN address
(`ssh <its user>@<its address>`) or through Proxmox's page; `aw` itself reaches each VM at its LAN address. That a
copied node key joins as the VM, and that the logout and the deletion end it, is Tailscale's, not tried here.

### 10. Every session ended on each VM

Taking a key off, changing a password, signing out or logging out of the tailnet ends no session already open, and
restarting sshd ends none either: a session, or a shared connection that opens new ones through it, can put the key
back in a file sshd reads, or the Claude login back in its file. A Tailscale SSH session is tailscaled's, and a Remote
Control session the server's, not sshd's. Rebooting the VM ends them all, Claude's own sessions on it among them:

```bash
ssh -t alpha sudo reboot      # -t: a terminal for a sudo that asks the password
```

Or **Reboot** in Proxmox's page. Where step 7 changed the VM's **Cloud-Init** tab, that start is a new cloud-init
instance, which adds every key of Proxmox's copy to the account: step 6 took the lost key out of that copy first.

Where sshd takes passwords (`common_harden_ssh: false`), change the password once more now, on each VM, in the vault
and in its **Cloud-Init** tab, as in step 7: a session still open at step 7 could read it as it was set, and none is
open now.

### 11. What is left, read on each VM

The key lines:

```bash
ssh alpha ssh-keygen -lf .ssh/authorized_keys      # every key of the file where this product puts them
ssh alpha ssh-keygen -lf .ssh/authorized_keys2     # says the file is not there where none is
```

A key in the first that is none of yours was added from the lost computer, or by someone with it: take it off as in
step 5, one fingerprint a run. sshd also reads `~/.ssh/authorized_keys2` by default, which nothing of the product
writes: `aw status` names each line there that no list names, and step 5's
`aw deploy --only configure --remove-key <fingerprint>` takes a line off there too.

Then Claude Code's login, which a session open until step 10 could have put back, a copy of its file or a new sign-in
in the lost computer's browser, so that the reboot started Remote Control with it:

```bash
aw status --only sign-ins                    # "not signed in" for each VM step 8 signed out
ssh alpha .local/bin/claude auth status      # its "loggedIn" and "authMethod" (npm: ssh alpha claude auth status)
```

`aw status` says that line only where the vault holds no API key; the second reads the login either way, by its
`authMethod`. A VM step 8 signed out answers `"loggedIn": false`, or, where the vault holds an API key,
`"authMethod": "api_key"`: Claude Code uses the key, which is no login. Any other answer, a `"claude.ai"` login above
all, even beside the key, is a login put back: a session undid step 8 before the reboot, and where the vault holds no
API key, Remote Control has run since. Stop its units and sign it out again as step 8 does, and build the VM again
([Tearing down](destroy.md)). The lost computer was root on
each VM, so other accounts' files and more could have been changed too: where you cannot tell, build the VM again.

### 12. The other secrets, and the sign-ins made again

`aw vault --list` names each secret the vault holds. For each one set but `vm_password`, step 7's, make a new one where
it was made, revoke the old there where step 1 did not, and put the new one in the vault:

- `anthropic_api_key`, at Anthropic's console: `aw vault anthropic_api_key`.
- `github_token`, on GitHub: `aw vault github_token`.
- `tailscale_auth_key`, and `tailscale_api_token` or the OAuth client, in Tailscale's admin console, revoked at step 1:
  each by its name.

Each asks for the value hidden, or takes it from a file with `--file`. Then `aw deploy --only configure` puts the new
API key and GitHub token on every VM.

Then the sign-ins each VM held, made again, each with `--only`: `aw login` with no `--only` signs Claude Code in too,
which is step 13's.

- **Tailscale**, on each VM step 9 logged out: `aw login alpha --only tailscale`, Tailscale's web login, since the
  VM's record says it joined and the vault's key is never sent to it again
  ([Where a join is recorded](tailscale.md#where-a-join-is-recorded)).
- **gh**, on each VM whose gh GitHub's device flow signed in (`aw login --only github`, or the Claude terminal of
  `aw code`): its token is in the account's `~/.config/gh/hosts.yml`, which the lost key could read. On GitHub, revoke
  GitHub CLI under Settings, Applications ([Releasing a VM](destroy.md#releasing-a-vm)). That ends every gh login
  the account made, this computer's and every other computer's too: sign each in again. Then
  `aw login alpha --only github` on each such VM.

### 13. Claude Code signed in again

Nothing on the VMs ends the lost computer's own sign-ins to your Claude account: its Claude Code login, the one in the
`~/.claude/.credentials.json` it could read, and its browser's at claude.ai and the Claude app's, from which a Remote
Control session is opened. Anthropic has no way to revoke a Claude Code login from outside
([Releasing a VM](destroy.md#releasing-a-vm)), and whether anything at claude.ai ends the others has not been tried. A
VM signed in again to that account with Remote Control on is back in the account's list, and the lost computer
reaches it there for as long as one of them lasts. Until you know each has ended:

- leave the VM's Claude Code signed out. Not only `aw login` signs it in: so do the Claude terminal `aw code` opens and
  `claude` run on the VM over ssh, and once a configure has run, Remote Control starts the moment a login lands
  ([Signing in another way](remote-control.md#signing-in-another-way)). Each run's and `aw status`'s "not signed in"
  line is then what you expect;
- or put the vault's Anthropic API key in (`aw vault anthropic_api_key`, then `aw deploy --only configure`): Claude
  Code uses the key, and Remote Control is off wherever the vault holds one, though `claude_code_remote_control` stays
  true;
- or sign it in with Remote Control off for the fleet, `aw settings claude_code_remote_control --value false`, then
  `aw deploy --only configure`.
- Then, where you sign it in, `aw login alpha --only claude` signs Claude Code in where it says it is signed out and
  the vault holds no API key; with one, the run says no sign-in is wanted. A whole `aw deploy` at a terminal asks for
  the same sign-in (`deploy_sign_in`, on by default), so give it `--only` meanwhile. This road has not been tried.

### 14. The other computers

Every other computer of the fleet's still holds the old vault and its old key, which open the old secrets alone. Set
each one up again from this one, as [A second computer](second-computer.md#setting-one-up) says from the copy on: the
folder and the new key in place of the old. Do the same for your backup.

A run the lost computer had under way leaves its line on the VMs it was changing, which `aw status` says as a run
from that computer until a run clears it. Give the next run on such a VM `--take-over`, which clears it: under the
default `machine_claims: inform` the run goes on past it anyway, and under `refuse` it stands back without it.

## Adopted machines

The lost computer logged in to each [machine of your own](machines.md) as its account, with its key, and was root
there wherever the account's sudo asks no password or takes the vault's `vm_password`, which it held. That password is
a login as well where sshd takes passwords, as Debian's and Ubuntu's packages do unless told otherwise, and where the
machines run Tailscale SSH the tailnet lets the computer in with no key at all. Where a machine runs Remote Control,
on by default, the person's Claude account is a way in too: the lost computer was most likely signed in to it, and a
Remote Control session is a shell on the machine as its account. The steps shut each way in before anything on the
machines is read: the tailnet and its credentials, the vault's key, then on each machine the key, the password,
Claude Code's login, the machine's own place on the tailnet and the sessions already open, so that nothing the lost
computer still holds can put a line back after step 11 reads them; step 13 says how Remote Control stays shut after.
Take them in their order, from a computer that still holds the fleet: its own key on every machine, and a copy of the
fleet's folder with the vault's key ([A second computer](second-computer.md#adopted-machines)).

- **A computer set up from the backup** has its key on no machine yet. Before step 1, put it in each machine's
  account's `~/.ssh/authorized_keys` by hand, at its console, and, where `vm_ssh_public_keys` is set to a list, add
  its line there too (a list at its default is this computer's own key), or step 11 names it as a key no list names.
- **A machine the lost computer adopted after your copy of the folder was made** is in no `machines.yml` you have:
  nothing lists a machine but that file, which nothing merges, and the lost computer's copy held it. Before step 1,
  list it again ([Listing a machine](machines.md#listing-a-machine)), with this computer's key on it as above where
  the lost computer's list did not hold it. Its marker names this fleet, so its first run at a terminal, step 5's,
  shows its host key's fingerprint and asks for the key alone. A machine left out keeps the lost key, and step 14's
  check passes without it.

In a fleet that has VMs too, take this list beside the steps above, in their order, each step both share once, for
both, with what each adds, so that every way into a VM or a machine is shut before step 11 reads either: steps 1 and
2 here are steps 1 and 3 above, with step 2 above between them; steps 3 to 5 here are step 5 above's, for both, after
step 4 above, with its nameless `aw deploy --only configure --remove-key <fingerprint>` run beside the machines'
line; steps 6 and 7 here are step 7 above's, after step 6 above, the new password going on each VM and into its
**Cloud-Init** tab too, since the vault holds one for both; steps 8 to 13 here are steps 8 to 13 above, each taken for
the VMs and the machines together, and a password changed once more at step 10 goes on both, as at step 7; then step
14 here, and step 14 above. Root on the Proxmox host and the token, the widest of what the lost computer held, are
taken back at steps 2 and 4 above, before any key comes off.

1. **The lost computer and the vault's Tailscale credentials off your tailnet**, as [step 1](#1-your-tailnet) says:
   its device removed, the auth key, the API token and the OAuth client the vault holds revoked, and the Machines page
   and the policy read. Where the fleet sets `tailscale_ssh: true`, layer 2 joins each machine to the tailnet with
   Tailscale SSH on (`--ssh=true`), as it does a VM, and the machine profile keeps it: port 22 on a machine's tailnet
   address is Tailscale's SSH server, which your tailnet's policy lets in, not a key. No step below shuts that; this
   one does, so it comes first.
2. **The vault sealed to a new key:** `aw vault --rotate`, as [step 3](#3-a-new-key-for-the-vault) says, before
   anything new goes into it (the password of step 7, the secrets of step 12): until then any copy of the folder, a
   synced folder or a backup, opens with the key the lost computer holds. Its own copy still opens with that key,
   which is why step 12 makes each secret new. Every other computer of the fleet's still holds the old vault and its
   key: set each up again from this one once step 13 is done, as [step 14](#14-the-other-computers) says, and your
   backup with them.
3. **The lost key's fingerprint.** Where `aw settings vm_ssh_public_keys` shows its line,
   `echo '<that line>' | ssh-keygen -lf -` prints its fingerprint, the `SHA256:` word. A list at its default is this
   computer's own key and holds no other: there `aw status` names the lost key, as a key no list names, by its
   fingerprint, and on a machine `ssh pi ssh-keygen -lf .ssh/authorized_keys` lists each key's fingerprint and then
   its comment, most often the account and the computer that made it.
4. **The lost key out of the fleet's list**, where it is there:
   `aw settings vm_ssh_public_keys --value "<every other line, comma-separated>"`. Every configure puts each key the
   list holds on each machine again, and `--remove-key` refuses a key the list still holds.
5. **The lost key off every machine:** `aw deploy pi build-box --only configure --remove-key <fingerprint>`, naming
   each adopted machine, since a configure that names none reaches the VMs alone, and is refused in a fleet with no
   Proxmox host. On each it takes every line of the key out of every file sshd reads for the account,
   `~/.ssh/authorized_keys2` among them, says how many it took from each, and then runs the rest of the configure, as
   [step 5](#5-the-lost-key-off-every-vm-and-machine) says. It refuses a key this computer's own ssh offers.
6. **A new sudo password, on each machine whose sudo asks one:** `passwd`, as the account, on the machine, right
   after the key: the old one, which the lost computer's vault holds, is sudo's password, and, where sshd takes
   passwords, a login as well. Every such machine takes the same new one, since the vault holds one for the fleet.
   Nothing here sets or changes a machine's password; a machine whose sudo asks none has none to change.
7. **The new password into the vault:** `aw vault vm_password`, asked hidden, or `--file` from a file you then
   delete. The vault is sealed to the new key of step 2 already; the next run gives sudo the new password.
8. **Claude Code signed out on each machine**, as `aw release` does, and as
   [step 8](#8-claude-code-signed-out-on-each-vm) says for a VM: Remote Control's path unit and its server stopped
   first, so that neither starts the server again nor leaves it running with the login, then the sign-out.
    - `ssh -t pi sudo systemctl stop claude-remote-control.path`, then
      `ssh -t pi sudo systemctl stop claude-remote-control.service`. The units are named by
      `claude_code_remote_control_service`, `claude-remote-control` unless you set it; where a machine has no such
      unit, systemctl says it is not loaded, and there is nothing to stop.
    - `ssh pi .local/bin/claude auth logout`, where the native installer puts it (the default; under
      `claude_code_install_method: npm`, `ssh pi claude auth logout`).
    - Remote Control (`claude_code_remote_control`, on by default) puts a machine signed in to claude.ai in that
      account's list, where a session opened from claude.ai or the Claude app is a shell on the machine as its
      account: the lost computer, signed in to the same account, opens one with no key, no password and no tailnet.
      Signed out, the machine's Remote Control server has no login to start from, so step 10's reboot brings none
      back. Where the vault holds an Anthropic API key, Remote Control is off on every machine already, and the step
      is harmless. Its `~/.claude/.credentials.json` was readable with the lost key: step 13 says what that leaves.
9. **Each machine off your tailnet**, where it is on it and the lost computer could become root there, as step 11
   says: root reads its node key, in `/var/lib/tailscale`, and with it the lost computer joins the tailnet as that
   machine, from anywhere, as [step 9](#9-each-vm-off-your-tailnet) says of a VM. Log it out, as `aw release` does,
   `ssh -t pi sudo tailscale logout`, then delete its device in the admin console's Machines page. Step 12 signs it in
   again.
    - Where `machines.yml` reaches the machine at its tailnet address, the logout cuts this computer's way to it, and
      the session that ran it. Give it there an address it answers on off the tailnet until step 12, then
      `aw deploy pi --only ssh-config`, so that `ssh pi` follows it, held to the same host key, before steps 10 and 11.
    - Where it answers on no other address, take step 10 at its console, then read its Claude Code login there as step
      11 does (`.local/bin/claude auth status`, as its account), before you sign it in again there with the flags
      layer 2 joins it with, every one said, from a reset:
      `sudo tailscale up --reset --hostname=<name> --ssh=<on> --accept-routes=<on> --accept-dns=<on>`. The name is
      the machine's in `machines.yml` unless `tailscale_hostname` is set; each `<on>` is `true` or `false`, as
      `aw settings tailscale_ssh`, `aw settings tailscale_accept_routes` and `aw settings tailscale_accept_dns` show;
      add `--advertise-tags=<tags>` and `--login-server=<url>` where `tailscale_advertise_tags` and
      `tailscale_login_server` are set, and `tailscale_up_args` last. Put the address `tailscale ip -4` then prints
      into `machines.yml`, and run `aw deploy pi --only ssh-config`: the runs of steps 11 and 12 reach it. The
      product counts that login as your own, as it does any it did not make: a configure leaves its settings,
      `aw status` says it was signed in outside this project, step 12's `aw login pi --only tailscale` passes over
      it and `aw release` leaves it, until the role's own join writes its marker again, or the machine is installed
      again.
    - That a copied node key joins as the machine, and that the logout and the deletion end it, is Tailscale's, not
      tried here.
10. **Every session the lost computer may still hold, ended on each machine.** Taking a key off, changing a password,
    signing out or logging out of the tailnet ends no session already open, and restarting sshd ends none either: a
    session, or a shared connection that opens new ones through it, can put the key back in a file sshd reads, or the
    Claude login back in its file. Rebooting the machine ends them all, Tailscale SSH's and Remote Control's among
    them: `ssh -t pi sudo reboot`. Without a reboot:
    - `sudo journalctl -b | grep -E 'Accepted (publickey|password|keyboard-interactive)'` on the machine lists each
      login sshd let in since the machine started: a key's by its fingerprint, a password's by the address it came
      from. The number in `sshd[...]` (on OpenSSH 10, `sshd-session[...]`) is the session's process.
    - `sudo kill <pid>` for each one still running (`ps -p <pid>`) that is not your own.
    - A session whose computer has gone silent, asleep or off the network, is ended by sshd's keepalive, which the
      product's drop-in sets to 60 seconds three times: three to four minutes later. One whose computer is awake and
      online lasts until it is killed.
    - A Tailscale SSH session is tailscaled's, and a Remote Control session the server's, not sshd's, and neither is
      in such a line: where the machine runs Tailscale SSH or Remote Control, reboot it.
    - Then, where sshd takes passwords, as it does on a machine unless told otherwise, change the password once more,
      on each machine step 6 changed and in the vault, as steps 6 and 7 do: a session still open at step 6 could read
      it as it was set, and none is open now.
11. **What is left, read on each machine.**
    - The key lines: `aw status` names each key line of the account that `vm_ssh_public_keys` does not list, by its
      fingerprint and file, from every file sshd reads for it (on a machine whose sudo asks a password, from the two
      files sshd reads by default alone, as [step 5](#5-the-lost-key-off-every-vm-and-machine) says). Take each one
      you do not know off as in step 5, one fingerprint a run; add each one that is yours to the list.
    - Claude Code's login, which a session open until step 10 could have put back, a copy of its file or a new sign-in
      in the lost computer's browser, so that the reboot started Remote Control with it: `aw status --only sign-ins`
      says "not signed in" for each machine step 8 signed out, where the vault holds no API key, and
      `ssh pi .local/bin/claude auth status` reads the login either way, by its `authMethod` (under npm,
      `ssh pi claude auth status`). A machine step 8 signed out answers `"loggedIn": false`, or, where the vault holds
      an API key, `"authMethod": "api_key"`: Claude Code uses the key, which is no login. Any other answer, a
      `"claude.ai"` login above all, even beside the key, is a login put back: a session undid step 8 before the
      reboot, and where the vault holds no API key, Remote Control has run since. Stop its units and sign it out again
      as step 8 does, and install the machine again.
    - Where the lost computer could become root (sudo with no password, the old password of step 6, or Tailscale SSH
      as root where your tailnet's policy allowed it), what root may have left there, another account's keys or a
      unit, no step here sees: only installing the machine again rules it out.
12. **The other secrets, and the sign-ins made again.** `aw vault --list` names each secret the vault holds. For each
    one set but `vm_password`, step 7's, make a new one where it was made, revoke the old there where step 1 did not,
    and put the new one in the vault, as [step 12](#12-the-other-secrets-and-the-sign-ins-made-again) says:
    `aw vault anthropic_api_key` at Anthropic's console, `aw vault github_token` on GitHub, and Tailscale's, revoked at
    step 1, each by its name, as `aw vault tailscale_auth_key`. The vendor's half is what ends the old secret: the
    vault's half alone leaves it working for whoever holds the lost computer's copy. Then
    `aw deploy pi build-box --only configure` writes the new API key into each machine's `~/.claude/settings.json`,
    and where gh is signed in from the vault's token, signs it in with the new one. Then the sign-ins each machine
    held, made again, each with `--only`: `aw login` with no `--only` signs Claude Code in too, which is step 13's.
    - **Tailscale**, on each machine step 9 logged out: `aw login pi --only tailscale`, Tailscale's web login, since
      the vault's auth key is never handed to a machine. Where step 9 gave a machine another address in
      `machines.yml`, give it back the tailnet address the machine has now (`tailscale ip -4` on it, or the admin
      console's Machines page), then `aw deploy pi --only ssh-config`.
    - **gh**, on each machine whose gh GitHub's device flow signed in (`aw login --only github`, or the Claude terminal
      of `aw code`): its token is in the account's `~/.config/gh/hosts.yml`, which the lost key could read. On
      GitHub, revoke GitHub CLI under Settings, Applications ([Releasing a VM](destroy.md#releasing-a-vm)). That ends
      every gh login the account made, this computer's and every other computer's too: sign each in again. Then
      `aw login pi --only github` on each such machine.
13. **Claude Code signed in again, on each machine step 8 signed out.** Nothing on the machines ends the lost
    computer's own sign-ins to your Claude account: its Claude Code login, the one in the
    `~/.claude/.credentials.json` it could read, and its browser's at claude.ai and the Claude app's, from which a
    Remote Control session is opened. Anthropic has no way to revoke a Claude Code login from outside
    ([Releasing a VM](destroy.md#releasing-a-vm)), and whether anything at claude.ai ends the others has not been
    tried. A machine signed in again to that account with Remote Control on is back in the account's list, and the
    lost computer reaches it there for as long as one of them lasts. Until you know each has ended:
    - leave the machine's Claude Code signed out. Not only `aw login` signs it in: so do the Claude terminal `aw code`
      opens and `claude` run on the machine over ssh, and once a configure has run, Remote Control starts the moment
      a login lands ([Signing in another way](remote-control.md#signing-in-another-way)). Each run's and
      `aw status`'s "not signed in" line is then what you expect;
    - or put the vault's Anthropic API key in (`aw vault anthropic_api_key`, then `aw deploy pi --only configure`):
      Claude Code uses the key, and Remote Control is off wherever the vault holds one, though
      `claude_code_remote_control` stays true;
    - or sign it in with Remote Control off for the fleet, `aw settings claude_code_remote_control --value false`,
      then `aw deploy pi --only configure`.
    - Then, where you sign it in, `aw login pi --only claude` signs Claude Code in where it says it is signed out and
      the vault holds no API key; with one, the run says no sign-in is wanted. A whole `aw deploy pi` at a terminal
      asks for the same sign-in (`deploy_sign_in`, on by default), so give it `--only` meanwhile. This road has not
      been tried.
14. **The check.** `aw deploy pi build-box --only configure` again changes nothing, and `aw status` reads every
    machine with no line about a key or the vault, and none about a login but Claude Code's where step 13 left it
    signed out.

What the lost computer held that needs no step of its own:

- **The fleet's folder:** machines' addresses and accounts, the settings and the sealed vault. What the vault held is
  steps 1, 6, 7 and 12.
- **Its own `state/` and known-hosts file:** no secret.
- **The shared connections it held open:** step 10 ends them.
- **On each machine, `~/.claude.json`:** account and project settings. Claude Code's login is in
  `~/.claude/.credentials.json`, which is steps 8, 11 and 13. It would be a step only where you put an MCP server's
  secret in it: replace that as in step 12.
- **Remote Control's units:** they hold nothing secret, and step 8 stops them. The way in Remote Control gives is the
  Claude login's, which steps 8, 11 and 13 take.
- **`~/.gitconfig`:** no secret. A `~/.git-credentials` of your own would be a step.
- **The adoption marker:** it names the fleet, not a computer, so the computer you kept goes on under it with no
  `release`.

## With nothing left

With no copy of the fleet's folder, set up a new computer with `aw init`, at a terminal, with root SSH to the Proxmox
host (step 2 first: the node's **Shell** puts this computer's key there and takes the lost one's out;
[Your first deploy](../getting-started/first-deploy.md)), giving `--pool <name>` where the fleet's pool is not
`aw-fleet`. It finds the pool carrying the fleet's mark, with no
secret of its token here, and asks whether to take the fleet over or use another pool: taking it over makes the
token's secret again, keeps the fleet's ID, and starts a new vault with a new key. Then:

- **Each secret** is revoked at its vendor at once, as steps 1 and 12 say: the lost computer still opens its own copy
  of the old vault. [Step 12](#12-the-other-secrets-and-the-sign-ins-made-again) makes each new and puts it in the new
  vault. Where sudo asks a password (`common_user_passwordless_sudo` off), put the VMs' current one in the new vault
  first, `aw vault vm_password`, for step 5's configure: step 7 replaces it. Each setting you had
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
- **The rest** is steps 1, 2 and 5 to 13, in their order: the lost computer and the vault's Tailscale credentials
  off your tailnet, the lost key off the Proxmox host and every VM, the new password, Claude Code signed out, each VM
  off the tailnet and every session ended before step 11 reads what is left, then the other secrets with the
  sign-ins, and Claude Code's login.
- **Adopted machines** went with the folder's `machines.yml`: list each again. This computer's key goes on each
  machine's account by hand, at its console. A fleet taken over keeps its ID, so a machine's marker still names it,
  and its first `aw deploy pi` at a terminal shows its host key's fingerprint and asks for the key alone; a fleet of
  machines alone made again by `aw init --machines` has a new ID, so each marker names another fleet, and the deploy
  asks you to type the machine's name to take it. A machine whose sudo asks a password needs it in the new vault,
  `aw vault vm_password`, before a run reaches it: put the old one there, which step 6 then changes. Then
  [Adopted machines](#adopted-machines), from step 1, less step 2: the new vault has a new key already.
