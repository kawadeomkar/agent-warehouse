# Your first deploy

Before this, the Proxmox host needs your SSH key for root - `aw init` offers to make the API token over it -
see [Proxmox access](proxmox-access.md), and [Requirements](requirements.md) for what the project assumes of
the host.

## Set up the project

```bash
git clone https://github.com/kawadeomkar/agent-warehouse.git && cd agent-warehouse
./aw init            # makes this checkout's environment on its first use, asks for your Proxmox host, your GitHub username and a VPN, and offers to make the API token
```

`./aw init` is the one first command. You need no Python of your own and no `just`. `aw`, the launcher at the
checkout's top, makes the checkout's environment by itself on its first use, as `aw install` makes it, saying so
first: a Python uv downloads (3.14) and the versions `uv.lock` pins, in a folder of the checkout's own outside it,
`~/.local/share/agent-warehouse/checkouts/<folder>-<number>/`, so that no other checkout's tools can change this
one's; and git's pre-commit hook. Then `init` asks its questions. While `aw` on your `PATH` is not this one, it ends by saying how to run it from any folder:
link it into a folder on your `PATH`, `mkdir -p ~/.local/bin && ln -s <checkout>/aw ~/.local/bin/aw`. The rest of
this wiki writes `aw`; `./aw` at the checkout's top is the same program.

To use a virtualenv of your own instead, of Python 3.13 or later and made with any tool
(`uv venv --python 3.13 ~/.virtualenvs/agent-warehouse`), activate it, or export its Python as
`PYTHON=~/.virtualenvs/agent-warehouse/bin/python`, and run `./aw install` first: `aw` never installs into a
virtualenv of yours unasked, and `aw install` then installs into it, removing nothing else there. A Python older
than 3.13 is refused, saying what to do instead. After a `git pull`, run `aw install` again: it syncs the
environment to the lock and puts the hook back.

`aw init` then asks, at the terminal, for each value a first deploy needs that is still unset, in this order:

1. **The Proxmox host's address**, as this computer reaches it: an IP address or a host name, without `https://`
   or a port.
2. **The API token's ID**, `user@realm!name` - its ID only. Enter keeps the engine's own,
   `agent-warehouse@pve!aw`.
3. **Whether to trust the API's certificate**, only where nothing on the host vouches for it, as when root SSH does
   not answer: it shows the certificate's SHA-256 fingerprint, and no is the safe answer
   ([Trusting the Proxmox certificate](proxmox-access.md#trusting-the-proxmox-certificate)).
4. **Whether to set up the API access.** `aw init` reaches the host over root SSH, shows what the access script
   would make there - the pool, the roles, the user, their grants and the token - and the commands it would run,
   and runs it on `y`, putting the token's secret straight into the vault
   ([Letting `aw init` set it up](proxmox-access.md#letting-aw-init-set-it-up)). It changes nothing on the host on
   `n`, Enter or Esc, and asks nothing when the host is set up already or root SSH does not answer. Where the host's
   settings and the command line name no storage for VM disks, or no bridge, it first lists the node's: the only one
   there is taken, and said; of several it asks which, the default (`local-lvm`, `vmbr0`) first and marked as the
   default, and takes none of them unasked.
5. **The token's secret**, unless `aw init` made the token in this run: the one the script printed, when you ran it
   yourself ([Setting it up yourself](proxmox-access.md#setting-it-up-yourself)). It is not shown as you type.
6. **The node, the storage for VM disks and the bridge**, where the host's settings name none: each a menu of what
   the host lists, with what the token lacks on each, or a yes or no where only one can be used.
7. **The SSH key the VMs get**, only where `~/.ssh/id_ed25519.pub` is not there and `vm_ssh_public_keys` is unset:
   a menu of your other public keys in `~/.ssh`.
8. **Your GitHub username**, whose repositories are cloned onto each VM.
9. **The VPN, `none` or `tailscale`.** If a VPN you already run routes this LAN - WireGuard on your router, a
   Tailscale subnet router - `none` is all you need: the VMs are reached at their LAN addresses wherever it reaches
   you ([Reaching your VMs from away](../guides/remote-access.md)). `tailscale` puts each VM on your tailnet itself
   ([Tailscale](../guides/tailscale.md)), and needs a Tailscale account. It is written into the fleet's settings as
   `vpn`, which you can change any time (`aw settings vpn --value tailscale`), and never asked again.
10. **A Tailscale auth key**, after `tailscale`, while the vault holds none: it joins each new VM by itself during
    `aw deploy`. It is not shown as you type. Enter goes without one, and each VM signs in on Tailscale's page
    during `aw deploy` instead; to always sign in on the page and never be asked, set `tailscale_auth_method: web`.

A yes or no, and a choice, is a menu. Enter at a question (Esc at a menu) leaves it for the next `aw init`, which
asks again for what is still unset; an answer that cannot be right (a URL for the address, a secret that is not one)
is asked for once more, saying the rule. What you answered is never asked again: `aw init` never writes over a value.
One Ctrl-C at a question ends the run with nothing written. The run is drawn live, the questions a row each, and it
ends with one summary and one `NEXT STEPS` block of what is left.

Then `aw init` checks what `aw deploy` will need of Proxmox ([What `aw init` checks](proxmox-access.md#what-aw-init-checks)):
each check prints `ok`, or `!!` with what to fix, and `aw init` exits 1 when one finds a problem, so run it again
once it is fixed.

### The fleet's files, and where they are

`aw init` writes the fleet into `.aw/` at the checkout's top, which git ignores. Each file has one writer, and a
person may edit the settings files by hand:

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

`.aw/fleet/` is the fleet, which you copy to a second computer; `.aw/client.yml` and the key are this computer's;
`.aw/state/` holds the runs' records, logs and locks, which can be made again. Every setting, with its default and
the file it is kept in, is in the [settings reference](../reference/settings.md); `aw settings` shows the value each
has now and where it was set, and `aw settings <name> --value <value>` sets one in its file.

**The vault's key.** The vault is one file, encrypted whole with a random age key, which the first `aw init` that
holds the token's secret writes, before its checks, and keeps when they fail: a file at mode 0600 that holds the key alone, never in `fleet/`, which you copy and may publish, nor in
the state folder, which a cleanup may remove. In a checkout it is `.aw/vault-key`; for an installed program, in its
data folder, `~/.local/share/agent-warehouse/vault-key`, beside its home in `~/.config/agent-warehouse/` and its
state in `~/.local/state/agent-warehouse/`. A run finds the key, in this order:

- `AGENT_WAREHOUSE_VAULT_KEY_FILE`, a file's path, for a script and the agents' server;
- `vault_key_command`, a command of yours whose output is the key, set in `client.yml`
  ([Keeping the vault's key in your keychain](#keeping-the-vaults-key-in-your-keychain));
- the file `vault_key_file` names in `client.yml`, by default the key file above.

A key file that other accounts may read, write or run is refused, saying `chmod 600` and the file, as `ssh` refuses
such a key; so is one named in `fleet/`, the state folder or the installed program's config folder.

**What to back up** is the fleet's folder, `.aw/fleet/`, and, apart from it, the key. The one without the other opens
nothing, and the two together open every secret of the fleet. No cleanup removes the key.

### Without a terminal, or scripted

With no terminal, or with `--no-prompt`, `aw init` asks nothing, makes nothing on Proxmox and writes what its
command line gives it and what its checks settle (below), so it can be scripted. Each answer is an option of
`aw init`'s, and the token's secret comes from a file, or from the environment, never from the command line, which
your shell keeps in its history and the process list shows (a word after the options is refused without being said).
With no storage or bridge given or set, its checks take the default only where it is the one the node lists to the
token; where the node lists another, alone or beside it, they say which, and `--storage` or `--bridge` gives the one
to use. The printed script, where neither is given or set, takes the node's only one and otherwise stops, naming the
option; where the one it took is not the default, give that same one to `aw init` with `--storage` (or `--bridge`).
Nor does it offer to set up the API access: run the printed script on the host yourself
([Setting it up yourself](proxmox-access.md#setting-it-up-yourself)) and hand over the secret it prints:

```console
$ (umask 077; printf %s "$PVE_SECRET" > ~/.config/aw-token)
$ aw init --address pve.lan --github-user octocat --token-secret-file ~/.config/aw-token
```

| Option | Answers |
|---|---|
| `--address` | The Proxmox host's address |
| `--host` | Another Proxmox host of the fleet, by its name: [More than one Proxmox host](../guides/hosts.md) |
| `--token-user`, `--token-id` | The token's user (`agent-warehouse@pve`) and ID (`aw`), each only when it differs |
| `--token-secret-file` | A file holding the token's secret, a path from where you run `aw`; or `AGENT_WAREHOUSE_TOKEN_SECRET` exported in the environment, from a CI secret or `read -rs`, never typed into a command |
| `--github-user` | Your GitHub username |
| `--storage` | The storage for VM disks: written whenever the token can use it there |
| `--bridge` | The bridge the template is built on, before it is: clones take the template's |
| `--pool` | Another pool than `aw-fleet` for the fleet's VMs |
| `--tailscale` | `on` or `off`: whether to use Tailscale, written as `vpn: tailscale` or `vpn: none`. Its auth key is asked for at a terminal only; scripted, put it in the vault with `aw vault tailscale_auth_key --file <file>` |
| `--certificate` | The SHA-256 fingerprint of the API's certificate to keep, where nothing on the host vouches for it: with nobody there, nothing else is kept. Where root SSH reads the host's CA, the CA's or the node's own certificate's matches |
| `--set` | A setting's value for this run alone, as on every verb: init writes none, and its checks read the fleet's files, so they say so in a `note` line, naming those init's own steps took before them (`tls_ca_file`, `proxmox_node`, `proxmox_pool`, `proxmox_audit_scope`). `aw settings <name> --value <value>` writes one, with `--host` where the fleet has several |
| `--no-prompt` | Ask nothing, even at a terminal |

A value given is held to the same rules as one typed, and fills only what is still unset: one equal to what is set
already changes nothing, so the same command can run again, and one that differs is refused, naming both, with
nothing written. At a terminal, the values given are taken and the rest asked, Enter still leaving one for later.

### Keeping the vault's key in your keychain

`.aw/vault-key` is a file, so a backup or a sync of your home, or anything that reads your files, has it. The key can
live in your system's keychain instead: set `vault_key_command` in `.aw/client.yml` to the command that prints it, as
a YAML list of words, one an item, since it runs without a shell. On macOS, store the key, pasting at the prompt the
one line `.aw/vault-key` holds (`cat .aw/vault-key` shows it), and name its reader:

```bash
security add-generic-password -a "$USER" -s agent-warehouse-vault -w
```

```yaml
vault_key_command: [security, find-generic-password, -s, agent-warehouse-vault, -w]
```

An item made with `security add-generic-password` is readable by any process of your account that runs
`security`, with no question, the same as after "Always Allow": it keeps the key out of your files and from other
accounts, never from your own programs. A dialog the keychain leaves on the screen after a run ended at its limit
is to be denied, never answered "Always Allow". Over SSH the login keychain is locked for that session: run
`security unlock-keychain` in it first, or keep the key in `vault_key_file`. On Linux with a Secret Service keychain
(GNOME Keyring, KWallet), `secret-tool store --label="agent-warehouse vault key" service agent-warehouse-vault`
stores it, and the command is `[secret-tool, lookup, service, agent-warehouse-vault]`.

The command is asked before the key file, and a command that fails is a refusal, with nothing after it tried. See
that it opens the vault with the key file moved aside, and only then delete the file, once you keep the backup of
the key that [What to back up](#the-fleets-files-and-where-they-are) asks for: the keychain is not one.

```bash
mv .aw/vault-key .aw/vault-key.aside
aw vault --list                    # opens the vault through the command alone
rm .aw/vault-key.aside             # once it did; mv .aw/vault-key.aside .aw/vault-key if it did not
```

A command that waits for a person has 30 seconds with nobody at the terminal and 120 at one. The agents' server's
runs read the key with nobody there, so a command that asks at each run cannot serve them: give the server a key file
with `aw mcp --vault-key-file <file>`. `aw vault --rotate` is refused
for a key from a command: put the key in the key file, set the command aside, rotate, and store the new key where
the command reads it.

## Deploy

```bash
# alpha is the VM's name: choose your own
aw deploy alpha
```

`aw deploy` is the whole thing in one command. It builds the base template if it is missing, creates the VM in the
fleet's pool and configures it, signs it in to Claude, GitHub and Tailscale, and opens it in your editor: VS Code by
default, where a terminal of the window starts a Claude session, or Zed (`aw settings editor --value zed`), where
Claude is a task of the window ([Zed](../guides/zed.md)). The sign-ins are yours, because no vendor lets anything
else take them: each opens a page in your browser, and the run waits for you there.

## The three sign-ins

1. **Claude.** Authorise Claude Code on the page. Your browser then comes back to the VM by itself, with nothing to
   paste, and the run waits up to `claude_code_login_approval_timeout`; where it cannot, the page shows a code
   instead, which you paste at the run's prompt. Remote Control starts in the same run, so the session is on your
   phone too. Skipped when the vault holds an Anthropic API key.
2. **GitHub**, when the vault holds no `github_token`. The page opens, the code is on your clipboard, you paste it
   on the page and authorise, and the private repositories are cloned in the same run.
3. **Tailscale**, when the VMs join your tailnet and the vault holds no `tailscale_auth_key` (with one, configuration
   joined the VM already). The page opens, you sign in and connect the VM, and the run waits up to
   `tailscale_login_timeout`. See [Tailscale](../guides/tailscale.md).

With `github_login_auto_start: false` or `tailscale_login_auto_start: false` the run asks first, VM by VM. A run
with nobody at the terminal skips the three, asking nothing, and says `aw login` in NEXT STEPS; the deploy still
finishes, `aw login alpha` does them later (`--only claude`, `github` or `tailscale` for one of them), and
`deploy_sign_in: false` leaves them out on purpose. A sign-in that fails is said, with the command that retries it,
and the rest of the deploy goes on. [During a run](../guides/runs.md) shows how each of these waits looks.

## Running it again, and the stages one by one

Every stage converges, so `aw deploy` is also what you run again after changing a setting: a VM already signed in is
only reported, and in VS Code the window comes to the front. (VM hardware — cores, memory and its minimum, disk — is
applied only when the VM is created; changing it for a VM that exists needs `proxmox_vm_force_update`, see
[Re-running](../guides/vms.md#re-running).) It works on the VMs it is given and nothing else, and signs them in one after
another. For more than one VM it opens no window, and ends with each VM's `aw code` line. Each stage is also a
command of its own, for when you want only that part - `aw deploy` with `--only`, then `aw login` and `aw code`:

```bash
aw deploy --only template             # build it where it is missing or its settings changed (over root SSH)
aw deploy alpha --only provision      # create and start a VM    (through the API)
aw deploy alpha --only configure      # set it up                (over SSH, as the VM's account)
aw login alpha                        # sign Claude, gh and Tailscale in; --only claude, github or tailscale for one
aw code alpha                         # open it in your editor; --editor zed for Zed
```

A second `aw deploy` builds nothing again. It reads the base template through the API and compares it with what its
settings would build: change one of them - its bridge, storage, CPU type or image - and the next `aw deploy` says so
and builds it again first; the VMs you have are full clones, which do not depend on it. The VMs are found by their
records in the pool, never made twice, and configuration changes only what has drifted.

A VM that exists but has been shut down is left that way: `aw deploy` does not start it or configure it, and says
so, with the line that does, `aw deploy alpha --start`.

`aw status` answers what is there later, for everything the fleet holds, and says what needs doing next. It is
read-only and changes nothing anywhere. At a terminal it draws the report at once and fills it in as each
value is read: each VM, its size and use, its addresses and SSH alias, its sign-ins, its system and its work. It exits
0 when nothing is wrong, 1 for a problem, 2 when something could not be read, so a script can ask it; `--json` prints
the report as JSON, `--only vms,storage` the sections named, and `aw status alpha` reads one VM.
[What aw status shows](../guides/vms.md#what-aw-status-shows) says what each part means.

Later, `aw code alpha` opens the VM in your editor again, and the alias the run wrote, named after the VM, makes
`ssh alpha` work too (see [VS Code](../guides/vscode.md) or [Zed](../guides/zed.md)).
[VMs and fleets](../guides/vms.md) covers naming, several VMs at once, and re-running.

## If a run fails

A run that fails stops and says why, and `aw logs` lists the runs and where each one's log is. Fix the cause and run
the same `aw deploy` again: a VM a failed run left half-made is taken up from where its record says it stopped. A run
exits 0 when it did what was asked, 1 when it was refused before anything ran, 2 when it began and failed, and 130
when you cancelled it. The usual snags on a first run:

| What the run says | What to check |
|---|---|
| `aw init` marks a check `!!` | The line says what to fix - an address, the token's ID or secret, a privilege for the role, root SSH: [What `aw init` checks](proxmox-access.md#what-aw-init-checks) |
| `aw deploy --only template` cannot refresh the package lists | An enterprise repository enabled on the host without a subscription: [Package repositories](requirements.md#package-repositories) |
| The token is refused (401 or 403) | The token's user and ID in the host's `host.yml`, its secret (`aw vault token`), and the role's privileges (`aw init --check`): [The API token](proxmox-access.md#the-api-token) |
| A VM never reports an address | The role's guest-agent privilege, `VM.GuestAgent.Audit`: [The guest agent's privilege](proxmox-access.md#the-guest-agents-privilege) |
| A VM is created but its label is refused | Datacenter → Options → User Tag Access, allowed before the first deploy; a VM made meanwhile is finished by the next `aw deploy` but carries no label until you add it in Proxmox: [User Tag Access](proxmox-access.md#user-tag-access) |
| The clone fails, or the disk cannot be created | `proxmox_storage` (an install on ZFS has `local-zfs`, not `local-lvm`) and `proxmox_node`, which must be the node that holds the template: [Requirements](requirements.md#storage) |
| A sign-in fails | The run names the command that retries it - `aw login` with the VM's name and `--only` the sign-in - and the rest of the deploy goes on |
