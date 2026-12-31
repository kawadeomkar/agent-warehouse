# Tearing down

```bash
aw destroy                          # agent-warehouse-default
aw destroy alpha beta               # several at once; they are deleted side by side
aw destroy alpha --confirm alpha    # no question: --confirm names exactly the VMs given
```

The names are given as [Naming and multiple VMs](vms.md#naming-and-multiple-vms) says.

It asks first, then saves here the Claude Code sessions that exist only on each VM, releases each VM from what it
signed in to, then stops it and deletes it with its disks, a disk that still carries its VMID but that its
configuration no longer lists included.

## The question

Before anything is changed, a CONFIRM DELETION block names the VMs, their disks, and the host where the fleet has more
than one, and asks you to type `yes`; `yes` or `true`, in capitals or not, deletes, and anything else, an empty answer included,
deletes nothing. With `destroy_confirm:
names` (`aw settings destroy_confirm --value names`), the stricter choice, you type the names of the VMs it deletes in
place of `yes`.

Without a terminal to ask at the answer is no, so nothing is deleted - but with `--confirm`, which answers it
for the VMs it names, and only when they are the VMs given (as a set, an underscore taken as a hyphen); an agent's
`destroy` passes it once you confirmed in Claude Code ([Agents in other projects](agents.md#confirmations)).

## Which VMs it deletes

Every name must be a VM of the fleet: a member of its pool in Proxmox that carries its record
([Which VMs are the fleet's](vms.md#which-vms-are-the-fleets)). A name no member carries, naming the pool, a VM outside
the pool, and a name two VMs share, which Proxmox allows, are refused before anything is asked or deleted; rename or
remove one of two first. So is the whole run while any member of the pool cannot be read, since it may be one of the
VMs named. A template is never deleted, nor a VM whose record names another VM's UUID, whatever is given.

A member of the pool with no record of the fleet's - a VM you added to the pool by hand - is refused too, so that a name it shares cannot delete a VM this fleet never made. `aw status`
names each such VM with the line that deletes it, which lets `destroy` take a member with no record for that one run:

```bash
aw destroy old --confirm old --set destroy_allow_unrecorded=true
```

Set in the fleet's settings (`aw settings destroy_allow_unrecorded --value true`), `destroy_allow_unrecorded` does so
for every run until you reset it. Each such VM is said before the question, as deleted only because of it; a template,
a VM outside the pool and one another fleet's record names stay out of reach under it.

Under `machine_claims: refuse`, a VM another computer's run is recorded as changing is refused too, with its own line
and `--take-over`, which goes on past it.

## Its Claude Code sessions

Claude Code keeps a session on the disk of the machine it runs on, the only copy it can resume, and its
auto memory too, so deleting a VM would end them for good. Before anything else, `aw destroy` copies to this
machine what of them exists only on the VM:

- the sessions begun there, Remote Control's included;
- the sessions `aw code` copied there that you continued;
- the folder beside each, with its subagents and tool results;
- each project's auto memory.

A copy `aw code` made that nobody continued is left: this machine has that session. Only
`~/.claude/projects/` is saved: auto memory kept elsewhere through `autoMemoryDirectory`, and subagents'
memory in `~/.claude/agent-memory/`, go with the VM. Remote Control stops while they are copied, so the
session it serves arrives whole, and starts again on a VM that is then kept. The VM user's own files
need no sudo, so a VM whose sudo now asks for a password is still saved - and then deleted without being
released, which the run says.

They go into `.sessions/<vm>-<YYYYMMDD-HHMMSS>/` in this checkout (`destroy_sessions_dir`, an absolute
path or one starting with `~` when you set it), which git ignores, laid out as the VM's
`~/.claude/projects/` and changed in nothing, readable by you alone. What arrives is what the VM sends,
so nothing of it is trusted: only plain files and folders are written, under the names Claude Code gives
its own - none that starts with a dot, and no `HEAD`, which would make a folder a repository to git - never a
link or anything outside that folder, and the run counts what it left out, naming the first 50. One VM's save
holds at most `destroy_sessions_max_size` (4G by default; `500M`, say): a VM that sends more, sends nothing for five
minutes, or takes more than an hour, fails its save, and is kept, neither released nor deleted, with what arrived
before in its folder. The run's line for the VM says how many it saved and where, and the `sessions.json` there names
the Proxmox host the VM was on, and each session with
its directory, branch, last write and the Claude Code version that wrote it - resuming it needs one at
least as new here - and the command that continues it, quoted where its path needs that. Run that command
in a checkout of its repository:

```bash
cd ~/demo
claude --resume /Users/you/agent-warehouse/.sessions/alpha-20261023-153000/projects/-home-dev-projects-demo/0a608ad8-1b2c-4d3e-8f90-123456789abc.jsonl
```

Given a transcript's path, Claude Code resumes it where it lies and goes on writing to that file. The
prompt it recorded names the VM's memory folder; that memory is saved beside it, in
`projects/<folder>/memory/`. The transcripts hold whatever their tools printed, secrets included, and
stay until you delete them. They are the VM's writing, saved as it sent them: what one says, and what
resuming it here asks to run, deserves the trust you give the VM, no more.

The save is not best effort. A save that fails - this machine's disk full, the folder not writable, the
connection lost part way - keeps that VM, neither released nor deleted, and the run fails saying why; its
line at the end, and its kept SSH alias, say it was kept for that, its deletion never tried.
`destroy_save_sessions: false` deletes the sessions with the VM.

With a control VM, the destroy runs there, and the save never lies there readable: the controller seals it to your
computer's key and to the recovery key as it arrives, and keeps only that sealed file. When the destroy ends, your
computer fetches each save, checks its size and digest, opens it with its key and unpacks it into
`destroy_sessions_dir`, as above; only then does the controller delete its copy. A destroy asked from another device,
which holds no key, says the save waits; the computer that holds the key collects every
save waiting with `control sync`, a word of the `control` command that comes with it. The recovery key opens a save
too, should that computer be lost. At a controller one VM's save holds at most 4G. The controller keeps three
recovery keys at most beside the computer's: the controller's page lists them under Recovery keys, each by its
fingerprint and when it was kept, and Remove takes one off at your passkey's approval (never the last), after which
the saves are sealed without it; a save already waiting still opens with it until it is collected, and so does a
save of a delete asked before you removed it, since a delete takes the keys when it is asked (its approval waits up
to 5 minutes, and its job may still be running).

On the controller's page, a VM's screen has Delete: it lists what would go, each VM with its host and VM ID and what is
saved first and released (unless the host's settings turn either off), under a field where you type the names, and
Continue stays off until they match. A destroy waits for a passkey's approval, whoever asked (but see `typed` below):
the page then opens the approval, which names each VM and its host, the `aw` line that runs, and what it does to the
sessions: saved first, or deleted unsaved where the request gives `--set destroy_save_sessions=false`, and any `--set
destroy_allow_unrecorded=true` or `--take-over`. Your passkey approves it. A destroy asked by an agent ends at the same
page; an agent gives no names, so the page asks you to type them before your passkey.

`aw destroy` at a computer that is a controller's client asks you to type the VMs' names at its terminal, as
`destroy_confirm: names` does without one, and sends them with the request; `--confirm=<names>` answers it instead.
With no terminal to ask at, it is refused before anything is asked of the controller, and says to run it at a terminal
or add `--confirm=<names>`.

At a terminal, the controller's `approvals_cli` setting says how a destroy you asked is approved:

- `page`, the default: `aw destroy` says the approval's ID and its page's link, opens that page in this computer's
  browser where it can, and waits there. Approve it with your passkey, and the run is drawn live as it goes on.
  Ctrl-C stops waiting; the approval still waits on the page until it expires, and its job starts if you approve it
  before then (`aw logs` lists it).
- `typed:<device>`, which you choose: the names you typed, at the one computer whose device it names, are the
  approval, with no passkey, at its terminal alone: its page still asks for your passkey, and any other device and an
  agent's device still wait for the page. Choose it only for a computer you alone use: whoever reaches its terminal
  deletes what they name, an agent running there as you included.
- `key`, a hardware key touched at the terminal, is not built yet, and is refused.

Under either, adding or revoking a device, and a change to `approvals_cli` itself, take a passkey on the page:
`aw settings approvals_cli --value typed:laptop1` waits for one.

## Reaching a VM

Saving and releasing happen on the VM, over SSH, since what it holds is on its disk; a stopped VM is started for them
(and stopped again should the run then not delete it), and the VMs are saved and released side by side. A VM is
deleted unsaved and unreleased only where nothing answered for it: its guest agent silent, so it has no address, or
no SSH server answering at its address (refused, timed out, no route to it). Where something does answer and the run
still cannot use it - another VM reports the same address, its guest agent answers with no address, an SSH server
answered and the login failed, or this machine cannot make the connection its settings ask for - the VM is kept,
neither released nor deleted, and its line says why; with both `destroy_release: false` and `destroy_save_sessions:
false` it is deleted as it is.

## Releasing a VM

| Service | What `aw destroy` does first | What is left |
|---|---|---|
| Claude | stops Remote Control and the unit that starts it, then `claude auth logout` | the session stays in the Claude app's list, offline: Anthropic has no way to revoke a Claude Code login from outside |
| GitHub | `gh auth logout --no-revoke` (a `gh` before 2.106.0: its plain logout, which revokes nothing) | the token, valid until you revoke it. Revoking the one this project's sign-in made means revoking GitHub CLI under [Settings → Applications](https://github.com/settings/applications), which signs out every `gh` you have, this machine's included, so `aw destroy` does not do it. The vault's `github_token`, which every VM shares, is never revoked, and on a controller neither is its own GitHub login, which it gives every VM |
| Tailscale | logs the node out, then, from this machine, deletes its device with the API credential in the vault (see [Removing devices for you](tailscale.md#removing-devices-for-you)), only where the device's name is the VM's, or Tailscale's `-<n>` of it that no other VM joins as | nothing with a credential; without one, the device, logged out, until you delete it |

Each step is best effort: one that fails is said, and the VM is deleted anyway, as you asked. The run ends
with one line for every VM you named, saying what became of it:

- deleted and released: what it was released from, and what is left, such as a GitHub token still valid;
- deleted without being released, and why - nothing answered for it, or its sudo failed - with what to
  remove by hand and where;
- not deleted, its deletion having failed (protection on, a stop that timed out), with why, and how far it
  was released first;
- kept, neither released nor deleted, because its sessions could not be saved or it could not be reached, with why.

A VM that is still there keeps its SSH alias, which its line says; run `aw destroy` for it again once the cause is
fixed - each line names the command, with any `--set` the run was given named after it - and the run exits 2
while any VM was not deleted, the others gone on. At a terminal the run is drawn live once you have answered, a row
for each VM's release from each service and each VM's state on it ([During a run](runs.md)); the lines above
print whole above it. Each VM's line is in NEXT STEPS too, once, except a VM deleted and released with nothing
left to do by hand. A deleted VM's host key stays in `~/.ssh/agent-warehouse.known_hosts`, under an identity no VM
made later has.
`destroy_release: false` deletes the VMs without releasing them, and says the same; their sessions are
still saved first, a stopped VM started for it, unless `destroy_save_sessions` is off too.

## See also

- Settings: [Sign-ins and teardown](../reference/settings.md#common) for
  `destroy_release`, `destroy_save_sessions` and `destroy_sessions_dir`, [VMs](../reference/settings.md#proxmox_vm) for
  `destroy_allow_unrecorded`, and
  [Secrets: Tailscale](../reference/settings.md#secrets-in-the-vault) for the API credential that deletes a
  device
- Sessions going the other way: [This machine's Claude sessions on the VM](vscode.md#this-machines-claude-sessions-on-the-vm)
- How it works: the workflow in [§4.5](../architecture/lifecycle.md#45-aw-destroy-confirm-save-release-delete),
  and the question, the save, the release and the deletion in
  [§16.4](../architecture/engine/4-engine.md#164-engine--the-workflows-one-module-a-verb)
