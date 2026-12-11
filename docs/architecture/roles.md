# 5. Roles

A VM is configured in two layers ([§4.4](lifecycle.md#44-a-vm-configured-layer-1-and-layer-2)). **Layer 1**, the
system layer, is Ansible: one `ansible-playbook` that the run starts as its own child, the system play
(`playbooks/system.yml`) over the one VM, which runs roles of `roles/` with `ansible.builtin`'s modules alone. **Layer
2** is plain code in the engine, `lib/claude_vm/guest/layer2/`: steps the run takes over SSH, each a read of the VM that
changes nothing and an apply that changes only what differs, so that a second run applies nothing. The sign-ins are
code of their own, `lib/claude_vm/guest/signin/`, which `aw login` and a bare `aw deploy` run after the configure
([§4.11](lifecycle.md#411-aw-login-the-sign-in-queue)). How each piece works, call by call, is
[§16.10](engine/10-guest.md); this page says what each role and each step makes of a VM, and the rules that hold
there.

A configure has six parts, in this order, each a name `--tags` takes:

| Part | Layer | What runs |
|---|---|---|
| `common` | 1 | the role `common`, whole ([§5.3](#53-common--os-baseline)); under its tag, the page writer Claude's sign-in hands claude ([The browser sign-in](#the-browser-sign-in)) |
| `vscode_server` | 1 | the role `vscode_server`, whole ([§5.7](#57-vscode_server--what-an-editors-remote-server-needs-on-the-host)) |
| `dev_tools` | 1 | the role `dev_tools`, whole ([§5.4](#54-dev_tools--developer-tooling)) |
| `claude_code` | 2 | the steps `claude-install`, `claude-settings` and `remote-control` ([§5.5](#55-claude_code--install-claude-code)) |
| `github_projects` | 2 | the steps `github-auth` and `clones` ([§5.6](#56-github_projects--sign-in-to-github-clone-an-accounts-repositories)) |
| `tailscale` | 1, then 2 | the role `tailscale`'s entry `system`, the package alone; then the step `vpn-join` ([§5.8](#58-tailscale--join-the-vm-to-a-tailnet)) |

Every converge also writes a cloud-init drop-in, under every tag, that keeps a later cloud-init instance from making
new SSH host keys or locking the account's password ([§16.10](engine/10-guest.md), "A later cloud-init instance").
The roles depend on none of each other (`dependencies: []`): the order is the play's and the engine's. The play's
variables are made from the settings by the engine ([§6.2](variables.md#62-from-a-setting-to-a-roles-variable)), and a
step of layer 2 reads the settings itself. Layer 1 runs only where the VM is not what it last converged to
([§8](convergence.md#what-a-configure-leaves-out)). An image carries layer 1's `image` entries of `common` and
`dev_tools` and layer 2's `claude-install`, and nothing else
([§4.14](lifecycle.md#414-the-golden-template-new-vms-clone)).

Every module a role calls is `ansible.builtin`'s, and a `command` or `shell` task has a reason on the ratchet's list
(`tests/unit/test_aw_layer1_ratchet.py`), so the play needs no Galaxy collection. No secret reaches a role but the VMs'
password, where `sudo` asks for one, through the run's own lookup and never in a file
([§16.10](engine/10-guest.md), "The one secret that can reach a play").

The roles `proxmox_template`, `proxmox_vm` and `github_projects`, and the tasks of `claude_code` and `tailscale` that
layer 2 took over, are the 2.x engine's: they stay in the tree until 3.0.0, reached by nothing but their own tests, and
[Until 3.0.0](#until-300-the-2x-engines-roles) at this page's end describes them.

## 5.1 `proxmox_template` — build the golden image

No role builds a template. The base template is built by the engine over root SSH on the node, and rebuilt where it
differs from what the settings would build ([§4.1](lifecycle.md#41-the-base-template-built-and-rebuilt-when-it-differs));
a golden template is made from it on a build VM by the image's steps, which `lib/claude_vm/guest/image.py` declares once
([§4.14](lifecycle.md#414-the-golden-template-new-vms-clone)). The 2.x role:
[`roles/proxmox_template`](#rolesproxmox_template--the-2x-build).

## 5.2 `proxmox_vm` — the core role

No role talks to the Proxmox API. A VM is made by the engine over its typed client: the clone into the fleet's pool, its
record, its settings, its start, its address and its host key
([§4.2](lifecycle.md#42-a-vm-made-the-clone-its-record-its-start-and-its-host-key)); the fleet is read back from the
pool and the records ([§4.3](lifecycle.md#43-the-fleet-read-back-the-pool-and-the-records)); a VM is deleted by
`aw destroy` ([§4.5](lifecycle.md#45-aw-destroy-confirm-save-release-delete)). What a run makes again and what it leaves
is [§8](convergence.md). The 2.x role: [`roles/proxmox_vm`](#rolesproxmox_vm--the-2x-engines-core-role).

## 5.3 `common` — OS baseline

Layer 1: the role runs whole, the system play's first part.

apt deletes each package it downloads once installed → apt cache refresh → optional safe upgrade →
baseline packages (~26, including `qemu-guest-agent` and `python3-debian`) → empty apt's download
cache of what was left → timezone → hostname → user, groups and passwordless sudo → authorised keys
→ sshd hardening → `~/.local/bin` on PATH for login shells → the same directories on PATH for ssh
commands, through an sshd drop-in checked with `sshd -T -C` → tmux's settings in `/etc/tmux.conf` →
enable and start services → mask the units a headless VM has no use for.

Notable choices:

- **Timezone via `/etc/localtime` + `/etc/timezone`**, not `community.general.timezone`, so it also
  works in containers with no `timedatectl`/dbus.
- **The person's keys are added with `ansible.builtin` alone, as the user** (`tasks/keys.yml`): `file` makes
  `~/.ssh` 0700; `replace` turns every line of a listed key in `authorized_keys`, found by its type and base64
  whatever options or comment it has, into the listed form, since sshd applies the first line of a key it finds; and
  `lineinfile` adds a key with no line at the end and makes the file 0600. A line commented out is left, no line but
  a listed key's changes and none is taken away. As the user, not root, since `~/.ssh` may be a link, which they
  follow: as root they would make the keys file in the link's target and set that folder to 0700, wherever it was.
  An item that is not one public key alone on its line (no key, a line break, a line commented out) is refused
  first, and so is a key listed twice: either would change the file at every run.
- **Every toggle is a pair of tasks** (`Grant`/`Revoke` sudo, `Harden`/`Remove` sshd). `template` has
  no `state: absent`, so this is the idiom for a reversible setting.
- **Passwordless sudo off takes away cloud-init's rule too** (`tasks/sudo.yml`). The user cloud-init creates
  gets `NOPASSWD:ALL` in `/etc/sudoers.d/90-cloud-init-users` and the groups `adm`, `cdrom`, `dip`, `lxd`
  and `sudo`, so removing only the role's own drop-in left the user root. Off, the role first sets the
  user's password from `common_user_password`, unlocked (hashed on the VM by `openssl passwd -6`, salted with
  the VM's name so a second run changes nothing: this computer's Python has no `crypt`), since sudo asks for
  it and every later run becomes root with it - layer 1 through the run's own lookup, which hands the play the
  vault's `vm_password` as `ansible_become_password` and `common_user_password` alike, and layer 2's root steps
  through `sudo -S` on standard input ([§16.10](engine/10-guest.md)) - an assert refuses
  the setting while the two differ or are empty, and another while `sudo -l -U` shows no rule that takes the
  password (Ubuntu's `%sudo`), which would lock every later run out. Then it removes both rules (`visudo -cf`
  on each change), writes a `cloud.cfg.d` drop-in whose `system_info.default_user` has no `sudo`, no
  `lock_passwd` and only the role's groups - a new cloud-init instance (a rename) writes the rule again for a
  user that exists and locks its password, which the `user` module, comparing hashes without the lock, would
  leave locked - takes the user out of `common_user_groups_revoked`, and fails on anything `sudo -l -U` still
  shows as `NOPASSWD` or `!authenticate`. On, the drop-in goes and the role's own rule is back; the groups
  stay out, sudo covering them. A new instance also sets the password Proxmox holds, the one the VM was
  made with (the create sends `cipassword` only then): after the vault's `vm_password` changes, a VM whose
  cloud-init runs a new instance takes the old one at sudo until the Proxmox console sets the new. Both layers become
  root through `/usr/bin/sudo` by its path, which layer 1's inventory names: the user's ssh sessions put
  `~/.local/bin` first on PATH, where a `sudo` of the user's own would be handed every module's arguments
  and the password.
- **`validate:` on the sudoers and sshd templates** — `visudo -cf` and `sshd -t -f`, so a bad render
  cannot lock anyone out. `sshd -t` needs `/run/sshd`, which is created first because it does not exist in a
  fresh container.
- **`lock_timeout: 600`** on every apt call: fresh cloud images run `unattended-upgrades` right after
  first boot, and the module's 60-second default is not enough.
- **apt keeps no package it downloads** (`common_apt_keep_downloads: false`). apt-get keeps every one -
  only the interactive `apt` deletes them - and a VM just deployed held 414 MB of them, cached in its
  memory as well. A drop-in in `/etc/apt/apt.conf.d` sets `APT::Keep-Downloaded-Packages "false"` before
  the role's first apt call, so every apt-get after it, the later roles' too, deletes each package once
  installed, and `APT::Periodic::CleanInterval "1"` empties the cache daily of what `unattended-upgrades`
  leaves, which installs through python-apt and keeps them regardless. What a first boot left goes once,
  through `apt-get clean` for its lock, after the installs: the clean makes apt's lock file in
  `/var/lib/apt/lists`, which dates lists that are not there as fresh, so before the refresh it made the
  refresh skip them.
- **Units are masked, not removed** (`common_masked_units`). A masked unit stops, and no socket, timer or
  D-Bus activation starts it again. Removing the packages is not safe: `multipath-tools` is a dependency
  of `ubuntu-server`, so removing it takes the metapackage too, and `apt autoremove` then what came with
  it. Only the units the VM has are masked, so the minimal image, which has snapd alone of them, gets no
  masks for the rest; and snapd only while no snap is installed, since a snap installed by hand stops
  working without it. Each is stopped before it is masked, timers and sockets before the services they
  start: `systemd_service` masks before it stops, a timer masked while it waits fails ("Unit to trigger
  vanished"), and the stop then skips it, leaving the VM `degraded`. A unit among them left failed is
  cleared with `systemctl reset-failed`.
- **The guest agent starts only where the VM has its port** (`common_guest_agent_port`,
  `/dev/virtio-ports/org.qemu.guest_agent.0`). Proxmox gives a VM that port while its agent is enabled,
  and the agent's unit is bound to it (`BindsTo=`), so a start without it waits 90 s for the device and
  fails. The machine type cannot tell: `virtualization_type` is `kvm` on a KVM guest without the port
  and on bare metal with the `kvm` module loaded, and not `kvm` under VirtualBox, which has no port. The
  other `common_enabled_services` start wherever systemd runs, containers included. See
  [§15.2](decisions.md#152-the-guest-agent-starts-where-its-port-is).
- **`~/.local/bin` is on PATH before it exists** (`/etc/profile.d/local-bin-path.sh`). Ubuntu's own
  `~/.profile` adds it only when it is there at login, so the first tool pipx or `uv tool` installs into
  it would not run until the next login - on a VM whose Claude Code came from npm, which installs into
  `/usr/bin`, nothing else makes it. Claude Code takes its shell snapshot with a login shell (`$SHELL -c -l`) when a
  session starts, so the same goes for a session Remote Control already started. A directory on PATH that
  is not there costs nothing. `dev_tools` does the same for `~/.cargo/bin` ([§5.4](#54-dev_tools--developer-tooling)),
  and ssh commands get both from the drop-in below.
- **`ssh vm <command>` gets the same directories from sshd** (`common_ssh_path_dirs`,
  `/etc/ssh/sshd_config.d/15-agent-warehouse-path.conf`). A command given to ssh runs in a shell that is
  neither login nor interactive: Debian's bash reads `/etc/bash.bashrc` and `~/.bashrc` for it, both return at
  once, so `/etc/profile.d` never runs and PATH is `/etc/environment`'s. sshd applies `SetEnv` after PAM's
  environment, so `SetEnv PATH=` under `Match User <vm_user>` wins for that user's sessions alone - root's, and
  sudo's `secure_path`, are untouched - and edits nothing of the user's. A block at the top of `~/.bashrc` would
  work too, but a dotfiles manager can remove it, the user can move it below the early return, and a switch to
  zsh skips it, each without a word. `SetEnv` takes no variables, so the drop-in holds the whole PATH: the
  directories in the user's home from `getent`, then the PATH line of `/etc/environment` as it is. sshd keeps the
  first `SetEnv` that applies, a `Match` block's replacing any global one, so the role asks `sshd -T -C` what
  applies to the user's connection, as `vscode_server` does ([§5.7](#57-vscode_server--what-an-editors-remote-server-needs-on-the-host)),
  and fails naming the file that sets another. `~/.cargo/bin` is listed whether or not `dev_tools` installs
  Rust.
- **tmux gets Claude Code's settings system-wide** (`common_tmux_settings`, a block of `/etc/tmux.conf`).
  Inside tmux, Claude Code's notifications and progress bar never reach the outer terminal and Shift+Enter
  submits, unless tmux passes escape sequences through and has extended keys on, as Claude Code's
  [terminal documentation](https://code.claude.com/docs/en/terminal-config#configure-tmux) asks. Ubuntu's
  tmux ships no `/etc/tmux.conf`, and tmux reads it before `~/.tmux.conf`, so a setting the user makes in
  their own file still wins and no file of theirs is touched; `blockinfile` leaves any other line of
  `/etc/tmux.conf` alone, and the mode of a file that was there. The `aw code` window does not run Claude
  in tmux: Claude Code's `--continue` and `--resume` can exit at startup in a fresh tmux pane, an open bug
  ([anthropics/claude-code#91530](https://github.com/anthropics/claude-code/issues/91530)), and a window's
  reload is already answered by `--continue`.
- **Ansible's modules run with the VM's `/usr/bin/python3`** (layer 1's inventory names it by its
  path), never a discovered interpreter. Discovery runs `command -v python3.14`,
  `python3.13` and so on over the connection and takes the first hit, and with `~/.local/bin` first on that
  PATH it would take a Python `uv python install` put there: one without `python3-apt`, run as root under
  `become`.
- Host-level settings are skipped under `common_container_virt_types`.

## 5.4 `dev_tools` — developer tooling

Layer 1: the role runs whole, after `vscode_server`.

Feature-toggled: Node.js (NodeSource), Docker Engine, GitHub CLI, uv, and Rust (rustup), the last off by
default (`dev_tools_install_rust`). Each
apt-repository task follows the same shape:

```yaml
deb822_repository:
  signed_by: "{{ lookup('ansible.builtin.file', 'docker.asc') }}"   # vendored, not downloaded
register: dev_tools_docker_repo
apt: { update_cache: "{{ dev_tools_docker_repo.changed }}" }        # refresh only when it changed
```

**Signing keys are vendored** in `roles/dev_tools/files/`, so a swapped download endpoint cannot
supply its own key. **uv is pinned by version and SHA-256 per architecture**, with the digests stored
in `defaults/main.yml` rather than fetched alongside the archive, so a compromised release endpoint
cannot swap both. Its download waits a minute and is tried three times more, since GitHub's release downloads
fail now and then: two deploys in four did so in one outage. Node.js is apt-pinned to NodeSource over the distro
package. The global npm packages a person lists (`dev_tools_npm_global_packages`) are read from `npm ls -g --json`,
and only those it lacks are installed, with `npm install -g`: one there at any version, or named at the version it is
at, is left as it is.

**Rust, where `dev_tools_install_rust` turns it on, comes from rustup, never Ubuntu's `rustc` and
`cargo`.** Noble's `rustup` package conflicts with
both (its proxies in `/usr/bin` take their names), and its `rustc` is 1.75. rustup installs
`dev_tools_rust_toolchain` for `dev_tools_user`, under `~/.rustup`, with the minimal profile and
`dev_tools_rust_components`, as that user with `HOME` set from `getent`. The role decides from
`rustup component list --installed`, which reads the installed toolchain's manifest offline: the toolchain
is installed only when it is missing, and only components the list lacks are added. It never re-runs
`rustup toolchain install`, which syncs the channel over the network and updates the toolchain - that is
`rustup update`, the user's to run. A new toolchain becomes the default only when none is set, so a
default chosen by hand stays. `/etc/profile.d/cargo-bin-path.sh` puts `~/.cargo/bin`, where
`cargo install` puts what it builds, on PATH for login shells, before it exists, as `common` does for
`~/.local/bin` ([§5.3](#53-common--os-baseline)): rustup from Ubuntu's archive never makes it. ssh commands
get it from `common`'s sshd drop-in.

## 5.5 `claude_code` — install Claude Code

Layer 2's. Of the role `claude_code` the engine reads its option specifications, by which its options are typed
([§6.2](variables.md#62-from-a-setting-to-a-roles-variable)), and the two unit templates Remote Control renders; no task
of it runs. Three steps of `lib/claude_vm/guest/layer2/` make the part, in this order:

- **`claude-install`** (`claude_install.py`) is every way Claude Code is installed, native by default or under npm
  (`claude_code_install_method`). Natively, the release is settled on this computer: the version a channel names, that
  release's `manifest.json` and Anthropic's detached signature of it, verified by the vendored key and held to be
  2.1.89 or later, the first release Anthropic signed, by `lib/claude_vm/vendors/downloads.py`'s `claude_release`
  ([§16.7](engine/7-vendors.md)); so whoever serves a channel can only pick among Anthropic's signed releases. The VM
  then downloads the binary for its platform with its own `curl` into the account's `~/.claude/downloads` (a `/tmp`
  mounted `noexec` would refuse to run it), its SHA-256 held to the manifest's here and again on the VM, and runs its
  own `install` of that exact release, never a channel's name, which the binary could resolve and fetch again for
  itself; what `~/.local/bin/claude` resolves to is held to the same digest, and the download is removed whatever
  happened. Anthropic's installer script is never used: it checks the binary only against a manifest from the same
  server and verifies no signature. An install counts only where the launcher resolves to a release's file that is
  the binary its signed manifest gives, and anything else is installed over; a channel (`stable`, `latest`) installs
  once and then updates itself, and an exact `claude_code_version` moves the install to it. Under npm, as root,
  `@anthropic-ai/claude-code` is installed with `npm install -g` where `npm ls -g` lacks it, or where an exact version
  is wanted that npm does not list, at its version only where an exact one is wanted.
- **`claude-settings`** (`claude_settings.py`) writes `~/.claude/settings.json` and `~/.claude/CLAUDE.md`
  ([Managed settings](#managed-settings)).
- **`remote-control`** (`remote_control.py`) installs and starts Remote Control's units, or removes them
  ([Remote Control](#remote-control)).

The sign-in is no step of a configure: it is `aw login --only claude`'s, and a bare deploy's after the configure
([The browser sign-in](#the-browser-sign-in)). `aw destroy`'s release signs Claude Code out
([§4.5](lifecycle.md#45-aw-destroy-confirm-save-release-delete)).

### Managed settings

`claude-settings` merges the managed settings over what `~/.claude/settings.json` holds, as Ansible's recursive
`combine` does, so a person's own edits to the file survive a run: `claude_code_settings`, the vault's
`anthropic_api_key` as `env.ANTHROPIC_API_KEY`, and, for a native install on a channel, `autoUpdatesChannel`, the
channel the binary updates on (an exact version sets none). The file is read and written as the VM's account, its
content on the call's standard input and renamed into place, mode 0600.

A merge alone can only add, so a key an earlier run wrote that no setting manages now is removed, with an `env` block
it leaves empty: a key taken out of the vault leaves the VM, where it would otherwise go on outranking the claude.ai
login. An empty file counts as `{}`, and one that is no JSON object fails, naming the file.
`claude_code_global_instructions` is `~/.claude/CLAUDE.md` as it is. The key is on the run's redaction list before the
file is read, and no value is an argument, an event or a difference: `aw deploy --check` names the settings that
would change, by name.

### Remote Control

`claude_code_remote_control: true` runs a Remote Control server on the VM, so that its session appears at
claude.ai/code and in the Claude mobile app while it runs on the VM.

This is the one part of the product that cannot be fully automated, and the reason is a hard constraint rather than an
omission. Anthropic supports exactly one credential for Remote Control:

| Credential | Model requests | Remote Control |
|---|---|---|
| `ANTHROPIC_API_KEY` | yes | **no** — "API keys are not supported" |
| `claude setup-token` → `CLAUDE_CODE_OAUTH_TOKEN` | yes | **no** — "can only make model requests, so it can't establish Remote Control sessions" |
| Interactive claude.ai `/login` (Pro, Max, Team, Enterprise) | yes | **yes** |

It is on by default, and what happens is **derived from the credentials on the VM** rather than from a switch, because
no switch can create the one credential that works. A configure turns it off where an API key is set, installs it
stopped with a path unit waiting where there is no login yet, and starts it where a claude.ai login is; what each
outcome means for a person is the guide's [table](../guides/remote-control.md#what-a-run-does-on-each-vm). A login is
what starts it: the run that signs the VM in starts the server in its work after the sign-ins
([§4.11](lifecycle.md#411-aw-login-the-sign-in-queue)), and a login made any other way starts it through the path
unit.

### Remote Control, step by step

The step automates everything around the login and stops at it:

1. **Wanted or not, decided once.** `remote_control_wanted` is `claude_code_remote_control` with no Anthropic API key
   set, since `ANTHROPIC_API_KEY` outranks the subscription login in Claude Code's credential precedence: both at once
   would authenticate as the API account, and the server would refuse to start. It is the one definition, and `aw
   status` reads it too. A VM on the API path is a normal configuration, not a failure. Not wanted, off is enforced
   rather than skipped: each of the two units that is installed, the path unit first, is stopped, disabled and removed,
   and systemd made to forget it; a key that turned it off is said. Both directions converge on a VM that was on the
   other path: `claude-settings` removes a key no setting manages, and eligibility (step 3) refuses any `apiKeySource`.
2. **Read, changing nothing**, as the VM's account: the binary (the native launcher, or under npm the `claude` its
   PATH finds), `claude auth status`, what in `settings.json` disables Remote Control (an `env` key of `BLOCKING_ENV`,
   the telemetry opt-outs that switch off the feature-flag evaluation it depends on and the token and provider switches
   that route it to a credential that outranks the login; an `apiKeyHelper`; an `ANTHROPIC_BASE_URL` whose host is not
   `api.anthropic.com`), whether `~/.claude.json` answers its three prompts, the sessions' directory, both units'
   files and what systemd says of each. `settings.json` is read after `claude-settings` wrote it, since that is what
   the server starts with.
3. **Eligible** only where the account is signed in through claude.ai, no `apiKeySource` of any kind is reported and
   nothing in `settings.json` is in the way. `authMethod` alone is not enough: it reads `claude.ai` whenever that login
   exists, even while an API key outranks it, and also for a Console login; only `apiKeySource` shows either. The plan
   is deliberately not checked: a new plan's name would become a false refusal, and an ineligible plan already fails
   at the service's start with Claude Code's own message.
4. **The sessions' directory** is made, and **the three prompts** that would stall a headless server are answered in
   `~/.claude.json`, each only where it is unanswered: first-run onboarding, workspace trust for the sessions'
   directory, and Remote Control's own `Enable Remote Control? (y/n)` (`remoteDialogSeen`), which reads standard input,
   which systemd points at `/dev/null`, so that without the answer the unit would start, print the question to the
   journal and stop without registering. Enabling `claude_code_remote_control` is the person's answer to it. Claude
   Code owns the file and rewrites it, so the whole document is never written back.
5. **The service's unit** is installed, rendered from `roles/claude_code/templates/claude-remote-control.service.j2`
   with jinja2 alone and held byte for byte to Ansible's template module by a test, since a unit whose text changed is
   restarted. With `spawn: worktree`, an eligible VM needs a git repository in the directory.
6. **The path unit** is removed where it is not wanted ([The path unit](#the-path-unit)).
7. **Started, and held to have stayed up.** Eligible, the service is enabled and started, restarted where its unit
   changed or it is not active. One `active` reading afterwards proves nothing, since a `Type=simple` service is
   active as soon as its process forks, before the server has tried to register: so where it was started, it must
   still be running under the same main PID with no restart 20 seconds later (`STAY_UP`). Not eligible, with the login
   the one thing missing, the path unit is installed, enabled and started; otherwise the service is left disabled and
   stopped rather than crash-looping, and the report says what is in the way and what to run.

Each outcome emits its report and its NEXT STEPS record; the step starts no sign-in. `systemctl` runs as root through
the VM's `sudo`, every unit file is written as root from the call's standard input, and a value of the settings that
is no single line is refused before a unit is rendered, since it would add lines to the unit.

### The service unit

The unit runs as the VM's account from the sessions' directory, with `Restart=always`, `RestartSec=10`,
`RestartSteps=5` and `RestartMaxDelaySec=300`, and no start limit (`StartLimitIntervalSec=0`). `always` because the
server stops by itself for reasons that are not failures (server mode exits after about ten minutes without a
network), and `on-failure` restarts only an unclean exit. No start limit because once reached it left the unit failed
until someone intervened, after an outage or a boot that raced the network. The delay backing off from 10 seconds to
five minutes is what keeps an expired login, which cannot be renewed without a browser, from spinning. `RestartSteps`
needs systemd 254; the VMs run Ubuntu 24.04, with 255.

### The browser sign-in

Claude's sign-in is `claude auth login`, held as the run's own `ssh` child on the VM, as its account, for as long as
the person takes, to a deadline (`lib/claude_vm/guest/signin/claude.py`). Nothing waits on the VM once that child is
gone, and nothing is written there for a sign-in: no pipe, no pidfile, no record of the run. Claude Code with no
terminal does not end when its channel does, so the command runs under a wrapper that ends claude's whole process group
however the channel ends (its input closed, the `ssh` ended, the run killed, the connection lost), while a claude that
ends by itself keeps its own exit status; `timeout` on the VM bounds it besides. claude starts its `BROWSER` with its
output on `/dev/null`, so it is handed `/usr/local/bin/aw-signin-page`, the page writer the system play puts on every
VM under `common`'s tag, which prints the page it is given to claude's own output. From that output come the short
page, the paste's, and the full one, whose `redirect_uri` names the port of claude's own callback; each must match
`PAGE_PATTERN` in `lib/claude_vm/guest/signin/claude.py`, and a page that is not Claude's is never offered.

At this computer the browser comes back by itself where all of this holds: `login_desktop` on, a full page whose port
a forward can take, a browser here (`page_opener`), and the run not itself over SSH (`SSH_CONNECTION`), where the
browser would be another computer's. A forward of its own then carries the browser's return to the VM
(`lib/claude_vm/guest/signin/forward.py`): `ssh` with one `-L` for each loopback family,
`127.0.0.1:<port>:127.0.0.1:<port>` and `[::1]:<port>:127.0.0.1:<port>`, and `ExitOnForwardFailure`, so a port held
here on either family fails it at once; its far end is `timeout <deadline> cat` on a pipe the run holds and never
writes, so that it ends on both sides the moment the run ends, however it ends. The page opens here, and the run waits
for claude to end once the browser's return reaches its callback, for `claude_code_login_approval_timeout` (300 s) at
most.

A forward that fails, or ends while the browser is away, falls back to the paste, and so does every other case: the
short page is said (and opened here at a terminal by the same rule), and `Code:` is asked, hidden. The code goes on the
run's redaction list and is written as one line to claude's standard input, the one place it goes; every line claude
says after it has it struck. Where claude asks for the whole code again, `Code:` is asked once more. Two sign-ins of
one VM never overlap, since the sign-in queue holds the VM's lock. What claude printed reaches a message only through
`plain_text`.

### No terminal probe

Nothing opens `/dev/tty`, and nothing decides from a probe of a terminal. Whether a person is there to answer is the
run's own standard input, a terminal whose foreground this process is (`lib/claude_vm/runs/ask.py`'s `terminal()`,
never `isatty` alone), or the agents' server's `--attended`, its word that someone is at the screen. With neither,
nothing is asked or forwarded: the attempt is ended, and the VM's `aw login <name> --only claude` line is kept for NEXT
STEPS. At a terminal `Code:` is asked through `runs/ask.py`; Enter alone or a blank code is the skip, which ends the
attempt and keeps the same line. One Ctrl-C at the question ends the run, and the attempt with it.

### The path unit

A VM that waits for its first login also gets a path unit, `claude-remote-control.path`, rendered from
`roles/claude_code/templates/claude-remote-control.path.j2`: `PathChanged=` on the credentials file and `Unit=` the
service, so that a login made any other way starts the server by itself. Probed in a systemd container: `PathChanged=`
starts the service when the file is created, by a plain write or an atomic rename, and leaves a stopped service
stopped; `PathExists=` restarts it instantly whenever it stops while the file exists, which with no start limit would
spin on a refused login and undo every `systemctl stop`. `PathChanged=` fires on any change to the file (created,
rewritten, renamed into place, removed, its mode changed), so a token refresh or a logout fires it again, and the unit
lives only while the login is the one thing missing: the run that finds the VM signed in, or a settings blocker,
removes it before it starts the service, so a start the server refuses (an organisation that disabled Remote Control)
leaves no path unit behind to start it again later.

### Under `aw status`

`aw status` reads, and never runs `claude` ([§4.6](lifecycle.md#46-aw-status-read-only-drawn-live)): the helper's probe
reads where the native launcher `~/.local/bin/claude` points, or under npm the package behind the `claude` on the
account's PATH, whether `~/.claude/.credentials.json` is there (the file's being there, never what it holds), and both
units with `systemctl show`, which reads a unit and starts nothing; whether Remote Control is wanted is the step's own
`remote_control_wanted`. It says the login as stored or not, and Remote Control as running, down, waiting for the
login, stopped, not set up, or off on purpose.

### How it is tested

`tests/unit/test_aw_claude_install.py` installs each way on stand-in machines against a fake download server with keys
of the test's own: a second run applying nothing, a manifest that does not verify, a binary not the manifest's never
run. `tests/unit/test_aw_claude_settings.py` holds both directions of Remote Control converging, a login starting the
service through the path unit, a stopped service left stopped, and `PathChanged=`. `tests/unit/test_aw_signin_claude.py`
runs the sign-in against a stand-in claude that, as Claude Code does, does not end at its input's end, and
`tests/unit/test_aw_signin_forward.py` both ways back at this computer, the paste at a pseudo-terminal of the test's
own, and the forward's endings, with nothing left on either side.

## 5.6 `github_projects` — sign in to GitHub, clone an account's repositories

Layer 2's. Of the role `github_projects` the engine reads its option specifications alone; no task of it runs. Two
steps make the part, in this order: `github-auth` (`lib/claude_vm/guest/layer2/github.py`) signs `gh` in with the
vault's `github_token`, and `clones` (`clones.py`) lists the account's repositories and clones them. A VM with no token
signs in by GitHub's device flow, a sign-in of `aw login --only github` and of a bare deploy after the configure
([The device flow](#the-device-flow)). `aw destroy`'s release signs `gh` out, and revokes no token
([§4.5](lifecycle.md#45-aw-destroy-confirm-save-release-delete)).

**Two credentials, one token.** A private repository is *listed* with an API token and *cloned* with a git credential,
and a push or `gh pr create` later needs the latter again. All three use the token `gh` holds on the VM: gh stores the
token it is signed in with, prints it back with `gh auth token`, and answers git's credential helper protocol with it
once it is git's helper. Which token that is follows the shape of Remote Control's decision
([§5.5](#55-claude_code--install-claude-code)): derived from what the VM holds, never from a switch alone.

### Signing gh in

`github-auth` reads, as the VM's account: whether gh is there; `gh auth status --json`, where a gh older than 2.81.0,
which has no `--json`, is a named failure where the run manages gh, never "signed out"; the active account and, wherever gh holds a login,
whether GitHub took its token; that token's digest and the kind its prefix tells, made by the VM's own `python3` from
the token piped into it, so that the token never leaves the VM; the marker `~/.config/agent-warehouse/gh-login`, the
digest of a login the product made with `github_token`; and git's helpers for github.com. One function, `decide`,
says what to do, by digests alone and never by a token's prefix, since a token a person pasted into gh looks the same:

- the vault's token signs gh in where gh is signed out, where the product signed it in, or where `github_auth_method`
  is `token`; a login made by hand stays, and the token only lists there;
- where no token is wanted (none in the vault, or the method `web`), only the login the marker names is signed out, by
  its account, and the marker goes once gh holds no login;
- a login whose check failed is a login all the same, said as unchecked or refused, never "not signed in";
- gh is made git's helper where git has no entry of gh's, so a second run changes nothing.

The sign-in is `gh auth login --with-token --insecure-storage`, with the token on its standard input alone. Under
`auto`, a token gh refuses for a missing scope still lists and leaves gh signed out, the scopes to add said: failing it
would fail every VM, since they share the token; under `github_auth_method: token` it fails. A method other than
`auto`, `web` and `token` is refused before the VM is read. Where `github_auth` is off, gh is left as it is. The token
joins the run's redaction list before anything is read, and no message, event, argument or difference carries it.

### Listing and cloning

`clones` lists on the VM, where the token is: a program for the VM's `python3`, of the standard library alone, started
with the vault's token on its standard input where one is held, else with the token gh stored there, which `gh auth
token` pipes into it on the VM, so that gh's token never leaves the VM and this computer makes no call to GitHub with
one. So the run after a device-flow login reaches the private repositories with nothing in the vault. It asks GitHub's
API for the token's own account first, then for every repository of the account where the token is its, else for its
public ones; a next page is followed only to the API's own scheme and host, and no redirect is followed. The
selection is the engine's: forks and archived repositories out but where the VM's own list names them, empty ones out,
a name with a leading dot never cloned and named, `github_projects_exclude` out; and in, the VM's own list where its
record keeps one (`aw deploy alpha --repos a,b`), else `github_projects`, else every one.

A private repository is cloned only where git has a credential for it, over ssh, or over https with gh signed in and
git's helper, never keyed off `github_auth` alone; otherwise it is skipped and named. The git identity is written only
under `github_auth`, each key on its own: `git_user_name` and `git_user_email` where set, else the account's name and
GitHub's noreply address where the key is unset, so one set by hand stays. The checkouts are the helper's verb
`clones`, run as the VM's account: each missing clone made in a partial folder and renamed into place once whole, and,
under `github_projects_update_existing`, a checkout that was there pulled by a fast-forward alone, only where it is
the repository's own clean checkout on its default branch; any other is left and said. Over ssh, GitHub's published
SSH host keys are read on this computer and put in the account's `known_hosts`. Nothing removes a checkout. A
repository not cloned, or a checkout git failed to pull, fails the step, each named with git's last line; the rest are
cloned.

### The device flow

A VM whose gh holds no login, where no token is wanted, signs in by GitHub's device flow, one attempt on one VM in the
sign-in queue (`lib/claude_vm/guest/signin/github.py`). It starts only where the run manages gh, the method takes the
web (`web`, or `auto` with no token), and gh holds no login but one GitHub refused: a login made by hand, or one gh
could not check with GitHub, is left as it is. The flow is `gh auth login --web` on the VM as its account, a child the
run holds under a wrapper that ends gh's whole process group however the channel ends, so that nothing of the flow is
left on the VM and no pid is kept. The code, the first word of GitHub's `XXXX-XXXX` shape in gh's output within 30
seconds, goes on the run's redaction list at once, so that no event, record or text log carries it, and is shown in
one line to the person at the run's terminal; under `login_desktop` it is also copied to the clipboard and the page
`https://github.com/login/device` opened here. With no terminal it is shown nowhere, and the sign-in says it needs
one. The run then waits for gh to end, by an approval, the code's expiry, the wait's limit or a stop of the run, and
the outcome is gh's state read again, never gh's words. A login gets the marker `gh-device-login`, which `github-auth`
never reads or signs out by.

**GitHub's ten.** GitHub documents that it keeps ten tokens for one user, one application and one set of scopes, and
revokes the oldest when an eleventh is made. Before a flow starts, the device-flow logins of the fleet's other running
VMs are counted on them, the token never leaving a VM, and a VM that could not be read is counted as one; the line
that shows the code says which of the ten this sign-in is. Past ten the flow starts only on a yes, whose default is no,
so that a run with no terminal never starts it.

## 5.7 `vscode_server` — what an editor's remote server needs on the host

Layer 1: the role runs whole, right after `common`, which owns the user and sshd. VS Code's documented requirements for a
Remote - SSH host are bash, tar and curl or wget and a glibc x86_64 or aarch64 system; Zed's server is a
static binary, which needs only the architecture. Every editor's connection needs an sshd that allows port
forwards - VS Code's server is reached through one, Claude's sign-in in the browser comes back through
one, and Zed's port forwards are `ssh -L` too - and any file watcher an inotify limit large enough to
watch a workspace. The image and `common` give the first two; this role checks them, writes the other
two, and proves the sshd one.

- **A drop-in of its own, `20-vscode-server.conf`**, with `AllowTcpForwarding yes`,
  `AllowStreamLocalForwarding yes` and `ClientAliveInterval`/`CountMax`, validated with `sshd -t`.
  Two files, two owners: `10-` is `common`'s hardening, `20-` is this.
- **`sshd -T -C` for the editor's connection.** sshd keeps the first value it reads for a keyword,
  and a `Match` block sets its own for the connections it matches, so a drop-in sorted before `20-`,
  `sshd_config` itself or a `Match User dev` block can each silently override the file this role
  just wrote. The role reads where the editor will connect from out of Ansible's own
  `SSH_CONNECTION` (without `become`, which drops it), asks `sshd -T -C user=<vm_user>,host=,addr=,
  laddr=,lport=` what applies to that connection (the `sshd_match_spec` filter, which `common` uses too,
  [§7.1](custom-code.md#71-libclaude_vmproxmoxpy-and-checkspy--what-proxmox-answers-and-what-a-vm-or-a-person-supplies)) - plain `sshd -T` skips `Match` blocks - and fails
  on forwarding that is off, limited to the remote direction, or removed by `DisableForwarding`,
  naming the file that does it (a `find` over `sshd_config` and the drop-ins, indented lines
  included, since that is how a `Match` block's settings are written). `sshd -T` parses the files
  on disk, so this checks the configuration the end-of-play restart will load; nothing is restarted
  first.
- **`fs.inotify.max_user_watches` = 524288**, written for the record everywhere by `copy` into
  `/etc/sysctl.d/60-vscode-server.conf` and applied by `sysctl -p` of that file only when the copy changed it and
  `/proc/sys` is writable (`vscode_server_container_virt_types`); at boot systemd-sysctl applies it again.
- **Off removes both files**, as Remote Control's off path removes its unit. The live sysctl stays
  raised until the next boot: a limit is harmless to leave high, and lowering it under a running
  watcher is not.

**Every editor's, not VS Code's alone.** The role runs whichever editor `aw code` opens,
since nothing it sets up is VS Code's own: Claude's sign-in in the browser forwards its callback to the
VM with `ssh -L` for every editor and for none, and this check is the one thing that says when forwarding
is off, where the sign-in would only fall back to the paste; Zed's port forwards are `ssh -L` too; the
keepalives reap any editor's session; any file watcher needs the inotify limit. Skipping it for another
editor would also skip its own removal half. It keeps VS Code's name, and its files theirs: `vscode_server` is the
part's name, which `--tags` takes.

Deliberately absent: a pre-installed server (its build is tied to the client's exact commit, so a
pre-warmed copy is stale on the first VS Code update), a `.code-workspace` file (opening `~/projects`
already shows every clone as a nested repository), and extensions (`remote.SSH.defaultExtensions` is
a client setting).

## 5.8 `tailscale` — join the VM to a tailnet

The last part of a configure, where `vpn` is `tailscale`: layer 1 installs the package, and layer 2 joins the node
([§4.10](lifecycle.md#410-tailscale-the-join-and-the-web-login)). Its failure is said with its own line once the VM's
record and alias are written, and never undoes the VM. The rules rest on facts established against Tailscale 1.104.1:
its source, a probe that never logged in, and a Headscale run on an internal Docker network.

- **Ownership.** The marker `/var/lib/agent-warehouse/tailscale-installed` is written before the package's
  repository: a Tailscale with it, or none at all, is the product's to install and maintain, never to remove; a
  package dpkg has without it, or a Tailscale dpkg does not know (Tailscale's static binaries, the snap), was installed
  some other way and is reported and left. `tailscale-joined` holds the node key of the login the product's own join
  made, or `pending` while a sign-in it started has not ended; only that login's settings are ever changed, so a login
  made by hand keeps its own, as a gh login made by hand does ([§5.6](#56-github_projects--sign-in-to-github-clone-an-accounts-repositories)).
- **The install, layer 1**: the role's entry `system` (`roles/tailscale/tasks/system.yml`), which the system play
  imports under the tag `tailscale` and never in an image: `ownership.yml`, then `install.yml` where Tailscale is the
  VPN and the product's. A systemd drop-in (`TS_NO_LOGS_NO_SUPPORT=true`, where `tailscale_upload_logs` is false)
  goes on before the package, whose postinst reloads systemd before it starts `tailscaled`, so that the drop-in covers
  the first start; the deb822 source carries the vendored key, under the distribution's own name; the package is
  `present`, never `latest`, since an upgrade restarts `tailscaled`. Nothing else of the role runs.
- **The join, layer 2**: the step `vpn-join` (`lib/claude_vm/guest/layer2/tailscale.py`). The state is read as root
  from `tailscale status --json`, again until it is neither `NoState` nor `Starting`, 30 seconds at most, and from
  `tailscale debug prefs`: everything is decided from those, never from human output. **The key is sent once**: only
  from a settled `NeedsLogin` with no `HaveNodeKey`, on a VM whose Tailscale never had a login, and never to a node that
  has one, since a key Tailscale no longer accepts logs it out (tailscale#19501). That a VM's Tailscale had a login is
  kept in its record in Proxmox (`joined`), where the VM cannot change it: the configure writes it from what the step
  saw, and hands it back to the step, which fails by name where a run hands it none. A VM logged out from inside, as its
  root can, is so never handed the fleet's key. The key goes in as `tailscale up --auth-key=file:/dev/stdin`, on its
  standard input alone, never a word or a file. The state is then read again, settled, and the marker made to say what
  the join left. A refusal is a report, not a failure, since the key is every VM's, and after an `up` that ends
  `Unreachable` the key is not sent again in that run.
- **Settings.** On a running login the product made, one `tailscale set` naming only what differs from `debug prefs`
  (the host name, Tailscale SSH, routes, DNS). Tags are compared and reported, never set: `set` has no
  `--advertise-tags`.
- **The join method** (`tailscale_auth_method`): `auto` joins with the key where one is held and the VM never joined,
  and leaves the VM for the web login otherwise; `key` is the key only, and a VM that had a login and has none fails,
  saying why; `web` leaves the key unused. An OAuth client's secret is never sent with no tags.
- **The web login** (`lib/claude_vm/guest/signin/tailscale.py`), a sign-in of the queue
  ([§4.11](lifecycle.md#411-aw-login-the-sign-in-queue)): one keyless `tailscale up --timeout=5s` an attempt, since each
  keyless `up` mints a new page and the one on screen would stop working; the page read once, said, and opened here
  only where it is Tailscale's own sign-in page or one under `tailscale_login_server`; then the state is read until
  `Running` or `NeedsMachineAuth`, up to `tailscale_login_timeout`. The marker says `pending` before the page is said,
  so that a page approved after the run is the product's login, which the next configure records. An expired login
  made by hand is reported and never signed in again over, since `up --reset` would take its settings and make it the
  product's.
- **The report** is one line a VM, `lib/claude_vm/status/lines.py`'s, which `aw status` says too, the tailnet named.
- **Off** (`vpn` not `tailscale`): the markers alone are read, and nothing is logged out, no device deleted and no
  package removed. Choosing no VPN and removing one are separate: taking it off is by hand (the guide's
  [Turning it off](../guides/tailscale.md#turning-it-off)), and `aw destroy`'s release does it for a VM it deletes: the
  node logged out, and its device deleted through Tailscale's API from this computer, only where its name is the VM's
  ([§4.5](lifecycle.md#45-aw-destroy-confirm-save-release-delete)).

`tests/unit/test_aw_tailscale.py` holds the join against `tests/molecule/fake_tailscale.sh` on stand-in machines, and
`tests/unit/test_aw_signin_tailscale.py` the web login, opening no page of the person's; the first greps every
event, file and call for every canned key.

## Until 3.0.0: the 2.x engine's roles

The roles and task files below are still in the tree, reached by nothing but their own tests, until the changes before
3.0.0 remove them. Each section here describes one of them and goes with the change that removes its files. The
subject each served is the numbered section above:

| The 2.x files | Its subject |
|---|---|
| [`roles/proxmox_template`](#rolesproxmox_template--the-2x-build) | [§4.1](lifecycle.md#41-the-base-template-built-and-rebuilt-when-it-differs), [§4.14](lifecycle.md#414-the-golden-template-new-vms-clone) |
| [`roles/proxmox_vm`](#rolesproxmox_vm--the-2x-engines-core-role) | [§4.2](lifecycle.md#42-a-vm-made-the-clone-its-record-its-start-and-its-host-key), [§4.3](lifecycle.md#43-the-fleet-read-back-the-pool-and-the-records), [§4.5](lifecycle.md#45-aw-destroy-confirm-save-release-delete) |
| [`roles/claude_code`'s tasks](#rolesclaude_code-the-2x-tasks) | [§5.5](#55-claude_code--install-claude-code) |
| [`roles/github_projects`](#rolesgithub_projects-the-2x-role) | [§5.6](#56-github_projects--sign-in-to-github-clone-an-accounts-repositories) |
| [`roles/tailscale`'s tasks but `system.yml`, `ownership.yml` and `install.yml`](#rolestailscale-the-2x-tasks) | [§5.8](#58-tailscale--join-the-vm-to-a-tailnet) |

### `roles/proxmox_template` — the 2.x build

Runs on the PVE node over SSH. Everything is guarded by a `qm config <vmid>` probe: a VMID that
exists but is *not* the finished template (a half-built earlier run, or an unrelated VM) is an error
rather than something to skip silently. The probe reads this node's configs only, so a VMID held by
a sibling node looks free to it; before building, the role reads pmxcfs's cluster-wide
`/etc/pve/.vmlist` and refuses a VMID another node holds, naming that node. Without that the build
ran to `qm create` - after the download and `virt-customize` - and died there with
`VM 9000 already exists on node 'pve2'`.

1. Download Ubuntu Noble's minimal cloud image, held to its digest in Ubuntu's `SHA256SUMS` once that list verifies
   by Ubuntu's signature (`SHA256SUMS.gpg`, by the vendored key `files/ubuntu-cloudimage.asc`, found by
   `proxmox_template_image_fingerprint`; `tasks/image_signature.yml`, [§7.15](custom-code.md#715-libclaude_vmopenpgppy--a-vendors-signature-checked-here)):
   the node reads the list and the signature with `uri`, this machine verifies them, and `get_url` is given
   `sha256:<digest>`. `proxmox_template_image_signature` is made from the checksum when that is a list of Ubuntu's
   own on `cloud-images.ubuntu.com`, so any Ubuntu cloud image is held so, and is empty for any other image, whose
   checksum alone holds it. Into
   `proxmox_template_image_dir` (`/var/lib/vz/agent-warehouse`, created `0755`; the build first moves
   `/var/lib/vz/claude-on-proxmox`, its 1.x name, there, so the download is not fetched again). Not a content
   directory of the `local` storage: under `template/iso` Proxmox listed the image as an ISO. The
   minimal image has 288 packages to the server image's 426: no multipathd, fwupd, ModemManager,
   udisks2, polkit or rsyslog, which a headless VM has no use for, and the same kernel package. What a
   development VM needs on top, `common` installs.
2. If `proxmox_template_install_guest_agent` (default true), **copy** the image and run
   `virt-customize --install qemu-guest-agent --truncate /etc/machine-id` on the copy. The pristine
   download is left untouched so `get_url` stays idempotent.
3. `qm create` with `--agent enabled=1`, virtio NIC, virtio-scsi, serial console, and `--pool` with
   `proxmox_template_pool` (`proxmox_pool`), so that a token granted the role on that pool alone may clone it.
4. `qm set --scsi0 <storage>:0,import-from=...,discard=on`, then add the cloud-init drive and boot order.
5. `qm template`, then remove the customised copy: `import-from` has copied the disk into the
   storage, so it is derived data a rebuild makes again, and it was ~600 MB per node otherwise.
   The download stays. Without the guest agent the import path *is* the download, which is kept.

Two non-obvious details, both load-bearing:

- **`dhcpcd-base` is installed alongside `libguestfs-tools`.** It is not pulled in on Proxmox 9, and
  without it the libguestfs appliance cannot DHCP, so `--install` fails with
  `Temporary failure resolving 'deb.debian.org'`.
- **`--truncate /etc/machine-id`.** Clones sharing a machine-id send the same DHCP client identifier
  and can be handed the same lease.

### `roles/proxmox_vm` — the 2.x engine's core role

The only role that talks to the Proxmox API. All API parameters come from `module_defaults` on the
`group/community.proxmox.proxmox` action group, and the whole block is `delegate_to: localhost`.

**`tasks/main.yml`** — four validation asserts, split by condition on purpose (a single catch-all
message once sent someone with a mistyped VM name off to check their API token): connection
settings, VM name, login credentials, VM ID. `proxmox_vm_state` is *not* asserted here because
`meta/argument_specs.yml` declares its `choices`, validated before the first task runs. Then: look
the VM up by name (with its config), refuse a duplicated name, record existence, then either refuse
an existing VM that is a template or lacks the tag and branch to `present.yml`, or run the ownership
check and `absent.yml`, both only for a VM that exists.

**`tasks/present.yml`**

| Step | Notes |
|---|---|
| Refuse another size | an existing VM given a size it does not have (`proxmox_vm_size_differs`) fails before anything about it changes, but where it needs configuration (`proxmox_vm_force_update`, or a run that stopped): a VM is never resized behind the run's back |
| Refuse a list, or add to one | `--repos` (`proxmox_vm_repos`) for a finished VM with no list of its own fails before anything changes; a finished VM's list is added to in one call, only when a name is new. A new VM's notes are read after the clone, and the settings call writes the line before the start, since a VM started but unfinished is reachable by `--only configure`, which would otherwise clone the fleet's list |
| Clone | `throttle: 1` only when Proxmox picks the VMID; a fleet's VMIDs are pre-assigned — see [§9](failure-modes.md). With `proxmox_vm_pool` (`proxmox_pool`), `pool=` makes the VM a member as the clone's task ends, for a token granted the role on that pool alone ([A pool of the project's own](../getting-started/proxmox-access.md#a-pool-of-the-projects-own)) |
| Assert `clone is changed` | a VMID collision returns `changed=False` and the *template's* VMID |
| Record VMID | `when: not proxmox_vm_exists` |
| Tag the new VM | its own call, straight after the clone — see [§8](convergence.md#rolesproxmox_vm-the-tag-set-first) |
| Apply hardware + cloud-init | cores, memory and its minimum (`balloon`, from `proxmox_vm_memory_min_mb`, equal to the memory unless set: Proxmox reads 0 as no balloon device, which would also stop the VM reporting its memory use), `proxmox_vm_size`'s where the run gives one; none of what a sized VM keeps on a repair, each part of its size the run does not give (`proxmox_vm_kept_size`), never the settings' in its place; `when: proxmox_vm_needs_configuration`; to `proxmox_vm_found_node`, the node the lookup found the VM on, as is every call after the clone — a migrated VM is no longer on `proxmox_vm_node` |
| Resize root disk | same condition, but not for a sized VM keeping its disk; `proxmox_disk` no-ops when already the right size |
| Start | `when: needs_configuration or proxmox_vm_start_existing` |
| Mark finished | removes `agent-warehouse-unfinished`, which the settings call added — see [§8](convergence.md#rolesproxmox_vm-the-cloud-init-user-and-the-unfinished-tag) — and tags a VM this run sized `agent-warehouse-sized`: only here, so a run that stopped before has sized nothing, and the next finishes the VM with the size it gives, or the settings' |
| Read NIC config | only for a VM this run cloned: `until` non-empty, `retries`/`delay`, `failed_when: false`; an existing VM's config is the one the lookup fetched (`proxmox_vm_found_config`); then a dedicated assert |
| Wait for guest agent | polls until an IPv4 appears, breaking early on 401/403 |
| Record address | `set_fact proxmox_vm_address`, then assert non-empty |

The read-then-assert pairs exist so a failure reports *what to fix* (check that the API token holds
`VM.Monitor` on PVE 8, `VM.GuestAgent.Audit` on PVE 9) instead of Ansible's generic retry timeout.

**`tasks/absent.yml`** — stop, delete
with `force: true` (which also covers a VM restarted between the two calls) and
`destroy_unreferenced_disks: true` (a disk that still carries the VMID but that the configuration no
longer lists goes with the VM - these VMs are deleted often, and the tag check has already
established the VMID is this project's). No SSH host key is forgotten: the VM's is filed under its identity, which no
VM made later has, so it only refuses any other VM given it ([§4.5](lifecycle.md#playbooksdestroyyml--confirm-release-delete)).
There are no cached facts to clear: the project has no fact cache ([§13](toolchain.md)).

**`vars/main.yml`** holds the role's lazily-evaluated internals — see [the 2.x role's computed internals](variables.md#rolesproxmox_vmvarsmainyml-computed-internals).

### `roles/claude_code`: the 2.x tasks

`getent` resolves the target user's home (tilde expansion for another user is not reliable), then one
of two install paths:

- **native** (default): probe `claude --version`; install when missing, or when `claude_code_version`
  is an exact `x.y.z` that differs from what is installed. `stable`/`latest` self-update, so they are
  installed once and never reinstalled. Never through Anthropic's installer script, which checks the binary
  only against a manifest from the same server and verifies no signature: the VM reads the version a channel
  names (`{base}/stable`), that release's `manifest.json` and Anthropic's detached signature of it
  (`manifest.json.sig`) with `uri`, from `claude_code_download_url`; this machine verifies the signature with
  the vendored key, `files/claude-code.asc`, found by `claude_code_release_fingerprint` (the
  `openpgp_verified` filter, [§7.15](custom-code.md#715-libclaude_vmopenpgppy--a-vendors-signature-checked-here));
  and the VM downloads the binary for its platform (`linux-x64` or `linux-arm64`, from the gathered
  architecture) held by `get_url` to the digest the verified manifest gives, into the user's own
  `~/.claude/downloads` (a `/tmp` mounted `noexec` would refuse to run it) in a `block` with an `always:` cleanup,
  and runs its own `install <the release verified>` - never the channel's name, which the binary could resolve and
  fetch again for itself - then holds what `~/.local/bin/claude` resolves to to the same digest. The channel is the
  `autoUpdatesChannel` setting `settings.yml` writes. It carries no signature and needs none: the version it names
  must have a manifest that verifies, be that version's (the manifest names it), and be `claude_code_signed_since`
  (2.1.89, the first release Anthropic signed) or later, so whoever serves the channel can only pick among
  Anthropic's signed releases. An exact version older than that is refused. The reads have a timeout, retries and
  a size bound, and run under `--check`. What the role verifies is what it installs: the binary's own updates
  after that are its own, from Anthropic's servers, and a VM installed before 2.6 is not compared with anything.
- **npm**: `community.general.npm` with `version: omit` for `stable`/`latest`.

#### `settings.yml`: managed settings

`settings.yml` merges managed settings *over* whatever is on the VM (`slurp` with
`failed_when: false`, `combine(recursive=True)`), so a user's own edits to `~/.claude/settings.json`
survive a re-run. Every task there is `no_log: true` because the API key passes through. For a native install on
`stable` or `latest` it also writes `autoUpdatesChannel`, the channel the binary updates on; a pinned version sets
none.

A merge can only add, so the role owns `env.ANTHROPIC_API_KEY` explicitly: when nothing managed
sets it, a key found on disk is stale and is removed, along with an `env` block it leaves empty.
Without that, clearing `claude_code_anthropic_api_key` changed nothing on the VM — the key an earlier
run wrote went on outranking the claude.ai login. The file is therefore read on every run, even with
nothing to manage, but parsed only when something is managed or its text contains the key — so with
nothing managed, a hand-broken file the role has no business with does not fail the run. A native install on
`stable` or `latest`, the default, always manages `autoUpdatesChannel`, so there the file is parsed. Once
something is managed the file has to be parsed: an empty or whitespace-only one counts as `{}`, and
one that is not a JSON object fails in a `block` whose `rescue` names the file, rather than as a
`from_json` traceback hidden by `no_log`. A key set through `claude_code_settings.env` counts as
managed and stays.

#### `main.yml`: Remote Control

`claude_code_remote_control: true` additionally runs a Remote Control server on the VM, so its
session appears at claude.ai/code and in the Claude mobile app while executing on the VM.

This is the one part of the project that cannot be fully automated, and the reason is a hard
constraint rather than an omission. Anthropic supports exactly one credential for Remote Control:

| Credential | Model requests | Remote Control |
|---|---|---|
| `ANTHROPIC_API_KEY` | yes | **no** — "API keys are not supported" |
| `claude setup-token` → `CLAUDE_CODE_OAUTH_TOKEN` | yes | **no** — "can only make model requests, so it can't establish Remote Control sessions" |
| Interactive claude.ai `/login` (Pro, Max, Team, Enterprise) | yes | **yes** |

It is on by default, and what happens is **derived from the credentials on the VM** rather than from
a switch — because no switch can create the one credential that works. `just deploy --only configure`
turns it off where an API key is configured, installs it stopped with a path unit waiting where there is
no login yet, and starts it where a claude.ai login is: the steps are below, and what each outcome means
for the user is the guide's [table](../guides/remote-control.md#what-a-run-does-on-each-vm).

A login is what activates it: `just login --only claude` and `just deploy` start the server in the run that
signs the VM in, and a login made any other way starts it through the path unit.

#### `remote_control.yml`, step by step

The role automates everything around the login and stops at it:

1. **Turn it off when an API key is configured**, or when `claude_code_remote_control` is false.
   `ANTHROPIC_API_KEY` outranks the subscription login in Claude Code's credential precedence, so
   configuring both would silently authenticate as the API account and the server would refuse to
   start. This is not a failure: with Remote Control on by default, a VM on the API path is a normal
   configuration, not a mistake. Off is enforced rather than skipped. `main.yml` decides once
   (`claude_code_remote_control_wanted`) and either includes `remote_control.yml` or, for each unit
   file this role installs that exists, the path unit first, stops and disables the unit, removes the
   file and reloads systemd (`tasks/unit_absent.yml`). Skipping alone left an earlier run's server taking sessions after the user opted out,
   and restarting on every boot with the key it could not use. Gating on the file keeps a VM that
   never had the unit untouched, and keeps check mode from asking `systemd_service` about a unit
   that does not exist.
2. **Read what `settings.json` disables.** The file is read back from disk after `settings.yml`
   wrote it, because that is what the server starts with and it keeps keys an earlier run left
   there. The `env` keys that block are the list `claude_code_remote_control_blocking_env` in
   `roles/claude_code/vars/main.yml`, which says why each does: the telemetry opt-outs switch off
   the feature-flag evaluation Remote Control depends on, and the token and provider switches route
   it to a credential that outranks the login. Checked separately, as the same file explains: an
   `apiKeyHelper`, which is a top-level settings key, and an `ANTHROPIC_BASE_URL` pointing anywhere
   but `api.anthropic.com`. The names found
   (`claude_code_remote_control_settings_blockers`, never the values) are part of eligibility in
   step 5, so a VM with one takes the same path as a VM with an unusable credential: unit installed,
   service stopped, the keys and the `claude_code_remote_control: false` switch named. It used to be an
   `assert`, which failed the host for a privacy setting its owner had chosen and kept
   `github_projects` from running behind it.
3. **Resolve the binary.** `command -v claude` under a login shell, because the native installer and
   npm put it in different places and systemd does not read a login shell.
4. **Pre-answer the three prompts** that would stall a headless server — first-run onboarding,
   workspace trust for the session directory, and Remote Control's one-time `Enable Remote Control?
   (y/n)` confirmation (`remoteDialogSeen`) — by seeding `~/.claude.json`. The confirmation is the
   one that matters most: it reads stdin, which systemd points at `/dev/null`, and anything but `y`
   exits 0, so without the seed the unit starts, prints the question to the journal and stops without
   ever registering. Enabling `claude_code_remote_control` is the user's answer to it. Written only when a
   flag is actually missing: Claude Code owns that file and rewrites it constantly, so reasserting the
   whole document every run would report `changed` forever.
5. **Check `claude auth status`**, which returns JSON carrying `loggedIn`, `authMethod`,
   `subscriptionType` and, when a key is in use, `apiKeySource`. Eligibility is
   `loggedIn && authMethod == "claude.ai" && !apiKeySource` and no blocker from step 2, defined once
   in `vars/main.yml` as vars that read the registered results, and shared with `just login --only claude`
   (below), which reads the same two things over SSH. `authMethod` alone
   is not enough: it reads `claude.ai` whenever that login exists, even while an `ANTHROPIC_API_KEY`
   outranks it, and also for a Console login, whose key is reported as `/login managed key`. Only
   `apiKeySource` shows either. The *plan* is deliberately not checked — hard-coding the strings for
   Pro/Max/Team/Enterprise would turn a new plan name into a false refusal, and an ineligible plan
   already fails at service start with Claude Code's own message.
6. **Install the unit either way**, then start it only when eligible. When it is not, the service is
   left disabled and stopped rather than crash-looping, and the play prints what to do — the login
   command, or what is in the way and how to remove it. The tasks that enable, start or stop the
   service also require the unit file to exist. In a real run it always does; in check mode on a VM
   that never had it, `template` wrote nothing and `systemd_service` fails on a missing unit whether
   or not it is in check mode, so without that `just deploy --check` failed on every such VM.
7. **Confirm the server stayed up.** The service is restarted unless the unit file is unchanged and
   the service already active: a server waiting out its restart delay reports `activating`, which
   `started` treats as running. One `active` reading afterwards proves nothing, because `Type=simple` is active as soon
   as the process forks, before the server has tried to register. So the role records the main PID
   and `NRestarts` right after the start, waits `claude_code_remote_control_stay_up_seconds` (20; the scenarios, whose
   server is a stand-in, pass 5 and 2 as an extra var), and requires the unit to be `active`/`running` with the same
   PID and count. An exit shows up either as `auto-restart` or as a
   new PID and a higher count. The count is compared, not required to be 0, because systemd keeps
   it for as long as the unit is not fully stopped, so a healthy server that once restarted through
   an outage has a non-zero count. The check runs only when the start task reports `changed`: a
   `started` against a server that was already running changes nothing, has nothing to prove, and
   would otherwise cost 20 seconds per batch of forks on every configure run of a live fleet. After a
   sign-in it always runs: the service waited disabled for the login, so enabling it for boot reports
   a change even when the path unit started it moments before. It is skipped in check mode too, where
   nothing was started. The role's Molecule side effect re-runs
   the role against the live server and asserts the PID and `NRestarts` are untouched, then changes
   the permission mode and asserts a new PID and the new unit text.

#### `remote_control.yml`: the service unit

The unit runs as the VM user from `~/projects`, with `Restart=always`, `RestartSec=10`,
`RestartSteps=5` and `RestartMaxDelaySec=300`, and no start limit (`StartLimitIntervalSec=0`).
`always` because the server stops by itself for reasons that are not failures — server mode exits
after about ten minutes without a network — and `on-failure` restarts only an unclean exit. No start
limit because once reached it left the unit failed until someone intervened, after an outage or a
boot that raced the network. The delay backing off from 10 seconds to five minutes is what keeps an
expired login, which cannot be renewed without a browser, from spinning. `RestartSteps` needs
systemd 254; the VMs run Ubuntu 24.04 with 255.

#### The sign-in playbook

`playbooks/claude_login.yml` (`just login --only claude`, and the sign-in step of `just deploy`) discovers
the VMs and runs the role's `login` entry point (`tasks_from: login`) on them, one VM at a time
(`serial: 1`). It reads `claude auth status` as `claude_code_user` through a login shell and decides
from the same vars as step 5, so the two cannot disagree: when the playbook decided from `loggedIn`
alone, a VM signed in with a Console account, a `setup-token` token or an API key was told by each
command to run the other. Bare, it reports each VM, with `just login <vm> --only claude` and the
by-hand `ssh -t dev@<address> "bash -lc 'claude auth login'"` for a VM with no login. The `bash -lc`
puts `~/.local/bin` on `PATH` on any VM: on one configured before `common`'s sshd PATH drop-in
([§5.3](#53-common--os-baseline)), `ssh` runs a command in a non-login shell without it, and Ubuntu's
`.bashrc` returns early for one.

Given names, or from `just deploy`, it signs a VM with no login and no API key in by the browser
(`browser_login.yml`). Once every VM has had its turn at the prompt, a follow-on play includes
`after_login.yml` for each VM signed in just now, which runs `remote_control.yml` as root, as `just deploy
--only configure` would, to start the server in the same run. The report says how each VM is signed in, and a
VM whose Remote Control is off on purpose (an API key from the vault, or `claude_code_remote_control: false`)
is said to be so, with nothing to fix; `just deploy <vm> --tags claude_code` is named only for a
VM signed in in a way Remote Control cannot use, which a fix by hand then needs started.

#### `browser_login.yml`: the browser sign-in

What it rests on was probed against Claude Code 2.1.296 in throwaway containers, never against a real
account. With no terminal, `claude auth login` prints `Opening browser to sign in…`, `If the browser
didn't open, visit: <url>` and `Paste code here if prompted >`, then reads one line from stdin. The
printed URL is the manual flow - `code=true`, redirecting to `platform.claude.com/oauth/code/callback`,
the page that shows the code after Authorize. Given `BROWSER`, claude also runs it with a second URL of
the same attempt (the same `state` and `code_challenge`) that redirects to
`http://localhost:<port>/callback`, and listens on `127.0.0.1:<port>`, a random port; a code arriving
there ends the attempt as a pasted one does (exit 0 signed in, 1 refused; probed 2026-10-11 with a
recording `BROWSER` and a bogus code through the callback). The first version of this flow saw only the
printed URL and concluded no tunnel could complete the login; the second URL is what makes one possible.
The line is `<code>#<state>`, split on `#`. A wrong code prints `Login failed: ...` and exits 1; a right
one writes `~/.claude/.credentials.json`, prints `Login successful.` and exits 0; a line without `#`
prints `Invalid code. Please make sure the full code was copied.` and waits for another. So the flow:
mkfifo a pipe under `~/.config/agent-warehouse/`; start `exec 0<>pipe && echo $$ >pid && exec claude
auth login` with `async`, so claude holds its own input open and never sees an early end of it, and the
recorded pid is claude's because the shell exec's into it (in a `( ... )` subshell `$$` is the parent's);
`wait_for` the URL. With `claude_code_login_redirect` (which follows `login_desktop`), claude's
`BROWSER` is a script that only records the page it is handed; the run reads it, takes the callback
port from its `redirect_uri` (1024-65535), and forwards that port from the controller with `ssh -f -n -T
-o ExitOnForwardFailure=yes -o AddressFamily=any -L 127.0.0.1:<port>:127.0.0.1:<port> -L
[::1]:<port>:127.0.0.1:<port> <user>@<vm> 'echo $$ >pidfile && exec sleep <wait+60>'` on a connection of
its own, from `delegate_to: localhost`. Two forwards, one per loopback address, never one on `localhost`:
OpenSSH listens on every loopback address for that one and counts it made once any one binds, so a port
another program holds here on one address does not fail it, while a browser tries both addresses for
`localhost`, whatever this machine's resolver says (Chromium `::1` first, Firefox both). With two,
`ExitOnForwardFailure` fails the ssh unless each binds; the cost is that a machine with no IPv6 loopback
always pastes. `AddressFamily=any`, because ssh binds each forward on the family that option names, so a
user's `AddressFamily inet` (or `inet6`) would fail the `::1` (or `127.0.0.1`) forward on every sign-in;
ssh keeps the command line's value over the config's, and the connection, to the VM's IPv4 address, is the
same either way. Up, it opens that page
here - only when it matches `claude_code_login_page_pattern`, Claude's own authorize URL, since the VM
chooses it - and waits on the async job with no prompt (`claude_code_login_approval_timeout`); the
`always` section kills the far end's `sleep` by its pid, only while `ps` names it a sleep, which ends the
forward. The opener is looked for first, and the redirect is taken only where `page_opener` finds one
(`BROWSER`, or `open` / `xdg-open` under `login_desktop`) and `SSH_CONNECTION` is unset on the controller:
a page opened on another machine sends that machine's browser to its own localhost, and the run would wait
out the approval for nothing. That, a forward that fails (the port taken here), a page that is not
Claude's, or a code given in `claude_code_login_code` falls back to the paste: say the printed URL; open it on the controller
(`login_desktop`, off in every test); `pause` for the code under `no_log`, which reads the terminal through the main `ansible-playbook` process and,
with no terminal, returns nothing at once - the skip; check with `async_status` that the attempt still
runs, since past `claude_code_login_timeout + claude_code_login_attempt_seconds` Ansible's async limit
has ended claude and a late code would go into a pipe nobody reads (said at once instead); hand the code
over on stdin to a writer that opens the pipe read-write, which never blocks even if claude is gone, and
refuses anything at that path but a pipe, since `<>` would otherwise create a plain file and write the
code into it; `wait_for` any answer after claude's prompt (`prompted > \s*\S`), not three known ones, so
a refusal nobody listed (an account on hold, a managed policy) ends the wait at once; on `Invalid code`,
which a code copied only up to its `#` gets while claude goes on waiting on the same page, ask once more
for the whole code; then, in an `always`, give claude a moment, end the recorded pid if the job still
runs (an attempt nobody completes, or a malformed code it is still waiting on) - a TERM, on which claude
exits at once, and a KILL only if `kill -0`, asked every tenth of a second, still finds the pid a second
later, so none goes to a pid claude no longer holds and the attempt ends the moment claude has - collect
and clean up the job, and remove the files. The outcome is `claude auth status` again, not what claude
printed. A pasted code is never written as a bare newline, which claude would answer `Invalid code` and
go on waiting.
Before any of it, a sign-in of the same VM still waiting - a run left at its prompt, a second `just
login --only claude` - is refused by name: its pidfile names a live process whose command line `ps` shows as
`auth login`, and taking over its pipe and pidfile would hand one run's code to the other's claude. A run
stopped while it waits - Ctrl-C, a closed terminal - ends there and then, with no `always` section run, so
its claude would wait out Ansible's async limit (`claude_code_login_timeout` plus half an hour), every sign-in
of the VM refused meanwhile, and the far end's `sleep` keep the forward, and this machine's port, up for the
wait and a minute more. Nothing can run at the Ctrl-C, so the next run recovers instead: each attempt
records, before its pid, the run that waits for it (`claude-login.run`, from the `controller_run` filter,
[§7.4](custom-code.md#74-libclaude_vmtextpy-and-desktoppy--what-a-machine-printed-made-plain-and-the-page-opener)) - this machine's name and boot
(Linux's boot ID, or macOS's PID 1 start), the pid of the run's own `ansible-playbook` (the parent of the
worker each task is forked into) and that process's start. A sign-in that finds an attempt waiting, or the
forward's far end still a `sleep`, reads that record and asks this machine about it
(`controller_run_state`): a run still under way is refused as before; a run of this machine, since it last
started, whose process of that start is gone leaves nothing waiting, so its claude is ended - a TERM, a KILL
only while it is still `auth login` a second later - and its far end's `sleep` with a TERM, which ends the
forward's `ssh` here, each pid asked again before every signal, and the sign-in goes on. A run this machine
cannot ask about - another machine's, this one's before it last started, or none recorded, as an earlier
version's - is refused too, with the `ssh <user>@<vm> kill <pid>` that ends the attempt by hand and when it
ends by itself. The record comes back from the VM, which may have written anything there: only a host name
and a pid are ever quoted from it, and nothing unreadable is ever taken for gone. What
claude printed reaches a message only without its control characters (`claude_code_login_said`): the VM
user controls that text, and 2.21 writes a failure's `[ERROR]` line to this terminal and the run log
raw.

#### `browser_login.yml`: no terminal probe

Nothing decides from a terminal probe. A `( : < /dev/tty )` in a `pipe` lookup runs in an Ansible
worker detached from the controlling terminal, so it says "no terminal" even on `just deploy` at one,
where `pause` reads fine; the main process reads only when it owns the terminal's foreground process
group. An answer is the one proof of an attended run, and it is per VM: the sign-in sets
`claude_code_login_answered` (a code entered, or the browser come back) or `claude_code_login_skipped`
(Enter, no terminal, or a browser that never came back) on the VM itself, and `just deploy` runs GitHub's
device flow and Tailscale's web login, which wait for a browser, never for the second
([`deploy.yml`](lifecycle.md#deployyml), [`roles/github_projects`](#rolesgithub_projects-the-2x-role)).

#### Failures under `serial: 1`

The sign-in play is `serial: 1` only when it can prompt (names given, or `just deploy`); a bare report
reads the fleet at once. Under serial a VM whose sign-in fails is a whole batch failed, which
`PlaybookExecutor` turns into the end of the run - every later VM and every later play. So the sign-in
play rescues a failure, says it with the `just login <vm> --only claude` that retries it (added where the
failure does not name it already), records it - for NEXT STEPS too, under `claude`, so a deploy that goes
on past it still lists it at the end - and a last play without serial fails each such VM, unless
`just deploy` imported the playbook (`claude_vm_login_in_deploy`): deploy has done its job and goes on to
GitHub and the editor's window. `rescue` handles failed tasks, never an unreachable host, so a play before it pings
every VM with `ignore_unreachable` and records one that does not answer the same way. Both records are
`playbooks/tasks/sign_in_failed.yml`, which GitHub's and Tailscale's sign-ins import as well: its fact,
`claude_vm_<sign-in>_login_failure`, and its NEXT STEPS stat are named from the sign-in's word, the
repository's one templated `set_fact` key (`set_fact` and `set_stats` template their keys), and the plays
around it stay each playbook's own. The rescued
block's condition is on its task, not on the block, whose `when` would also skip the rescue's message
once the failure it tests for is recorded. The rescue's first
task re-raises `pause`'s abort (Ctrl-C, then A): the person asked for the run to end, not for the next
VM's page. The work after a sign-in - Remote Control's start and its stay-up check - is not a sign-in,
so it runs in the follow-on play, after the last prompt, and a failure there is recorded in
`claude_vm_configure_failures` with the command that retries it, and for NEXT STEPS under
`remote_control`, failing the VM at the end of `just login --only claude` and at the end of `just deploy`
alike.

#### `remote_control.yml`: the path unit

A VM that waits for its first login also gets a path unit, `claude-remote-control.path`, with
`PathChanged=` on the credentials file and `Unit=` the service, so a login made any other way - the
Claude terminal of `just code`, or by hand - starts the server by itself. Probed in a systemd
container: `PathChanged=` starts the service when the file is created, by a plain write or an atomic
rename, and leaves a stopped service stopped; `PathExists=` restarts it instantly whenever it stops
while the file exists, which with no start limit would spin on a refused login and undo every
`systemctl stop`. `PathChanged=` fires on any change to the file - created, rewritten, renamed into
place, removed, its mode changed - so a token refresh or a logout fires it again, and the unit lives
only while the login is the one thing missing (`claude_code_remote_control_bridge_wanted`): the run
that finds the VM signed in, or a settings blocker, removes it (`tasks/unit_absent.yml`, shared
with turning Remote Control off) before it starts the service, so a start the server refuses - an
organisation that disabled Remote Control - leaves no path unit behind to start it again later.

#### Under `just status`

`just status` reads, and never runs `claude`: whether `claude auth status`
can refresh a login's token, and so write, is still to be checked on a real VM, and `just status` changes
nothing ([`tools/status`](lifecycle.md#toolsstatus--read-only-drawn-live)). It reads where the native
installer's `~/.local/bin/claude` link points - its version, the target's name - whether
`~/.claude/.credentials.json` is there (the file's being there, never what it holds), and Remote Control's
service and path unit with `systemctl show`, which reads a unit and starts nothing. `just status` then says the login as
stored or not, and Remote Control as running, down (failed or restarting, with its restarts), waiting for
the login, stopped, not set up, or off on purpose.

#### How the 2.x tasks are tested

`tests/unit/test_remote_control_playbooks.py` runs the playbook against canned `claude auth status`
output, and the check-mode path against a stand-in `systemctl`; `tests/unit/test_claude_login.py` runs
the sign-in against `tests/molecule/fake_claude.sh`, which behaves as probed, for every outcome claude
has (accepted, refused, malformed, refused in other words, an error in place of the page, an attempt
that ended, a sign-in still waiting, a stale earlier attempt, one a stopped run left waiting) and five times at a pseudo-terminal;
`tests/unit/test_sign_in_plays.py` runs the playbooks' shape - the reach play, the follow-on play, the
batches - and deploy's own sign-in steps; the claude_code role scenario lands a login with only the
path unit waiting and sees the server start; and the configure scenario's side effect signs its
container in with the stand-in, after which the real role starts Remote Control under systemd.

### `roles/github_projects`: the 2.x role

`main.yml` validates the username, includes `auth.yml`, resolves the target directory from the home
`auth.yml` read and makes it, then includes `clone.yml`.

**Two credentials, one token.** A private repository is *listed* with an API token and *cloned*
with a git credential, and a push or `gh pr create` later needs the latter again. The role gives
all three jobs the same token through `gh` on the VM, which stores the token it is signed in with
(`~/.config/gh/hosts.yml`, 0600), prints it back with `gh auth token`, and answers git's credential
helper protocol with it (`gh auth git-credential`). Which token that is follows the same shape as
Remote Control's decision ([`roles/claude_code`](#rolesclaude_code-the-2x-tasks)): derived from what the VM holds, never from a switch alone.

#### Signing gh in: `auth.yml`

`auth.yml`, as `github_projects_user`:

1. **Read gh's state**, as `just login --only github` reads it (`login_read.yml`): the user's home
   (looked up only when `github_projects_home` does not give it), `which gh` (a VM built with
   `dev_tools_install_gh` off gets a message, not a failure), then `auth_status.yml`:
   `gh auth status --hostname github.com --json hosts`, which exits
   0 signed in or out and keeps its prose on stderr, and, when signed in, `gh auth token` under
   `no_log`, and the role's own marker (step 3). `vars/main.yml` turns the JSON into
   `github_projects_signed_in` and `github_projects_login_kind` - `env` from `tokenSource`, else
   `pat` (`ghp_`, `github_pat_`) or `oauth` (`gho_`) from the prefix of the token `gh auth token`
   printed, because the status JSON carries no token without `--show-token`. The kind is for
   `just login --only github`'s report; the logout in step 3 does not rely on it. A non-zero exit from the
   status command is gh refusing `--json`, which came in gh 2.81.0 (2025-10-01), and fails the host
   naming the version: read as "signed out" it would print the sign-in command on every run and
   never configure the helper. `auth_status.yml` is a file because it is included again after a
   change: a skipped include leaves the registers alone, where a skipped copy of the tasks would
   overwrite them with a skipped result.
2. **Sign in from the vault token** when there is one and the stored token differs, and only over a
   login that is not the user's own - gh signed out, the role's own by step 3's marker, or
   `github_auth_method: token` (`github_projects_token_sign_in`); a login made by hand stays, and each
   run says the token only lists there: `gh auth login --with-token --insecure-storage`, the token on
   stdin, `no_log`. A headless VM
   has no credential store and gh would fall back to the plain-text file anyway; asking for it keeps
   a future gh that finds a store from putting the token where the role cannot read or remove it.
   A refused token fails the host with gh's own line, which names the cause and never the token - but under
   `auto`, one gh refuses for want of a scope (a classic token with `repo` alone, as earlier versions asked
   for, lacks `read:org`) keeps listing and gh stays signed out, the scopes to add said
   (`github_projects_token_short`): every VM shares the token, so failing it would fail every VM on upgrade.
   `github_auth_method: token` still fails. Every task that renders the token is `no_log`, and a message or a
   task var asks `github_projects_token_set`, never the token itself.
3. **Sign out the login the role made when the vault token is cleared**, the other direction of
   the same rule, as `settings.yml` removes the API key it wrote. gh cannot tell the role's token
   from one the user pasted by hand, so the role leaves a marker whenever the login is the vault
   token's - the token's SHA-256 digest in `~/.config/agent-warehouse/gh-login`, 0600, rewritten
   if it goes missing - and signs out, by account (`--user`), only a stored token whose digest the
   marker holds, removing the marker with it. No marker, a stale one, a device-flow login, a
   `GH_TOKEN`: each stays whatever the vault says. A device-flow login the role made leaves a marker
   of its own, `gh-device-login` (the digest of the token that sign-in stored), apart from this one so
   that its logout rules stay the vault token's: `just destroy`'s `release` entry point reads it to say
   where that token is revoked ([`playbooks/destroy.yml`](lifecycle.md#playbooksdestroyyml--confirm-release-delete)).
   It does not revoke it: GitHub ends every GitHub CLI sign-in of the account with it.
4. **Make gh git's credential helper** with `gh auth setup-git --hostname github.com`, once:
   gh writes `credential.https://github.com.helper` twice, an empty entry that cuts any inherited
   helper chain and then `!/usr/bin/gh auth git-credential`, and the role looks for an entry whose
   command is `gh` the way gh itself does, so a second run changes nothing. The helpers are read
   whenever gh is signed in, `github_auth` or not.
5. **Say what is missing** on a signed-out VM: the device-flow command (or, under `just deploy`,
   `github_projects_sign_in_follows`, that the deploy signs it in next), which adds
   `github_projects_login_scopes` to gh's default scopes (`repo`, `read:org`, `gist`) with `-s` - none by
   default, since `workflow` lets a push change `.github/workflows/`, the road to a repository's Actions
   secrets - and that private repositories are not listed until then.

#### Listing and cloning: `clone.yml`

`clone.yml` lists with `github_projects_listing_token` - the vault token, else whatever gh holds -
so the run after a device-flow login reaches the private repositories with nothing in the vault.
The identity is read first, key by key: a configured `git_user_name`/`git_user_email` is written
always, otherwise each is derived only where `~/.gitconfig` has none - the display name or login, and
GitHub's noreply address `<id>+<login>@users.noreply.github.com`. `github_repos` returns the account
only when something is left to derive (`account`): the token's own from `/user`, which the token is
checked against anyway, else `github_username`'s public profile (one more unauthenticated request); an
organisation gives none, which is said. Written with `community.general.git_config` before the helper,
so the two writers of `~/.gitconfig` each check before writing. The listing is `no_log`; its failure
is said by the next task in the module's words, which the module masks (it strips the token and masks
the stripped form too). The filters (`exclude`, then `include` if non-empty, repositories with no branch -
never pushed, or created and given no commit yet - dropped as `empty`, and any whose name starts with a dot, which would be a folder of settings in the projects
folder whose Claude Code trust Remote Control accepts in advance - `.claude`, `.vscode`) are vars in
`vars/main.yml`. A VM with a list of its own (`github_projects_vm_repos`, `just deploy --repos`, published with the VM
from its notes in Proxmox and never read from the VM) takes it in `include`'s place, asks the listing for forks and
archived repositories since naming one asks for it, and has a name GitHub does not list said, never failed: a private
one is listed only once gh is signed in, and the role runs again after the sign-in. A private repository is cloned only where git has a
credential for it - over SSH always, over HTTPS with gh signed in and git's helper (made here, or by
hand) - else skipped and named rather than cloned and failed. The clone runs as the user
under `sudo -H`, so git reads that user's `~/.gitconfig` and the helper reads that user's
`hosts.yml`, with `GIT_TERMINAL_PROMPT=0` so a repository the credential cannot reach fails with
"terminal prompts disabled" and its name instead of git's attempt to prompt. For SSH clones the
role first fetches GitHub's published host keys from `<api_url>/meta` and seeds them into the
user's `known_hosts`.

**The repositories are cloned several at a time, with their submodules** (`github_projects_clone_jobs`,
8), by the role's module `git_clone_many`: one at a time, 24 took 37-41 s, eight at a time 3.3-3.7 s, and sixteen no
less. Each is cloned into `<name>.aw-partial` and renamed into place once git has finished, so a
folder named for a repository is always a whole checkout: a failed clone's partial folder is removed,
and so is one a run cut short left behind (the next run removes it first, as a link if it is one,
never following it). A folder that exists is left as it is, whatever it holds. Every repository is
tried, and the run fails after the last, naming each that failed with git's last line, through
`plain_text`. Full clones only: `--filter=blob:none` measured no faster here, and would lose history
once gh is signed out. `update_existing` defaults to **false** so a re-run never disturbs local work;
on, the checkouts that existed before the run are pulled one at a time with `ansible.builtin.git`.

#### `just login --only github`

`playbooks/github_login.yml` (`just login --only github`) runs the role's `login` entry point, which reads
gh's state as `auth.yml` does, the user's home included (the marker lives under it; when only `main.yml`
looked it up, the entry point's first real run found it missing), decides from the same vars and
reports how a VM is signed in - and, for a
device-flow login that lacks the `workflow` scope `github_projects_login_scopes` asks for, the `gh auth refresh`
that adds it. It names only
what can run there: with `github_auth: false` nothing, and for a vault token not applied yet the
`just deploy ... --tags github_projects` that applies it. Given names, any number, it runs the device
flow itself (`device_flow.yml`) for each VM signed out, then, after the last approval, the whole role
for every VM named, signed in now or before, so the private repositories arrive in that run (and a
vault token is applied); under `just deploy`, whose configure has just run the role, only for the VMs
signed in just now.

`login.yml` is three parts: `login_read.yml` (the home, `which gh`, `auth_status.yml`), the prompt and the
device flow, both on `github_projects_login_due` (gh the role's, signed out, and the device flow its way
in: a fact, which `github_login.yml` reads after the role to say, for a VM whose Claude sign-in nobody
answered, why the flow was not started), and `login_report.yml` (the report, and its NEXT STEPS record,
decided by `github_projects_login_left`, from the core's words, `github_projects_login_report`). `just status` reads
gh's login the same way and says the same line, so it says what `just login --only github` would and signs nothing in.
A check gh could not make with GitHub - no network - is `github_projects_auth_unchecked`: gh says both it
and a refused token as state `error`, and only a refusal carries GitHub's `HTTP 401` or `403`, so status
says "not checked", never "not signed in".

#### `device_flow.yml`: the device flow

The flow, as far as GitHub allows it to go: gh is started on the VM
in the background with no terminal (`async`, stdin closed, both streams to a file under the user's
config; `async_status` resolves `~/.ansible_async` through the connection's shell rather than the
task's environment, which on a VM is the same home the wrapper used and in the unit harness is not,
so the harness sets `ansible_async_dir` per host), which is what makes it print the code and the
page at once and poll. That file is unlinked, never truncated, before gh starts: a run that failed
after starting gh leaves gh polling for up to fifteen minutes, and truncating would share the file
with it, whose expiry line would then end the new wait early, while an unlinked file leaves it its
own inode to die on. gh runs in the job's background, its pid recorded, and the job writes
`gh exited: N` once gh ends however it ends; both waits end on it. A `wait_for` reads the code out of
the file - a word of its own in GitHub's shape, `XXXX-XXXX` - the run prints it with GitHub's own page,
`https://github.com/login/device`, and never a URL out of gh's output, which the VM chooses (a page of the
VM's choosing would open in your browser just as the run asks you to sign in to GitHub). The pages gh
printed are read only to say, when `github_projects_login_page_pattern` (`^https://github[.]com/login/device$`,
gh signing in to github.com alone) does not match one, that gh named another, a sign the VM may not be yours:
such a page is never opened, and the failures that quote gh's own lines (`github_projects_login_said`: gh
started no flow, or ended unapproved) have `<a page that is not GitHub's own>` in its place, so no message
quotes it. On the controller GitHub's page is opened by the `page_opener` filter
(`filter_plugins/desktop.py`, shared with the Claude sign-in: the first `BROWSER` command, `%s`
substituted, else `open`, else `xdg-open`) and the code copied (`pbcopy`, `wl-copy`, `xclip`), both
best effort and both gated by `github_projects_login_desktop`, which every
scenario and the unit harness turn off because their `localhost` is the developer's machine, with a
test that keeps it so. Those controller tasks carry `become: false`: the play's `become` is the VM's
passwordless sudo (or its password, with `common_user_passwordless_sudo` off), and inherited by a task delegated to the controller it is the developer's, which
asks for a password and fails the run (the first real run found this; the harness runs with become
off, so a static test holds it). Control characters are stripped from gh's text before any message
quotes it. Everything after gh's start is a block whose `always` gives gh a moment, ends it by pid if
it still runs, collects the job (`until`, 10 × 1 s), and removes the job file, the output and the
pidfile. The outcome is `gh auth status`, never gh's wording. The wait (930 s) outlasts gh's fifteen
minutes and the async limit (960 s) outlasts the wait, so gh's own expiry line is quoted; a job the
limit ended, or a gh the run ended, is said to have expired. The user's part is the one GitHub
insists on: the code entered on the page. `github_projects_auth_method` picks the credential: `auto`
takes the token when set and the device flow otherwise, `web` the device flow always with a token
used for the listing only, `token` the token only with an empty vault a named failure. The device
flow asks for `github_projects_login_scopes` on top of gh's own and tells gh the clone protocol.

#### Under `just deploy`, one VM at a time

With `github_login_auto_start: false`, `just deploy` (and `just login` with names) asks first: Enter goes
for a VM whose Claude code was entered and `n` skips it; any other VM goes on `y` only. The sign-in play
decides both switches by the rule Tailscale's shares (`claude_vm_login_starts`, `claude_vm_login_asks` in
`playbooks/vars/sign_in.yml`), after Claude's under both commands (`claude_vm_login_after_claude`). With no terminal
a question would return nothing at once, which is Enter, and start a fifteen-minute flow nobody watches,
so the justfile passes `claude_vm_login_terminal: false` then (`no_tty_args`), and `github_login.yml` asks
no VM: one it would have asked (`claude_vm_login_unasked`) gets neither switch, so no flow, and is told
so where the flow would have run (`github_projects_login_due`), with `just login <vm> --only github`, the
line NEXT STEPS keeps in place of the report's. A `/dev/tty` probe could not tell ([no terminal probe](#browser_loginyml-no-terminal-probe)), so the run is
told. One VM at a time:
`github_login.yml` runs its sign-in play `serial: 1` where it can prompt (names given, or `just
deploy`), and the fleet at once for a report, and `device_flow.yml` refuses a batch of
more than one, since the browser step would otherwise run for each before any waiting began. The
guard reads `ansible_play_batch`: `ansible_play_hosts` is every host of the play, serial or not. A
failed VM is rescued, said and raised again by a later play without serial, so it neither stops the
VMs after it nor, under `just deploy`, the run ([Failures under `serial: 1`](#failures-under-serial-1)); an unreachable one is caught by the reach play
before it, and a failure of the role run after the sign-in is a configure failure, raised at the end
of `just deploy` too, naming the failed repositories and `--tags github_projects`. The flow runs from
`just login --only github` and from `just deploy`, never from `just deploy --only configure`.

### `roles/tailscale`: the 2.x tasks

Runs last in `configure.yml`, in a rescued block ([§4.4](lifecycle.md#playbooksconfigureyml)).
The design rests on facts established against Tailscale 1.104.1 - its source, a probe that never
logged in, and a Headscale run on an internal Docker network - and recorded with their sources in the
plan's research record.

- **Ownership.** `/var/lib/agent-warehouse/tailscale-installed` (`/var/lib/claude-on-proxmox` through 1.x, moved by
  `names.yml` before anything reads it, and read by `ownership.yml` there until then) is written before the repository: a
  Tailscale with it, or none at all, is the role's to install and maintain - never to remove (Off, below); a package dpkg has
  without it, or a Tailscale dpkg does not know (a `tailscaled` of Tailscale's static binaries in
  `/usr/sbin` or under `/usr/local`, the snap's `/snap/bin/tailscale`), was installed some other way and
  is left alone, on and off, and reported while on - off, `configure.yml` runs the role only where the
  marker is: the package beside it would start a second `tailscaled`. Written first, so
  a run that fails halfway leaves something the role knows to finish or remove. `tailscale-joined` holds
  the node key of the login the role's own join produced (`Self.PublicKey`): only that login's settings are
  changed, so a login made by hand keeps its own, as a gh login made by hand does ([`roles/github_projects`](#rolesgithub_projects-the-2x-role)). It holds
  `pending` while a sign-in the role started has not ended - written before the web login shows its page,
  and after a join with the key that ran out of time, which tailscaled goes on with - and the next
  configure records the login that sign-in ended in by its node key, so a page approved after the run is
  still the role's; a join that failed any other way - a refused key, tags the key may not apply - leaves
  nothing pending (`tailscale_join_under_way`: `up`'s timeout line, and no `invalid key:`), since a login
  made by hand after it would otherwise be taken for the role's, and its settings changed. A login is recorded only once it is `Running` or
  `NeedsMachineAuth`: an expired node keeps `HaveNodeKey`, and its old key, while the page that replaces
  it waits. dpkg is asked with `dpkg-query`, not `package_facts`, which needs python3-apt and so cannot run
  on the developer's Mac, where the unit tests run these files.
- **Install.** A systemd drop-in (`TS_NO_LOGS_NO_SUPPORT=true`, when `tailscale_upload_logs` is false)
  before the package: its postinst reloads systemd before starting `tailscaled`, so the drop-in covers the
  first start. Never a pre-created `/etc/default/tailscaled` - a conffile, which dpkg keeps when it exists,
  without `PORT`, and `--port=${PORT}` would fail the daemon. The legacy `tailscale.list` goes (beside a
  deb822 source with another keyring it breaks every apt update), the deb822 source carries the vendored
  key, under the distribution's own name (`/stable/ubuntu`, `/stable/debian`: Tailscale keeps each apart),
  and the package is `present`, not `latest` (an upgrade restarts tailscaled). `python3-debian`, which the
  source needs, is installed with apt's lists refreshed when they are over an hour old, so the role needs no
  refresh made before it: run alone on Ubuntu 24.04 and Debian 12 and 13, with only the lists a cloud image's
  first boot leaves, it passed. A failed install takes the
  repository back out before it fails: a source whose host cannot be reached fails every apt refresh on
  the VM, `common`'s first. `tailscale_daemon_flags` edit `FLAGS` after the package; restarts are tasks
  gated on a change, never handlers, which would run outside `configure.yml`'s rescue. In check mode on a
  VM without the package the package, flags and service are skipped: `apt` fails in check mode on a
  package from a repository the same run adds, and `systemd_service` on a unit that does not exist.
- **State** (`state.yml`). `tailscale status --json`, read `until` the state is neither `NoState` nor `Starting`, 30 s
  at most: tailscaled tells systemd it is ready before its backend has a state, and a joined node waits in
  `Starting` for a relay. Still unsettled is a report. A daemon the role just started that does not answer
  is a failure, named with the CLI's own line. Everything is decided from this JSON and `debug prefs`,
  never from human output.
- **The key.** Used from a settled `NeedsLogin` with no `HaveNodeKey` only - a node that never joined, or
  one logged out by hand, which reads the same - because a key Tailscale no longer accepts, sent to a node
  with a login, logs it out (tailscale#19501). And only on a VM whose Tailscale never had a login: a VM
  logged out from inside, as its root can - or one whose `tailscale` says it was - would otherwise be handed
  the fleet's key, a reusable one that joins devices of the VM's own long after it is gone. Whether it had
  one is kept in Proxmox, where the VM cannot change it, and recorded wherever a run sees it:
  `connect.yml` and the `login` entry point end by setting `tailscale_login_to_record` from
  `tailscale_login_seen` - any login on the Tailscale the role installed, the role's own, one made by hand or
  one expired, each of which leaves a node key, and a sign-in under way, the role's pending marker or a page
  tailscaled holds, which may be approved after the run - and the play after each of them,
  `configure.yml`'s after the role and `tailscale_login.yml`'s after the sign-ins, runs
  Tailscale's plan (`tasks/vpn_members.yml`) and `tasks/vm_marks.yml`, which tags each such VM
  `<ownership tag>-tailscale` (`claude_vm_tailscale_tag`)
  through the API - VM by VM, reading its tags first and writing them back as read, on the VM of that name
  and VMID that carries the ownership tag, never in check mode, and saying, with a NEXT STEPS line, a VM
  Proxmox could not read or write for - and discovery, provisioning's publish (from the role's lookup) and
  `just status` hand the tag to the role as `tailscale_joined_before` (`tailscale_first_join`,
  `tailscale_key_held_back`). Such a VM is left for the web login under `auto`, and fails under `key`,
  naming the tag to remove for one more join with the key (`tailscale_joined_tag`, the role's own input, wired
  from `claude_vm_tailscale_tag`); `proxmox_vm` keeps the tag whenever it replaces
  a VM's tags (`proxmox_vm_kept_tags`). Without a Proxmox VM - Vagrant, the scenarios - nothing is
  recorded, and a VM logged out reads as one that never joined, as before; nor is a login no run saw, made by
  hand on the VM and logged out before the next. It goes in as `--auth-key=file:/dev/stdin`, the key as the
  `command` module's stdin under `no_log`: nothing on argv, no file - `copy` would stage one in
  `~/.ansible/tmp` - and with pipelining never on the VM's disk. The flags are every managed setting
  after `--reset`, so tailscale's "requires mentioning all non-default flags" never fires. A refusal is a
  report naming Tailscale's `invalid key:` reason, not a failure: the key is shared by every VM. The
  reason is `up`'s own line, else a Health message that was not there before the join
  (`tailscale_health_before_join`): tailscaled keeps a login error until an attempt after it ends, so an
  earlier key's refusal is still there when a new key's join runs out of time.
- **Settings.** On a Running login the role made, one `tailscale set` naming only what differs from
  `debug prefs` (`Hostname`, `RunSSH` with `--accept-risk=lose-ssh`, `RouteAll`, `CorpDNS`). Tags are
  compared only when `tailscale_advertise_tags` is set, reported with the admin console as the fix, and
  never changed: `set` has no `--advertise-tags`, and a web login without tags would make a tagged VM the
  user's own device.
- **The web login** (`tasks/login.yml`, `web_login.yml`), where `tailscale_login_possible` holds, as the
  fact `tailscale_login_due` that the question and the login go on, and that `tailscale_login.yml` reads
  after the role to say, for a VM whose Claude sign-in nobody answered, or one a run with no terminal would
  have asked about with `tailscale_login_auto_start: false` (`claude_vm_login_unasked`: never asked, since
  `pause` would answer at once with nothing, which is Enter; as for GitHub, [`roles/github_projects`](#rolesgithub_projects-the-2x-role)), why it was not started - in NEXT STEPS
  in place of the report's line only where the VM is merely signed out (`tailscale_login_signed_out`, the
  report's `NeedsLogin` case), never over a page still waiting, an expired login or a refused key. One `up --timeout=5s` per attempt - each keyless
  `up` mints a new page - then the page is read from `AuthURL` once and opened here, only when it is
  Tailscale's own sign-in page (or one under `tailscale_login_server`), and the state is polled until
  `Running` or `NeedsMachineAuth`, up to `tailscale_login_timeout`. tailscaled finishes a login approved
  after that on its own - seen in the Headscale run - so a wait that runs out is a report, and a later one
  finds the page still pending in the state and says so, before an expired key or a refused one: a fresh
  page would end the one waiting. An expired login is signed in again only when it is the role's (the
  marker holds its node key, which an expired node keeps) or a sign-in of the role's is pending
  (`tailscale_login_expired_elsewhere`): `up --reset` over one made by hand would replace its settings and
  make it the role's, so that one is reported, to be signed in again the way it was made. `just deploy`'s sign-in play still holds its configure play's join, so
  without that order a refusal from earlier in the run hid the page.
- **The report.** One line per VM, the core's words (`lib/claude_vm/status/lines.py`, `tailscale_report_result`), everything the VM reports through `plain_text`, and
  the tailnet named (`CurrentTailnet.Name`), so a login someone else approved into their tailnet shows -
  but not under `tailscale_login_server`, where Headscale sends a constant. Which line applies
  (`tailscale_report_case`) and whether it leaves something to do (`tailscale_report_left`, NEXT STEPS'
  record) come from the same call, and `just status` makes it too. A VM not signed in is told the key joins it
  only where one is filed (`tailscale_key_wanted`, whether a key is set, never the key) and the VM never joined:
  under `auto` with none, the web login alone; under `key` with none, on a VM that never joined, to put one in the
  vault (on `aw`'s road by the vault's own name, `aw vault tailscale_auth_key`), and on one that joined before, filed
  or not, that `key` sends it no key.
- **Under `just status`**: what `ownership.yml` and `state.yml` read, once (`connecting` is said, not waited out), and
  the report's own line, and nothing else - no install, join, setting or sign-in. The report's check-mode cases
  say what a configure would do, which status words as what is missing.
- **The join method** (`tailscale_auth_method`): `auto` joins with the key when there is one and leaves the
  VM for the web login otherwise; `key` is the key only - an empty one fails at the role's first task by
  name, the web login is never offered or started (`tailscale_login_possible`), and an expired node is told
  to be logged out by hand - and its tag in Proxmox removed, where it has one - since the key is never sent
  to a node that had a login, or to a VM that held one of the role's; `web` leaves the key unused
  (`tailscale_key_wanted`).
- **Deleting the device** (`api_delete.yml`), from the controller with `tailscale_api_credential`, which
  `tailscale_api_auth_method` decides: `auto`, the default, takes whatever the vault holds - a credential
  there is the opt-in, as the auth key is for the join - so `token` when there is an API access token (it
  reaches every device; an OAuth client only its tags'), else `oauth` when either half of an OAuth client
  is set (half of one is said by name and never sent), else `none`; `none`, `token` and `oauth` name one.
  `token` is an API access token, `oauth` an OAuth client, exchanged at `/api/v2/oauth/token` for a
  one-hour token (it needs `devices:core`). `GET /api/v2/device/<Self.ID>` first, then `DELETE` only when
  the device's MagicDNS name's first label is `tailscale_hostname` or `<it>-<n>`, and that is not the name
  another VM joins as: `destroy.yml` passes the names of the fleet's other VMs from Proxmox's listing, and of the
  checkout's other hosts' VMs from their aliases (`tailscale_release_other_vms`), and `tailscale_sibling_labels`
  makes each the machine name it joins as, by the same `tailscale_label` rule, with whatever this VM's
  `tailscale_hostname` has around its own (`dev-web-2` beside `dev-web`). Where nothing tells the devices apart -
  a `tailscale_hostname` with no label of the VM's name in it, one name for every VM, or two VMs whose names make
  the same label (`alpha.lab` and `alpha-lab`) - no device of the name is deleted, and the release says so. The VM
  reports the ID, can read its peers' in its own `tailscale status`, and the credential can delete any
  device. A stronger rule - the node's ID recorded in Proxmox at the join, and only that one deleted - would
  need a record of its own (an ID is mixed case, which a tag is not) and readers of it; it is the way to go
  if a VM compromised after its join must name no device at all. The ID goes into the path, and `urlencode` leaves `/` alone, so
  one that is not letters and digits (`tailscale_node_id_pattern`) is said, and no call is made with it. A 404 is a device already gone. Every call is `no_log` and
  `delegate_to: localhost`; the file is always included and its tasks carry the condition, so no register
  is an earlier run's. Run by the `release` entry point, which
  `destroy.yml` runs before deleting a VM: start a stopped `tailscaled`, read the node's ID, log it out,
  delete the device, and record a clause in `tailscale_release_said` - whatever Tailscale the VM has,
  since the VM itself is going.
- **Off** (`unmanaged.yml`), only with the installed marker - `configure.yml` runs the role at all, off, only
  where its `stat` finds the marker ([`playbooks/configure.yml`](lifecycle.md#playbooksconfigureyml)) - says that the Tailscale
  this project installed is left as it is, unmanaged, and changes nothing: no logout, no device deleted, no
  package or repository removed, not even its 1.x names moved. Choosing a VPN and removing one are separate:
  through 2.0, off logged the node out and removed what the role installed, and a `local.yml` that relied on
  Tailscale being the default would have lost it from every VM at the first run after the default became none.
  Taking it off is by hand (the Tailscale guide's "Turning it off"), and `just destroy`'s release does it for a
  VM it deletes. `just status` reads such a VM's state as it does a managed one's (`tailscale_status_unmanaged`:
  the marker and the package both there) and shows it on the tailnet, unmanaged.
