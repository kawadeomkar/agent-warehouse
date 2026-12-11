# 9. Failure modes

The traps this design exists to avoid, and how each is handled. The facts of Proxmox here were found on Proxmox VE 9,
most on 9.2 in experiment 6, the one major release the engine speaks to
([§15.16](decisions.md#1516-proxmox-ve-9-only)).

## VMID allocation is racy

Proxmox offers no atomic reservation: a client asks `/cluster/nextid` and then clones, so two clones sent at once are
handed the same free ID. On a Proxmox VE 9.2 host (experiment 6), a clone onto a VMID this node's VM already holds is
refused at the call, `config file already exists`, whether the token sees that VM or not; of two clones onto one VMID
that both passed the call, the loser's task fails on the new VM's file lock after a second, `can't lock file
'/var/lock/qemu-server/lock-<vmid>.conf' - got timeout`, never `already exists`. So the engine asks for the VMID and
sends the clone under a short lock of its own for the host, the section `nextid-<host>`, which every run's clone on
this computer takes, and lets it go once the call has answered. A VMID taken anyway - at the call, or in the task by a
clone that came first from another computer or from Proxmox's own page - is asked for again, and nothing is deleted
there. The VMID and its node are written into the run's record before the clone is sent, so a run cut short leaves a
clone a later run can find and adopt
([§16.4](engine/4-engine.md#164-engine--the-workflows-one-module-a-verb)). No write ever takes a VM by its VMID alone:
each is held to the SMBIOS UUID read just before it, so a VM that took a VMID since is never reached
([§4.3](lifecycle.md#43-the-fleet-read-back-the-pool-and-the-records)).

A clone sent with no notes of its own carries its source's, the template's record among them, so no clone is sent
without the record's first form as its description; a record that names another VM's UUID is read as a copy, never as
the VM's own. Proxmox takes at most 8192 characters of notes on a later write, but takes more on a clone, so the first
form is held to 8192 before anything is sent.

## A power task sent seconds after a start

A task on a VM waits for the VM's file lock while another holds it: on a Proxmox VE 9.2 host (experiment 6) a power
task sent seconds after a start waits up to ten seconds on it, and where the lock is still held then fails in its
task with `can't lock file '/var/lock/qemu-server/lock-<vmid>.conf' - got timeout`, the call itself taken. The client
reads it as `Locked`, its lock `file`, and never sends a write twice
([§16.5](engine/5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges)); the workflow that sent
such a task sends it once more ([§16.4](engine/4-engine.md#164-engine--the-workflows-one-module-a-verb)). A clone's new
VM waits one second on the same lock, which is how the loser of two clones racing for one VMID fails. The fake does not
hold a lock across requests, so a test plants that failure with `PUT /api2/json/fake/task-fail`.

## A host slow to answer during a clone

A host copying a template's disk for a full clone - a NUC's single disk, live - can take more than a few seconds to
answer a poll of the clone's task. Every read of the client waits 30 seconds for an answer, and a guest agent's call 10
(`AGENT_READ`), after a connection made within 5. A clone whose answer was lost is never sent again under another
VMID: the client reads the VMID it was sent to until no clone's lock holds it, and only then is it judged, so a slow
host leaves no second VM and no VM without its record.

## A 403 looks like a slow boot

A token without the guest agent's privilege (`VM.GuestAgent.Audit`) is answered as a VM that has not finished booting
would be, and so is a VM whose configuration turns the agent off (`agent: 0`): Proxmox answers an agent turned off as
one not started yet. Waiting the full deadline (300 seconds) to say so helps nobody, so the wait for a VM's address
reads its configuration first and stops at once where the agent is not turned on (`NoAgent`, its sentence naming the
setting), and stops at the first 401 or 403 (`Denied`) rather than polling on. A VM that is not running is never
waited on.

## A problem `aw init --check` finds

`aw init --check`, and `aw init`'s own checks, read the host without changing it and say what `aw deploy` will need,
one line each, `ok`, `!!` (a problem for deploy), `--` (not checked, or not needed) or `note`; a `!!` makes it exit 1, so
a scripted one fails ([§4.13](lifecycle.md#413-aw-init---check-and-the-apis-certificate)). Nothing carries the token
before the API's certificate is settled.

| `!!` line | Cause, and the fix |
|---|---|
| `Proxmox at ... is ...` (too old) | the engine speaks to Proxmox VE 9 or later alone |
| `Proxmox at ... refused the token ...` | a token named otherwise goes in the host's `host.yml` as `token_user` and `token_id`; `aw vault` puts a wrong secret right |
| `nothing that reads as Proxmox answered at https://...` | the host's address, or a firewall between this computer and port 8006 |
| `the pool ... could not be read` | where it is not on the host, `aw init` at a terminal makes it (answer `y`), and `aw init --print-commands` prints the commands that do |
| the pool's mark refused | the pool's comment carries no mark, another fleet's, or one that names a controller ([§3](README.md#3-the-identity-model)) |
| `Proxmox would not list its nodes`, `the cluster has no node ...`, `node ... is not online`, `which node ... is cannot be told`, `proxmox_node is not set for ...` | set `proxmox_node` to the node that holds the template; where it can be told, `aw init` writes it |
| `the base template could not be read`, or what was found of it | `aw deploy` builds or rebuilds it over root SSH |
| `the template's network cards name ...` | set each card's bridge in Proxmox to one the node lists |
| `root SSH to ... failed` | deploy builds the template over it: install your key with `ssh-copy-id` |
| `the token lacks ... on ...` | grant the role there, or add what it lacks: `aw init` at a terminal offers to (answer `y`), or `pveum acl modify` / `pveum role modify --append 1` as root on the host |
| `the token holds ... on /vms, beyond VM.Audit` | it can change every VM of the node: `pveum acl list` shows the grant that gives it, and `pveum acl delete` takes it out |
| `the token lacks ... on ..., the template ...` | a clone of a template of your own is refused: `aw init` at a terminal grants the clone role there |
| the route's refusal | the VMs cannot be reached as `vm_ssh_route` says ([§4.15](lifecycle.md#415-through-the-proxmox-host-the-route)) |
| `Proxmox would not say what the token may do on ...`, `Proxmox would not list the storages on ...` or `the bridges on ...` | the token or the host refused a read: run `aw init --check` again, and look at the token's grants |
| `storage ...` or `bridge ...: the token cannot see it on ...` | set `proxmox_storage` or `proxmox_bridge` to one it can use |
| `the VMs would get no SSH key` | make one with `ssh-keygen -t ed25519`, or name yours in `vm_ssh_public_keys` |
| `... could not be written into ...` | the settings file the node, storage or bridge goes in |

`--` `the token may not read /vms (VM.Audit)` is no problem for deploy: `aw status` will not show the node's other VMs.
`aw init` at a terminal grants it, or `proxmox_audit_scope: pool` reads the pool's alone.

## Duplicate names

Proxmox permits them. A name given is the one member of the pool of that name: two members of one name are refused,
by name, and nothing is done to either. A name to create that a VM outside the pool already carries is refused where
the token may read `/vms`.

## Twins

A backup restored without `unique` makes a second VM with its source's SMBIOS UUID (experiment 6). Both carry a record
that names that UUID, so neither can be told for the VM it was written for: the engine refuses both, as twins, and
changes neither ([§3](README.md#3-the-identity-model)).

## Tags decide nothing

A tag is a word any user who may change a VM writes, and an unanchored search for `agent-warehouse` would also claim
`agent-warehouse-staging`. Tags are read whole, a VM's list split as Proxmox splits it, and no tag makes a VM the
fleet's: ownership is the pool and the record alone
([§15.12](decisions.md#1512-a-vm-is-the-fleets-by-its-pool-and-its-record)). The label each VM carries
(`vm_label`, `agent-warehouse`) is for a person reading Proxmox's list. A golden's build VM carries `<label>-build`,
never the label.

## Stale host keys

A VM's key is kept under its identity (`agent-warehouse-<SMBIOS UUID>`), never its address, so a lease handed to
another VM, or a VM made again at an old VMID, meets no stale key: each VM's identity is new. A deleted VM's key is
kept: no VM made later has its identity, so it only refuses one given it by hand or a backup restored without
`unique` ([§4.5](lifecycle.md#45-aw-destroy-confirm-save-release-delete)). A VM renamed in Proxmox, or given new keys
or a new password there, starts a new cloud-init instance at its next start, which by default makes new host keys; a
file of the product's on every VM (`ssh_deletekeys: false`) keeps them, so its key still holds
([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)). A key that changed anyway is
refused with both fingerprints, and `ssh-keygen -R agent-warehouse-<uuid> -f ~/.ssh/agent-warehouse.known_hosts` clears
it. A line is appended to the file under a short lock and never replaced, so two runs lose no key either filed.

## `/cluster/resources` lags

A listing's status is the one the cluster last polled, up to ten seconds old, and it can trail a VM cloned moments ago.
So it is never read for what the same run changed: whether a VM runs, and its address, are read from the VM's own
endpoint, and an entry with no name yet - a clone in flight - is read by its own configuration.

## A migrated VM

A call about a VM goes to the node it is on, which the pool's listing gives for each member, never to the node
`proxmox_node` names, so a VM moved to another node is reached there.

## An API key silently outranks the subscription login

A VM with both an `ANTHROPIC_API_KEY` and the `/login` credential authenticates as the API account, and Remote Control,
which needs the login, refuses to start with no obvious cause. So Remote Control is wanted only where
`claude_code_remote_control` is on and no key is set, and is eligible only where the login is claude.ai's with no
`apiKeySource` of any kind; a key that turned it off is said, and a unit installed before is stopped and removed
([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)).

## A golden template's build fails, or another run has one under way

Neither fails the deploy: the build is the last thing it does, its VMs are already made, and it is said once. A build
that fails at any step deletes its VM where it is still the run's, and a VM already gone is the goal reached. A build is
bounded to 25 minutes, so a build VM started under 30 minutes ago is another run's: this run leaves it alone, and one
of the same key means this run builds none, its new VMs cloned from the base. An older one was left by a run cut short,
and the next deploy deletes it by its record alone, whether golden templates are on or off. Two runs that start in the
same second can both build: both are correct, selection takes the newest, and the other goes by age
([§4.14](lifecycle.md#414-the-golden-template-new-vms-clone)).

## A golden Proxmox will not delete

A golden past 14 days is collected, but an old golden a linked clone still uses is kept and said, never failed.
Golden templates themselves are always cloned in full, so only a clone made by hand holds one.

## A stopped run's step goes on on the machine

`sshd` sends a command no signal when the `ssh` here ends, since a session has no terminal (`RequestTTY=no`): a run
stopped by Ctrl-C, a closed window, a kill or `kill -9` ends everything it started on this computer, and the command an
`ssh` step was running goes on on the machine, under the shared master's session or, once the connection has gone,
under init; so does layer 1's task in flight, though no later task begins (experiment 37, on Linux and on macOS). The
runner bounds each command at its far end by its own limit, `timeout <seconds>`, as a forward's far end is a `cat` on a
pipe the run holds, bounded by its deadline ([§16.6](engine/6-ssh.md#166-ssh--the-runner-over-openssh)), and the line a
stopped run says names a step under way on a machine as one that may still finish there
([§16.8](engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)). After `kill -9` the play
itself runs on to the end of its task in flight while the run's locks are already free, so a second run may take the
machine meanwhile (some 18 seconds in C16's trials): no ladder can close that, since nothing of the killed run is left
to act; only a lock the play holds itself, for as long as it lives, would.

## Inside layer 1

Layer 1 is `ansible-playbook` run as a child of the engine's, on one machine at a time, with `ansible.builtin`'s modules
alone ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)). What would go wrong in
Ansible is closed where the child is started:

- **A value is a template, or splits.** A value given as `-e key=value` splits on whitespace, and any string Ansible
  is handed is a template it renders. Every variable reaches the play in one JSON file of the run's, each string marked
  unsafe so that no `{{` in a VM's name or a setting is ever rendered, none of them an `ansible_` connection variable,
  and none of them a secret.
- **A prompt takes its default.** `vars_prompt` with no terminal does not hang: it takes its `default:` quietly. The
  system play has no prompt, and the child's standard input is `/dev/null`.
- **A pattern selects the hosts.** Each child is given an inventory of its one machine, reached by the runner's own
  connection, so no `--limit` or group decides which machines a play reaches; the names a person types are matched by
  the engine, against the pool.
- **A password on the command line.** The become password reaches the play only through a lookup of the run's own
  over a Unix socket, never `-e` and never a file ([Secrets](security-model.md#the-credentials-a-run-handles)).
- **A skipped task still overwrites its register.** A `when` that skips a task sets its register all the same, to a
  skipped result: a 2.x play once lost a listing that way and failed before it began. A role of layer 1 registers only
  in a task that always runs, or reads the result as one that may have been skipped.
