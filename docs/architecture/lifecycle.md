# 4. Lifecycle and control flow

Each verb of `aw` is a workflow, run in the command's own process on the person's computer: `deploy`, `destroy`, `code`,
`login`, `init` and `mcp` are a module each in `lib/claude_vm/engine/`; `vault`, `settings` and `host` are
`lib/claude_vm/fleet/`'s; `logs` and `cancel` are `lib/claude_vm/runs/`'s; `status` is `lib/claude_vm/cli/status.py`'s,
over `lib/claude_vm/status/`; and `install` and `help` are `lib/claude_vm/cli/`'s. This page says what each does, step
by step, and who acts at each step; the mechanisms behind a step are §16's, a page a subpackage ([§7](custom-code.md) lists them), and each
section here names the one that holds its detail. What every run shares, its record, its locks, its log and its end, is
§4.16.

```mermaid
stateDiagram-v2
    [*] --> NoTemplate
    NoTemplate --> Template: aw deploy, its first link (root SSH)
    Template --> Template: rebuilt when it differs from its settings
    Template --> Cloning: the clone, with the record's first form (in parallel for a fleet)
    Cloning --> Unfinished: its UUID read, its record written
    Unfinished --> Running: cloud-init settings, start, address, host key
    Running --> Finished: configure, layer 1 then layer 2
    Finished --> Finished: aw deploy again converges what differs
    Finished --> SignedIn: the sign-ins, in deploy or aw login
    SignedIn --> Window: aw code, the editor over the alias
    Finished --> [*]: aw destroy (save, release, delete)
    Unfinished --> Running: aw deploy again resumes a half-built VM
```

A bare `aw deploy` walks the first five links in order (§4.7); each `--only` form runs one of them and nothing after
it. Every link is safe to run again: it reads what is there first, and a VM a run left part way through says in its
record how far it got.

## 4.1 The base template: built, and rebuilt when it differs

Every VM is a full clone of the base template (`proxmox_template_vmid`, 9000, named `proxmox_template_name`), or of a
golden template made from it (§4.14). `aw deploy --only template`, and a bare `aw deploy` as its first link, make
sure of it (`lib/claude_vm/engine/template.py`), under the fleet's lock held exclusively where no VM is named:

1. **`aw` compares**, with the host's one token and GETs alone: the cluster's listing, and where a guest stands at the
   template's ID, its configuration and the record in its notes. `lib/claude_vm/pve/template.py` judges what was
   read: missing; the same; differing from what the settings would build, each difference said; a difference that
   `proxmox_template_rebuild: false` keeps; a template of the person's own (`proxmox_template_custom`); or refused, a
   guest there that is no template of this engine's, outside the pool or on another node. `aw status` judges by the
   same functions, so the two never disagree.
2. **A way to build.** A template a VM may be cloned from as it is is said and left. Any other needs root SSH to the
   host that answers in batch mode. Where none answers, nothing is created: at a terminal the sentence says what
   would give one (the account's key on the host, the agent, `ssh_identity_file`); with nobody there the run refuses,
   and NEXT STEPS holds `aw deploy --only template` to run at a terminal.
3. **`aw` builds**, holding the host's `template` section exclusively, so that the build waits for clones in flight
   and they wait for it. On this computer, the image's SHA-256 from its checksum list, verified by Ubuntu's key or
   the person's own. On the host, each step one argument list over root SSH with nothing on standard input: the image
   fetched by the host's own `curl` into the engine's image directory and held to that digest; the image tool
   installed by apt where the guest agent goes in and the tool is missing; a copy of the image customised with
   `virt-customize`; the template that differs judged again just before it is destroyed, and removed only where it
   is still this engine's, under the same SMBIOS UUID; `qm create` with the record as its notes and the fleet's
   pool, the disk imported, the cloud-init drive, `qm template`; and the template read back and judged again.
4. **What the build made is recorded** in the host's `host.yml` (`made`) as it is made, an image file, the template
   and each package of the image tool this run installed, so that a cleanup removes exactly that.

A refusal exits 1; a build that began and did not end well exits 2. No run clones from a template that was to be
built and was not. A template a linked clone uses is never removed: Proxmox's refusal is said with
`proxmox_template_rebuild: false` as the way on. A template of the person's own is never built over. Detail:
[§16.4](engine/4-engine.md) ("The base template") and [§16.5](engine/5-pve.md) (its judgement and its commands).

## 4.2 A VM made: the clone, its record, its start and its host key

`aw deploy --only provision`, and a bare `aw deploy` as its second link, makes or resumes each VM named, or
`vm_default_name` (`agent-warehouse-default`) where none is, side by side, at most `run_forks` at once, each under
its own lock (`lib/claude_vm/engine/create.py`). Before anything is created the fleet is read by a changing read
(§4.3), the route settled (§4.15), a VM with no key in `vm_ssh_public_keys` and no console password in the vault
refused, and the base template compared, or a golden template of the VM's key chosen (§4.14). Then for each VM, each
step an event of the run and each safe to run again:

1. **The clone.** Under the host's `nextid` section the next free VMID is asked for, written with its node into the
   run's record, and the clone sent onto it: full, onto `proxmox_storage`, into the pool, carrying the record's first
   form (kind `vm`, stage `cloning`, the name and the run's job) as its description, which Proxmox writes into the
   VM before it joins the pool, so that no member is ever without a record. A VMID another clone took meanwhile is
   asked for again; nothing is deleted there. From the send to the record's write the run's shield holds a Ctrl-C
   off, since a clone cannot be undone.
2. **The record and the label.** The new member is owned by the run's own job and its own clone's task, its SMBIOS
   UUID read, and its record written at stage `unfinished`, with its own list of repositories where `--repos` gives
   one and the agent's mark where an agent's run made it; then `vm_label` in a call of its own.
3. **The settings**, only where the VM needs them (a new VM, one not yet `provisioned`, or a repair under
   `proxmox_vm_force_update`): the cloud-init user, its keys and network, the start at boot, the guest agent, the
   cores and the memory, and the console password where the vault holds `vm_password`. The root disk is grown at
   the create alone; a VM that exists keeps its size, and another size for it is refused.
4. **The start and the address.** The VM is started where it does not run, its address waited for from its guest
   agent on its own network card and held against every running member's; then the record gains `provisioned` and
   the size it was made with. A provisioned VM that is stopped stays stopped unless `--start`.
5. **The host key.** For a VM with no key filed under its identity, a connection of its own takes the key at first
   use into a scratch file, tried again while its `sshd` comes up; the key is filed under the identity in
   `~/.ssh/agent-warehouse.known_hosts`, the record made `keyed`, and the key kept in the fleet's vault where that
   holds none. A `keyed` VM with no key filed is never taken at first use again, since whatever answers at its
   address would be trusted: the step fails, naming the fleet's vault, from which another computer's key reaches
   this one.

A step that fails fails its VM alone, and the run exits 2 while any failed. A run cut after the record's write leaves
a member that the next `aw deploy` resumes from its stage. One cut before it leaves the clone in its first form, which
only the run that cloned it owns: a later run of this computer's waits for a clone a lost run left in flight and takes
it up, and refuses any other first form with the line to delete that VMID in Proxmox. Detail:
[§16.4](engine/4-engine.md) ("A VM made").

## 4.3 The fleet read back: the pool and the records

There is no inventory and no discovery step: every workflow reads the fleet from Proxmox as it starts, through
`lib/claude_vm/engine/fleet.py`, and `aw status` by the same rules (§4.6).

1. **The host opened.** The run's host is `--host`'s, else `client.yml`'s current one; its folder gives the address,
   the certificate the API is held to and the token's ID, and the vault the token's secret
   (`lib/claude_vm/fleet/opened.py`).
2. **The names held**, before Proxmox is asked anything: each to the pattern of a VM's name, none one of the fleet's
   hosts or `localhost`, none `ssh` would take for another host.
3. **The mark**, for a run that changes something: the pool's comment must carry this fleet's mark with
   `controller=none` ([§3](README.md#3-the-identity-model)).
4. **The members.** Each member of the pool is read by its own configuration and judged by the one rule of ownership.
   A name given is the one member of that name: two members of one name are refused; a name none carries is missing,
   or for a deploy that creates, a name to create, refused where a VM of that name stands outside the pool (where the
   token may read `/vms`) or in another host's pool. With no name, every member, and one the run may not change is
   left out and said.
5. **Whether each runs, and its address.** Read from the VM's own endpoint, never from a listing, which lags a run's
   own change; the address from its guest agent alone, held against every other running member's, so that two VMs
   that report one address are both left without it.
6. **The host keys.** Where the run reaches machines, each VM's host key that the vault holds and this computer does
   not is filed here first, so a second computer checks a VM the first one made strictly from its first connection.

A write never takes what a read gave: it takes the `Owned` the rule of ownership made. The client holds the VM at that
VMID to the VM's SMBIOS UUID, read again just before the write, so no write reaches a VM that took the VMID since. A
deletion, a conversion and a write of the changes a decision was made on are held besides to the configuration's digest
of the read that decision was made on; an edit of the record or the settings, and a resize, send the digest of their own
fresh read, so a change made in between is read again.
Detail: [§16.4](engine/4-engine.md) ("The fleet as the engine reads it") and [§16.5](engine/5-pve.md) ("What is the
fleet's").

## 4.4 A VM configured: layer 1 and layer 2

`aw deploy --only configure`, and a bare `aw deploy` as its third link, configures each VM named, or every VM of the
pool the fleet may change where none is (`lib/claude_vm/engine/configure.py`); `aw deploy alpha --tags claude_code`
is the same run for the parts named. The parts are six, in this order: `common`, `vscode_server` and `dev_tools`,
the system layer (layer 1), run by Ansible; `claude_code` and `github_projects`, layer 2, run as plain code over
SSH; and `tailscale`, last, the package from layer 1 and the join from layer 2. For each VM, side by side:

1. **Provisioned and running.** A VM whose record is not `provisioned` fails, naming the provision line; a stopped
   one is said and left.
2. **Reached.** Its host key must be filed under its identity, or it fails before any connection. Its connection is
   the route's (§4.15), strict against the product's known-hosts file; a key refused, or another host key than the
   one filed, ends the reach at once with both fingerprints. Where `--remove-key` names a key, it is taken off the
   VM's account here, before the system layer; a VM that never held it is said to hold none, layer 1 decided as
   without the flag.
3. **Layer 1, or not.** The record's `converged` digest against what the settings and the code make now, and the
   helper's read of the VM (apt's upgrades, a package or a file layer 1 installs gone, cloud-init not done), decide
   whether the system layer runs; a run with `--tags` always runs it. Where it runs, both digests are cleared first,
   so a run that fails leaves none.
4. **The system layer**: `ansible-playbook` as a child of the run, the system play (`playbooks/system.yml`) over the
   one VM, its variables in the run's own directory, held to every secret the run opened, which are struck from
   everything it says. A failed task fails the VM, named.
5. **Layer 2**: Claude Code's install, its settings and Remote Control; `gh`'s sign-in with a pasted token and the
   clones of the account's repositories, or the VM's own list; then Tailscale's join (§4.10), whose failure is said
   with its own line and never undoes the VM.
6. **The record and the alias.** The stage becomes `finished` only where a configure ran all six parts, in one write
   with `keyed`, the VPN joined, and the digests a later configure leaves layer 1 out by; then the alias (§4.8).

A step that fails fails its VM alone and the run exits 2. A configure writes its run's line in each VM's record while
it changes it, and clears it at the end (`machine_claims`: another computer's line is said, or refuses the VM under
`refuse`, with the same line and `--take-over` to run). `aw deploy --check` is the same configure with every change a
read: the system layer's `--check --diff`, each step's own difference, and nothing changed. Detail:
[§16.4](engine/4-engine.md) ("A VM configured", "A run's line on a machine", "The dry run") and
[§16.10](engine/10-guest.md) (the system layer's child, layer 2's steps, what a machine should be).

## 4.5 `aw destroy`: confirm, save, release, delete

`aw destroy alpha beta` deletes each VM named, or `vm_default_name` where none is, with its disks, each under its own
lock (`lib/claude_vm/engine/destroy.py`):

1. **The read**, a changing one (§4.3), and stricter: a name two members carry, a name no member carries, a VM the
   fleet does not own, and any member of the pool that could not be read refuse the run, since an unread member may
   carry a target's UUID. `destroy_allow_unrecorded` lets a member with no record be deleted, said before the
   question; never a template, a copy, or one with no SMBIOS UUID.
2. **The question**, naming each VM, its disks and its host: `Type yes to continue:`, or the names under
   `destroy_confirm: names`. `--confirm alpha,beta` answers it, held to the names in the command's own process. With
   no terminal and no `--confirm`, the answer is no: nothing is deleted and the run exits 1.
3. **The save**, with `destroy_save_sessions` on: a stopped VM started for it, reached over the route, Remote
   Control paused as root, and what of the VM's Claude Code sessions exists only there exported by the VM's own
   `tar` into `destroy_sessions_dir` on this computer (`.sessions/` in a checkout), bounded in size as it arrives. A
   save that fails keeps the VM, neither released nor deleted. A running VM is deleted unsaved only where this run
   tried its `sshd` and nothing answered, or its guest agent was silent; any other failure to reach it keeps it.
4. **The release**, with `destroy_release` on: Claude Code signed out, `gh` signed out (no token revoked), and the
   Tailscale node logged out and its device deleted through Tailscale's API from this computer, only where its name
   is the VM's. A release never stops the deletion; what is left to do by hand is the VM's NEXT STEPS line.
5. **The deletion**, side by side: a running VM stopped, owned again from a read after the stop, then deleted in the
   run's shield, held to its identity and the read's digest, its task followed, and its absence confirmed from the
   listing, never from a refusal's words.
6. **The alias** taken out of the managed SSH config, for a VM said gone. Its host key stays in the known-hosts file,
   the tombstone of its identity.

Each VM is said in one line, `deleted, with its disks.` or why it was not, with its own line to run again. The run
exits 0 where every VM was deleted, 2 where one was not, 130 where a person stopped it. Every root command on the VM
goes through `sudo -n` first, and the vault's `vm_password` on standard input only where the VM's sudo asks. Detail:
[§16.4](engine/4-engine.md) ("A VM deleted") and [§16.10](engine/10-guest.md) ("A save of a machine's sessions").

## 4.6 `aw status`: read-only, drawn live

What every VM of the fleet is doing, and what needs doing next. **Status changes nothing**: it reads Proxmox through
GETs and each VM over SSH, signs nothing in, starts and stops nothing, takes no lock and writes no record, and adds
nothing on this computer, no host key and no alias. It keeps one thing, its cache of apt's answers for each VM, in the
state folder. It runs no `ansible-playbook` and imports no workflow: its engine is `lib/claude_vm/status/engine.py`,
which reads everything directly, and `lib/claude_vm/cli/status.py` hands it the fleet's settings and its reader of the
pool.

1. **The outline** is drawn at once, each section with a spinner, before anything has been read.
2. **The settings and the host**: the registry's defaults under the fleet's files and the run's `--set`, the host
   `--host` names or the current one, its certificate and its token from the vault.
3. **The Proxmox API**, GETs alone, each with a limit: the pool's members, each one's configuration and record judged
   by the one rule of ownership that every changing verb judges by (§4.3), so that a member with no record, or one
   the rule refuses, is said in one line and is never a VM of the report; the node's totals; the base template
   against its settings (§4.1); and each running VM's address from its guest agent. Under `proxmox_audit_scope:
   node` the node's other VMs are read too, for its capacity.
4. **Each VM over SSH**, where a section asked for needs it and the VM runs and has an address: one connection, as
   the route says (§4.15), strict against the product's known-hosts file and taking no key, and one program on the VM,
   the probe, doing every read at once, bounded in size and time.
5. **Each piece drawn as it lands**; what was found is ranked into what needs doing, each with the command that deals
   with it.

With more than one host, and neither `--host` nor a VM named, each host is read by a child of its own
(`aw --emit status --host <host>`), the vault's key opened once and handed to each, and the screen merges what they
send. The record gives what a VM's stage, its own repositories, its size and the agents' mark are; a run another
computer recorded on a VM is shown as that computer's. `--json` prints the report as JSON alone, with the same exit
status: 0 nothing wrong, 1 a problem, 2 something not read, 3 the read itself failed, and 130 where a person stopped
it. Detail: [§16.3](engine/3-cli.md) (`aw status` on the reused engine) and [§16.6](engine/6-ssh.md) (the probe's
connection).

## 4.7 `aw deploy`: the whole chain

A bare `aw deploy` (`lib/claude_vm/engine/deploy.py`'s chain) walks its links in order under each VM's lock, the live
view given every stage, and each VM going on only where the link before it went well:

1. **The names read and the route settled once** (§4.3, §4.15): a refusal of either exits 1 with no link run.
2. **The base template made sure of** (§4.1): a refusal exits 1 and a failure 2, before any VM is touched.
3. **One sentence of what follows**: the VMs named, the sign-ins whose page will open in the browser, the editor.
4. **Each VM provisioned** (§4.2); one that failed goes no further, one left stopped goes to the editor's line alone.
5. **Each VM provisioned configured** (§4.4).
6. **The sign-ins** (§4.11), where `deploy_sign_in` is on and a person can answer (a terminal, or `--attended` from
   the agents' server): Claude, GitHub, Tailscale, one VM after another. With nobody to answer, NEXT STEPS holds the
   `aw login` line and the deploy is still done.
7. **The editor** (§4.9), where `deploy_code` is on: for one VM its window, with `--project`'s folder where one is
   given; for several, no window but each VM's `aw code` line. A failure here skips the window with the line that
   opens it later, and fails nothing.
8. **The golden template** (§4.14), last, once a run: the one the run's new VMs want built, and the goldens past
   their age collected. Its failure is a line, never the run's outcome.

The run's exit status is 0 where every VM came through, 2 where one failed at any link, 1 where it was refused before
anything was sent, 130 where a person stopped it. `--only template`, `--only provision`, `--only configure` and
`--only ssh-config` each run one link and nothing after it; `--check` is the dry run of a configure (§4.4), which
changes nothing and takes no lock. `aw deploy --detach alpha` is the same run in a session of its own (§4.16).
Detail: [§16.4](engine/4-engine.md) ("The whole chain").

## 4.8 The SSH aliases and the known-hosts file

`aw deploy --only ssh-config`, and the end of every configure, give each VM its alias in the managed SSH config,
`~/.ssh/agent-warehouse.conf`, so that `ssh alpha` and the editor reach it as a person's own `ssh` would
(`lib/claude_vm/engine/aliases.py`). The run is read-only against Proxmox (§4.3, reading only). A block is written
between `# BEGIN agent-warehouse: <name>` and its `# END`:

```
# BEGIN agent-warehouse: alpha
# origin: lab                     ← the host the VM is on, by the fleet's name for it
Host alpha
  HostName 192.0.2.51             ← the guest agent's address, read this run
  User dev                        ← vm_user
  ProxyJump ...                   ← only where the route goes through the Proxmox host (§4.15)
  HostKeyAlias agent-warehouse-<the VM's SMBIOS UUID>
  UserKnownHostsFile ~/.ssh/agent-warehouse.known_hosts
  CheckHostIP no
  UpdateHostKeys no
  StrictHostKeyChecking yes
  ...
# END agent-warehouse: alpha
```

So a VM's key is looked up under its identity, never an address, in the product's file alone, which the alias never
writes: the key was filed there when the VM was made (§4.2), or from the fleet's vault (§4.3). A deleted VM's key stays
there, under an identity no later VM has. Each write is a compare-and-swap: the file read, the text worked out and
checked by `ssh -G` against a scratch copy, and replaced only where it is still what was read; a text that changes
nothing is not written. The person's `~/.ssh/config` gains one `Include` line of the managed file at its top, once,
and nothing else of it is changed (`claude_ssh_config_include: false` leaves even that to the person). Refused before
anything is written: a name, an account or an address that is not one plain word; an option the block writes itself;
a name a `Host` line of the person's own names, or one `ssh` would take for another host. A VM with no address keeps
the alias it had. With no VM named the run also prunes this host's blocks of VMs that are gone, and never touches a
block another host of the fleet wrote. `aw destroy` takes out the deleted VM's block (§4.5). Detail:
[§16.4](engine/4-engine.md) ("The aliases") and [§16.6](engine/6-ssh.md) ("A host key").

## 4.9 `aw code`: one VM's window, with the sessions and the repository

`aw code alpha` opens one VM in the editor over its alias (`lib/claude_vm/engine/code.py`): VS Code with its Remote -
SSH extension, or Zed, as the setting `editor` says. It changes nothing on Proxmox and reads the fleet without changing
it (§4.3). In this order, every read and refusal before the first write:

1. **Refusals**, each in one sentence, exit 1, nothing written: an editor `code` cannot open; the managed SSH file off;
   a VM not there or not the fleet's; a stopped one, with `aw deploy alpha --start`; one with no address or no key
   filed; a projects folder or `code`'s own folder on the VM that is not one plain absolute path, or a link out of it.
2. **The sessions' reads** (`lib/claude_vm/engine/handoff.py`): with `claude_sessions_sync` on, or `--session`, this
   computer's recent Claude Code sessions, the checkouts they ran in and the VM's checkouts, matched by their git
   origin, never by a folder's name; with `--session`, that session's checkout is the folder opened.
3. **The carry's reads** (`lib/claude_vm/engine/carry.py`): the auto memory of each repository the VM has a checkout
   of, the global instructions and rules, an allowlist of settings, the plugins enabled here, the skills and the like,
   each behind a switch of its own.
4. **The alias** (§4.8), then what a repository sync would carry from the folder `aw` was started in to the VM's
   checkout of the project (`lib/claude_vm/engine/repository.py`, with `repo_sync` on).
5. **The editor found here** and its plan made; then `code`'s own directory on the VM, 0755 where new, and every path
   the notes and the plan will write in it looked at, a link at any refused.
6. **The writes, in this order**, as the VM's account: the sessions copied into Claude Code's own folder on the VM,
   `~/.claude`, through their mirror in `code`'s own directory, and with `--session` that checkout fetched, switched and
   fast-forwarded to the session's commit; then the carry, into `~/.claude` too; the repository sync, its commits sent
   into the refs of the VM's checkout and applied there; the session notes the window's Claude terminal reads; then the
   plan's directories, helpers and files, in `code`'s own directory, each into a file beside it and renamed into place.
7. **The window**, started to outlive the run, and the plan's report: what was copied, and what was left.

No trust is set and no question of VS Code's, Zed's or Claude Code's answered: those stay the person's. Inside
`aw deploy` the same steps are the editor's stage, where a failure skips the window with its `aw code` line. Detail:
[§16.4](engine/4-engine.md) ("One VM's window", "The session handoff", "The carry beside the sessions", "The
repository sync").

## 4.10 Tailscale: the join and the web login

Where `vpn` is `tailscale`, a VM joins the tailnet in two ways, and leaves it in one.

- **The join**, the last part of a configure (§4.4): layer 1 installs the package, and layer 2's step `vpn-join`
  reads the node's state as root and joins it with the auth key from the vault only from a settled `NeedsLogin`, on
  a VM whose record says it never had a login (`joined`), so that a key is never spent twice and a node that has a
  login is never handed one. A Tailscale or a login the product did not make is reported and left. A failure of the
  join is said with `aw deploy alpha --tags tailscale` and never undoes the VM.
- **The web login**, where no key is held or the method is `web`: `aw login alpha --only tailscale`, or the sign-ins
  of a deploy after Claude's (§4.11), starts `tailscale up` on the VM, opens the page it gives in this computer's
  browser and waits for the node's login.
- **The release**, in `aw destroy` (§4.5): the node logged out, and its device deleted through Tailscale's API from
  this computer by the node's ID, only where its name is the VM's.

A login seen, by the join or the web login, is written to the VM's record (`joined`), which is how a later configure
knows the VM joined before; it is never read back from the machine. Detail: [§16.10](engine/10-guest.md)
("Tailscale's install and join", "Tailscale's web login").

## 4.11 `aw login`: the sign-in queue

`aw login alpha` signs each VM named in to Claude, GitHub and Tailscale, in that order, one VM after another
(`lib/claude_vm/engine/login.py`); `--only` names one of them. A bare `aw deploy` runs the same queue as its sign-ins.

1. **Each VM reached**, all at once, over the route. A VM stopped, with no address, refused by the route or not
   answering is said with the line that signs it in later, and failed at the end.
2. **One VM after another, each sign-in in turn.** The provider reads the VM's state, changes nothing, and says it;
   where a sign-in is wanted there and a person can answer (a terminal, or the agents' `--attended`), it signs the VM
   in. With nobody to answer it asks nothing and starts nothing: the line that does it stays in NEXT STEPS. A failure
   is said with the line that retries it, and the queue goes on.
3. **Claude's sign-in** holds `claude auth login` on the VM as the run's own `ssh` child: the page opens in this
   computer's browser, its return reaches the VM over a forward, or the person pastes the code; nothing waits on the
   VM once that child is gone.
4. **GitHub's device flow** runs `gh auth login --web` on the VM where `gh` holds no login and no token was pasted,
   says the count against GitHub's ten device logins and asks before an eleventh, and shows the code to the person
   (or hands it to the agent that started the run).
5. **Tailscale's web login**, after Claude's (§4.10).
6. **The work after the sign-ins**, once the last prompt is answered, on every VM signed in, at once: Remote Control
   started after Claude's sign-in, and the clones after GitHub's, so private repositories arrive in the same run.

`aw login` with no name reads how every VM of the pool is signed in, at once, and asks and starts nothing; it takes no
lock. The run exits 2 once every VM had every turn where anything failed, 130 at a person's Ctrl-C at a prompt.
Detail: [§16.4](engine/4-engine.md) ("The sign-in queue") and [§16.10](engine/10-guest.md) ("Claude's sign-in",
"GitHub's device flow").

## 4.12 `aw init`: the fleet, and what it makes on the host

`aw init` is the first command in a fresh clone: the launcher makes the checkout's environment on its first use, then
`init` sets up the fleet's folder and a Proxmox host to work in (`lib/claude_vm/engine/init.py`), under the fleet's
lock. Every step finds what is there and goes on, so a run that stops anywhere is run again.

1. **The host's questions**, at a terminal, each asked only where its value is still unset and each left by Enter: the
   host's address, then the token's ID. With `--no-prompt`, or no terminal, nothing is asked: the values come from the
   options, the token's secret from `--token-secret-file` or `AGENT_WAREHOUSE_TOKEN_SECRET`, never from the command
   line.
2. **The certificate settled** before anything that carries a credential is sent, a terminal asked whether to trust one
   nothing on the host vouches for (§4.13).
3. **The offer**, at a terminal alone, between the token's ID and its secret: what `init` would make on the host is one
   list in code (`lib/claude_vm/engine/access.py`), rendered each time as one script and never written into the
   checkout. Over root SSH the node is read first (`hostname -s`) where the settings name none; where no storage or
   bridge is given or set, the script's `--list` is read, and the one in effect taken where the node lists it, else the
   person asked which from what it lists; then its dry run is read, and where something is missing, the plan (each
   object with its privileges, and whether it is there) and the commands are shown with "Set it up now? y or n", no
   first. On a `y` the script runs on the host as root, `sh -s` reading it from standard input: the pool `aw-fleet` (or
   `proxmox_pool`), its comment the fleet's mark; the role `AgentWarehouse`, whose privileges are what the one table of
   privileges needs; under `proxmox_audit_scope: node` the audit role, `VM.Audit` on `/vms`; where
   `proxmox_template_custom` names a template outside the pool, the role `AgentWarehouseClone`, `VM.Audit` and
   `VM.Clone` on that template alone; the user `agent-warehouse@pve`; the token `aw`, with privilege separation; and
   their grants, the same for the user and the token. Under either scope the engine's role on the node carries
   `Sys.Audit`, which `status` needs for the node's capacity and which also reads the node's report, where every guest's
   configuration is. The token's secret, printed once, is sealed in the vault before anything else runs; what the script
   made is recorded in `host.yml`'s `made`.
4. **The rest of the questions**: the token's secret, hidden, where it was not given, held or printed by the offer's
   script; the node, the storage and the bridge the offer did not settle, each a menu of what the host lists to the
   token; the SSH key the VMs will accept, where `~/.ssh/id_ed25519.pub` gives none; whose repositories are cloned; the
   VPN, and Tailscale's auth key, hidden. Each answer is held to its kind.
5. **By hand**: `aw init --print-commands` prints the same script for a person to run on the host as root, and the
   next `init` takes the token's secret from a file. With nobody there no offer is made and nothing is made on
   Proxmox: the administrator's commands must have been run first.
6. **The pool's mark.** A pool whose comment carries no mark is taken only where it is named; one whose mark names
   another fleet is offered as a take-over or another pool, and neither is done unasked. The fleet's ID is written to
   `fleet.json` before the script that marks the pool with it runs.
7. **The fleet's files written**: `fleet.json`, the vault (its key made where there is none, in its own file outside
   the fleet's folder, or from `vault_key_command`), the host's folder, the settings, `client.yml`; only what is unset.
8. **The checks** (§4.13), which end the run: it exits 1 exactly where one of them said `!!`.

`aw init --host <name>` sets up a further host by the same road, its pool marked with the same fleet's ID, its token's
secret the vault's `token@<name>`; nothing of the fleet's own is asked again. Detail: [§16.4](engine/4-engine.md)
("What `init` makes on a host", "The script that makes them", "`init` with nobody there", "`init` at a terminal",
"The offer, and `--print-commands`", "A further host") and [§16.9](engine/9-fleet.md) (the fleet's files, the vault
and its key).

## 4.13 `aw init --check`, and the API's certificate

**The certificate** (`lib/claude_vm/engine/certificate.py`). Before `init` sends a Proxmox host anything that carries a
credential it settles what the API's certificate is held to, by probes that carry none. Where this computer's
certificates verify it (certifi's list, with `tls_ca_file`'s), no anchor is kept, and a host whose CA renews still
verifies. Otherwise the host's own certificate files are read over root SSH: its CA where what the address presents
chains to it, else the node's own certificate, held to its fingerprint. Where nothing on the host vouches for what
the address presents, its fingerprint is shown and kept only on the person's yes or where `--certificate` gives it;
what is none of the host's own is refused as an impostor. What is kept is the host's anchor in its folder, and every
later connection's token goes only on a connection whose certificate verified against it
([§16.5](engine/5-pve.md), "The pinned connection").

**The checks** (`lib/claude_vm/engine/init_checks.py`). Once `init` has written, and on their own as `aw init --check`,
which writes nothing and takes no value but `--host`, it checks what a first `deploy` needs of the host, each one of
today's lines, `ok`, `!!`, `--` or `note`, with the fix after a colon: the API answers, is Proxmox VE 9 or later and
takes the token; the pool is there and its mark names this fleet with `controller=none`; the node; the base template
(§4.1); every privilege the one table of privileges needs, on the pool, the storage, each bridge and the node, each
missing one named with its path; `VM.Audit` on `/vms` and nothing more there; root SSH where the template is to be
built; the route and the hop's login (§4.15); the storage and the bridge as the node lists them; and that the VMs
will get an SSH key. Every call is a read. It exits 1 exactly where it said a `!!` line. Detail:
[§16.4](engine/4-engine.md) ("The API's certificate", "The checks").

## 4.14 The golden template new VMs clone

Where `proxmox_template_golden` is on, a new VM is cloned from a golden template of its key on its node, made once
from the base template with what a configure installs already in it, so that a new VM's configure has little left to
do (`lib/claude_vm/engine/golden.py`). The decisions are `lib/claude_vm/proxmox.py`'s functions, given the engine's
records:

1. **The key** of a golden is the base template's build number, its identity and the image's digest: a change to any
   makes a new key. A VM's clone takes the newest golden of its key on its node, fresh within 7 days; otherwise the
   base template, said with why (none of the key, its disk too small, the goldens not read).
2. **The build**, last in a bare `aw deploy` (§4.7), once a run, where the run's new VMs want a golden not yet there:
   the base cloned in full into the pool as a build VM named `<label>-build-<key>`, its notes one line naming the run's
   job, carrying the tag `<label>-build` and never the label, so that no command of the fleet reaches it and every
   reader of the pool leaves it out. Its cloud-init user and keys, its disk grown, its start and its address; then the
   image's build steps and its generalise play over the run's route. **Nothing is done to a machine that is not the
   build VM**: the first command on its connection reads its own SMBIOS UUID as root and holds it to the one Proxmox
   gives the build VM, and every step after it rides that one connection alone, so a lost connection fails the step
   and never logs in to whatever answers then.
3. **The golden made**: shut down, what a clone would inherit deleted (the cloud-init user, password and keys, the
   nameservers, the tags), the golden's record written as its notes with its name `<label>-golden-<key>`, read back as a
   clone would read it, and made a template. A build is bounded to 25 minutes from its record's stamp, so a build VM
   past 30 minutes is never a live one.
4. **The leftovers**: a build VM another run left is deleted once stale, and a golden past 14 days collected, each
   only where its record names its own UUID, read again just before the deletion.

A build never fails the run: how it ended is a line. Any failure deletes the build VM, where it is still the run's.
A golden's VMs are configured in full as any new VM, since the image's key and the configure come from the same
settings. Detail: [§16.4](engine/4-engine.md) ("The golden image") and [§16.10](engine/10-guest.md) ("An image").

## 4.15 Through the Proxmox host: the route

A run settles once how it reaches its host's VMs, and every connection it makes holds to that
(`lib/claude_vm/engine/routes.py`, over `lib/claude_vm/route.py`'s rule). `vm_ssh_route` is this computer's own for the
run's host, from `client.yml`: `direct` dials each VM's address; `host` goes through the Proxmox host; `auto`, the
default, is `host` where every address `ssh` dials for the host is a tailnet one, worked out at each run and never
kept.

1. **The hop** is the Proxmox host as `ssh` reaches it: `host.yml`'s address, its SSH account and port, and this
   computer's `ssh_identity_file` for it. Its login is made once, at the run's start where every VM takes it, and a
   hop that cannot be used stops the run with the sentence that names `vm_ssh_route`: there is no fallback either way.
2. **Each VM's arguments** come from one function, `Route.targets`: its identity, its one address, the account, the
   person's `vm_ssh_options`, and where the route goes through the host and the VM brings no jump of its own, the
   hop's `ProxyCommand` after the product's options. The runner dials nothing a route did not make, or one changed
   after it was made.
3. **Before anything connects**, each VM's own `ssh` is asked with its whole line which proxy it takes, and any other
   than the route's is refused; then the hop's login, then one forward to the first VM by name, whose verdict (a host
   that refuses to forward, an `ssh` that cannot use it) stops the run.
4. **The aliases** gain `ProxyJump` through the hop only once its login was made (§4.8).

A VM that says nothing to the forward is said once and fails alone when it is first reached. Every connection to a VM
is strict against the product's known-hosts file under the VM's identity, whichever way it goes. Detail:
[§16.4](engine/4-engine.md) ("The route to the machines") and [§16.6](engine/6-ssh.md) ("The one control directory and
the route").

## 4.16 A run: one process, its job, its locks and its end

Every verb that changes something is a run, at a terminal or detached, and every run goes the same way
([§16.8](engine/8-runs.md)):

1. **The words.** `aw` reads the words against the one table of verbs and options and refuses a wrong one, with its
   sentence and exit 1, before any engine is loaded ([§16.3](engine/3-cli.md)).
2. **The job.** `jobs/<id>/` in the state folder, its `lock` taken first and held for the life of the process, then
   `job.json`: the verb, the command as typed with no secret, the inputs, what started it, the host, the machines and
   the locks. A job's state is never stored: it is `running` while its lock is held, and `lost` where the process
   ended without writing how.
3. **The locks**, the kernel's file locks in the state folder's `locks/`, all or none, never waited for: the fleet's,
   shared by a run that names machines and exclusive for one that names none; one for each machine, by its host and
   name, from before the VM exists to its deletion; and short sections waited for around the next VMID and a clone
   (`nextid`) and around the base template (`template`). A lock another run holds refuses the run, naming that run.
   The kernel lets every lock go when the process ends, however it ends, so nothing is left to clear.
   `run_lock: fleet` takes the fleet's lock exclusively for every run.
4. **The work**, drawn live at a terminal from the run's own events, and written to its text log in the state folder's
   `logs/` as it goes; each machine's steps are events of that machine, and several machines run side by side, at
   most `run_forks` at once, a machine that fails failing alone.
5. **The end.** NEXT STEPS, each line a command that deals with what is left, recorded by the step that said it; the
   job's outcome and each machine's in `job.json`; the exit status: 0 done, 1 refused before anything ran, 2 a
   machine failed or the run stopped short, 130 cancelled.

**A stop.** A Ctrl-C stops the run at its next step and ends its children after a grace; a second ends it at once; a
closed terminal or `aw cancel` stops it the same way. A step that cannot be undone (a clone being sent, a deletion)
runs in the run's shield and finishes first. A VM a stopped run left says in its record how far it got, and the next
run resumes it.

**Detached.** `--detach`, on every verb whose run is a job, starts the same command in a session of its own, which
makes its own job, takes its own locks, writes its own record and keeps its own limit: there is no supervisor. The
starter waits until the run is under way, says any refusal, then prints the job's ID with `aw logs <job> --follow` and
`aw cancel <job>`. `status`, `logs`, `settings`, `cancel`, `mcp` and `help` are no runs that change anything: they take
no lock. Nor are `vault` and `host` runs: `vault --rotate` and a `host` switch or removal hold the fleet's lock
for their one write alone, and a vault's put, removal or edit takes only the vault's own short lock (§4.17).

## 4.17 `aw vault` and `aw settings`: the fleet's files

Neither is a run of the fleet's machines: each changes the fleet's files on this computer and nothing on Proxmox.

- **`aw vault`** (`lib/claude_vm/fleet/vault_verb.py`): the fleet's secrets are one file, `vault.age`, encrypted whole
  with age to a random key read from a file (`.aw/vault-key` in a checkout, never inside the folder a person copies)
  or from the command `vault_key_command` names. `aw vault` opens it in the person's editor; `aw vault vm_password`
  sets one value, typed with its echo off or read from `--file`; `--list` says each name of the closed list set or
  not, never a value; `--remove` takes one out; `aw vault --rotate` seals it again to a new key, holding the fleet's
  lock exclusively so that no run writes under the key it read before. Each write is one write of the whole file
  under its own short lock. The vault also holds each VM's SSH host key under its identity (§4.3).
- **`aw settings`** (`lib/claude_vm/fleet/settings_verb.py`): one typed table of every setting a person may write
  (`lib/claude_vm/fleet/registry.py`), and each role option passed through to the system layer. Alone it lists the
  groups; a group lists its rows, each value and the file that set it; a name explains one.
  `aw settings vm_cores --value 4` writes one value, held to its type, in the file its row's home names (the fleet's `settings.yml`, a
  host's own, or this computer's `client.yml`); `--reset` takes it out; never a secret, which is the vault's. A run's
  `--set` gives one value for that run alone, held the same way.

Detail: [§16.9](engine/9-fleet.md) ("The vault", "The vault's key", "The settings table", "The overrides", "The
settings verb", "The vault verb").

## 4.18 `aw host`: the fleet's hosts

A fleet may span several Proxmox hosts, each a folder of the fleet's files, `fleet/hosts/<name>/`, set up by
`aw init`, the first, or `aw init --host <name>` (§4.12) (`lib/claude_vm/fleet/host_verb.py`). `aw host` lists them
from the files alone and says which is current, the one a run reaches where no `--host` is given, kept in this
computer's `client.yml`. `aw host <name>` makes another current; `aw host <name> --remove`, at a terminal and with the
name typed, removes a host's folder, but never the fleet's one host or the current one. A change holds the fleet's
lock for its one write, so it is refused while any run lives. Every verb that reaches machines takes `--host`, and a
creating deploy asks every other host whether the name is a VM of its pool (§4.3). Detail:
[§16.9](engine/9-fleet.md) ("The hosts", "The host verb").

## 4.19 `aw logs` and `aw cancel`: a run read and stopped

- **`aw logs`** (`lib/claude_vm/runs/listing.py`) lists every job newest first: its ID, its state, its start, how long
  it ran, its command and its log's path. `aw logs <job>` prints that job's text log; `aw logs <job> --follow` follows
  it as it grows until the job's lock is free, then says its outcome and each machine's. A Ctrl-C ends the follow and
  leaves the job running. A `lost` job is said so: its run ended without saying how, and its machines may have been
  changed after it was lost.
- **`aw cancel`** (`lib/claude_vm/runs/stop.py`) stops a job: with an ID that job, with none the one job that runs,
  naming what started it, since it may be another's than the person's. It writes the stop into the job's record
  under the lock the run writes its own end under, only while the run lives, and signals the run's group; the run
  then stops as at a Ctrl-C (§4.16). A job that has ended, or is lost, is said so and left as it is.

Neither takes a lock or loads a workflow. Old runs' logs and records are pruned when a run that writes a log starts,
past `LOG_RETENTION_DAYS`. Detail: [§16.8](engine/8-runs.md) ("The text log", "The prune", "`logs`", "`cancel`").

## 4.20 `aw mcp`: the agents' server

`aw mcp` registers the agents' server with Claude Code, through Claude Code's own command line (`claude mcp add`),
for one project or for the person; the product writes nothing in Claude Code's files itself
(`lib/claude_vm/engine/mcp.py`). Every value the server needs is an argument of the registered command, never an
environment variable a project could set: the program, the fleet's folder and its state folder, and where given the
vault's key file. The server, `tools/mcp`, never exits at its start; a registration that lacks what it needs is
refused per call, naming `aw mcp`.

- **Its reads**: `status`, `logs` and `settings` run `aw` as a child and return what it prints; `job` reads a job's
  record and its log in the state folder.
- **Its runs** (`deploy`, `login`, `code`, `init`, `install`) start `aw <verb> --detach` as a child of the server's,
  in a session of its own, the job recording the server as its starter, and return at the run's first wait or end;
  `job` follows it and `cancel` stops it (§4.16). A `deploy` that would create a VM is refused past `agents_vm_cap`
  VMs that an agent's run made. A GitHub device flow's code reaches the agent through a pipe the server holds, never
  the job's record.
- **Its gated tools**, `install`, `init`, `destroy` and `settings_set`, are marked for Claude Code's own prompt
  (`requiresUserInteraction`), and any client but a verified Claude Code is refused them. `destroy` and
  `settings_set`, the two gates, run besides only after a dialog that shows what is at stake and wants a code with the
  names; a decline changes nothing.

Detail: [§16.3](engine/3-cli.md) ("The agents' server over the program", "The run tools", "The two gates") and
[§16.4](engine/4-engine.md) ("The agents' server registered").

## 4.21 `aw install` and `aw help`

- **`aw install`** makes the checkout's Python environment from the lock and puts the git hook in place: the
  launcher's own step, run as a run under the fleet's lock, so it is refused while any run that changes something
  lives ([§16.3](engine/3-cli.md), "`install` in a checkout"). In a fresh clone the launcher runs it by itself on its
  first use, so `./aw init` is the one first command. `aw install --lock` writes the lock after a pin is edited.
- **`aw help`** prints the verbs, or one verb's options, from the one table of verbs and options, which the command
  reference, the parser and the agents' schemas read too ([§16.2](engine/2-schema.md)).

## Until 3.0.0: the 2.x engine's files

The playbooks, task files and tool below are still in the tree, reached by nothing but their own tests, until the
changes before 3.0.0 remove them. Each section here describes one of them and goes with the change that removes its
file. The subject each served is the numbered section above:

| The 2.x file | Its subject |
|---|---|
| [`playbooks/configure.yml`](#playbooksconfigureyml) | [§4.4](#44-a-vm-configured-layer-1-and-layer-2) |
| [`tools/status`](#toolsstatus--read-only-drawn-live) | [§4.6](#46-aw-status-read-only-drawn-live) |

### `playbooks/configure.yml`

Its guest play alone, kept for the Vagrantfile's end-to-end test until K29, and as the opening tasks the layer-1 play is
held equal to ([§4.4](#44-a-vm-configured-layer-1-and-layer-2)):

```yaml
hosts: claude_vms, become: true, gather_facts: false
  pre_tasks: wait_for_connection (300s) unless configure_wait_for_connection is false, the base check (raw), setup,
             cloud-init status --wait (rc 0 or 2)
  roles: common → vscode_server → dev_tools → claude_code → github_projects   (each tagged)
  tasks: block (tagged tailscale): import_role tailscale
         rescue: append the failure to claude_vm_configure_failures, say it
  post_tasks (tagged always): getent vm_user → claude_vm_workspace fact
hosts: claude_vms  (tagged always)
  fail each VM with a failure in claude_vm_configure_failures
```

The base check is a `raw` task, so it needs nothing of the VM but a shell: what configure needs and the VM lacks
(Python, sudo, apt, systemd, cloud-init, the OS family), and, apart, what the VM is and nothing given to it changes
(`uname -m` other than `x86_64` or `aarch64`, `getconf LONG_BIT` other than 64, no `avx` among an x86_64 CPU's
flags, musl's loader, ostree's or NixOS's mark), each said by name. The play gathers no facts itself: `setup`
runs once the check has passed, so a VM without Python is named there, never failed at "Gathering Facts". It
configures the hosts of its inventory's `claude_vms` group, as the Vagrantfile gives it one. `cloud-init status
--wait` accepts exit code 2 ("done with recoverable errors").

Tailscale runs last, from the play's `tasks:` - after `roles:`, before `post_tasks:` - in a block whose rescue records
a failure in `claude_vm_configure_failures`, with the retry command, and says it. The VM stays in the play, so it still
records its workspace; a second play, tagged `always`, then fails each VM with such a failure. `import_role`, not
`include_role`: a static import takes the block's tag, so `--tags tailscale` runs the role's tasks, where an include's
tag reaches only the include. Off (`vpn` not `tailscale`, which it is not unless chosen), a `stat` first looks for the
marker the role's install writes, and the import, whose condition each of the role's tasks carries, runs only where it
is there - and only to say that the Tailscale it installed is left as it is, unmanaged: choosing a VPN never removes
one - so a VM it never installed Tailscale on gets that one read and nothing of the role. Tailscale is optional, which
is why only it gets this treatment: a failure in it is the VM's last, not its first
([§5.8](roles.md#58-tailscale--join-the-vm-to-a-tailnet)).

### `tools/status` — read-only, drawn live

What every VM this project created is doing, and what needs doing next. **Status changes nothing**: it
reads Proxmox through GETs and each VM over SSH, signs nothing in, starts and stops nothing, and adds
nothing on this machine, not a host key or an alias, and nothing to `~/.ssh` or `~/.claude`. It writes only
in its own folder, `.cache/status/` (`STATUS_DIR`, git-ignored and refused by
`tests/check_no_local_files.sh`, 0700), and the log every recipe keeps. Proxmox's access log records its requests
and each VM its SSH login and its sudo, as for every run. It is the one recipe that runs no `ansible-playbook`:
Ansible spends 0.3 to 0.6 s of a run on every task of every host, whatever the task does, and a report of a few
dozen reads spent seven of its twenty seconds on the first reply. The engine, `lib/claude_vm/status/engine.py`, reads
the same things directly ([§7.7](custom-code.md#77-libclaude_vmstatus--aw-statuss-model-and-its-run)): VM rows on the
screen in a quarter of a second and a finished report in about two, against five and twenty-one over a tunnel
([§15.7](decisions.md#157-just-status-runs-no-playbook) has the measurements and what else was tried).

**Through the Proxmox host** ([§4.15](#415-through-the-proxmox-host-the-route)), the reads of the VMs
go through the host's sshd, and status's SSH to the host runs nothing and carries forwards. Only where it opens SSH at
all: the API's sections alone check nothing. What `auto` makes of the setting is worked out at each run, never kept;
the setting as written is, and the hop's settings - the Proxmox host's user, port, key, ssh program and control
directory, as Ansible resolves them for it, `--private-key` in `ANSIBLE_ARGS` among them (`HOP`). A VM given a jump of
its own is read by it, whatever the hop's state. The first VM that takes the hop makes its login through the core, the
others waiting on it, and a run with none - every VM stopped or bringing its own jump - makes none; the hop's ssh is
given `StrictHostKeyChecking=yes`, `UpdateHostKeys=no`, `BatchMode=yes` and `LogLevel=INFO` outright, so no key is
taken; with more than one host each host's child makes its own. A hop that cannot be used is one line under PROXMOX,
the reason first, with where to look by what ssh said - the host's key, which any run that configures or `ssh` to it by
hand takes, or the login, tried with the hop's own port and key - and the VMs that take it are each not read for its
sake, never with a VM's own words. Where ssh found no key of the host under the address it looks up, `aw status` says
that address in place of ssh's words, with the same two ways to file the key.
Each VM's options are status's own, `vm_ssh_args`, the hop, then what the VM is
given, as a run has them, its socket named with the hop; one whose own options hold another proxy is not read, and
before each probe its ssh is asked (`ssh -G -F /dev/null` and the probe's whole line) whether it takes the hop's
command word for word, or, for a VM given a jump, some proxy: one it would not, or a line ssh refuses, is not read,
with what ssh showed. Over the shared connection a closed port and a forbidden forward both read "Connection closed by
UNKNOWN port 65535", and a silent far end a time-out, so after the probes, for the VMs whose connection ended before
their sshd spoke - those words, `kex_exchange_identification`, a refused stdio forward, never a refusal the VM's sshd
made - one forward of its own goes to each of the first three by name: one answered there with an SSH server's banner,
and the shared connection had gone stale (a laptop that slept), is told `-O stop` - never `-O exit`, which would cut
the forwards another run has on it - opened again, and every such VM read once more, through the pool, one that still
does not answer said in the hop's words; a VM that takes each connection and closes it without a word is no stale
connection, and stops none. Otherwise what the hop said is each one's line (refused there, no route, no answer,
closed without a word, a login to the host for the forward that never finished, or forbidden for that address), and
the rest are said as not having answered through it. Lines that say `ssh` to a VM gain its `-J`. The hop's line is in
the report however late its login fails: the fleet is landed again once the probes are joined. A VM whose options
cannot be split into words is that VM's line alone, and a Ctrl-C ends the hop's login with every other ssh: none is
started on the main thread, which Python raises the Ctrl-C in, and each is recorded as it starts, so that none is left
to run on by itself once the run has ended.

**The order of a run.**

1. The report's outline is drawn at once, each section with a spinner, before anything has been read.
2. The settings: a snapshot where one holds, otherwise Ansible's own in this process
   ([below](#what-a-run-keeps)).
3. The Proxmox API, as GETs eight at a time: the listing (as 2.x's discovery read it, until K25 deleted it), the version, the storages and the nodes
   first, and each VM drawn the moment the listing lands; then every VM's config and its agent's address, so that
   none waits behind another VM's history, then the own reads of each VM read further, so that one on a node that is down
   holds nothing up, the template's config, and each of this
   project's storages' disks. Each read waits `status_api_timeout`, 10 s. A VM's address reaching the engine starts
   that VM's probe at once, whatever the rest of the fleet is doing. A read cut short, or an answer that is no HTTP, is that
   read failed.
4. Each VM over SSH, where a section asked for needs it (`access`, `sign-ins`, `system`, `work`) and the VM runs
   and has an address: one connection, one program (the probe) doing every read at once, and no more VMs at once
   than `forks` (20 in `ansible.cfg`), as Ansible would reach them.
5. Each piece is drawn as it lands; `status_report` ranks what was found and works out the exit code.

**More than one host** ([§7.14](custom-code.md#714-libclaude_vmhosts--the-kinds-of-host-and-which-host-a-run-is-against)). Without
`--host` or a VM named, `just status` reads every host of the checkout's at once
(`lib/claude_vm/status/hosts.py`): the engine is not safe to run twice in one process - `reach` ends every probe at
one host's refusal, and Ansible's `GlobalCLIArgs` is one per process - so each host is read by a child of
`tools/status`'s own, run with `--emit`, today's engine with that host's sources as `-i`, its vaults and its own
folder of `.cache/status/<host>/`, which draws nothing and writes what it lands, then its finished report, as JSON
lines. The parent draws each host's report as it fills in, by the same `status_report`, through the one live region, a
block a host, each titled with its host's name and `▸` for the current one; a host that does not answer is its block
alone, the others drawn meanwhile. Once every child has ended it adds what only the whole checkout shows: an alias
recorded for a host whose listing has no VM of that name (`todo`, with the prune that clears it), and a VM name two
hosts each have (`problem`). The JSON keeps every key 1.0 promised, the single objects (`proxmox`, `template`, `others`,
`goldens`) the current host's, and adds `hosts` - each host's name, whether it is the current one, its exit, why it
failed, its report - and `host` on every row of `vms`, `storages`, `capacity` and `attention`. The exit is the highest
of the hosts', a host that did not answer counting only where it is the current one. A host that cannot be read - not
set up, a token in the wrong vault - is said in its block, never the others' refusal. With `--host`, or names, which
route to their host, it is one host's run as before, its settings kept in that host's folder. `just deploy` asks the
other hosts through the same children (`--taken`, the listing only) before it may make a VM no alias records, and
refuses a name one of them has.

**The fleet.** A refused token is told from a host that did not answer by the listing's own status, and each says
what to check; a token refused a VM's config or address names the privileges it lacks, and no VM is read over SSH
after it, as none was when the playbook stopped there. A run that fails part way ends every connection it opened
and starts none after, and exits 3 at once. `status_fleet` turns the listing and the reads into the fleet: this project's VMs, other VMs as totals
only (never named, never read), the storages, the template. A VM is read further only by a name no other tagged VM
carries, that a recipe's pattern takes, on a node that answers; the others are shown from the listing, and two VMs of
one name are a problem. A name given that matches no tagged VM is "not read", naming any nameless VM on a node that
is down as the one it may be. With `claude_vm_discovery` off, Proxmox is not asked and the inventory's `claude_vms`
are read as they are, each reached as the inventory says (ssh with its own port and key, docker, local): the
`configure` scenario's container, a Vagrant box.

**One VM's reads.** Its own GETs, `status/current`, a day of `rrddata`, `pending` and from a running VM's agent
`get-osinfo` and `get-fsinfo`; its config, uncut, compared with what `just deploy` would send (`proxmox_vm_drift`,
[§7.1](custom-code.md#71-libclaude_vmproxmoxpy-and-checkspy--what-proxmox-answers-and-what-a-vm-or-a-person-supplies)), which needs no connection. Over SSH, one run of the probe
(`playbooks/module_utils/status_probe.py`, sent on stdin and run by the system's Python): as root, for Tailscale's
state and markers, and in a child that has become the VM user for the system (the OS, the kernels, a reboot waiting,
the load, apt's simulation, the user's claude processes and each editor's windows), Claude Code's state, gh's login
and what of each checkout is on no remote or not committed, as of its last fetch. Each read is a thread with a limit
of its own, one that hangs or fails said by name and the rest kept; the connection as a whole has 45 s, and a VM that
takes the connection and says nothing is not waited on past 20 s. A VM that
does not answer SSH is said for what it is - no host key held here, a host key changed, a timeout, a refusal - and
nothing more is asked of it. Where `sudo` asks for a password the VM user's goes on stdin, never on a command line,
and where `sudo` cannot be had at all the VM user's reads are still made and Tailscale's are said not to have been.
Claude's never runs `claude`: whether `claude auth status` can refresh a login's token is still to be checked on a
real VM, so the login is the file it is stored in being there, and the version where the installer's link points.
The lines the roles say are the roles' own, one function both call (`lib/claude_vm/status/lines.py`,
[§5.6](roles.md#56-github_projects--sign-in-to-github-clone-an-accounts-repositories),
[§5.8](roles.md#58-tailscale--join-the-vm-to-a-tailnet)), so a line status shows is the one `just login` and NEXT
STEPS give; `tests/unit/test_status_vms.py` runs the roles' own tasks and the engine on the same stand-in VMs, state
by state, and holds the two equal.

**Read-only, and how that is held.** The engine makes GETs to Proxmox and nothing else - through the host, SSH to it
that runs nothing: `-O check`, the open, `-O stop` and forwards - and follows no redirect, which would
carry the token elsewhere. The probe runs nothing but the fixed list of `ALLOWED` in its source, each a read, opens
every file to read, and writes only to its own standard output: `tests/unit/test_status_vms.py` holds all of that
statically and runs it against stand-in VMs whose every file must be unchanged after. `gh`'s token never leaves the
VM: only which kind it is, and whether the role's marker holds its digest.

**Host keys.** Status adds and changes none. Each VM is reached with `status_ssh_args`: `ansible.cfg`'s own `ssh_args`
with `StrictHostKeyChecking=yes` and `UpdateHostKeys=no`, OpenSSH's default being yes, first on ssh's command line,
since ssh keeps the first value it is given for an option. What else a VM is given follows them, as it did the hosts
discovery added: `ansible_ssh_common_args` and `ansible_ssh_extra_args` (a jump host), `ansible_port` and
`ansible_ssh_private_key_file`, a VM's own `host_vars` file included, or where the inventory says nothing, the same
settings in `ansible.cfg` or the environment (`ANSIBLE_SSH_COMMON_ARGS`, `ANSIBLE_PRIVATE_KEY_FILE` and the like),
and after them `vm_ssh_args` for its identity, on a shared connection of its own. A VM whose key this machine does not
hold under its identity - made since, or kept by address before 2.6 and not carried over yet - is "not read", naming
`just deploy <vm> --only ssh-config`, which carries a kept key over, and `just deploy <vm> --only configure`, which
takes a new VM's key as every run does. One whose key differs - renamed, another machine at its address, or another
VM with its identity - is "not read", with `ssh-keygen -R <identity> -f <the project's file>` once the cause is
known. Its address changing changes nothing: the key is filed by identity.

**What a VM supplies is not trusted.** `status_clean` makes every string of what a VM sent one line of plain text
(`one_line`, [§7.4](custom-code.md#74-libclaude_vmtextpy-and-desktoppy--what-a-machine-printed-made-plain-and-the-page-opener)) before anything keeps it: a
newline, a carriage return, an escape sequence, a bidi control or a zero-width character never starts a line of its
own, and every value is capped. The text report and `--json` are both built from that cleaned model. What a VM sends
is also held to a size and a time, and read with care for its shape: its root chooses every byte. A number JSON can
say and Python cannot count (`1e999`, `NaN`) is no answer, and whatever else of a VM's answer cannot be read costs only
that VM.

**What counts.** Each item is "not read" (exit 2), a problem (exit 1) or a thing to do (exit 0), and the
code is the highest found:

| Level | When |
|---|---|
| not read | Proxmox did not answer, or refused the token. A name given that matches no tagged VM. A VM on a node that is down. A running VM whose agent reports no address on `proxmox_nic` after three minutes. A VM whose reads Proxmox did not answer. A VM that did not answer SSH, or whose host key is not held here or changed. A read inside a VM that failed or ran past its limit. gh's login that could not be checked with GitHub |
| problem | Two tagged VMs of one name. A root disk or a storage 90% full. Remote Control failed or restarting. `tailscaled` not running where the role installed it |
| to do | The VM's settings differ from `local.yml`'s, with the `proxmox_vm_force_update` run that sends them and what else it does. A change waiting for a restart. A first deploy that did not finish (the unfinished tag). A VM with no SSH alias. A root disk or a storage 80% full. A reboot waiting, with the claude processes and each editor's windows open. Security upgrades waiting. Claude Code not signed in or not installed. Remote Control stopped or not set up. The GitHub and Tailscale roles' own lines, wherever NEXT STEPS would give them |

Stopped VMs, CPU pressure over a tenth of the last hour, other VMs, a thin pool provisioned beyond its
size, the template's age, Remote Control off on purpose, a gh left alone and work on no remote or not
committed are shown and not counted: a branch kept local is often on purpose, and WORK never says "clean". A run
that failed exits 3, and one a person interrupted exits 130.

**Live at a terminal.** The report is drawn at the bottom of the screen from the first moment, its outline, then a
spinner wherever a value is still being read, redrawn as each piece lands; when the run ends the live region is
erased and the finished report printed once. Piped, in the log, under `--json` or at a terminal that cannot take
it, only the finished report appears, or nothing. It is drawn in the region every live output shares
([§7.8](custom-code.md#78-libclaude_vmtui--every-live-output)), as `just deploy`'s run is:
nothing wraps, a resize pushes the screen into the scrollback and starts afresh, the cursor is never hidden. The
tab's title says `status · reading 3 VMs` while VMs are read, and `status · done` at the end. Everything but apt's
simulation lands first, so only the UPDATES cell keeps its spinner while apt works.
`tests/unit/test_status_live.py` runs the real engine at a pseudo-terminal of its own and reads the bytes back
through a small terminal (`tests/unit/vt.py`).

#### What a run keeps

Two files in `.cache/status/`, 0600, each only ever a way to work the same thing out sooner, and either can be
deleted at any time:

- **`settings.json`.** Asking Ansible for the settings takes most of a second, and they change only when a file
  does. The answer is kept, keyed by the name, size and time of every file it is made from: `ansible.cfg`,
  `inventory/` (another host's `hosts.yml`, `group_vars/` and the `proxmox-trust.pem` beside them), the roles'
  `defaults/` and `vars/`, the filters and `lib/claude_vm/` they are rendered through, the
  installed ansible-core, `requirements.yml` and the collections installed, the `~/.ssh/*.pub` the default keys come
  from, the vault's password files, and the
  environment's `ANSIBLE_*`, `HOME`, `PATH` and `REQUESTS_CA_BUNDLE`. It holds no secret: the API token is a mark
  there, read from the vault at each run, and every other secret-derived setting is kept only as whether it is set.
  A snapshot that would hold anything else the vault holds - looked for as JSON writes it, but for a value that
  only identifies, which `just settings` does not look for either (a GitHub username someone keeps there) - is not kept, and the run's log
  names what held it back. A run given extra vars by hand (`-e`, through `ANSIBLE_ARGS`) neither reads nor writes
  one: it asks Ansible.
- **`upgrades.json`.** apt's simulation takes one to two seconds, the slowest read of a VM, and its answer depends
  only on dpkg's status, the package lists and apt's own configuration. Each VM's answer is kept against a digest of
  those files' names, sizes and times, which the probe works out in milliseconds, so the simulation runs only when
  they have changed.

**The recipe.** `just status [names] [--only sections] [--json]` runs `tools/status` through `tools/run-logged`, and
exits with the report's own code. `--only` takes `vms`, `storage`, `capacity`, `access`, `sign-ins`, `system` and
`work`; `vms`, `storage` and `capacity` read the API alone and never open SSH. Capacity is each node's CPU threads and
memory from `/cluster/resources?type=node`, which Proxmox fills in only for a token with `Sys.Audit` on the node,
beside what the VMs listed on it hold, running and stopped (`status_capacity`); without the privilege, the node's
`grant` says how to give it to the token's user (`proxmox_api_user`), on the node: the lines the section prints, and
an agent reads in `--json`. A VM's own list of repositories is read from its notes (`own_repos`), which the report does
not otherwise keep, since they are a person's. From `ANSIBLE_ARGS` it takes `-e`, `-i` and `--private-key` (under the inventory's own key,
over `ansible.cfg`'s and the environment's, as Ansible ranks it); it runs no playbook, so any other option is warned of
and ignored, but for `--ask-vault-pass`, which it refuses, naming `.vault_pass` and
`ANSIBLE_VAULT_PASSWORD_FILE`: the report is drawn at once, and nothing asks. The vault opens with `.vault_pass`, or
the password file `ANSIBLE_VAULT_PASSWORD_FILE` or `ansible.cfg` names, as `ansible-playbook` would; an executable one
is run for the password, as Ansible runs it, once in a run and before anything is drawn, since it may ask at the
terminal: only then does the outline wait. Ansible resolves the roles' `module_defaults` group from the Galaxy collections
installed, so the engine runs `tools/check collections` itself, the moment it asks Ansible for the settings, and
refuses as every recipe does, naming `just install`; the recipe does not, since there it would hold back the
outline. `settings.json` is keyed by `requirements.yml` and the collections installed, so a snapshot that holds was
made where the check passed.
