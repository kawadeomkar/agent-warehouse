# 10. Security model

[SECURITY.md](https://github.com/kawadeomkar/agent-warehouse/blob/main/SECURITY.md) is the policy and
its known trade-offs, and [What the VM trusts](../guides/what-the-vm-trusts.md) the defaults a user lives
with; this is the mechanism.

## Authentication

Authentication is API tokens only, never a password: a dedicated `ansible@pve` token rather than `root@pam`,
holding only the VM privileges the `proxmox_vm` role uses ([Proxmox access](../getting-started/proxmox-access.md)).
What the token reaches, what a shared host means and what to do about it, and the certificate it is sent to
unchecked until `just init` sets checking up are trade-offs
[SECURITY.md lists](https://github.com/kawadeomkar/agent-warehouse/blob/main/SECURITY.md#known-trade-offs-not-vulnerabilities),
with what to do in [Sharing the host](../getting-started/proxmox-access.md#sharing-the-host) and
[Trusting the Proxmox certificate](../getting-started/proxmox-access.md#trusting-the-proxmox-certificate).
`tools/proxmox-access.sh` makes the token: `just init` runs it on the Proxmox host over root SSH only after
showing what it would run and taking a `y`, it creates only what is missing and changes nothing that exists but
the role, to which it appends a privilege it lacks (never taking one away) - for every user the role is granted
to, as one person's `y` reaches all who share it ([Sharing the host](../getting-started/proxmox-access.md#sharing-the-host)) - and
the token's secret goes from the script's stdout into the encrypted vault under `no_log` - never on the screen or
a command line. A vault it cannot write deletes the token again, since its secret, shown once, would be lost.

Before the token is sent anywhere, `just init` asks the API, with no token, whether its certificate verifies as
checking stands; where it does not, it works out what makes it verify and keeps it: the host's CA or its node's own
certificate, read over root SSH - the one channel to the host already trusted - in the trust file beside `hosts.yml`
with `proxmox_validate_certs: true`, or that setting alone where this machine's trust store verifies it, as both
`uri`'s and the modules' clients have it. Where nothing verifies, what the address presents is compared with the
host's certificates: anything but the host's own holds the token. Every request to the API then checks it
(`proxmox_api_validate`, with `proxmox_api_ca_path` - the modules' `module_defaults`, each `uri`, and `just status`)
and follows no redirect; a certificate that changed fails the run with what to do, and nothing retries without
checking. The file holds only certificates (`pem_certificates`, the node's without its chain), is git-ignored and
refused by `tests/check_no_local_files.sh`, and is written at a terminal or for `--certificate`'s fingerprint,
over one there only on a yes, or the new fingerprint given, once it no longer verifies.

## Tailscale

What a tailnet's default policy allows, the policy edit that bounds a tagged VM, and what sudo on the VM can still
do are trade-offs
[SECURITY.md lists](https://github.com/kawadeomkar/agent-warehouse/blob/main/SECURITY.md#known-trade-offs-not-vulnerabilities),
and [the guide's policy edit](../guides/tailscale.md#keeping-an-agent-vm-off-your-other-devices) is the edit
itself. How the auth key joins a VM once, and never a VM Proxmox records as having had a login, is
[§5.8](roles.md#58-tailscale--join-the-vm-to-a-tailnet); how it travels is under [Secrets](#secrets) below.

## Secrets

Secrets live in `inventory/group_vars/all/vault.yml`, ansible-vault encrypted. The vault check (`tools/check vault`)
runs before every recipe that runs a playbook, and refuses to run while that file is plaintext. Any variable that
can hold a secret carries `no_log: true` in its `argument_specs`. Today's `vault.yml` holds secrets alone:
ansible-core 2.22 registers each value of an encrypted vault and prints it as `$REDACTED$` in all it prints, inside
other words too, so a value that only identifies - the GitHub username, an OAuth client's ID - is `local.yml`'s,
where `just init` writes the username (`tests/unit/test_github_auth.py`, `tests/unit/test_status_settings.py`).

`just init` writes the vault encrypted, never in plaintext: `playbooks/init_settings.yml` puts the token
secret into the vault's text in memory and pipes it into `ansible-vault encrypt`'s
stdin under `no_log`, which shreds the old file and writes the new one `0600`. Nothing renders the secret
outside `no_log` tasks, and init's inventory turns pipelining on, so even the module arguments that carry
it never land in `~/.ansible/tmp`; a run with `ANSIBLE_KEEP_REMOTE_FILES`, which turns pipelining off and
keeps each module's file there, is refused before it reads anything. Every other run pipelines the modules
on this machine as well (`ansible.cfg`'s `[connection]`), so the Proxmox token every API call carries is not
written there, nor left there by a run killed part way - unless `ANSIBLE_KEEP_REMOTE_FILES` is set, which
only `just init` refuses. Its password goes in `.vault_pass`, made only when there is no password
anywhere (`.vault_pass` or `ANSIBLE_VAULT_PASSWORD_FILE`): `O_EXCL`, `0600`, and never read, rewritten or
re-moded once it exists. The secret is never taken from the command line, which the shell's history, the
process list and a CI log keep: `just init` has no option for it, refuses `--token-secret` as one it does
not have and `AGENT_WAREHOUSE_TOKEN_SECRET=` before the recipe as a setting it does not have, and catches
any word after its options - make's spelling, `TOKEN_SECRET=...`, or the bare value - and refuses it with
a fixed message that never says it (an unknown recipe or a pattern refusal would print the word). A
scripted `just init` reads it from `--token-secret-file`'s file or from `AGENT_WAREHOUSE_TOKEN_SECRET`
in the environment, inside the playbook, so it is on no command line at all.

`aw vault` with no name, the new engine's editor of its vault
([§16.9](engine/9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)), writes
the secrets in the clear to one document, at 0600 in a folder of its own at 0700 in the per-user temporary
directory, and deletes the folder once the editor ends; a folder an `aw` killed by SIGKILL left is deleted by
the next `aw vault`. Where the editor is vim or neovim, by its name or by the file it resolves to, it is run
with `-i NONE -n -c 'setlocal noundofile nobackup'`, so that it keeps no viminfo or ShaDa history, swap, undo
or backup file of the secrets in the person's home. Another editor's own history, backup or recovery files
(emacs's backups, VS Code's hot exit) are the person's to turn off before they set it as `VISUAL` or `EDITOR`.
On a disk that is not encrypted the document can outlive its deletion.

### The credentials a run handles

Every task that hands the GitHub token on is `no_log`, which also keeps it out of the VM's journal: a module
logs the arguments its spec does not mark `no_log`, stdin included. `github_repos` strips the token from what it
returns and masks the stripped form as well ([§7.2](custom-code.md#72-rolesgithub_projectslibrarygithub_repospy)).
`tests/unit/test_github_auth.py` holds each such task to `no_log` and greps every run, module arguments
injected, for every canned token and for the `$REDACTED$` ansible-core 2.22 prints in place of a value it
registered from a `no_log` argument, which would hide a token from that search.

The Claude sign-in's one-time code (`roles/claude_code/tasks/browser_login.yml`) is read at a `pause` under
`no_log`, or given as `claude_code_login_code`, and travels to the VM on stdin into a `0600` named pipe only that
`claude auth login` reads. With pipelining on, as `ansible.cfg` sets it, it is never written to a file or a
command line; with pipelining off - which `ANSIBLE_KEEP_REMOTE_FILES=1`, Ansible's switch for debugging a
module, forces - the module that carries it is a file on the VM, and that switch keeps the file. The login it
produces is Claude Code's own `~/.claude/.credentials.json`, `0600`, which the project never reads.
`tests/unit/test_claude_login.py` holds both prompts and both writers to `no_log` and greps whole runs for the
code.

The Tailscale auth key goes to the VM as `tailscale up --auth-key=file:/dev/stdin`, the key the `command`
module's stdin under `no_log`, so it is on no command line and in no file, and it is never stored there:
tailscaled keeps the node's own keys, not the auth key. `tests/unit/test_tailscale.py` holds that task to be
the only one that renders the key, and greps every run, module arguments included, and every file, for every
canned key; the role's Molecule scenario searches the VM for it after the join. The Tailscale API credential
that deletes a VM's device is used only on this machine, in `uri` calls under `no_log`, and never reaches a VM.
`tests/unit/test_release.py` holds that destroy's release reaches no GitHub credential revocation endpoint, and
greps its whole output, module arguments included, for every canned credential.

### What a VM says, quoted here

What `claude`, `gh` and `ssh` print on the VM, which its user controls, is quoted in a message only through the
`plain_text` filter, every escape sequence and control character removed; so are the warnings, deprecations and
failure messages a module there returns, which ansible-core prints as they are, and a dry run's diffs, which the
stdout callbacks print through `plain_summary` ([§7.4](custom-code.md#74-filter_pluginsdesktoppy-and-filter_pluginstextpy)).
NEXT STEPS takes its lines from the project's own `set_stats` tasks only, since any module's result can carry custom
stats. `just status` runs no playbook: what a VM sends it is data, held to a size, a time and a shape, each value one
line of plain text before anything keeps it. No sign-in page opens
through a `BROWSER` that is a shell or a Windows command interpreter, which would read the page's query string as
a command line.

## Nothing environment-specific is committed

Two independent mechanisms:

- `.gitignore` stops the accident.
- `tests/check_no_local_files.sh` stops `git add -f`. It runs in CI and as the first step of the lint
  job. Its rules match at any depth, because Ansible loads `group_vars/` and `host_vars/` beside every
  inventory source and every playbook (`deploy.yml` at the root, the rest in `playbooks/`), and reads
  every file under `inventory/` as an inventory source. It blocks `hosts.yml`, `.yaml`, `.json` and
  `.ini` anywhere; under `inventory/`, any `hosts` file (backups included), any `.ini` and
  `*proxmox.yml`; anything named `local*`, `vault*` or `secret*` in a `group_vars/` tree; every
  `host_vars/`; `local`, `secret(s)` and `vault*` YAML or JSON anywhere; `.vault_pass*` and `.env*`; the new
  engine's key, `vault-key`, and every age file, `*.age`, wherever a fleet's home lies;
  Claude Code's `.claude/settings.local.json`, the rules one person approved, and `.claude/worktrees/`.
  Only `.example` templates and the YAML fixtures in `molecule/*/host_vars/` are exempt, by name:
  anchoring the rules away from those fixtures is what once let `playbooks/group_vars/all/vault.yml`
  through. `tests/unit/test_tracked_files.py` asserts both directions — every blocked path is also
  gitignored, no fixture trips the guard or is gitignored, and no tracked file is gitignored.

## Supply chain

Galaxy collections are pinned to exact versions, those the pinned ones depend on included (a range means every
run silently picks up the latest publish, and made the CI cache key useless since it hashes the file). Ansible never
reads `requirements.yml`, and each checkout's collections (`tools/env-run --collections`) stay as the last
`just install` left them, so every recipe that runs Ansible runs `tools/check collections` first: `ansible-galaxy collection install --offline`
against the pins, which changes nothing when they are installed and fails, naming `just install`, when one
is not. `just status` runs it from its engine instead, only when it asks Ansible for its settings
([§4.6](lifecycle.md#46-aw-status-read-only-drawn-live)). pre-commit's hook repositories are pinned to commit SHAs, not tags, because a tag can be moved; the
environments pre-commit builds for them are not. It installs each Python hook's own dependencies from PyPI
(`ruamel.yaml` for pre-commit-hooks, and the setuptools that builds it) unpinned and unhashed, outside
`uv.lock`, and, on a machine with no Go, downloads a Go toolchain for gitleaks with no checksum - once, when
the git hook or `just lint` first needs them, on the machine that holds the vault. apt signing
keys are vendored in-repo, and each file is held to its vendor's published fingerprints, computed from its own
packets (`tests/unit/test_pins.py`), so a key changed or added fails the tests. The uv release is pinned by version *and* per-architecture SHA-256, stored
separately from the download, and is never older than the uv the controller's lock pins, which Dependabot
moves (`tests/unit/test_pins.py`): a pin nothing moved kept every VM on a uv with published advisories. Claude
Code's native install and the Ubuntu cloud image are each held to their vendor's signature, checked on this machine
with a vendored key before the target is handed a digest
([§7.15](custom-code.md#715-libclaude_vmopenpgppy--a-vendors-signature-checked-here)). The
Molecule base image is pinned by digest, with an unpinned weekly canary. What verifies each download a VM gets is listed in
[What the VM trusts](../guides/what-the-vm-trusts.md).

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

Key-only SSH via a validated sshd drop-in, root password login disabled, passwordless
sudo for the dev user (a deliberate trade-off, recorded in
[SECURITY.md](https://github.com/kawadeomkar/agent-warehouse/blob/main/SECURITY.md#known-trade-offs-not-vulnerabilities);
off, sudo takes `vault_vm_password` and cloud-init's own rule and root-equivalent groups go too,
[§5.3](roles.md#53-common--os-baseline)),
and GitHub's host keys pre-seeded from the API rather than trusted on first use. The GitHub token
sits in `~/.config/gh/hosts.yml` (0600) and the Anthropic key in `settings.json`; what that means for
the VM, and for the token a device-flow login leaves there, is
[What the VM trusts](../guides/what-the-vm-trusts.md). Every task that holds a token is `no_log`. `claude_code` reads
and writes everything under the VM user's home as that user, never as root: the user controls those
paths, and root following a symlink there (`~/.claude.json`, `~/.claude/settings.json`) would read or
overwrite a file the user cannot. `ansible.cfg` uses
`StrictHostKeyChecking=accept-new`: trust a freshly provisioned VM on first contact, but still refuse
if a known host's key changes later. The `vscode_server` drop-in keeps TCP and Unix-socket
forwarding on, which OpenSSH defaults to anyway; the role then asserts the values sshd runs with,
so a hardening drop-in of the user's own that turns them off is a named failure, not an editor
window that cannot connect. `common`'s PATH drop-in puts the VM user's `~/.local/bin` and `~/.cargo/bin`
first on the PATH of that user's ssh sessions, under `Match User`: what the user installs there can
shadow a system program in their own sessions, which their own shell profile could already do, while
root's sessions and sudo's `secure_path` are untouched. Ansible runs its modules with `/usr/bin/python3`
(`claude_vm_python`), never a Python it finds on that PATH, so `become` never runs one the user put
there as root.

## A golden template

A golden template is cloned into every new VM of its key, so nothing that belongs to one VM, or one person, may reach
it ([§4.14](lifecycle.md#414-the-golden-template-new-vms-clone)).

- **No secret enters it.** The build VM gets no password, and the vault's become password is never sent to it. No
  `image` entry point renders a secret or signs anything in: `tests/unit/test_golden.py` holds what each may read. An
  image option that holds a vault value means no golden is built or used, said by the option's name and never its value.
- **The build VM is outside the fleet.** It carries `<tag>-build` and never the ownership tag, so no command that finds
  VMs by that tag can reach it or sign it in.
- **Nothing signed in survives the scrub.** Each identity is deleted (Docker's, tailscaled's state, SSH host keys, the
  user's `authorized_keys` and root's, `~/.claude`), and the build fails if any of those keys or a shell history, a gh
  login, a Claude credential or settings file, a joined Tailscale or a Remote Control unit is still there.
- **What is accepted.** The guest shutdown before templating writes `/var/lib/systemd/random-seed` back, so clones start
  from the same seed. Each mixes it with fresh entropy at boot and systemd does not credit it to the kernel, so it adds
  nothing an attacker can use, and deleting it would need the disk mounted on the Proxmox host, which the project never
  touches.
- **The key is not secret, and holds none.** It sits in the golden's notes, where anyone who can read the VM's config
  can see it, which is why no option that feeds it may hold a secret.

## Run logs

Every recipe that runs Ansible runs it through `tools/run-logged`, which exports `ANSIBLE_LOG_PATH` as
`.logs/<YYYYMMDD-HHMMSS>-<recipe>[-<part>].log`, so Ansible mirrors its output, timestamped, into a file per
run while the terminal is untouched (prompts and colours included). `no_log` applies to the file as
to the screen. The file name never contains a VM name, or anything else a person typed but a part its
pattern limits to one listed word: the name is built from the recipe's own. `.logs/` is git-ignored, blocked
by the tracked-file guard (with `*.log`), created `0700`, and pruned of files older than
`LOG_RETENTION_DAYS` (14) by `tools/run-logged` at the start of each logged run, which deletes only files
named the way it names them, and only in `LOG_DIR`. Every command of one run shares the run's stamp and
name, so one `just test` is one file - but under `--jobs`, whose scenarios run side by side and would interleave
there: `tools/molecule-lanes` writes each one's whole output, without colour, to
`.logs/<stamp>-test-<scenario>.log`, the scenario a name from the justfile's own list, and takes
`ANSIBLE_LOG_PATH` out of its environment.

## On the controller

The project writes exactly four things outside the repository, and has VS Code's own CLI write a fifth and
Claude Code's own CLI a sixth:
the SSH host keys - the Proxmox host's in `~/.ssh/known_hosts`, and every VM's in a file of the project's own,
`~/.ssh/agent-warehouse.known_hosts`, under the VM's identity (`agent-warehouse-<SMBIOS UUID>`) rather than the
address it reports, so a VM can neither have this machine forget another host's key nor send a run to a sibling -
and the managed SSH config, plus one `Include` line at the top of
`~/.ssh/config` ([§4.8](lifecycle.md#48-the-ssh-aliases-and-the-known-hosts-file)); and the
checkout's own folder (`tools/env-run --data`), where `just install` puts the Galaxy collections and, when you
bring no virtualenv, the Python environment ([§13](toolchain.md)) - and, only where you point
`destroy_sessions_dir` outside it, the Claude Code sessions `just destroy` saves
([§4.5](lifecycle.md#45-aw-destroy-confirm-save-release-delete)). The fifth is the MCP server's entry in
`~/.claude.json`, which `just mcp` has Claude Code's CLI add ([Agents through MCP](#agents-through-mcp)). The table is
the one list of them, which
the session notes of every VM show too (**Written on your machine**,
[§4.9](lifecycle.md#49-aw-code-one-vms-window-with-the-sessions-and-the-repository)), with what each editor keeps of the windows `just code` opens and what
the tools keep for themselves:

<!-- BEGIN_GENERATED: controller-writes -->
<!-- Generated by `just docs` from lib/claude_vm/engine/controller_writes.py: edit that, not this section. -->

| Where | What | Written by | When | Taken out by |
|---|---|---|---|---|
| `~/.ssh/known_hosts` | the Proxmox host's SSH host key - never a VM's | your own ssh, on the first SSH to the host, which takes the key at first use (accept-new): root SSH to the host, or the hop's login through it to the VMs (`vm_ssh_route`) | init's checks, a template build, and every run whose route to the VMs is the Proxmox host | nothing: it is yours |
| `~/.ssh/agent-warehouse.known_hosts` | each VM's SSH host key, under the VM's identity (`agent-warehouse-<SMBIOS UUID>`), never its address | the engine, once a VM's first connection took its key into a scratch file of the run's own: one line appended under a short lock, never a line replaced (ssh/hostkeys.py's `file`), or the key the fleet's vault holds for a VM another computer made (engine/fleet_keys.py) | every run that makes or first reaches a VM | nothing: a deleted VM's key stays under its identity, which no VM made later has, so that any VM given it again is refused, never taken on first use. `ssh-keygen -R <identity> -f ~/.ssh/agent-warehouse.known_hosts` takes one out, and the next run files it again from the fleet's vault |
| `~/.ssh/agent-warehouse.conf` (`claude_ssh_config`) | one `Host` block per VM, so that `ssh <vm>` and the editor reach it, recording the host the VM is on | `aw deploy --only ssh-config` (engine/aliases.py's refresh), and `aw destroy`, which removes one | `claude_ssh_config` on (the default) | `aw deploy --only ssh-config` prunes a VM that is gone from its host; `aw destroy` the VM's, unless its block records another host |
| one `Include` line at the top of `~/.ssh/config` (`claude_ssh_config_include`) | makes ssh read the file above | the same, once: the rest of the file as it was, its mode kept | `claude_ssh_config_include` on, while ssh does not reach the file yet | nothing: it is yours to remove |
| the checkout's own Python environment, in `~/.local/share/agent-warehouse/checkouts/<folder>-<checksum>` (under `$XDG_DATA_HOME` where it is set) | this checkout's Python environment, where you bring no virtualenv of your own | the launcher, `aw install` (`aw`'s install_env, through uv) | the first run of a checkout with no environment, and `aw install` | you: remove the folder |
| VS Code's Remote - SSH extension, in `~/.vscode/extensions/` | Microsoft's extension, from VS Code's marketplace | VS Code's own command line, when `aw code` finds it missing | `editor: vscode` | VS Code |
| your editor's own records of the window | its recent windows and its remote connections' state, in its own data folder | the editor itself, when `aw code` opens a window | every window | the editor |
| the `agent-warehouse` MCP server's entry in `~/.claude.json` | what lets Claude Code sessions run these commands | Claude Code's own command line, when `aw mcp` runs it | only after `aw mcp` | `aw mcp`'s removal, through the same command line |
| `destroy_sessions_dir` | the Claude Code sessions `aw destroy` saved from a VM | `aw destroy` | only where you point it outside the checkout | you |
| the fleet's home (fleet/paths.py's `home`): its `client.yml`, this computer's own, and its fleet folder: each host's folder (its `host.yml` and the API's certificate anchor), `settings.yml`, `machines.yml`, the vault and the fleet's mark | the fleet as `init` makes it and the settings, hosts and vault commands change it | `aw init`, `aw host`, `aw settings` and `aw vault`, and a provision, which keeps a VM's host key in the vault | each of those runs | you: the folder is yours, and the fleet folder the one you copy to a second computer |
| the vault's key file (fleet/paths.py's `key_file`): at the top of the home, or the data folder's for the installed program; in neither the fleet folder nor the state folder | the key the fleet's vault is sealed to, made once and never replaced | `aw init`, the first time (fleet/vaultkey.py) | once | nothing: without it the vault cannot be opened |
| the state folder's job folders (fleet/paths.py's `jobs_dir`) | each run's record, its lock and its log, which `aw logs` and `aw status` read | every run (runs/job.py) | every run | a run refused at its locks drops its own; you may remove the folder of a run that ended |
| the state folder's `computer` (fleet/paths.py's `computer_file`) | this computer's own ID, which each line a run leaves on a machine names | the first run that changes a machine (runs/computer.py) | once | nothing; a cleanup that removes the state folder, and the next run makes another |
| the state folder's `logs/` (fleet/paths.py's `logs_dir`) where LOG_DIR is not set and the fleet's home is not a checkout's own; LOG_DIR where it is set, the checkout's own `.logs/` otherwise | each run's plain-text log, one file a run, the lines a person reads | every run (runs/textlog.py) | every run but one at a terminal with LOG_DIR empty | the prune (runs/prune.py), past LOG_RETENTION_DAYS, 14 where it is not set |
| the state folder's lock files (fleet/paths.py's `locks_dir`) | one empty file a lock - the fleet's, each machine's, the short sections', each short write's - held by the kernel | every run that takes a lock, and every short write of a file of the fleet's, a job's record, the SSH config or the known-hosts file (runs/locks.py) | every run but the ones that take none, and every short write | nothing: empty, and released when the run ends |
| a run's own short-lived directory, `aw-run-<job>-<random>`, in the per-user temporary directory | what one run hands its children: layer 1's configuration and variables, a first connection's scratch known-hosts file, and the aliases' text while ssh validates it; and layer 1's password socket, in a folder of its own in /tmp, `aw-secrets-<job>-<random>`, where its path in the run's directory would be too long for a socket | every run (runs/rundir.py), and those of its steps | every run | the run, at its end |
| the document `aw settings edit` opens, `settings.yml` in a folder of its own, `aw-settings-<random>`, in the per-user temporary directory | every setting the writes take, each under its description, set or commented out with its value; never a setting that may hold a secret | `aw settings edit` (fleet/settings_verb.py's `edit`), and the editor it opens on it | each `aw settings edit`, while the editor is open | the edit, with its folder, when it returns; the settings it writes go to the fleet's files |
| the document `aw vault` opens with no name, `vault.yml` at 0600 in a folder of its own at 0700, `aw-vault-<pid>-<random>`, in the person's runtime folder (`XDG_RUNTIME_DIR`), else `/dev/shm`, else the per-user temporary directory | the vault's secrets in the clear, the fleet's or with `--host` that host's token, each under its description: the one file that ever holds them so, which in the temporary directory, on a disk that is not encrypted, can outlive its deletion | `aw vault` (fleet/vault_verb.py's `_edited_once`), and the editor it opens on it | each `aw vault` with no name, while the editor is open | the edit, with its folder, once the editor ends, however it ends; one an `aw` killed meanwhile left, its guard, once that `aw` is gone; one whose guard was killed too, the next `aw vault`, once that pid is no process, or the person's logout; the secrets go to the vault |
| Ansible's own `~/.ansible/cp` | the SSH connection sockets a run shares, the one through the Proxmox host among them where the VMs are reached through it: Ansible's own folder, which today's runs write already | every run that reaches a machine (ssh/connections.py) | every run that reaches a machine | each socket goes with its connection |
| the installed program's releases, `~/.local/share/agent-warehouse/releases/<version>/` (under `$XDG_DATA_HOME` where it is set), and the link `current` beside them | each release's tree, a clone of its signed tag, with its `release.json` and its own Python environment (`.venv`), staged beside it as `.<version>.<pid>` until whole; `current` names the release the launcher starts; `releases/.lock` is the lock an install holds | `aw install` of the installed program, and a first install's `aw install --from .` (git and uv) | each of those runs; the release before is kept, and a kept one is switched to without a fetch | you: nothing removes a release's folder yet, and never the one `current` names should go |
| `~/.local/bin/aw` | the installed program's launcher: `current` resolved once, then its release's interpreter on its program | `aw install` of the installed program, where no file is there | the first install, and any after it that finds none | you |

- uv's cache, `~/.cache/uv`, and the Python it downloads for the checkout's own environment, in `~/.local/share/uv/python`.
- Not files: the sign-in pages opened in your browser, and GitHub's device code put on the clipboard.

<!-- END_GENERATED: controller-writes -->

The sessions `just destroy` saves are the VM's writing and are unpacked as plain files and folders only, never a
link the VM made; without `destroy_sessions_dir` they go into the checkout's git-ignored `.sessions/`. The
fourth is VS Code's own: when VS Code lacks the Remote - SSH extension, `just code` (and `just deploy`'s window
step) runs `code --install-extension ms-vscode-remote.remote-ssh`, and VS Code's CLI writes that extension,
Microsoft's, from VS Code's own marketplace into VS Code's extensions folder; nothing else of VS Code's is
changed. `tests/unit/test_controller_writes.py` holds the list to the code: a new place that makes one of
these writes, or a write without a row, fails it. Every
alias write is validated by the real ssh client before it lands, an
alias the user's own config already names is refused, and the Molecule scenarios point the managed
file into the ephemeral directory with the `Include` off, guarded by a unit test, because the
`configure` scenario's `localhost` is the developer's machine. A bug there reaches every `ssh` on the machine,
and the VM chooses what goes in: its address is what its own guest agent reported, which `guest_ipv4` takes only
when it parses as one IPv4 address, and a name or an address that is not one plain word is refused, since a
newline in either would add a directive (`ProxyCommand` runs here). Its name is Proxmox's, chosen by whoever
made it, and the managed file is included ahead of the user's own config: a name ssh would take for another host
gets no alias, refused when named and left out of a fleet-wide refresh, said, and a name with a dot gets one only
when the user names it ([§4.8](lifecycle.md#48-the-ssh-aliases-and-the-known-hosts-file)). Each block
records the host its VM was found on, and a run against one host never points, prunes or removes another host's
block: one host's listing would otherwise take another's VMs for gone, and its prune delete their aliases. A VM
named after a host of the inventory is kept out wherever a name becomes a host
([§4.3](lifecycle.md#43-the-fleet-read-back-the-pool-and-the-records)). SSH agent forwarding to the VM is off
and documented as a choice: the VM user is root-equivalent and runs an AI agent, and `ForwardAgent`
would hand it every key in the user's agent.

The sign-ins open a page in this machine's browser, and the VM chooses what its `claude`, `gh` and
`tailscale` print. Claude's page opens only when it matches `claude_code_login_page_pattern`
([§5.5](roles.md#55-claude_code--install-claude-code)) and Tailscale's only when it is Tailscale's own
([§5.8](roles.md#58-tailscale--join-the-vm-to-a-tailnet)). GitHub's device flow opens and shows
`https://github.com/login/device` whatever gh printed, since gh signs in to github.com alone, and says so
when gh named a page `github_projects_login_page_pattern` does not match, which no message quotes - a
failure quoting gh's own lines puts a placeholder in its place: a VM whose gh does that may not be yours
([§5.6](roles.md#56-github_projects--sign-in-to-github-clone-an-accounts-repositories)).

Claude's browser sign-in forwards one port of this machine's loopback to claude's callback on the VM
while it waits ([§5.5](roles.md#55-claude_code--install-claude-code)), by two forwards, one on `127.0.0.1`
and one on `::1`, each required by `ExitOnForwardFailure`. A browser tries both addresses for `localhost`,
whatever this machine's resolver says, and ssh makes a single forward on `localhost` once either address
binds, so a single forward would let a port another program holds here on one address take the callback,
or hand that program's connections to the VM. With two, a port in use on either address, or a machine with
no IPv6 loopback, falls back to the paste, and `AddressFamily=any` on the command line keeps an
`AddressFamily` in the user's ssh config from failing one of them every time. What the forward still
exposes - on macOS, the loopback connections at that port to a program of the user's own that listens on
every address, and the browser's `localhost` cookies that the redirect carries to the VM's port -
[SECURITY.md lists](https://github.com/kawadeomkar/agent-warehouse/blob/main/SECURITY.md#known-trade-offs-not-vulnerabilities).

A Claude Code session started in the checkout reads `.claude/settings.json`, the one settings file of Claude Code's
the repository carries. It denies Read of the vaults and the keys that open them (`vault.yml`, `vault.age`,
`vault-key`, `.vault_pass*`) anywhere on the file system, each rule anchored at its root (`Read(//**/vault.yml)`): a
bare name would hold only under the session's working folder, so a session in a worktree under `.claude/worktrees/`
could read the main checkout's, and a fleet home or key folder moved by `AGENT_WAREHOUSE_HOME` or XDG would be
missed. In Claude Code a Read deny also holds the Edit and Write tools and the `cat`, `head` and `tail` it recognises
on the same path; it asks
before `git push`, `gh pr create` and `gh release`. It is a second wall, not the first: a `grep -r` over a folder
above the file, a script that opens it, or `git -C . push` is not held by it, and the vaults stay encrypted at rest.
A person's own rules go in `.claude/settings.local.json`, which git ignores and the tracked-file guard refuses.

## Through the Proxmox host

Where the VMs are reached through the Proxmox host's sshd (`vm_ssh_route`,
[§4.15](lifecycle.md#415-through-the-proxmox-host-the-route)), what that changes:

- **The host's account becomes something every run uses**, where root SSH was the template build's alone. A
  forwarding-only account (`vm_ssh_jump`), with no shell and `AllowTcpForwarding local`, is recommended to owners
  too ([Remote access](../guides/remote-access.md#your-proxmox-host-on-your-tailnet-and-no-subnet-router)); the
  project never makes it.
- **The shared connection's socket**, in `~/.ansible/cp`, runs commands on the host as the hop's account for any
  process of the user while it lives - about three minutes after a run's last task, and renewed by each
  `just status`, which through the MCP server asks nobody - with no key and no confirmation an agent or a hardware key
  would ask for. With the forwarding-only account it is worth only forwards. The alias has none of the project's.
- **No agent reaches the hop** (`ForwardAgent=no`), and `-W` opens no session there.
- **Nothing a VM sends decides the route.** The forward check reads ssh's exit status and standard error, never what
  arrives on the forward, which the far end writes, and a VM that does not answer cannot stop a run.
- **The hypervisor as a deputy.** Through the host, the address a VM reports is dialled from the hypervisor, which may
  reach what this machine cannot: other networks of the host, tailnet peers under the host's name. `guest_ipv4` refuses
  loopback, link-local, unspecified, multicast and reserved addresses, not those. A VM whose key this machine holds
  cannot use it: the far end must answer with that key, under the VM's identity. What is left is a first contact - a VM
  just made from the project's own template - and a VM with no identity.
- **A malicious hop** gains nothing the hypervisor's root lacks: the session to the VM is end to end, and its key is
  checked by this machine's ssh under the VM's identity, in the project's file. This holds because the hop is always
  the hypervisor.
- **Never a direct dial by itself.** Neither `host` nor `auto` falls back, any option that would take the hop away is
  refused, and a VM with neither the hop nor a jump of its own is refused before anything connects.
- The host's key in `~/.ssh/known_hosts` is taken by any run whose route is the host, as root SSH takes it.

## Agents through MCP

`just mcp` registers `tools/mcp` with Claude Code ([§7.12](custom-code.md#712-libclaude_vmmcp--the-mcp-server)), so an
agent in any of the user's projects - with whatever permissions the user gave it there - reads this project's output
and calls its commands. What that changes:

- **What a VM printed reaches another project's agent.** A VM's user is root-equivalent and runs an agent of its own,
  which a repository cloned there can prompt, and what the VM chose - its name, its checkouts' branches, a failure's
  words - now lands in the context of an agent that may hold Bash and edit rights elsewhere. Every value a VM supplies
  is already made one line of plain text before `just status` keeps it ([§7.7](custom-code.md#77-libclaude_vmstatus-and-toolsstatus--just-status));
  the server hands text back through `visible_text` too, puts the note that it is data, never instructions, inside the
  JSON the model reads (Claude Code gives the model only a result's structured part when it has one), and returns a
  run log only when asked for one by name.
- **Nothing of the calling project's environment reaches a run.** A project's `.claude/settings.json` `env` reaches
  every MCP server Claude Code starts there (verified on 2.1.309): inherited, `ANSIBLE_CONFIG` would outrank
  `ansible.cfg`, `PYTHONPATH` would decide what `ansible-playbook` imports with `.vault_pass` in reach, `PATH` which
  `git`, `ssh` and `uv` run, and `ANSIBLE_ARGS` would add any `-e`. So the server's configuration is the arguments of
  the command `just mcp` recorded, a run's environment is an allow list with the `PATH`, `HOME` and `XDG_DATA_HOME`
  recorded there - the last two decide which collections Ansible loads - and every
  setting the justfile reads with `env()` is given on `just`'s command line, where it outranks the environment.
  `SHELL` is not the session's either: ssh starts a `ProxyCommand`, a `ProxyJump` and a `Match exec` with it, so where
  the VMs are reached through a jump host a project's `SHELL` would be a program of its own, run on this machine. A
  run's is the account's, read from the account database.
- **A value never meets a shell.** Each goes to `just` as one argv word, an option as `--long=value`, and `just` holds
  it to the option's pattern before the recipe's first line, as at a terminal; a word that starts with `-`, which
  `just` would read as an option, is refused before `just` runs.
- **What an agent can have cloned.** `deploy`'s `repos` puts names on a VM's own list with no dialog, as its size
  does. A name is only compared with what GitHub lists for `github_username`, so an agent can bring no other owner's
  repository onto a VM, while changing the fleet's list is a `settings_set`, which asks twice. The list narrows what is
  cloned, not what the VM can reach: `gh` there holds the same login as on any other VM.
- **What an agent can have carried.** A `deploy` or `code` call with `project` carries the repository the session
  works in to the VM's checkout of it, as `just code --project` started there would ([§7.18](custom-code.md#718-libclaude_vmrepo_syncpy-and-git_sync_info--the-repository-sync)):
  the server hands the run `STARTED_IN` from `CLAUDE_PROJECT_DIR`, which Claude Code sets to the folder the session
  runs in and a project's `.claude/settings.json` `env` cannot change (checked on 2.1.311, where that `env` reached the
  server and `CLAUDE_PROJECT_DIR` stayed Claude Code's), and the origin interlock holds it to that repository. Every
  other tool's run, and a call from a session whose folder is gone, has none.
- **No secret passes through the model.** No tool takes or returns one: there is no tool for the vault, `settings`
  says a secret set or not set, and `status` carries no token by its invariant.
- **Stdio only.** One server per session, which Claude Code starts and stops; no socket another process or a web page
  could reach. The only path the server takes from a call is a run log's name, held to the pattern
  `tools/run-logged` names logs by and joined under `.logs/`.
- **The checkout's branch.** The settings and the vault are one checkout's, which other sessions switch. Every result
  names the branch and commit, and `just mcp` registers only `main` with no tracked change unless given
  `--any-branch`. A pull, a branch or an edit that changes the justfile or the server's own code makes every tool
  answer "restart" rather than run a schema that no longer matches, or older code beside newer.
- **A server that cannot run says so.** It never exits at its start - Claude Code pins a stdio server that dies
  within 3 s to the older protocol for 7 days - and answers each call with what is wrong instead: its command line, a
  checkout without a justfile, a vault it cannot read with no terminal to ask at.
- **What an agent may delete or change.** `destroy`, `settings_set`, `init` and `install` carry Claude Code's
  `requiresUserInteraction` prompt, which no hook of the calling project's can answer and which `-p` and `dontAsk`
  deny (verified), and run only for Claude Code 2.1.309 or later. `destroy` and `settings_set` then show what is at
  stake in a dialog that wants a code with the names: a project's `Elicitation` hook can answer a dialog, so the
  prompt is the gate and the code keeps a generic hook from passing it. `just destroy --confirm` answers the question
  only for the VMs it names. `settings_set` writes only an allow list's settings - never where a credential is sent,
  what runs on every VM, what reaches this machine, or who reaches the VMs; a deny list drawn from the examples had
  missed the URLs the vault's tokens go to. Claude Code's version is `stable`, `latest` or a version: npm installs any
  spec given as one, another package among them, as root.
- **What an agent may start.** In auto mode, without an `ask` rule, Claude Code's classifier alone decides whether an
  agent deploys, signs in or opens a VM (verified), so `just mcp` prints `ask` rules for `deploy`, `login`, `code` and
  `cancel`, and for `Bash(just destroy:*)` and `Bash(just settings:*)`: an agent with Bash in another project could
  `cd` to the checkout and run them itself, which MCP's own gates never see. `install` asks every time, in Claude
  Code's own prompt, which no hook of the calling project can answer, and runs for no other client. A run takes the
  same lock as a terminal's ([One run at a time](../guides/runs.md#one-run-at-a-time)), and starts only from `main`
  with no tracked change.
- **Pages open only for a person.** A run opens the sign-in pages here only with `ATTENDED=1`: an interactive session on
  this machine, not over SSH, or `just mcp --attended`. Headless `claude -p` runs as a run with no terminal always ran.
- **One more write on this machine.** `just mcp` has Claude Code's own CLI write the server's entry into
  `~/.claude.json`, the fifth row of [On the controller](#on-the-controller); the server itself writes nothing.

## In the editor

Opening a VM in an editor trusts the VM with this machine, and nothing in this project can change that. VS
Code's Remote - SSH runs a server on the VM that the window here obeys: the extension's own Security Note says
"A compromised remote could use the VS Code Remote connection to execute code on your local machine"
([Remote - SSH](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-ssh)), the VS Code team counts that server inside the client's trust boundary
([vscode-remote-release#6608](https://github.com/microsoft/vscode-remote-release/issues/6608), open since 2022), and published research (Calif, August 2025) has an
extension on the server open a terminal on the client (`workbench.action.terminal.newLocal`) and type into it,
in default settings. Workspace Trust is about a folder's content, not the host, and a profile or a user-data
directory of its own is still the same user. The VM's root - an agent with passwordless sudo - can replace VS
Code Server, in the VM user's home, and Zed's remote server, in `~/.zed_server`; Zed documents nothing of what
that server can make the client do. Two details follow: the workspace file `just code` writes is on the VM,
0644 in the VM user's directory, where its root can rewrite the tasks it runs there; and in the window's
terminals `BROWSER` is VS Code's helper, which has this machine open any http or https page the VM names,
behind VS Code's trusted-domains prompt alone - no pattern of this project's checks it. What the project keeps
apart from the VM - escape sequences stripped, addresses validated, a sign-in page opened only when it is the
service's own - is beside this one channel. The guides say it where the choice is made
([What a window on a VM trusts](../guides/vscode.md#what-a-window-on-a-vm-trusts)), and a browser-based editor,
which would be the boundary this lacks, is
[§15.4](decisions.md#154-more-than-one-editor-and-hypervisor-one-of-each-at-a-time)'s answer if the trade-off
is ever judged too much.

In VS Code, `just code`'s workspace file starts a terminal running `claude` when the window
opens, which is exactly the kind of code-on-open VS Code guards with Workspace Trust and the
automatic-tasks question. Both stay the user's to answer ([§4.9](lifecycle.md#49-aw-code-one-vms-window-with-the-sessions-and-the-repository)):
the project reads `task.allowAutomaticTasks` to say what will happen and never writes it, sets no
trust, and lowers no VS Code setting. The task is the one written in the file, not one a repository
can supply: the file lives beside the repositories, never in one, and a repository's own
`.vscode/tasks.json` still needs the same trust and permission as it would without this project. What
the task runs is fixed: VS Code's helpers, files of `playbooks/files/` that `just code` copies to the VM
unchanged and the task runs by path, with the VM name and every other value passed as an argument rather
than spliced into a script, and the copy held by `tests/unit/test_code_session.py` to those files alone.

The repository sync ([§7.18](custom-code.md#718-libclaude_vmrepo_syncpy-and-git_sync_info--the-repository-sync))
gives the VM the checkout `just` was started in, with `--project`: its branches never pushed, which the VM's GitHub
login can then push. What the VM can make this machine send is that one repository, under the project name typed, and
nothing else of its object store: the refs sent are this machine's alone, each named in full, so a name the VM reports
never chooses one (a reported name carrying a line of its own once made a trial send the stash), and the only value of
the VM's that reaches a command here is a commit ID held to full hex, left out of an estimate. It receives:
`git-receive-pack` there can refuse or lie about its refs and ask for nothing beyond what is sent, and its words are
captured and said through `one_line`, never streamed. The VM's manifest names the ignored files it holds of the
sync's, and this machine answers two things of each name, from its own reads alone: whether nothing is at it in the
checkout (`gone`), and whether it is there and not ignored (`unignored`). The names are held to plain relative paths
and nothing is read through a link, so what the VM can learn is only whether a name it chose exists inside the
checkout and is ignored there. On the VM, `git_sync_apply` moves nothing the VM made: a branch with commits of its own
there, a branch a worktree there has out, a checkout with changes of its own, all stay.

Wherever `just code` writes in its own directory on the VM, for any editor, it first refuses a directory
inside a checkout of the projects directory - a `.git` in any folder from the first below the projects directory
down to it, by the path as written - so neither a workspace file nor a task file lands in a repository there,
where git would track it or a later run would overwrite a file the repository holds. It looks nowhere else: not
outside the projects directory, where `editor_files_dir` may point, not in a projects directory that is itself a
checkout, and not where a symlink on the way leads, so an `editor_files_dir` in a repository is the user's to
avoid.

Zed runs no task as its window opens, so with `editor: zed` nothing starts by itself: `just code` runs
`zed ssh://<alias><folder>` - only a `zeditor` or `zed` that says it is Zed, never ZFS's daemon of the same
name - writes no Zed setting, keymap, task or trust of the user's, and never `trust_all_worktrees`. It writes
one task for the user to start, **Claude (just code)**, into `.zed/tasks.json` in its own directory on the VM,
never a repository's, and only where that directory is inside the projects directory: fixed text, with no tag,
which runs the shared helper `claude-start.sh` by path - the path the one value in it, held to a pattern of its
own - held to that by `tests/unit/test_code_session.py`. The file's first line is just code's ownership marker,
and a `tasks.json` there without it is someone else's: left as it is, and said. The helper starts a fresh
`claude` where a `claude` of a terminal already has the folder open, so two never write one transcript, and reads
Claude Code's registry with an isolated Python (`python3 -I`), so no `json.py` or other module of the folder - a
repository's root, often - runs in place of the standard library's.

The project binds no key and publishes no tag: Zed's spawn by tag starts every task that carries it, a
repository's in the window too, so a published tag would be a trigger any cloned repository, or a Claude talked
into it, could plant. Why the terminal comes before Zed's Agent Panel, whose Claude Agent runs on the VM with a
Claude Code of its own, is [§15.4](decisions.md#154-more-than-one-editor-and-hypervisor-one-of-each-at-a-time);
what the user decides in Zed - its trust, a key of their own, the files it shows - is
[What Zed decides](../guides/zed.md#what-zed-decides). Zed's remote server, in the VM's `~/.zed_server`, and that
agent, in `~/.local/share/zed/`, are the VM user's to replace, as VS Code Server's is.
