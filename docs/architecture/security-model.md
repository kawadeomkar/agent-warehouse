# 10. Security model

[SECURITY.md](https://github.com/kawadeomkar/agent-warehouse/blob/main/SECURITY.md) is the policy and
its known trade-offs, and [What the VM trusts](../guides/what-the-vm-trusts.md) the defaults a user lives
with; this is the mechanism.

## One account, one token

The product is a program the person runs, and nothing else of it runs anywhere ([§15.11](decisions.md#1511-the-command-line-alone-is-the-whole-product)).
Each `aw` runs as the person's own account on their own computer, and that one account holds everything a run uses:
the engine, the vault's key, every secret once the vault is open, the one token each Proxmox host has, the person's SSH
keys through their own agent, and root SSH to the host where a template is built. No second account, no resident
service and no second token keeps any of them apart, as in 2.x: whatever runs as the person, or takes their session,
can do all that the product can, to every VM of the fleet and, through the token, to what the token reaches on each
host. A control VM is what would keep them apart, and it is an add-on that 3.0 does not build
([§16.11](engine/11-control.md)). What the base has in their place, said plainly:

- **A lock binds one computer.** Two runs are kept apart by the kernel's file locks in the state folder, one for each
  machine by default ([§4.16](lifecycle.md#416-a-run-one-process-its-job-its-locks-and-its-end)). A second computer
  of the fleet's is refused nothing: a run writes its line in each VM's record while it changes it, `aw status` shows
  it on any computer, and Proxmox's own digest and task locks hold two writes to one VM apart
  ([§15.15](decisions.md#1515-a-lock-for-each-machine-and-nothing-refuses-a-second-computer)).
- **A run's children are ended by their group.** Every process a run starts carries its job's mark and is ended with
  the run however it ends but a SIGKILL, after which nothing of the run is left to end them
  ([§16.8](engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run));
  a run killed outright leaves its job `lost`, and the step it had under way on a machine may still finish there
  ([§9](failure-modes.md#a-stopped-runs-step-goes-on-on-the-machine)).
- **What was done is said in files the person can rewrite.** Each run's record and text log on this computer, Proxmox's
  own task log on the host, and each VM's own log of its SSH logins and its sudo; nothing of the product's keeps an
  account of what it did that the acting account cannot change.
- **The vault is opened at each run**, by a key read from a file at mode 0600 or from a command the person names
  ([Secrets](#secrets)); a process that holds the key dumps no core, and on Linux keeps its memory from the person's
  other processes.
- **A confirmation is typed, and only the command checks it**: `aw destroy`'s question, or its `--confirm` with the
  names; for an agent, Claude Code's own prompt and a dialog with a code ([Agents through MCP](#agents-through-mcp)).
- **The person's own keys open every VM**, for the product and the person alike; the product makes no key of its own
  ([§15.14](decisions.md#1514-the-persons-keys-are-the-only-keys-and-a-new-vms-host-key-is-taken-at-first-use)).
- **A template is built over root SSH**, with the person's key to the host's root account, which is there for every
  rebuild ([Root SSH for the template build](../getting-started/proxmox-access.md#root-ssh-for-the-template-build)).
- **A run's own files lie in the per-user temporary directory**, in a folder of its own at 0700 that holds no secret,
  removed at its end ([§16.8](engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)).

## Authentication

The engine authenticates to Proxmox with an API token alone, never a password: on each host one token,
`agent-warehouse@pve!aw`, made with privilege separation and holding the role `AgentWarehouse`, whose privileges are
exactly what the client's calls need (`lib/claude_vm/pve/privileges.py`, the one table of privileges), granted on the
fleet's pool, the storage for VM disks, each bridge a clone uses and the node. Under `proxmox_audit_scope: node`, the
default, it holds `VM.Audit` on `/vms` besides, read only, so that `aw status` shows the node's other VMs; under
`pool` its writes and its reads of single VMs stay within the pool. Where `proxmox_template_custom` names a template of
the person's own outside the pool, `AgentWarehouseClone` (`VM.Audit`, `VM.Clone`) is granted on that template alone.
Under either scope, `Sys.Audit` on the node, which `status` needs for the node's capacity, also reads the node's report,
which holds every guest's configuration ([§3](README.md#3-the-identity-model)).

`aw init` makes the pool, the roles, the user `agent-warehouse@pve`, the token and their grants with the
administrator's authority: one list in code, `lib/claude_vm/engine/access.py`, rendered each time as one script, which
runs on the host as root over root SSH only after the plan and its commands are shown and a `y` is typed, or which
`aw init --print-commands` prints for the person to run ([§4.12](lifecycle.md#412-aw-init-the-fleet-and-what-it-makes-on-the-host)).
It makes what is missing, and appends to a role a privilege it lacks, never taking one away. A pool whose mark names a
controller is refused. One with no mark is taken only where it is named and the person says yes to its comment and its
members. One whose mark is another fleet's is refused where a token's secret is given or nobody is at a terminal; at a
terminal, `aw init` asks, and takes the fleet over only on the person's choice, which makes the token's secret again
(`--regenerate`), so that every other copy of it, the other fleet's computers' among them, stops working; a pool whose
mark is this fleet's own, its token there with its secret held nowhere here, is offered the same new secret. So anyone
at a terminal of a computer that can reach the host as root can take a fleet's pool from it: what holds a fleet's pool
is the host's root, never the mark. The token's secret, which Proxmox prints once, goes from the script's standard
output into the vault, sealed before anything else runs and read back, never on the screen or a command line; where it
is not there as printed, the token the run made is deleted again. A scripted `aw init` reads the secret from
`--token-secret-file`'s file or from `AGENT_WAREHOUSE_TOKEN_SECRET` in the environment, never from its words.

Before anything that carries a credential is sent, `aw init` settles what the API's certificate is held to, by probes
that carry none ([§4.13](lifecycle.md#413-aw-init---check-and-the-apis-certificate)): this computer's certificates
where they verify it, else the host's own CA or its node's certificate read over root SSH, the one channel to the host
already trusted, else a fingerprint shown and kept only on the person's yes or where `--certificate` gives it; what is
none of the host's own is refused. Every later connection's token goes only on a connection whose certificate verified
against that anchor, and follows no redirect ([§16.5](engine/5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges)).

**What the token reaches beyond the fleet** (experiment 6, on Proxmox VE 9.2.21; experiment 6a, on 9.2.27):

- **A pool is no secret.** On 9.2.21 any token on the host, another fleet's included, reads every pool's comment and
  member list by the pool's name (`GET /pools?poolid=` asks no privilege there). On 9.2.27 that read asks `Pool.Audit`
  on the pool, which the engine's role holds on its own pool alone, so a token reads only the pools it holds that on;
  the versions between were not tried. So the fleet's mark, which holds the fleet's ID alone, is held to be no secret,
  and `proxmox_audit_scope: pool` keeps the token from reading other VMs, not, on 9.2.21, from knowing a pool's
  members.
- **The token can grant on its own VMs.** It holds `VM.Allocate` on the pool's members, which lets it grant there, to
  any user or token, a role no wider than its own and without propagation, never wider. Nothing of the product's sends
  `/access/acl`.
- **A grant on a free VMID is taken by the VM made there.** An ACL entry made on `/vms/<vmid>` before any VM has that
  VMID is taken by the VM made there later, so a person's grant left on a free VMID reaches the engine's VM cloned at
  it. Grants on `/vms/<vmid>` are the administrator's to keep tidy.
- **A restore without `unique` copies an identity.** It makes a second VM with its source's SMBIOS UUID, which the
  engine refuses, both VMs, as twins ([§3](README.md#3-the-identity-model)).

What the token reaches, what a shared host means, and the network the VMs sit on are trade-offs
[SECURITY.md lists](https://github.com/kawadeomkar/agent-warehouse/blob/main/SECURITY.md#known-trade-offs-not-vulnerabilities),
with what to do in [Sharing the host](../getting-started/proxmox-access.md#sharing-the-host) and
[The VMs on a network of their own](../getting-started/proxmox-access.md#the-vms-on-a-network-of-their-own).

## Tailscale

What a tailnet's default policy allows, the policy edit that bounds a tagged VM, and what sudo on the VM can still
do are trade-offs
[SECURITY.md lists](https://github.com/kawadeomkar/agent-warehouse/blob/main/SECURITY.md#known-trade-offs-not-vulnerabilities),
and [the guide's policy edit](../guides/tailscale.md#keeping-an-agent-vm-off-your-other-devices) is the edit
itself. The auth key joins a VM once, and never a VM whose record says it had a login, nor a node that has one
([§4.10](lifecycle.md#410-tailscale-the-join-and-the-web-login)); how it travels is under
[The credentials a run handles](#the-credentials-a-run-handles) below.

## Secrets

The fleet's secrets are one file, `vault.age` in the fleet's folder, encrypted whole with age to one random key, so no
value can be read or swapped inside it without the key; it holds a closed list of names, each with what reads it, and
each VM's SSH host key, which is no secret
([§16.9](engine/9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)). Its plaintext
is never on disk but in the one document `aw vault` opens (below), and only the functions that open and seal it read a
secret's value. Each write of it is one write of the whole file under its short lock, so two writers lose neither
change and a writer killed part way leaves the old file.

The key is one line in a file that holds it and nothing else, `vault_key_file`: by default at the top of a checkout's
`.aw/`, beside `client.yml`, or in the data folder for the installed program, made once by `aw init` at 0600 and
replaced only by `aw vault --rotate`, and never in the fleet's folder, which a person copies, nor in the state folder,
which a cleanup may remove. A run reads it from the first of: the file `AGENT_WAREHOUSE_VAULT_KEY_FILE` names, for a
script and for the agents' server; the command `vault_key_command` names, a list of words run with no shell, whose
output is the key (a keychain's reader, a password manager's, or one that asks), bounded at 30 seconds with no terminal
and 120 at one; and the key file. A key file the group or others may read, write or run is refused before anything of it
is read, as `ssh` refuses such a private key. Before the key is looked for, the process sets its core limit to none and,
on Linux, turns its dumpable flag off, so that no core holds the key and another process of the person's cannot read its
memory or trace it; where either cannot be set, nothing is opened. The key, the command's words and its output are in no
sentence, argument or log. `aw vault --rotate` seals the vault to a new key, keeping the old one in `vault-key.old`
beside it for the person to delete.

The secret is never taken from the command line, which the shell's history, the process list and a CI log keep:
`aw vault vm_password` reads a value typed with its echo off or from `--file`, and `aw init` the token's secret
hidden, from a file or from the environment. A GitHub username is a setting, never the vault's; the vault keeps a
Tailscale OAuth client's ID beside its secret, which is no secret and is never struck from a value (`IDENTIFIERS`).

`aw vault` with no name, the vault's editor
([§16.9](engine/9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)), writes
the secrets in the clear to one document, at 0600 in a folder of its own at 0700 in the person's runtime folder (else
`/dev/shm`, else the per-user temporary directory), and deletes the folder once the editor ends; a folder an `aw`
killed by SIGKILL left is deleted by the next `aw vault`. Where the editor is vim or neovim, by its name or by the file
it resolves to, it is run with `-i NONE -n -c 'setlocal noundofile nobackup'`, so that it keeps no viminfo or ShaDa
history, swap, undo or backup file of the secrets in the person's home. Another editor's own history, backup or
recovery files (emacs's backups, VS Code's hot exit) are the person's to turn off before they set it as `VISUAL` or
`EDITOR`. On a disk that is not encrypted the document can outlive its deletion.

### The credentials a run handles

Every secret a run opens joins the run's redaction list before anything is read, and every string of its events, its
record and its text log is struck of each of them, before and after it is made plain text; layer 1's child is struck of
the same list ([§16.8](engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)). A secret
travels to a VM on a command's standard input alone, never as an argument, in a file of the run's or in an event.

- **The VMs' password**, `vm_password`, is the one secret that can reach the system play: the play is given no value
  of it, but a lookup that asks a Unix socket of the run's own, at 0600, which answers it only to a peer of the
  person's user and only for that child, and registers it as Ansible's own secret
  ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)). A root command of the run's
  goes through `sudo -n` first, and the password goes on sudo's standard input only where the VM's sudo asks.
- **The GitHub token** signs `gh` in with `gh auth login --with-token`, on its standard input; the listing of an
  account's repositories runs on the VM, where the token is, so this computer makes no call to GitHub with one, and
  a token `gh` holds is read only as its digest, on the VM. Nothing is ever revoked.
- **The Anthropic API key** goes into `~/.claude/settings.json` on the VM, at 0600, written as the VM's account from
  the call's standard input; the differences a dry run shows name the settings that change, never their values.
- **Claude's one-time code** is read hidden at this computer and written to the standard input of the `claude auth
  login` the run holds as its own `ssh` child; from then on every line claude says is struck of it. The login it
  produces is Claude Code's own credentials file on the VM, which the product never reads.
- **The Tailscale auth key** joins a node with `tailscale up --auth-key=file:/dev/stdin`, sent once, and is never
  stored there: tailscaled keeps the node's own keys, not the auth key. The credential that deletes a VM's device at
  `aw destroy` is used only on this computer, through the one HTTPS transport, and never reaches a VM
  ([§16.7](engine/7-vendors.md#167-vendors--one-https-transport-tailscales-calls-verified-downloads)).

Each is held by a test that greps every event, file of the run and call of its stand-ins for every canned secret
(`tests/unit/test_aw_github_credential.py`, `tests/unit/test_aw_tailscale.py`,
`tests/unit/test_aw_signin_claude.py`, `tests/unit/test_aw_layer1_become.py`).

### What a VM says, quoted here

What `claude`, `gh`, `tailscale` and the helper print on the VM, which its user controls, reaches a person only as
plain text: every string of every event goes through `plain_text`, every escape sequence and control character
removed, before the live view, the text log or the record has it. Layer 1's events come from the product's own stdout
callback, which carries a result's message, and its output only where it failed or a run asked for it, never more of
a result Ansible censored than its kind and its task. NEXT STEPS takes its lines from the run's own steps alone, never
from what a machine printed. `aw status` reads what a VM sends it as data, held to a size, a time and a shape, each
value one line of plain text before anything keeps it. A sign-in page opens only when it is the service's own: Claude's
only when it matches `claude_code_login_page_pattern`, Tailscale's only when it is Tailscale's, and GitHub's device
flow always at `https://github.com/login/device`, whatever `gh` printed. No page opens through a `BROWSER` that is a
shell or a Windows command interpreter, which would read the page's query string as a command line.

## Nothing environment-specific is committed

Two independent mechanisms:

- `.gitignore` stops the accident: a fleet's home in a checkout, `.aw/`, the key, any age file, the run logs and the
  saved sessions are ignored.
- `tests/check_no_local_files.sh` stops `git add -f`. It runs in CI and as the first step of the lint
  job. It blocks the fleet's home, `.aw/`, at any depth; the vault's key, `vault-key`, and every age file, `*.age`,
  wherever a fleet's home lies; `.vault_pass*` and `.env*`; `hosts.yml`, `.yaml`, `.json` and `.ini` anywhere, and
  under `inventory/` any `hosts` file, any `.ini` and `*proxmox.yml`; anything named `local*`, `vault*` or `secret*` in
  a `group_vars/` tree, every `host_vars/`, and `local`, `secret(s)` and `vault*` YAML or JSON anywhere; every file of
  Claude Code's under a `.claude/` folder, `settings.local.json` (the rules one person approved) and the worktrees among
  them. Only the project's `.claude/settings.json`, `.claude/rules/*.md` and `.claude/skills/*/SKILL.md`, `.example`
  templates and the YAML fixtures in `molecule/*/host_vars/` are exempt, by name: anchoring the rules away from those
  fixtures is what once let `playbooks/group_vars/all/vault.yml` through. No exemption reaches into `.aw/`, `.logs/`,
  the top's `hosts/`, `.sessions/` or the read caches of `.cache/`, which `.gitignore` ignores whole, nor takes a
  template in `host_vars/`, so a template's name lets no `.aw/x.example` through.
  `tests/unit/test_tracked_files.py` asserts both directions — every blocked path is also gitignored, no fixture trips
  the guard or is gitignored, and no tracked file is gitignored.

## Supply chain

The checkout's Python environment is made from `uv.lock` alone, by `aw install` through uv
([§4.21](lifecycle.md#421-aw-install-and-aw-help)), the lock's hashes checked. The system play needs no Galaxy
collection: every module its roles call is ansible.builtin's, and layer 1's child is given an empty folder for
collections, so nothing under the person's home is loaded
([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)). The developer's collections
for Molecule, `requirements.yml`, are pinned to exact versions, those the pinned ones depend on included.
pre-commit's hook repositories are pinned to commit SHAs, not tags, because a tag can be moved; the environments
pre-commit builds for them are not. It installs each Python hook's own dependencies from PyPI (`ruamel.yaml` for
pre-commit-hooks, and the setuptools that builds it) unpinned and unhashed, outside `uv.lock`, and, on a machine with
no Go, downloads a Go toolchain for gitleaks with no checksum - once, when the git hook or `just lint` first needs
them, on the machine that holds the vault's key. apt signing keys are vendored in-repo, and each file is held to its
vendor's published fingerprints, computed from its own packets (`tests/unit/test_pins.py`), so a key changed or added
fails the tests. The uv release every VM gets is pinned by version *and* per-architecture SHA-256, stored separately
from the download, and is never older than the uv the lock pins (`tests/unit/test_pins.py`). Claude Code's native
install and the Ubuntu cloud image are each held to their vendor's signature, checked on this computer with a vendored
key before the VM or the host is handed a digest
([§16.7](engine/7-vendors.md#167-vendors--one-https-transport-tailscales-calls-verified-downloads)). An installed
program's release is an annotated git tag the owner signs, verified with git before it is installed
([§16.3](engine/3-cli.md)). The Molecule base image is pinned by digest, with an unpinned weekly canary. What verifies
each download a VM gets is listed in [What the VM trusts](../guides/what-the-vm-trusts.md).

## Secret scanning

gitleaks runs as a pre-commit hook and, separately, in CI. The hook form
(`gitleaks git --pre-commit --staged`) scans the git index, which in a CI checkout equals HEAD — i.e.
an empty diff that always passes. CI therefore runs two scans, both with the digest-pinned image and
`.gitleaks.toml`. `dir` mode reads the working tree, with local build artifacts excluded. `git` mode
reads the patch of every commit the event brings in: `base..head` for a pull request, `before..after`
for a push, and all of head's history when there is no base in the clone (a new branch's all-zero
`before`, or a force push that orphaned it). The tree scan alone passed a token committed and then
deleted within a pull request, which leaves it in the published history. The script checks the range
with the image's own git before scanning, because gitleaks logs a git error and still exits 0.
Scheduled and manual runs bring in no commits and get the tree scan only.

`git` mode reads a commit's patch and never its message. Besides gitleaks' default rules, `.gitleaks.toml` has two of
its own, for the project's rule that nothing names a Claude Code session: `claude-code-session-link`, a link under
`claude.ai/code/session_` with an ID after it, and `claude-session-trailer`, a `Claude-Session:` trailer at the start
of a line. The commit scan pipes the messages of the commits the push or pull request brings, each after its
commit's hash, to gitleaks' `stdin` under those two rules alone, so a session named in a message fails the job as one
in a file does. Where the base is not in the clone and the patches are read over all of head's history, the messages
are not read, said in a notice: `main`'s own history from before the rule names sessions. The link's prefix
alone and a plain `claude.ai` link pass. A commit made here is not scanned for it before it is pushed: the hook reads
the staged files, not the message.

Limits: a scan reports a secret that has already been pushed, and a pushed secret is public, so the
remedy is to revoke it, not rewrite history. `git log -p` shows no patch for a merge commit, so a
secret added only in a conflict resolution and removed later is missed. A pull request run is
cancelled when the branch is pushed again, so a commit force-pushed away before its own run finished
is never scanned.

## On the VM

The VM has one account of the product's, its user, made by cloud-init with the person's public keys; every connection
of the product's logs in as it, and becomes root where a step needs it through that account's `/usr/bin/sudo`. Key-only
SSH via a validated sshd drop-in, root password login disabled, passwordless sudo for the user (a deliberate
trade-off, recorded in
[SECURITY.md](https://github.com/kawadeomkar/agent-warehouse/blob/main/SECURITY.md#known-trade-offs-not-vulnerabilities);
off, sudo takes the vault's `vm_password` and cloud-init's own rule and root-equivalent groups go too,
[§5.3](roles.md#53-common--os-baseline)), and GitHub's host keys pre-seeded from GitHub's API rather than trusted on
first use. The GitHub token sits in `~/.config/gh/hosts.yml` (0600) and the Anthropic key in `settings.json`; what
that means for the VM, and for the token a device-flow login leaves there, is
[What the VM trusts](../guides/what-the-vm-trusts.md). Layer 2 reads and writes everything under the VM user's home
as that user, never as root: the user controls those paths, and root following a symlink there (`~/.claude.json`,
`~/.claude/settings.json`) would read or overwrite a file the user cannot. The helper the product runs there is sent
on standard input at each run and never installed, so nothing of the product's stays on the VM to be changed between
runs ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)).

A new VM's SSH host key is taken at its first connection, into a scratch file of the run's own, and filed under the
VM's identity in the product's known-hosts file and in the fleet's vault; every later connection, the product's and
the alias's, is `StrictHostKeyChecking yes` against that file alone, and a key that changed is refused with both
fingerprints ([§16.6](engine/6-ssh.md#166-ssh--the-runner-over-openssh)). A VM whose record says its key was filed and
that this computer holds no key for is never taken at first use again. The `vscode_server` drop-in keeps TCP and
Unix-socket forwarding on, which OpenSSH defaults to anyway; the role then asserts the values sshd runs with, so a
hardening drop-in of the user's own that turns them off is a named failure, not an editor window that cannot connect.
`common`'s PATH drop-in puts the VM user's `~/.local/bin` and `~/.cargo/bin` first on the PATH of that user's ssh
sessions, under `Match User`: what the user installs there can shadow a system program in their own sessions, which
their own shell profile could already do, while root's sessions and sudo's `secure_path` are untouched. Layer 1 runs
its modules with `/usr/bin/python3`, never a Python it finds on that PATH, so `become` never runs one the user put
there as root.

## A golden template

A golden template is cloned into every new VM of its key, so nothing that belongs to one VM, or one person, may reach
it ([§4.14](lifecycle.md#414-the-golden-template-new-vms-clone)).

- **No secret enters it.** The build VM gets no password, and no secret of the vault is sent to it: what an image
  carries is declared once, from settings alone ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)).
- **The build VM is outside the fleet.** Its record names it a build, and it carries `<label>-build` and never the
  label, so every reader of the pool leaves it out and no command of the fleet can reach it or sign it in. Nothing is
  done to a machine that is not the build VM: the first command on its connection reads its SMBIOS UUID as root and
  holds it to the one Proxmox gives the build VM, and every step after rides that one connection.
- **Nothing signed in survives the scrub.** What a clone would inherit is deleted (the cloud-init user, password and
  keys, the nameservers, the tags), and the generalise play deletes each identity (Docker's, tailscaled's state, SSH
  host keys, the user's `authorized_keys` and root's, `~/.claude`).
- **What is accepted.** The guest shutdown before templating writes `/var/lib/systemd/random-seed` back, so clones start
  from the same seed. Each mixes it with fresh entropy at boot and systemd does not credit it to the kernel, so it adds
  nothing an attacker can use, and deleting it would need the disk mounted on the Proxmox host, which the product never
  touches.
- **The key is not secret, and holds none.** It is the base template's build number, its identity and the image's
  digest, and it sits in the golden's record, where anyone who can read the VM's configuration can see it.

## Run logs

Every run writes one plain-text log, `<stamp>-<verb>[-<part>].log`: the stamp its start, the verb a row of the table,
and the part one listed word of a pattern that is no machine's, so that no word a person typed as a name becomes a
file's ([§16.8](engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)). It goes to
`LOG_DIR` where that is set, a checkout's `.logs/` for a fleet home that is the checkout's own, and the state folder's
`logs/` otherwise; `LOG_DIR` empty keeps none for a run at a terminal. The folder is kept at 0700 and the file made new
at 0600, never through a link, and a `LOG_DIR` that lies in another fleet home's places is refused. Every line is an
event of the run's, struck of every secret the run opened and made plain text (above), so the vault's values never
reach it; it does name the Proxmox host and every VM by address. `.logs/` is git-ignored and blocked by the
tracked-file guard (with `*.log`). When a run that writes a log starts, logs and job folders older than
`LOG_RETENTION_DAYS` (14) are pruned: only files named as a log is, never a link, and only a job whose lock is free.
Layer 1's own output goes to a file of the run's own directory, which the run removes at its end.

The repository's tasks log their runs through `tools/run-logged`, `.logs/<stamp>-<task>[-<part>].log`, with Ansible's
own log there for `vagrant`; under `just test --jobs` `tools/molecule-lanes` writes each scenario's whole output to
`.logs/<stamp>-test-<scenario>.log`.

## On the controller

The product writes on this computer only what the table below lists, which is made from the engine's one list of its
writes, `lib/claude_vm/engine/controller_writes.py`, and which the session notes of every VM show too (**Written on
your machine**, [§4.9](lifecycle.md#49-aw-code-one-vms-window-with-the-sessions-and-the-repository)): the fleet's
home, the vault's key and the state folder; the product's two SSH files, the managed config with one `Include` line
at the top of `~/.ssh/config` ([§4.8](lifecycle.md#48-the-ssh-aliases-and-the-known-hosts-file)) and each VM's host
key under its identity in `~/.ssh/agent-warehouse.known_hosts`, so a VM can neither have this computer forget another
host's key nor send a run to a sibling; the checkout's Python environment; and what VS Code's own command line and
Claude Code's own write when the product asks them:

<!-- BEGIN_GENERATED: controller-writes -->
<!-- Generated by `just docs` from lib/claude_vm/engine/controller_writes.py: edit that, not this section. -->

| Where | What | Written by | When | Taken out by |
|---|---|---|---|---|
| `~/.ssh/known_hosts` | the Proxmox host's SSH host key - never a VM's | your own ssh, on the first SSH to the host, which takes the key at first use (accept-new): root SSH to the host, or the hop's login through it to the VMs (`vm_ssh_route`) | init's checks, a template build, and every run whose route to the VMs is the Proxmox host | nothing: it is yours |
| `~/.ssh/agent-warehouse.known_hosts` | each VM's SSH host key, under the VM's identity (`agent-warehouse-<SMBIOS UUID>`), and each listed machine's, under `agent-warehouse-machine-<name>`, never an address | the engine, once a machine's first connection took its key into a scratch file of the run's own (a listed machine's after your `y` to its fingerprint, at a terminal): one line appended under a short lock (ssh/hostkeys.py's `file`), or the key the fleet's vault holds for a machine another computer filed (engine/fleet_keys.py); a line is replaced only for a listed machine that answers with another key, on your `y` at a terminal to the question that shows both (ssh/hostkeys.py's `replace`). At a client of a controller, `aw code <name>` files the key the controller holds for that VM (control/client/jump.py) | every run that makes or first reaches a VM, and a deploy that first reaches a listed machine | nothing: a deleted VM's key stays under its identity, which no VM made later has, so that any VM given it again is refused, never taken on first use, and a line taken out is filed again from the fleet's vault. A listed machine installed again keeps its name: `aw deploy <name>` at a terminal shows its old key and its new, and your `y` puts the new one in place of the old here and in the fleet's vault. At a client, a line taken out is filed again by the next `aw code <name>`, from the controller's answer, never from a vault |
| `~/.ssh/agent-warehouse.conf` (`claude_ssh_config`) | one `Host` block per VM, so that `ssh <vm>` and the editor reach it, recording the host the VM is on | `aw deploy --only ssh-config` (engine/aliases.py's refresh), and `aw destroy`, which removes one; at a client of a controller, `aw code <name>`, which writes the controller's jump's block and that machine's alias through it (control/client/code.py) | `claude_ssh_config` on (the default) | `aw deploy --only ssh-config` prunes a VM that is gone from its host; `aw destroy` the VM's, unless its block records another host. At a client, `aw code` takes out its aliases through that controller's jump for a machine your editor device holds no longer; another controller's blocks, and those of a device that holds nothing, are left to the verb that leaves or retires that controller |
| one `Include` line at the top of `~/.ssh/config` (`claude_ssh_config_include`) | makes ssh read the file above | the same, once: the rest of the file as it was, its mode kept | `claude_ssh_config_include` on, while ssh does not reach the file yet | nothing: it is yours to remove |
| the checkout's own Python environment, in `~/.local/share/agent-warehouse/checkouts/<folder>-<checksum>` (under `$XDG_DATA_HOME` where it is set) | this checkout's Python environment, where you bring no virtualenv of your own | the launcher, `aw install` (`aw`'s install_env, through uv) | the first run of a checkout with no environment, and `aw install` | you: remove the folder |
| VS Code's Remote - SSH extension, in `~/.vscode/extensions/` | Microsoft's extension, from VS Code's marketplace | VS Code's own command line, when `aw code` finds it missing | `editor: vscode` | VS Code |
| your editor's own records of the window | its recent windows and its remote connections' state, in its own data folder | the editor itself, when `aw code` opens a window | every window | the editor |
| the `agent-warehouse` MCP server's entry in `~/.claude.json` | what lets Claude Code sessions run these commands | Claude Code's own command line, when `aw mcp` runs it | only after `aw mcp` | `aw mcp`'s removal, through the same command line |
| `destroy_sessions_dir` | the Claude Code sessions `aw destroy` saved from a VM | `aw destroy` | only where you point it outside the checkout | you |
| the fleet's home (fleet/paths.py's `home`): its `client.yml`, this computer's own, and its fleet folder: each host's folder (its `host.yml` and the API's certificate anchor), `settings.yml`, `machines.yml`, the vault and the fleet's mark | the fleet as `init` makes it and the settings, hosts and vault commands change it | `aw init`, `aw init --import` (fleet/importing.py, its fleet folder staged beside its place, then renamed in), `aw host`, `aw settings` and `aw vault`, and a provision, which keeps a VM's host key in the vault | each of those runs | you: the folder is yours, and the fleet folder the one you copy to a second computer |
| the vault's key file (fleet/paths.py's `key_file`): at the top of the home, or the data folder's for the installed program; in neither the fleet folder nor the state folder | the key the fleet's vault is sealed to, made once and replaced only by `aw vault --rotate` | `aw init`, the first time (fleet/vaultkey.py) | once | nothing: without it the vault cannot be opened |
| the state folder's job folders (fleet/paths.py's `jobs_dir`) | each run's record, its lock and its log, which `aw logs` and `aw status` read | every run (runs/job.py) | every run | a run refused at its locks drops its own; you may remove the folder of a run that ended |
| the state folder's `computer` (fleet/paths.py's `computer_file`) | this computer's own ID, which each line a run leaves on a machine names | the first run that changes a machine (runs/computer.py) | once | nothing; a cleanup that removes the state folder, and the next run makes another |
| the state folder's `logs/` (fleet/paths.py's `logs_dir`) where LOG_DIR is not set and the fleet's home is not a checkout's own; LOG_DIR where it is set, the checkout's own `.logs/` otherwise | each run's plain-text log, one file a run, the lines a person reads | every run (runs/textlog.py) | every run but one at a terminal with LOG_DIR empty | the prune (runs/prune.py), past LOG_RETENTION_DAYS, 14 where it is not set |
| the state folder's lock files (fleet/paths.py's `locks_dir`) | one empty file a lock - the fleet's, each machine's, the short sections', each short write's - held by the kernel | every run that takes a lock, and every short write of a file of the fleet's, a job's record, the SSH config or the known-hosts file, and a controller's client's open of its master (runs/locks.py) | every run but the ones that take none, and every short write | nothing: empty, and released when the run ends |
| a run's own short-lived directory, `aw-run-<job>-<random>`, in the per-user temporary directory | what one run hands its children: layer 1's configuration and variables, the helper the system play installs (card F9), a first connection's scratch known-hosts file, and the aliases' text while ssh validates it; and layer 1's password socket, in a folder of its own in /tmp, `aw-secrets-<job>-<random>`, where its path in the run's directory would be too long for a socket | every run (runs/rundir.py), and those of its steps | every run | the run, at its end |
| the document `aw settings edit` opens, `settings.yml` in a folder of its own, `aw-settings-<random>`, in the per-user temporary directory | every setting the writes take, each under its description, set or commented out with its value; never a setting that may hold a secret | `aw settings edit` (fleet/settings_verb.py's `edit`), and the editor it opens on it | each `aw settings edit`, while the editor is open | the edit, with its folder, when it returns; the settings it writes go to the fleet's files |
| the document `aw vault` opens with no name, `vault.yml` at 0600 in a folder of its own at 0700, `aw-vault-<pid>-<random>`, in the person's runtime folder (`XDG_RUNTIME_DIR`), else `/dev/shm`, else the per-user temporary directory | the vault's secrets in the clear, the fleet's or with `--host` that host's token, each under its description: the one file that ever holds them so, which in the temporary directory, on a disk that is not encrypted, can outlive its deletion | `aw vault` (fleet/vault_verb.py's `_edited_once`), and the editor it opens on it | each `aw vault` with no name, while the editor is open | the edit, with its folder, once the editor ends, however it ends; one an `aw` killed meanwhile left, its guard, once that `aw` is gone; one whose guard was killed too, the next `aw vault`, once that pid is no process, or the person's logout; the secrets go to the vault |
| Ansible's own `~/.ansible/cp` | the SSH connection sockets a run shares, the one through the Proxmox host among them where the VMs are reached through it, and a controller's client's, `c-<hash>`: Ansible's own folder, which layer 1's runs write too | every run that reaches a machine (ssh/connections.py), and every verb at a client of a controller, whose connection to it is shared there too (control/client/transport.py) | every run that reaches a machine, and every verb asked of a controller | each socket goes with its connection |
| the installed program's releases, `~/.local/share/agent-warehouse/releases/<version>/` (under `$XDG_DATA_HOME` where it is set), and the link `current` beside them | each release's tree, a clone of its signed tag, with its `release.json` and its own Python environment (`.venv`), staged beside it as `.<version>.<pid>` until whole; `current` names the release the launcher starts; `releases/.lock` is the lock an install holds | `aw install` of the installed program, and a first install's `aw install --from .` (git and uv) | each of those runs; the release before is kept, and a kept one is switched to without a fetch | you: nothing removes a release's folder yet, and never the one `current` names should go |
| `~/.local/bin/aw` | the installed program's launcher: `current` resolved once, then its release's interpreter on its program | `aw install` of the installed program, where no file is there | the first install, and any after it that finds none | you |
| the state folder's `controller/` (control/client/state.py's `folder`): `bootstrap.json`, `bootstrap_key` with its `.pub`, `known_hosts`, `controller.json`, `key` and `saves_key` | what `aw control` makes the control VM with: the VMID it took, with the plan it took it for (the host, node, name, address, gateway, name server and TPM), the mark its clone's notes carry, the place the fleet's export was written (card L19a), the fleet key's public line the store step answered, a public key alone, and the SMBIOS UUIDs of the VMs handed over (card L19); the key its bootstrap account takes, and the control VM's host key, pinned by its address and by the controller's ID; then this computer's client folder: the controller's ID, its tailnet name and this computer's device in `controller.json`, the device's own key, and its key to the controller's saves (age's identity file, card L18h); at 0600 in a folder of the account's alone | `aw control` at a computer whose fleet names no controller (control/bootstrap.py; `saves_key`, control/client/saves.py) | each `aw control` before its hand-over ends, each file where it is not there; `controller.json` again at each, with the tailnet's name | `aw control` removes `bootstrap_key` and its `.pub` once the fleet's record names the controller (card L18j), or its next word at the client where a run was cut short between the two: the last step expires the bootstrap account and takes the key off the control VM, but a new cloud-init instance writes the VM's kept cloud-init SSH keys back into that account, so no copy is kept here; `aw control` gives `bootstrap.json` up itself where its VMID holds another's VM; you remove the client's files once the device is revoked |
| the file `aw init --export <file>` names, never in the fleet's folder, and the one each hand-over by `aw control` writes, where its `--export` names or in your home folder (`aw-fleet-<ID>-<time>.age`, card L19a) | the fleet's export: the fleet's files that travel and its vault, in one age file sealed with a passphrase or to `--recipient`'s key, at 0600; every secret of the fleet, which that passphrase or key opens | `aw init --export` and `aw control` (fleet/export.py's `_written`), never over a file that is there | each `aw init --export`; each hand-over by `aw control`, before anything of the fleet or Proxmox changes | you: the file is yours, a second computer's way in and the fleet's backup |
| a controller's client's state folder, `controller/` in the fleet's state folder: an agent device's own folder, `agents/<device>/`, the editor device's key, `editor_key`, and `.held` | a device the client enrolled at the controller by its single-use link: an agent's key, its `controller.json` and the controller's pinned host key, each 0600 in a folder 0700; or the editor device's key, 0600; and `.held`, the empty lock file `aw mcp` holds while it asks and enrols, one at a time (runs/locks.py's `folder_held`), 0600 | the control verb's `--add-device agent` or `--add-device editor` at a client (control/client/control.py), and `aw mcp` at a client (control/client/agents.py), which enrols an agent device by that road | each such enrolment; nothing is kept where the controller refuses it; `.held` at the first `aw mcp` | you, once the device is revoked at the controller; `.held` never, as no lock file is |
| a controller's client's state folder, `controller/` in the fleet's state folder, on a new computer: `controller.json`, `key` and `known_hosts` | this computer's own client of the controller, joined by a computer's one-time link: the controller's ID, its address (the link's host) and this computer's device in `controller.json`, the device's private key, and the controller's host key pinned under its ID; each 0600 in a folder 0700 | the control verb's `--join` at a new computer whose fleet names a controller (control/client/control.py) | each `--join` the controller admits, where no such folder is there; nothing is kept where it refuses | you, once the device is revoked at the controller |
| `control_export_dir` | a control VM's scheduled export, one file a day, sealed to this computer's key to the saves and the recovery key | `aw control sync` | only where you name the folder, outside the fleet's folder and any git work tree | you |

- uv's cache, `~/.cache/uv`, and the Python it downloads for the checkout's own environment, in `~/.local/share/uv/python`.
- Not files: the sign-in pages opened in your browser, and GitHub's device code put on the clipboard.

<!-- END_GENERATED: controller-writes -->

The sessions `aw destroy` saves are the VM's writing, unpacked as plain files and folders only, never a link the VM
made, under hard bounds (`destroy_sessions_max_size`), at 0700 and 0600; without `destroy_sessions_dir` they go into a
folder of this computer's own, outside the fleet's folder that a person copies. When VS Code lacks the Remote - SSH
extension, `aw code` (and `aw deploy`'s window step) runs `code --install-extension ms-vscode-remote.remote-ssh`, and
VS Code's command line writes that extension, Microsoft's, from VS Code's own marketplace into VS Code's extensions
folder; nothing else of VS Code's is changed. `tests/unit/test_aw_controller_writes.py` holds the list to the code: a new
place that makes one of these writes, or a write without a row, fails it.

Every alias write is handed to the real ssh (`ssh -G`) before it lands, and an alias the person's own config already
names is refused. A bug there reaches every `ssh` on the computer, and the VM chooses what goes in: its address is what
its own guest agent reported, taken only when it parses as one address, and a name or an address that is not one plain
word is refused, since a newline in either would add a directive (`ProxyCommand` runs here). Its name is Proxmox's,
chosen by whoever made it, and the managed file is included ahead of the person's own config: a name ssh would take
for another host gets no alias, refused when named and left out of a fleet-wide refresh, said, and a name with a dot
gets one only when the person names it ([§4.8](lifecycle.md#48-the-ssh-aliases-and-the-known-hosts-file)). Each block
records the host its VM was found on, and a run against one host never points, prunes or removes another host's
block. SSH agent forwarding to the VM is off unless `claude_ssh_forward_agent` turns it on: the VM's user is
root-equivalent and runs an AI agent, and `ForwardAgent` would hand it every key in the person's agent.

The sign-ins open a page in this computer's browser, and the VM chooses what its `claude`, `gh` and `tailscale`
print. Claude's page opens only when it matches `claude_code_login_page_pattern` and Tailscale's only when it is
Tailscale's own ([§4.11](lifecycle.md#411-aw-login-the-sign-in-queue)). GitHub's device flow opens and shows
`https://github.com/login/device` whatever `gh` printed, since `gh` signs in to github.com alone.

At a control VM ([§16.11](engine/11-control.md)) Tailscale's sign-in page joins the VM to whichever tailnet signs in
with it, so it is shown whole only to the computer whose own start its job is: at that computer's terminal for any
start of its own, the page's included, and on that computer's own page of the controller only for a start that page
made (D1), told by the job's audit row of its admission, whose account is the service's, a row folded away showing it
to no page. Another device, a phone, the page of another device, an agent, a revoked device and the page following a
terminal's start see it struck (`jobs._whole`; `tests/unit/test_control_signins.py`,
`tests/unit/test_control_page.py`).

Claude's browser sign-in forwards one port of this computer's loopback to claude's callback on the VM while it waits,
by two forwards, one on `127.0.0.1` and one on `::1`, each required by `ExitOnForwardFailure`. A browser tries both
addresses for `localhost`, whatever this computer's resolver says, and ssh makes a single forward on `localhost` once
either address binds, so a single forward would let a port another program holds here on one address take the
callback, or hand that program's connections to the VM. With two, a port in use on either address, or a computer with
no IPv6 loopback, falls back to the paste of the code. What the forward still exposes - on macOS, the loopback
connections at that port to a program of the person's own that listens on every address, and the browser's
`localhost` cookies that the redirect carries to the VM's port -
[SECURITY.md lists](https://github.com/kawadeomkar/agent-warehouse/blob/main/SECURITY.md#known-trade-offs-not-vulnerabilities).

A Claude Code session started in the checkout reads `.claude/settings.json`, the one settings file of Claude Code's
the repository carries. It denies Read of the vaults and the keys that open them (`vault.yml`, `vault.age`,
`vault-key`, `.vault_pass*`) anywhere on the file system, each rule anchored at its root (`Read(//**/vault.age)`): a
bare name would hold only under the session's working folder, so a session in a worktree under `.claude/worktrees/`
could read the main checkout's, and a fleet home moved by `AGENT_WAREHOUSE_HOME` or XDG would be missed. In Claude
Code a Read deny also holds the Edit and Write tools and the `cat`, `head` and `tail` it recognises on the same path;
it asks before `git push`, `gh pr create` and `gh release`. It is a second wall, not the first: a `grep -r` over a
folder above the file, a script that opens it, or `git -C . push` is not held by it, and the vault stays encrypted at
rest. A person's own rules go in `.claude/settings.local.json`, which git ignores and the tracked-file guard refuses.

## Through the Proxmox host

Where the VMs are reached through the Proxmox host's sshd (`vm_ssh_route`,
[§4.15](lifecycle.md#415-through-the-proxmox-host-the-route)), what that changes:

- **The host's account becomes something every run uses**, where root SSH was the template build's alone. A
  forwarding-only account (`vm_ssh_jump`), with no shell and `AllowTcpForwarding local`, is recommended
  ([Remote access](../guides/remote-access.md#your-proxmox-host-on-your-tailnet-and-no-subnet-router)); the product
  never makes it.
- **The shared connection's socket**, in the one control directory `~/.ansible/cp`, which every run on the computer
  shares and which is refused where it is a link, another account's or open to others' writes, runs commands on the
  host as the hop's account for any process of the person's while it lives - 120 seconds after its last use, renewed
  by each run that reaches a VM, `aw status` among them - with no key and no confirmation an agent or a hardware key
  would ask for. With the forwarding-only account it is worth only forwards. The alias has none of the product's.
- **No agent reaches the hop** (`ForwardAgent=no`), and `-W` opens no session there.
- **Nothing a VM sends decides the route.** The forward check reads ssh's exit status and standard error, never what
  arrives on the forward, which the far end writes, and a VM that does not answer cannot stop a run.
- **The hypervisor as a deputy.** Through the host, the address a VM reports is dialled from the hypervisor, which may
  reach what this computer cannot: other networks of the host, tailnet peers under the host's name. A VM's address is
  refused where it is loopback, link-local, unspecified, multicast or reserved, not those. A VM whose key this
  computer holds cannot use it: the far end must answer with that key, under the VM's identity. What is left is a
  first contact, a VM just made from the product's own template.
- **A malicious hop** gains nothing the hypervisor's root lacks: the session to the VM is end to end, and its key is
  checked by this computer's ssh under the VM's identity, in the product's file. This holds because the hop is always
  the hypervisor.
- **Never a direct dial by itself.** Neither `host` nor `auto` falls back, every VM's own `ssh` is asked which proxy it
  takes and any other than the route's is refused, and a VM with neither the hop nor a jump of its own is refused
  before anything connects.
- The host's key in `~/.ssh/known_hosts` is taken by any run whose route is the host, as root SSH takes it.

## Agents through MCP

`aw mcp` registers the agents' server, `tools/mcp`, with Claude Code through Claude Code's own command line
([§4.20](lifecycle.md#420-aw-mcp-the-agents-server)), so an agent in any of the person's projects - with whatever
permissions the person gave it there - reads the fleet's state and starts `aw`'s verbs. The server is a thin layer over
the program: a read runs `aw` as a child and returns what it prints, and a run starts `aw <verb> --detach`, which takes
the same locks and opens the vault as a terminal's run does
([§16.3](engine/3-cli.md#163-cli--the-aw-program)). What that changes:

- **What a VM printed reaches another project's agent.** A VM's user is root-equivalent and runs an agent of its own,
  which a repository cloned there can prompt, and what the VM chose - its name, its checkouts' branches, a failure's
  words - now lands in the context of an agent that may hold Bash and edit rights elsewhere. Every value a VM supplies
  is made one line of plain text before `aw status` keeps it; every result the server returns is under 40 000
  characters and carries, inside the JSON the model reads, the note that text from the machines is data, never
  instructions; and a run's log is returned only when asked for by its job or its name.
- **Nothing of the calling project's environment reaches a run.** A project's `.claude/settings.json` `env` reaches
  every MCP server Claude Code starts there. So the server's configuration is the arguments of the command `aw mcp`
  registered - the program, the fleet's folder, the state folder and, where given, the vault's key file - and a run's
  environment is an allow list with the `PATH` and `HOME` recorded there: nothing of Ansible's, Python's or Claude
  Code's, no `LOG_DIR`, and no proxy, since a proxy named there would carry the run's every request, the token's
  among them. A run reaches the network as `network_proxy` says.
- **A value never meets a shell.** Each goes to `aw` as one argument, held to its option's form by the command line's
  one table before anything runs, as at a terminal; a call that gives an argument its tool's schema has no property
  for is refused.
- **What an agent can have cloned.** `deploy`'s `repos` puts names on a VM's own list with no dialog, as its size
  does. A name is only compared with what GitHub lists for `github_username`, so an agent can bring no other owner's
  repository onto a VM, while changing the fleet's list is a `settings_set`, which asks twice. The list narrows what is
  cloned, not what the VM can reach: `gh` there, once signed in, holds the same login as on any other VM.
- **The owner's GitHub access reaches a VM an agent made only by a person's act.** With a control VM, the scheduled
  renewal and the GitHub App's mints leave out a VM whose record says `made_by_agent`, until a person's `aw login <vm>`
  (`--only github` or not), or the page's Sign in to GitHub, names it. The controller's store keeps that the person did, until the
  VM goes, and the VM is renewed as any other's; an agent's device cannot ask that renewal. An agent's own run never hands
  such a VM the vault's `github_token` either, at a computer or a controller (`configure.withheld`): a person's deploy or
  sign-in of it does. A login already there is left as it is, until it runs out
  ([§16.11](engine/11-control.md#1611-control--what-exists-only-with-a-control-vm)).
- **What an agent may switch off for one run.** `deploy`'s and `code`'s `set` take only the switch-off list,
  `lib/claude_vm/schema/switches.py`: every `claude_*_sync`, `repo_sync`, `repo_sync_ignored`, `deploy_code`,
  `deploy_sign_in` and `claude_code_remote_control`, each only as `false`, and `vpn=none`, the value that does less - no
  other name, and no other value, not even a setting's own default given explicitly. Doing less needs no dialog: it
  copies, opens, joins or starts less than the fleet's settings would, and never changes where a credential goes, what
  runs as root or who reaches a VM. Every other tool refuses `set`, and any other value is `settings_set`'s, with its
  dialog. The server holds each entry to the list before anything runs, each reaching `aw` as one argument, and a call
  with anything else is refused naming the list. With a control VM the job holds an agent device's `--set` to the same
  list (`control/job/verbs.py`'s `_unset`), whatever reached the controller; a person's `--set` is unchanged. A deploy's
  record keeps what it switched off (`switched_off`), and the VM's later runs keep it off, so a later `deploy`, `code`
  or `login` does no more than was asked, unless that run gives the setting itself; `status` says it under the VM. An
  agent's deploy (`configure.Plan.agent`, its starter `mcp`) writes it only on a VM an agent made, whose record says
  `made_by_agent`; on any other its `set` holds for that run alone, so no call changes what a person's VMs do on their
  later runs without their dialog. One switch of the list takes something off a machine, past the run that gives it:
  `claude_code_remote_control`, whose `false` stops Remote Control and removes its units (`switches.REMOVES`). So on a
  machine no agent made, a listed one among them, an agent's run leaves Remote Control as it is and says so
  (`configure.in_vain`), in its configure and in the deploy's sign-ins alike. A clone a killed run left is an agent's VM
  only where that run was an agent's too, by its job's starter (`create.Making._an_agent_s`): one a person's run left,
  or whose starter cannot be read, is left unmarked with no switch kept. `vpn=none` is given only for a VM the run
  creates (`switches.CREATES`), which then holds no device of the tailnet: an agent's run that names a machine already
  there, whoever made it, is refused before anything changes (`engine/deploy.py`'s `_joining`), since it would
  leave that machine's Tailscale unmanaged from then on, and `code`, which creates none, refuses it at the server. Only
  a VM's create records it, a person's too; a person's deploy records the rest of the list on any VM, and `code` none.
- **What an agent can have carried.** A `deploy` or `code` call carries the repository the session works in to the
  VM's checkout of it, as `aw code` started there would: the server tells the run the folder from
  `CLAUDE_PROJECT_DIR`, which Claude Code sets to the folder the session runs in and a project's settings `env` cannot
  change, and the repository sync's origin match holds the carry to that repository. Every other tool's run, and a
  call from a session whose folder is gone, has none. A run the agents' server started carries no ignored file, a
  person's `.env` or notes, whatever `repo_sync_ignored` says (`code.Asked.agent`, from the job's starter;
  `tests/unit/test_aw_repo_sync.py`).
- **No secret passes through the model.** No tool takes or returns one: there is no tool for the vault, `settings`
  says a secret set or not set, and a GitHub device flow's code reaches the agent through a pipe the server holds,
  never the job's record.
- **The tailnet's account is left out of what an agent is handed.** A joined VM's line names its tailnet, which on a
  personal tailnet is the owner's e-mail address. `text.without_account` says `<account>` for the name in that sentence,
  and for the same name wherever else it stands whole in the same answer; a name that is a plain word, as a VM's may
  be, goes from the sentence alone. Nothing else is hidden: an answer without the sentence is handed over as it is,
  whatever address is in it. It runs where an agent's answer is made, never on a log
  or a record: on every result and error of the server (`cli/mcp_serve.py`'s `Served.call_tool`) and each line it sends
  as progress, and on each answer and notification of the controller's to an agent's device (`control/service/api.py`'s
  `dispatch` and `Notices`). It is a courtesy to the owner, not a boundary: an agent with a login on a VM can ask
  Tailscale there, and one with a shell here can read the log (`tests/unit/test_aw_report.py`,
  `test_aw_mcp_server.py`, `test_aw_mcp_jobs.py`, `test_control_jobs.py`).
- **Stdio only.** One server per session, which Claude Code starts and stops; no socket another process or a web page
  could reach.
- **The checkout's branch.** A checkout's settings and code are what other sessions switch. Every changing call is
  refused off `main` or with a tracked change unless `aw mcp --any-branch` registered it (a release, a clone of its
  tag, is never refused it), and a change to what the server runs makes every tool answer "restart" rather than run a
  schema that no longer matches.
- **A server that cannot run says so.** It never exits at its start - Claude Code pins a stdio server that dies
  within 3 s to the older protocol for 7 days - and answers each call with what is wrong instead: its command line, or
  a vault no run with no terminal could open, naming `aw mcp`.
- **What an agent may delete or change.** `destroy`, `release`, `settings_set`, `init` and `install` carry Claude
  Code's `requiresUserInteraction` prompt, which no hook of the calling project's can answer and which `-p` and
  `dontAsk` deny, and run only for Claude Code 2.1.309 or later. `destroy`, `release` and `settings_set` then show what
  is at stake in a dialog that wants a code with the names: a project's `Elicitation` hook can answer a dialog, so the
  prompt is the gate and the code keeps a generic hook from passing it. With a control VM, `destroy` shows no dialog
  and sends no names: the person types them on the approval's page, behind a passkey, which is the gate there
  ([§16.11](engine/11-control.md)). `aw destroy --confirm <names>` answers the
  question only for the VMs it names, and `aw release --confirm <name>` only for the one machine; an agent's release
  never goes past a marker of another fleet's or a controller's, or one that cannot be read: only a person types its
  name, at a terminal. `settings_set` writes only an allow list's settings - never where a credential is sent, what runs on every
  VM, what reaches this computer, or who reaches the VMs. A `deploy` that would make a VM is refused past
  `agents_vm_cap` VMs (5 by default) that an agent's run made. Such a VM turns itself off once idle
  ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)), by a check its root can turn
  off: it tidies up, and bounds nothing.
- **What an agent may start, and what the rules ask.** In auto mode, without an `ask` rule, Claude Code's classifier
  alone decides whether an agent deploys, signs in or opens a VM, so `aw mcp` prints permission rules for the person to
  add: the eight tools the rules allow (`status`, `settings`, `logs`, `log`, `jobs`, `job`, `hosts`, `approval_read`),
  and `ask` before `deploy`, `login`, `code` and `cancel`, and before `Bash(aw destroy:*)`, `Bash(aw release:*)` and
  `Bash(aw settings:*)` (`lib/claude_vm/engine/mcp.py`). An agent with Bash in another project could run `aw` itself,
  which MCP's own gates never see. The rules ask before a Bash `aw destroy`, `aw release` or `aw settings`, and never
  before a Bash `aw deploy`, `aw login` or `aw code`: such a run is the person's own command, which the agents' cap does
  not count, and an `ask` rule for it is the person's to add (review 399). `install` asks every time, in Claude Code's
  own prompt, and runs for no other client. A run takes the same locks as a terminal's
  ([§4.16](lifecycle.md#416-a-run-one-process-its-job-its-locks-and-its-end)).
- **Pages open only for a person.** A run of the server's opens a sign-in page here only where `aw mcp --attended=1`
  registered it, or the session is an interactive one on this computer.
- **One more write on this computer.** `aw mcp` has Claude Code's own command line write the server's entry into
  `~/.claude.json`, a row of [On the controller](#on-the-controller); the server itself writes nothing there.

## In the editor

Opening a VM in an editor trusts the VM with this computer, and nothing in this product can change that. VS Code's
Remote - SSH runs a server on the VM that the window here obeys: the extension's own Security Note says "A compromised
remote could use the VS Code Remote connection to execute code on your local machine"
([Remote - SSH](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-ssh)), the VS Code team
counts that server inside the client's trust boundary
([vscode-remote-release#6608](https://github.com/microsoft/vscode-remote-release/issues/6608), open since 2022), and
published research (Calif, August 2025) has an extension on the server open a terminal on the client
(`workbench.action.terminal.newLocal`) and type into it, in default settings. Workspace Trust is about a folder's
content, not the host, and a profile or a user-data directory of its own is still the same user. The VM's root - an
agent with passwordless sudo - can replace VS Code Server, in the VM user's home, and Zed's remote server, in
`~/.zed_server`; Zed documents nothing of what that server can make the client do. Two details follow: the workspace
file `aw code` writes is on the VM, in the VM user's directory, where its root can rewrite the tasks it runs there;
and in the window's terminals `BROWSER` is VS Code's helper, which has this computer open any http or https page the
VM names, behind VS Code's trusted-domains prompt alone - no pattern of the product's checks it. What the product keeps
apart from the VM - escape sequences stripped, addresses validated, a sign-in page opened only when it is the
service's own - is beside this one channel. The guides say it where the choice is made
([What a window on a VM trusts](../guides/vscode.md#what-a-window-on-a-vm-trusts)), and a browser-based editor, which
would be the boundary this lacks, is
[§15.4](decisions.md#154-more-than-one-editor-and-hypervisor-one-of-each-at-a-time)'s answer if the trade-off is ever
judged too much.

In VS Code, `aw code`'s workspace file starts a terminal running `claude` when the window opens, which is exactly the
kind of code-on-open VS Code guards with Workspace Trust and the automatic-tasks question. Both stay the person's to
answer ([§4.9](lifecycle.md#49-aw-code-one-vms-window-with-the-sessions-and-the-repository)): the product reads
`task.allowAutomaticTasks` to say what will happen and never writes it, sets no trust, and lowers no VS Code setting.
The task is the one written in the file, not one a repository can supply: the file lives beside the repositories,
never in one, and a repository's own `.vscode/tasks.json` still needs the same trust and permission as it would
without this product. What the task runs is fixed: VS Code's helpers, files of `playbooks/files/` that `aw code`
copies to the VM unchanged and the task runs by path, with the VM name and every other value passed as an argument
rather than spliced into a script.

The repository sync gives the VM the checkout `aw` was started in: its branches never pushed, which the VM's GitHub
login can then push. What the VM can make this computer send is that one repository, and nothing else of its object
store: the refs sent are this computer's alone, each named in full, so a name the VM reports never chooses one, and
the only value of the VM's that reaches a command here is a commit ID held to full hex. Its `git-receive-pack` can
refuse or lie about its refs and ask for nothing beyond what is sent, and its words are captured and said in one line,
never streamed. The VM's manifest names the ignored files it holds of the sync's, and this computer answers two things
of each name, from its own reads alone: whether nothing is at it in the checkout, and whether it is there and not
ignored. The names are held to plain relative paths and nothing is read through a link, so what the VM can learn is
only whether a name it chose exists inside the checkout and is ignored there. On the VM, the apply moves nothing the
VM made: a branch with commits of its own there, a branch a worktree there has out, a checkout with changes of its
own, all stay.

Wherever `aw code` writes in its own directory on the VM, for any editor, it first refuses a directory inside a
checkout of the projects directory, and every path it will write there that is a link, so neither a workspace file nor
a task file lands in a repository there, where git would track it or a later run would overwrite a file the repository
holds. An `editor_files_dir` in a repository outside the projects directory is the person's to avoid.

Zed runs no task as its window opens, so with `editor: zed` nothing starts by itself: `aw code` runs
`zed ssh://<alias><folder>` - only a `zeditor` or `zed` that says it is Zed, never ZFS's daemon of the same name -
writes no Zed setting, keymap, task or trust of the person's, and never `trust_all_worktrees`. It writes one task for
the person to start, **Claude (aw code)**, into `.zed/tasks.json` in its own directory on the VM, never a
repository's: fixed text, with no tag, which runs the shared helper `claude-start.sh` by path. The file's first line is
the product's ownership marker, and a `tasks.json` there without it is someone else's: left as it is, and said. The
helper starts a fresh `claude` where a `claude` of a terminal already has the folder open, so two never write one
transcript, and reads Claude Code's registry with an isolated Python (`python3 -I`), so no `json.py` or other module
of the folder - a repository's root, often - runs in place of the standard library's.

The product binds no key and publishes no tag: Zed's spawn by tag starts every task that carries it, a repository's in
the window too, so a published tag would be a trigger any cloned repository, or a Claude talked into it, could plant.
Why the terminal comes before Zed's Agent Panel, whose Claude Agent runs on the VM with a Claude Code of its own, is
[§15.4](decisions.md#154-more-than-one-editor-and-hypervisor-one-of-each-at-a-time); what the person decides in Zed -
its trust, a key of their own, the files it shows - is [What Zed decides](../guides/zed.md#what-zed-decides). Zed's
remote server, in the VM's `~/.zed_server`, and that agent, in `~/.local/share/zed/`, are the VM user's to replace, as
VS Code Server's is.
