# A control VM

A control VM is an always-on VM of the fleet's own that runs the fleet's work in your place: `aw control` makes one
on your Proxmox host and hands the fleet over to it. From then on every `aw` command at this computer, but `aw init`
and `aw install`, is asked of the control VM, which runs it, and `aw init` itself is refused there. Without one, `aw` runs everything from this computer, as
the rest of this wiki describes; nothing below is needed for that.

## What a control VM gives

Twenty-six things need something resident, a second account or a second party. This is the list of what a control VM
adds; everything else the product does, it does from the command line alone. The third column says what a fleet
without a control VM has in the place of each.

| # | What a control VM gives | What a fleet without one has instead |
|---|---|---|
| 1 | A page on a phone or a computer: the fleet, what waits for you, new VMs and runs, and every operation but a computer's own, which it shows as the line to run there | The command line. The page is the control VM's client |
| 2 | Notifications on each device that turns them on: a run of its own that ended or whose sign-in waits, an agent's sign-in that waits, an approval another device asked | The terminal's bell and the tab's title, for a run at a terminal; nothing for a detached job |
| 3 | A run that goes on while the computer is asleep, closed or off | A detached run outlives its terminal and its session, and never its computer |
| 4 | A scheduler: a daily look, and warnings before a login or a credential lapses | `status` when asked, or from your own scheduler; a lapse is seen after it happens |
| 5 | Status at once, with ages, and the last known state of a machine that is off | A live read of about two seconds; nothing for a machine that does not answer |
| 6 | GitHub as the owner with no sign-in on each VM, no limit of ten, and tokens of at most eight hours renewed round the clock | A sign-in on each VM, counted against GitHub's ten, or one pasted token on every VM |
| 7 | A GitHub App's hourly token narrowed to one VM | Refused by name; a fine-grained token with an expiry is the narrow choice |
| 8 | Approvals a second party verifies: a passkey, two approvers; a destroy still takes the names typed at the terminal, or `--confirm=<names>` with none | A typed confirmation that only the command itself checks: the names, or `--confirm`; for an agent, a dialog with a code |
| 9 | `every_change` for an agent, and a gate on a change to the whole fleet and on starting a stopped VM | The two gates on a destroy and a setting; the rest under Claude Code's own rules |
| 10 | A cap on an agent's VMs that the agent's own account cannot reach around | The MCP server holds the cap, and a shell passes it |
| 11 | Accounts kept apart: the service, each job, the key holder, the bridge and the jump ([below](#what-runs-on-the-control-vm)) | One account, yours, holds the engine and the token in one process tree |
| 12 | A unit and a control group for each job: containment by the kernel, a sandbox, a watchdog, an exit record from systemd | A walk of the process table, with a sweep by marker; `lost` after a kill |
| 13 | Devices enrolled and revoked one at a time | A second computer by a copy of the fleet's folder; one computer is revoked only by new tokens and a key removed from the machines |
| 14 | A lock that holds whichever computer asks | A lock for each machine on one computer; across computers, Proxmox's own locks |
| 15 | An audit trail the acting account cannot rewrite, with a line for each secret released and each signature made | Job records and logs; Proxmox's own task log; each machine's log of its SSH logins and its sudo |
| 16 | A store that seals again, opens itself after a restart, slows wrong attempts and has a recovery key | A vault opened at each run by a key in a file at mode 0600, or by the keychain, a command or a typed passphrase |
| 17 | A backup made on a schedule | A copy made by hand or from your own scheduler |
| 18 | Sessions saved encrypted until collected, when a destroy is asked from another device | Saved straight to the computer that asked |
| 19 | Claude's sign-in finished from a device with no route to the machine | The forward or the paste, at a computer that reaches the machine |
| 20 | The editor's jump through the controller, limited to one machine | The Proxmox host's `sshd` as a jump, or a route of your own |
| 21 | A golden image built in the background and removed on a clock | Built as the last link of a deploy, and collected at the next one |
| 22 | An updater your account cannot rewrite, a weekly patch of the interpreter, and a client and a controller one release apart | `aw install`, run by you, which checks a release's signature too |
| 23 | A fleet key that is no person's, with a key for reads alone | Your own keys on every machine, for automation and for you alike |
| 24 | No standing authority of the administrator on your computer for template builds | A root SSH key, or a storage grant on the change token, so that a rebuild needs nobody there |
| 25 | One store and one set of overrides for every device | Two computers are two copies that can drift |
| 26 | A job's files that never touch a disk | A directory under the per-user temporary directory, which holds no secret |

On an adopted machine ([Machines of your own](machines.md)) rows 5, 14 and 23 hold in a weaker form: the control VM
holds no key for reads there by default, the lock binds the product's own clients alone, and the fleet's key logs in
to the owner's own account.

The GitHub App of row 7 is made by GitHub's own manifest flow, with `aw control app` at a computer of the control VM,
and no job of the control VM waits on you while you make it: a short job says the App's manifest and ends; the word
prints a page on this computer's own loopback whose one button posts the manifest to GitHub; once you have made the App
there, GitHub sends your browser back to that page, which hands what GitHub brought to a second short job, which keeps
the App's ID and key in the key holder alone, and the word ends saying the App's install page. Make the App within an
hour of the first job, while that page is open, or start again. An App kept is never made over: one deleted at GitHub,
or whose key is lost, is replaced by `aw control app --replace`, which waits for the approval a secret's replace takes
(your passkey on the approval's page, or none from the one computer `approvals_cli` names typed). Once GitHub has
made the App, every way the word ends names it: where it fails, or you press Ctrl-C (which ends it with 130), it says
whether the control VM keeps the App, or that it may (a later `aw control app` then says one is kept), and otherwise
that the App is left at your GitHub's `settings/apps`, to delete there before you make it again.

What a control VM asks of you in return: a tailnet, a phone, two passkeys (this computer's and the phone's), a
passphrase, and a recovery key written down.

## What runs on the control VM

Five programs, each under an account of its own, and root's updater. What each holds, and what it never does:

| Program | Holds | Never |
|---|---|---|
| The service (`aw-service`): the page and the API, the scheduler, the approvals and the notifications | Its store: the devices and their passkeys' public halves, the jobs, the approvals, the audit trail and the settings it keeps; and the key that signs its notifications | Keeps another secret: a secret you give the page goes on to the key holder, which never hands it back (one you type at a computer reaches the key holder through the bridge, never the service). Runs a step of a job |
| A job (`aw-job`), one systemd unit for each | The secrets its kind is granted, for its run alone, which it asks the key holder for itself; its files, on a memory file system its unit owns | Gets a secret outside its kind's list, or reaches another job's files |
| The key holder (`aw-keys`) | The fleet's secrets, in a store sealed by your passphrase, and the fleet's own key, in OpenSSH's agent | Gives a value to the service, a device or you |
| The bridge (`aw-bridge`) | Nothing: each device's SSH key is forced to it | Gives a shell: it says which device connected, then only copies bytes to the service, or a secret you type to the key holder |
| The jump (`aw-jump`) | Nothing: each editor device's key forwards to the SSH port of the machines it holds | Gives a shell, or reaches anywhere else |
| The updater (root) | The releases, the one that runs and the one before | Installs a release whose tag no key of the signers file signed |

Among the jobs, the status read job reads every host on a schedule, with the host's read-only token and a key the
machines force to the read, and, where sudo asks for a password, a digest of it the key holder works out, never the
password: it changes nothing, holds them only while it runs, and is told of the vault's other secrets only whether each
is set. The service that starts it never opens the vault. The page can ask for a read now rather than wait for the
schedule: it is told a read is running, or ran under a minute ago, or is due and starts at the scheduler's next tick
(never while a retire holds the controller). The golden image's build and collection open their Proxmox
host as `aw deploy` does at a computer, but with no vault: the service hands the job the fleet's record and the host's
`host.yml` and anchor, none of them a secret, and the job asks the key holder for the secrets its kind is granted alone.
The service starts by itself a minute after the control VM boots, and is woken at least hourly, so these scheduled jobs
go on after a reboot with no device connected. GitHub's renewal runs only where the fleet's `github_auth` is on
and the controller keeps a GitHub login, or setup's GitHub way is the sign-in, and it leaves out a VM an agent made
until you sign that VM in to GitHub.
The list of repositories the page's New VM form offers is a short job that reaches GitHub alone, with the
controller's GitHub login, else `github_token`, else no token, and says the repositories' names and nothing else; a
list under an hour old is answered again without a job. An agent's device cannot ask for it. New VM ticks from it the
repositories to clone, ticked at first as `github_projects` (or all of them, where it names none), says whether the
name is on the host already and each host's room at its last read, and shows the `aw deploy` line it asks for; with no
script the names are typed.
The files a run writes go to the job's own folder and go with it. A deploy at the control VM opens its host the same
way, and the service hands it the control VM's machines.yml and SSH aliases as text, so it refuses what a deploy at a
computer refuses; machines.yml is never written. Two things it cannot see yet refuse the deploy, naming them: a new VM's
name, where the fleet has another Proxmox host (the job holds no other host's token), and a VM it would reach whose SSH
host key the control VM does not hold, such as one made from a computer since. Run those from a computer of the fleet's.
The control VM hands a deploy the SSH host keys of the VMs it names alone, and keeps the key of each VM a deploy there
makes; a VM whose key is not the one kept is never given a new one by a deploy: it fails, naming the VM. A VM a
deploy there makes, and the build VM of a golden image built there, takes the fleet key's public line in its first
boot's keys beside your `vm_ssh_public_keys`, so the control VM reaches it with no VMs' password in the vault; the job
asks the key holder for that line, never for the key. A deploy there
reaches its VMs by the control VM's own `vm_ssh_route` for the host and its `vm_ssh_options` (its client.yml), as a
sign-in there does, never your computer's: through the host, it logs in there with the hop's key the control VM
keeps, checked against the host keys it holds for that host; a template that waits for a computer's repair is said with
the command that repairs it, never offered there. `aw deploy` at a computer is offered it first and builds it at the
computer, over its root SSH, with the Proxmox administrator's login you type, by the settings the control VM's own jobs
read, the fleet's and the host's. The VMs' password is asked only by a deploy that reaches the VMs it names, `--check`
among them, never by `--only template` or `--only ssh-config`. A destroy there deletes only the VMs you approved, each
still the machine the approval named, and releases each from Claude Code, GitHub and Tailscale as a destroy at a
computer does, through the same road and keys as a deploy there; the control VM's key holder then no longer signs for a
VM it deleted.
A job does not wait for you: an approval is given before its job starts, and a Claude sign-in's attempt waits in the
service for your code, which goes to the key holder, and a job of its own finishes it; the GitHub App's setup is two
short jobs in the same way (above), and so is a VM's Tailscale sign-in at a client: one job leaves its page for your
browser and ends, and another, asked each time you press Enter, reads once whether the VM is signed in. One job still
waits for you, holding its lock while it does: the controller's sign-in to GitHub, for up to about 15 minutes while you enter its
code at GitHub's page. Credentials' Sign in, Setup's Connect GitHub and `aw login --only github` start it with no VM,
and `aw login <names> --only github` at your computer asks it where the controller keeps no GitHub
login yet, then gives the token to the VMs named. It stays one job: making it two would need a new way for the
controller to keep a sign-in going between jobs, which it does not have.
The page starts the same sign-ins for a VM that exists: Claude's, naming the VM's host where two hosts hold a VM of
that name, as `aw login <name> --host <host>` does at your computer (Claude's sign-in alone); Tailscale's web login, whose page it shows whole only on your computer's own page that started it, never on
your phone's, another device's or an agent's; and GitHub's renewal, which gives the controller's GitHub login to the
VMs you name, as `aw login <names> --only github` does (where the controller keeps no login, sign it in at Credentials
first); like Tailscale's, it refuses a name two hosts hold, whose token would reach both.

## Making one

At a computer whose fleet `aw init` made, and at a terminal (the run shows a link and a recovery key that go nowhere
else):

```sh
aw control --address 192.0.2.30/24 --gateway 192.0.2.1
```

The computer you run it at is on your tailnet as yourself: signed in to Tailscale with your own login, never by a
tagged auth key, since the control VM enrols this computer's passkey from this computer's own node, and a tagged node
is no person's. The plan reads `tailscale status` first and refuses, before anything is made, a computer that is not
(not running, tagged, or no person's login); where `tailscale` is not on its PATH, the enrolment's own check refuses
it later, after the control VM is made.

`--nameserver`, `--name` and `--no-tpm` are optional. You sign in as a Proxmox administrator once, at the start: the
login is kept in memory for the run's last step, which names the control VM in the pool's mark, and asked again only
where Proxmox no longer takes it (a login lasts two hours) or a run again begins at that step; the administrator's
password reaches neither the control VM nor any file. A run keeps its plan until the hand-over begins on the control VM: run
again with other options, it says both plans and asks whether to drop the kept one (`--replan` drops it without
asking). Where the control VM is made already and nothing of the fleet's is on it yet, the run asks you to confirm its
removal too, through its own host's administrator where it is on another host, and removes it only once you say yes
to the plan, then makes it again; once its store is made, it goes on only as it was planned. The run says its plan and asks a yes, then clones the control VM
from the base template, installs a signed release on it, and asks along the way for a Tailscale auth key
(single-use, tagged, pre-authorised), whether to serve the page over HTTPS on your tailnet, this computer's passkey
(a link and its comparison code), your phone as the second approver, and whether the recovery key it shows once is
written down. The page's Setup screen says while a second approver is missing, and its Add a phone opens the
Controller screen's Add a device with A phone chosen; once the phone's passkey is enrolled, Setup names the phone
instead. Where the one approver left is a phone, it says a computer is missing, and its Add a computer chooses A
computer. A key or passphrase of the wrong shape is asked at most three times in all, the run showing at the terminal
alone its length (a passphrase's never), its prefix and each character refused by place and code point, never what was typed.

The plan also names the fleet's export, a file in your home folder (`aw-fleet-…-….age`), or where `--export <file>`
says (outside the fleet's folder and any git work tree: give it where your home folder is one). `aw control` writes
it right after the yes, before anything of the fleet or Proxmox changes, sealed with a passphrase it asks twice: the
fleet's files and its secrets, as `aw init --export` writes them. Keep it apart from this computer: it holds the fleet
as it was before the hand-over, which `aw init --import` brings back on any computer should the hand-over stop and
this computer be lost (a fleet with a Proxmox host's; one of machines alone exports too, and a controller imports it,
but `aw init --import` does not read it yet). A run again names the export an earlier run wrote while it is where it was written; one you
moved is written again, with its passphrase asked again. Once the hand-over is under way a run again writes none
and says where the export is. An export that cannot be written stops the run before anything changes.

A run that stops anywhere is run again with the same options: each step reads what is there first and goes on from
where the last run got to. A run whose output is no terminal is refused before anything is made, until a run at the
terminal has reached the last step. A fleet of several hosts is handed over whole: the control VM is made on the
current host, and you sign in as each other host's administrator too, at the start, that login kept for the last step,
which names the control VM in every host's pool mark.

### A computer with no browser

The page admits this computer's passkey only from this computer's own tailnet node, so this computer too is on the
tailnet as yourself, never by a tagged key, as above. Where `aw control` runs on a
computer with no browser (a server, say), the run shows, above the passkey's link and its question, two commands for
your own computer, filled in with this run's names: an SSH forward of the page's port (443) to your own computer's
loopback, through this computer, and a Chrome of its own (its own profile folder, named for this computer's device
and the controller, the control VM's name) that takes the page's name to that forward. The forward names this
computer by its own host name; where you reach it over SSH by another name, put that one in its place:

```
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8443:<the control VM's name>:443 <this computer's name>
open -na 'Google Chrome' --args --user-data-dir="$HOME/.chrome-<device>-<controller>-page" --host-resolver-rules='MAP <the control VM's name> 127.0.0.1:8443'
```

On Linux the second is `google-chrome` or `chromium` with the same two options. Quit any Chrome already open on that
folder first: `open` hands the link to it, with its own options, not these, and the page then sees your own
computer's node and answers "Not admitted.". Keep the forward open (it stops at
once where its port is taken), open the link in that Chrome, compare the code and enrol. The page sees the request come from this computer's node and its
own name, so the passkey's check holds; nothing else of your computer goes through the forward, as a SOCKS proxy of
everything would. The passkey is your own computer's, enrolled as this computer's device: its keychain, a security
key or that Chrome's own folder holds it, so keep the folder. Signing in at the page as this device later, and adding
your phone after it, take the same road. Each device's passkey is its own, even where one password manager syncs
them all; where the place you pick holds this device's passkey already, the page says so: pick another place.

## The hand-over

The last step hands the fleet over. Before it is sent, the fleet's record (`fleet.json`) says the fleet is being
handed over to the control VM. On the control VM, the key the bootstrap logged in with is taken off and its account
closed (expired); the control VM's updater does both again at each start where a run was cut short between them. Once
the control VM answers, each host's pool mark on Proxmox names it, then the record names it as the fleet's
controller, and only then is the bootstrap key removed on this computer. A last step whose login Proxmox refuses, or that you leave,
keeps what was made and says so. A run cut short before the record is run again and finishes; one cut short between
the mark and the record leaves every other command at this computer refused at each host whose mark names the control
VM, saying that `aw control` run again finishes the hand-over (a host whose mark it had not reached yet still takes
commands, and the run again hands over the VMs they made); the run again finishes over the hosts it began with, and
refuses, naming it, a host added or removed in between;
one cut short between the record and the key's removal leaves the key behind, which the next `aw` command asked of the
control VM removes, saying so (not `aw init`, `aw install` or `aw control --join`, which stay at this computer).

The last line says the record names the controller. From then on:

- every `aw` command but `aw init` and `aw install` is asked of the control VM;
- `aw init` is refused before it writes anything, so no vault, vault key or token comes back to this computer; its
  `--check`, `--export` and `--import` still run here;
- `aw control` with the bootstrap's options (`--address` and the rest) is refused: the control VM is made;
- `aw control sync` collects every session a destroy saved on the control VM into this computer's
  `destroy_sessions_dir`, and each scheduled export into its `control_export_dir`, and needs this computer's key to
  the saves.

`aw init` at this computer never copies a pool's mark of none over a record that names the controller: it refuses,
and says how to bring the record up.

### A fleet with VMs

Where the fleet already has VMs, the plan names them, and the last step hands each one over before the control VM's
own last ssh. The plan is refused before anything is made where one of them is not running (start it first), or where
its name is one the fleet's record cannot list (a dot in it, say: rename it in Proxmox first).

First the fleet's record lists them as still to hand over; then, one VM at a time, the run logs in to it with your
key, as `aw deploy` does, and puts the fleet's key on the account the fleet logs in as (its automation account where
it has one, otherwise `vm_user`), beside your own key; then it sets the VM's cloud-init keys in Proxmox to the fleet's
key, as the administrator. Then it gives the VM an account `aw-reader`, the one the control VM's status reads it
as: its sudo rule lets it run the installed status reader as root for `vm_user` and its workspace, and nothing else,
and its one key line is the control VM's status key, restricted to that command. Then it takes the VM off the list. Where
`vm_user` is root or the workspace is not a plain absolute path, no `aw-reader` is made and the run says that the
control VM's status will not read inside that VM. Changing those keys makes the VM's next start by Proxmox a
new cloud-init instance, which adds the keys Proxmox lists to the account, removing none, and runs cloud-init's user,
password and package steps again. A VM whose first deploy finished keeps its SSH host keys and its name; one that never
finished it may come back with new host keys, which this computer then refuses. The password is put back to the one
Proxmox holds for it (`cipassword`), where it holds one.

A VM the run cannot hand over stops it with a sentence that names the VM: one the run cannot log in to, or one whose
`authorized_keys` holds the fleet's key commented out, which is taken as your no, or one where `aw-reader` was not
made (an `aw-reader` agent-warehouse did not make, say: remove or rename it). The VMs left stay listed, and
neither the pool's mark nor the record names the control VM. `aw control` run again reads the pool again: it hands
over the VMs left and any VM of the fleet's made since (by `aw deploy`, say, which the hand-over does not stop), takes
off the list a VM no longer in the pool, and names the control VM only once a last reading of the pool finds every VM
of the fleet handed over.

Then the control VM takes the fleet over. Before its last step, this computer sends it the fleet's export, which it
opens with the export's passphrase (asked again where a run again needs it): the vault's secrets go into its key
holder, and the fleet's other files into its own folder. Where the export kept is gone, or a secret or a host changed
since it was written, it is written again first, and the run names the new file. Once the record names the control VM, each VM is proved in
turn by a job on the control VM that logs in with the fleet's key alone, then takes every other key off the account
the fleet logs in as, so the fleet's key is its only way in. Your own `vm_user` account is not changed: where the fleet
logs in as `vm_user` itself (no `vm_automation_user` set, the default), no key is taken, your key and this computer's
vault stay, and the run says so. A VM whose sshd does not say which files it reads, or takes keys from a command, is
not changed either.

The run names each VM by its name beside its identity. A VM whose proof fails, or that the control VM cannot reach
(one powered off, say), keeps your key, and the run says which and why, names it under NEXT STEPS and ends with exit
2; `aw control take` runs the proofs again from the first VM left, once the control VM can reach it, and `aw status`
lists each VM left as a thing to do until then. A VM no longer in the fleet is left out. Only once every VM is
proved is this computer's copy of the fleet's vault removed, and only where it is the one the control VM imported;
its vault key goes too where nothing kept here is opened by it (the export the hand-over wrote is sealed with your
passphrase, and no `aw init --export --recipient` sealed one to this key); otherwise the key stays, and the run says
why. From then on this computer changes
the fleet only through the control VM.

### Machines of your own, and what the plan says plainly

Machines of your own ([Machines of your own](machines.md)) are handed over at the last step too, after the VMs, one
at a time. For each, the controller reads its SSH host key at the address its copy of `machines.yml` gives and this
computer compares it with the key it holds for the machine: a machine the controller cannot reach, one that shows
another key, or one whose marker names another controller or fleet is named and left as it is. Then your key adds the
controller's line to the machine's `authorized_keys` (a line you edited is found by its key and left; a copy of it
commented out is your no, and the machine is left), the controller proves a login with the fleet key (as `aw-auto`
where `machines.yml` sets `automation`, else as the machine's user), reads the marker and runs `sudo -n true`, and
only then this computer writes the marker naming the controller. A machine whose sudo asks that account a password
is never handed over, whatever the vault holds: its proof fails at every run, so give the account sudo with no
password, or opt the machine in to `automation`, first. Nor is a machine whose sshd takes keys from an
`AuthorizedKeysCommand`: no retire could prove the controller's key gone from it, so the line is taken out again and
it stays on the list until that command is out of its sshd. A key file sshd reads that the account does not own
(root's, say, under `/etc/ssh`) is never written: give it to the account. A configuration manager that rewrites
`authorized_keys` from a copy of its own puts back what that copy holds: a rewrite between the line's add and the
controller's proof fails the proof, nothing left; later, a copy without the controller's line locks the controller
out, and a copy with it puts the line back after a retire, so the retired fleet key logs in again (the retire reads
the file back once, as it takes the key out). Put the controller's line in the manager's copy once the machine is
handed over, and take it out again before `aw control --retire`. A machine whose proof fails has the line taken out again, its
file as it was, and stays on the fleet's record's list with the reason said; so does each machine not begun when you
stop the run (Ctrl-C); the run ends with status 2, and `aw control` run again at this computer, bare or with the first
run's own options (`--address` and the rest) and no other, goes on from them; a later word, `--retire`, `--replace` or
`--approve` is not this run. The controller's copy of `machines.yml` is the one the hand-over took; where you change
the file afterwards (a wrong address, port, user or `automation` fixed, or a machine added), that run again sends it
to the controller before anything else and says so, and hands nothing over where the controller refuses it, with its
reason. That holds while the list names a machine: once the hand-over is whole, a change to `machines.yml` is not sent
until a later release's adoption at a client sends it. Until the list is empty this computer keeps its vault and its
key, which reach them, and says so.

Where the fleet lists any, the plan says plainly what that leaves: they are held by their markers, which their own
root can write, so a root that writes the fleet's fields on one gets it changed with no yes, and a marker rolled back
lets a computer that never learnt of the controller in; and until each is handed over, a computer of the fleet's that
never learnt of the controller still changes it, and nothing that computer holds can tell it so. Its record is brought
up by copying the fleet's folder to it from a computer that has it, or by an `aw init` there that reads the pool's
mark, which copies the controller in. Never run `aw control` there: it refuses, before it asks anything, where the
pool's mark names a controller its record does not.

Every plan also says never to start a second copy of the controller beside one that runs, from a backup or another
control VM on Proxmox (no marker tells two copies apart, so each machine would have two drivers); a lost control VM is
rebuilt from its export once it is stopped (`aw control --rebuild`, below), whose plan says so in its own words. At a
fleet of machines alone (`aw control --on <machine>`) the plan names no Proxmox, rebuild or pool's mark: a second copy
is never started from a backup or on another machine, and it says plainly that nothing rebuilds a lost controller there
yet, since `aw init --import` does not read that fleet's export; a computer of the fleet's that never learnt of the
controller has its record brought up only by copying the fleet's folder to it from a computer that has it. And it says
that "only a person" means a person at a terminal: what is asked at a terminal (a typed name, a yes, and an approval
under `approvals_cli: typed:`) an agent with a shell and a pseudo-terminal can type too; a passkey it cannot give, and
the MCP tool never types.

A controller can run on a machine of your own, always on, in place of a control VM: `aw control --on <machine>`, where
`<machine>` is a name your `~/.ssh/config` resolves (`aw control --on ctl`, its account one with `sudo`). Its run asks
what a control VM's asks, the export's passphrase, the key holder's, the Tailscale auth key, the passkey at the link it
shows and the recovery key written down, and your `sudo` password on that machine once, and hands every machine of
`machines.yml` over to the controller; one it cannot reach, off say, stays to hand over, and `aw control --on <machine>`
run again finishes it, asking nothing. In a fleet with Proxmox hosts it signs in as each host's administrator before its
plan, as `aw control` does, makes no VM there, only each host's read-only token for the status reads, and at its last
step hands each host's pool and VMs over to the controller on your machine. It refuses, before it asks anything, a
machine whose Tailscale is already signed in or whose address no one interface holds. On that machine it changes the
controller's own accounts, folders, packages and units; Tailscale's and GitHub CLI's apt sources, each added only where
the machine has none of its own for it; sshd's settings for its two accounts alone, whose keys answer only from the
tailnet and the network you reach it on; and Tailscale, which it signs in. Your interfaces, your firewall, your apt's
upgrade settings, your other services and sshd's password settings for every other account stay as they were.

## Approvals at a control VM

Some requests wait for your passkey: deleting a VM, any credential, adding or revoking a device, a setting the
controller lists, an update or a reboot of the control VM, a change to the whole fleet with no names given, the start
of a VM that is not running (as the controller's last status read found it; one that read could not see counts as not
running), and, under the GitHub App opt-in alone, a later change to a machine's repository list or a push given
to it. Each makes one approval, which names what it does and every machine it touches; the page asks your passkey for
it, and its job starts only once the approval verifies. An agent's device asks as any device does and never gives one.
A request the asking device must send again once approved (an update, a reboot, a setting, a secret, a device's link,
an agent's change at `every_change`) does not run where the passkey that approved it was removed, or its computer
revoked, in between: ask again.

You can also refuse a request, from a computer's page and with no passkey, since a refusal only ends it and never starts
anything. The approval's page has Refuse beside Approve with passkey, and the Inbox lists the approvals that wait, each
with Review, which opens its page, and Refuse. With the page's script, Refuse asks you once more in a dialog; without
it, it refuses at once. The page then says the request is refused and that nothing ran. A refused approval ends there
and then, and its page then says no approval waits. The device that asked reads it as refused, never by whom, and its
command, a terminal's, an agent's or MCP's, stops with one line saying so and does not wait again. An approval nobody
approves or refuses ends unsigned at its expiry, five minutes after it was asked.

A secret is replaced behind your passkey too, on the page's Credentials or with `aw vault <name>` at a computer, and the
one secret the controller's key holder takes out, `anthropic_api_key`, is removed with `aw vault anthropic_api_key
--remove`, which waits for your passkey and sends the name alone; every other `--remove` is refused, nothing asked.
Credentials lists the fleet's secrets, never a value, with each host's read-only API token, which the controller's
status reads use, and GitHub's sign-in, Not set where the controller keeps none. Each says what the controller's jobs last found
of it (Working, Refused or Ended; Not checked before any job has), or else Set or Not set (Not known while the
controller's key holder is locked or does not answer), and when it was last checked. Test on a host's read-only token
starts a status read, and on GitHub's sign-in asks GitHub whether it still takes it, renewing and
changing nothing; one GitHub refuses says Refused until a sign-in, a refresh or a later Test works. GitHub's sign-in also has Sign in, beside Test where the controller keeps none or GitHub refuses it and under Details otherwise, whose
run shows the code to enter at GitHub's page. Remove on `anthropic_api_key` takes it out behind your passkey,
as `aw vault anthropic_api_key --remove` does.

The controller's `approvals_cli` setting says where a request asked at a terminal is approved: at the page, by your
passkey (the default), or, set to `typed:<device>`, at that one computer's terminal. Then every request on the list
that computer asks through its own terminal is admitted with no passkey, a destroy with the names you typed there; but
adding or revoking a device, enrolling one and changing `approvals_cli` itself still wait for the passkey, and a
request from the page, another device or an agent's device never goes through this way. [Tearing down](destroy.md)
says what each costs.

The weaker point, said plainly: your passkey's approval is checked by the same service that serves the page. A bug in
the way the page handles a request runs in the process that holds the check. The check takes from the page only the
answer your browser signed, unread, and the names you typed, and works out the rest from the approval it stored when
the request was made; the page and its check are reached only by enrolled devices, over the tailnet.

## Devices, and revoking one

Each computer, phone, agents' server and editor that reaches the control VM is a device of its own, with its own key
and, for a computer or a phone, its own passkey. At an enrolled computer, `aw control --add-device phone` (or
`computer`, `agent`, `editor`) makes a single-use link for one, behind your passkey: an agent's or an editor's key is
made at that computer, a phone opens the link itself, and a new computer, with the fleet's folder copied to it, joins
by it with `aw control --join`. The page's Controller screen lists every device with its kind (a computer, a phone, an
agent or an editor), which one is the device you are on, and when each one's newest sign-in to the page began (not
signed in once it signs out or its sign-in ends), and revokes one at your passkey's approval. Under Running now it
links each job that runs to its run's page.

On an iPhone, open the phone's link in Safari and make the passkey there; then, in Safari, Share, then Add to Home
Screen. Open the page from that icon and sign in once with the passkey, since the Home Screen app keeps its sign-in
apart from Safari's. Notifications are offered only there, in the Home Screen app, and never asked by themselves: in
that app, go to Setup, then Turn on notifications (`/setup#notifications`, which the enrolment's end links), or to the
same switch at the foot of the Inbox, and choose Turn on. Each device answers for itself: Turn on tells that device of a
run it started that ended or whose sign-in waits, of a sign-in an agent started that waits (told to every computer that
is on), and of an approval another device asked (at most one push for an asker's approvals in a minute, an approval told
to no one not counted), and Not now silences that device alone and takes its subscription out. A push names no VM, run
or approval: it opens the page it is about. A one-time link is spent by one load of its page, so it is never reloaded:
for a fresh one, run `aw control --add-device phone` again.

The Home Screen app has no address bar, so every screen is reached by the page's own navigation. On a phone, the tabs at
the foot are Fleet, Inbox, New VM and Runs, and More holds the rest (Settings, Hosts, Credentials, Controller, Setup,
All operations); on a computer, the sidebar holds them all, narrowed to a rail of icons in a narrow window. The Inbox's
badge counts what needs you, and Runs counts the jobs running that you or an agent asked for, without those the control
VM starts by itself (a status read, a renewal, an export). To find a VM, an operation or a setting by name, use Search:
on a computer press ⌘K (Ctrl-K) or `/`, type, and press Enter to go to the result chosen (↑ and ↓ choose another, Escape
closes it); on a phone tap the search icon at the top. With two Proxmox hosts or more, the sidebar's host button (on a
phone, the chip at the top of the fleet) shows one host's VMs alone, or All hosts. The sidebar's foot, or More on a
phone and in the rail, holds Show commands, which puts the command line a form stands for beside it, and the theme (Auto
follows the system's; the sign-in, unlock, enrol and approval pages follow it too), each remembered on this device for a
year; it says how long this sign-in has left (twelve hours from it, in amber under the last 15 minutes), and holds Sign
out.

The screens, in the navigation's order. The fleet puts what needs you first, by the number the Inbox has, three things
at most (one on a phone) and a link to the Inbox for all of them, then a table of each host's VMs (a card each on a
phone) with their state and their CPU and memory as the last status read found them, and each host's room; Refresh asks
for a read now and draws the fleet again when it ends. A VM's ⋯ menu signs it in to Claude, GitHub or Tailscale,
configures it again, restarts Remote Control, dry-runs its deploy, starts it where it is stopped (after your passkey's
approval), copies its `aw code` line, or deletes it. A VM's page, opened from its name, lists its next steps each with
its button (or Copy where the page cannot run it), its sign-ins with a button each, how to open it (in the Claude app
while Remote Control runs, else why not, and its `aw code` line), its CPU, memory and disk as the last read found them,
its five newest runs, and About: its host, VM ID, when it was made, its size and its repositories. On a phone, Overview,
Runs and About jump to each part, and a bar at the foot holds the first step's button and the ⋯ menu. Its Delete asks
you to type the VM's name in a dialog (a whole-screen sheet on a phone) and then goes to your passkey's approval;
without the page's script it opens the delete screen, which asks the same. The Inbox (`/inbox`) holds what waits for
you: Approvals, each with Review, which opens its page, and Refuse; Waiting for you, the Claude sign-ins waiting for
their code, each with Open to the sign-in's run; To do, the problems and to-dos of the last status read and what it could
not read where a command mends that, each with the button that fixes it or its line to copy; and Setup, the setup tasks left; then this device's notifications switch. Its
badge leaves the setup tasks out, and is checked again every 30 seconds while the page is shown. New VM is the form
above, which shows the `aw deploy` line it asks for. Runs shows All, Running, Failed or Mine (those this device
started), out of the newest 200 runs, each row with its machines, host, device and age; on a computer a run you choose
opens beside the list. A run that made a VM ends with its Ready card: the `aw code` line to copy and a link to the VM's
page. Under Manage, Settings finds a setting by name or shows those changed and edits one at a time, Hosts shows each
host's room, storage and template, Credentials is said under [Approvals](#approvals-at-a-control-vm), and the Controller
and Setup screens are said above. All operations (`/operations`) lists each operation you may run from the page, with
its form (a configure is `deploy` there, `/operations/deploy`), and each one the page leaves to a computer as the line
to run there.

A revoke closes the device's connections to the control VM and ends its page sessions at once, and refuses every
request it left waiting for an approval, and every approval its passkey gave that has not run yet: none of them runs.
Its next login over SSH fails once the control VM has written again the key file `sshd` reads: the key is not looked
up at each login. Where that write fails, the revoke says so and holds all the same, and the key's line stays until
the next write succeeds. An editor's forwards through the jump end with that write too. A device's key on the machines
themselves is another matter: taking a lost computer's key off each machine by a job is not built yet.

## The machine slot's way out

Where the control VM keeps a machine slot, its key holder opens its store at a start with no person, through a
credential systemd sealed to that VM (its TPM, where it has one). The slot asks for the control VM's own image,
Ubuntu 24.04 with systemd 255: on the TPM, the key holder's unit lets systemd open the TPM device for that credential alone, so the key
holder starts again after an update and after a reboot. A credential that no longer opens (the VM's TPM state lost, a
disk moved to another VM) fails the key holder's start, five times and then systemd's start limit, which the controller's
page says on its fleet screen (`aw status` at this computer does not show it). The way out: as root on the control VM, take the machine slot out (`remove` in
`lib/claude_vm/control/keys/slots.py`, run by the installed release's own Python): it takes the unit's drop-in out and
then stops where the key holder does not answer. Then `systemctl reset-failed aw-keys.service aw-keys.socket
aw-keys-agent.socket` and `systemctl start aw-keys.socket aw-keys-agent.socket`, run `remove` again, and unlock the
store with the passphrase (`aw control unlock`), as on a control VM with no machine slot.

A backup of the control VM (Proxmox's `vzdump`) leaves its disk out, which holds the store, but always holds its TPM's
state, since Proxmox cannot leave that out. The machine slot needs the disk's host secret as
well as the TPM, so that state alone opens nothing.

## The recovery key

The recovery key opens a save of a VM's Claude Code sessions without this computer. It is shown once, during the
hand-over, and kept nowhere: write it down and keep it apart from this computer. A run of `aw control` that makes this
computer's key to the saves again shows a new one, and the control VM keeps it beside the ones before. The
controller's page lists the recovery keys kept, each by its fingerprint, and removes one at your passkey's approval:
[Tearing down](destroy.md) says what that changes for the saves.

## The scheduled export

Once a day the control VM writes an export of itself, and once more as soon as it is handed the fleet: its service's
store, checked first, with the audit trail's last row, and its key holder's store as it lies sealed, never the machine
slot, and never GitHub's sign-in, which a control VM made again asks for afresh. The file is in the format
`aw init --export` writes, sealed to this computer's key to the saves and to the recovery key, so either opens it; the
control VM writes nothing of it in the clear. It waits on the control VM, the newest seven kept, until `aw control sync`
collects it here. Name a folder for it first, in this computer's own `.aw/client.yml`, which no other device reads:

```yaml
control_export_dir: ~/agent-warehouse-exports
```

Each export lands there as a file of its own, `export-<time>-<save>.age`, never over another. The folder may not be in
the fleet's folder or in a git work tree. The first export, made as `aw control` keeps the recovery key, comes before
the hand-over's end and carries no record of the fleet naming the control VM, so a take-over refuses it: the control
VM makes the next at once when it is handed the fleet, and `aw control sync` says when the newest export it collects is
the earlier one, and when the next is due. Copy the files somewhere apart from this computer, as you keep the recovery
key: with the recovery key alone, an export outlives this computer. `aw init --import` refuses a control VM's export by
name; making a control VM again from one is not built yet. An export that finds the audit trail changed outside the
service still writes it, and the attention list says the last row it breaks at once, until you dismiss it; a row changed
after that one is said again. Past 512 MiB of the service's store no export is written: the attention list says the
store's size from half that.

The control VM keeps a year of the audit trail in its store; older rows are folded away each day, and from then on
the control VM's journal is their only copy. The journal keeps by size, not by age, and is not yet sized to keep a
year of them beside every job's output: where a full trail matters to you, check that the journal's oldest audit
entry is no later than the fold health names, and keep your own copy of the journal before it is.

## Updating the control VM

`aw control --update <version>` updates the control VM to that release, and `aw control --reboot` reboots it, each
once it is approved (by your passkey, or at the typed computer's terminal). The updater takes only a release whose tag a key of the signers file signed, and waits
until no job runs: a job asked during the switch itself is refused as a busy controller, for the switch alone. It
keeps two releases, the one that runs and the one before it, never more, so going back is to that one alone, with
`aw control --update` and its version. Two things a step back does not undo:

- Where the newer release moved the service's store to a newer format, going back puts back the copy of the store the
  newer release made before it migrated. Every row written since is lost, the audit trail's rows among them.
- The signers file is not stepped back: a key the newer release retired stays retired.

What systemd shows of a job's unit names the release installed now, which is not always the one the job runs: the
job's process's command line names that one. A job's record does not name its release yet.

## The control VM's size

`aw control` makes the control VM with 2 cores, 4 GiB of memory and a 16 GiB disk at least. It runs at most twenty
deploy jobs at once, the twenty-first refused until one ends, and its jobs together are held to 3 GiB of memory: a
job that passes that bound is ended inside it. Nothing yet keeps the kernel's own out-of-memory killer off the service
or the key holder when the whole VM runs short, as it could with the key holder unsealing while twenty jobs run. That,
and the size measured under twenty whole deploys with the key holder unsealed meanwhile, are not written yet.

## Locked out, and the ways back

| What happened | What it costs | The way back |
|---|---|---|
| The phone that holds a passkey is lost | Nobody approves at the page from it | The second passkey, this computer's, which the making of the control VM required; failing both, the administrator's console on the control VM |
| The passphrase is forgotten | The key holder's store opens nowhere, the export's copy included; the machines and their Claude logins are untouched | Make the fleet's secrets again: new tokens, the GitHub App and the Tailscale client again, a new fleet key on each VM |
| The control VM hangs | The page and every command asked of it are gone; the fleet's token cannot restart a VM outside the pool | The administrator restarts it in Proxmox. Keep the scheduled exports collected here for the day it cannot be: never make a second control VM beside one that runs |
| The control VM is lost or broken for good | The controller answers nothing; the machines run on | Stop it, remove its device from the tailnet, then, at the computer that made the controller, `aw control --rebuild <export>`, with the export `aw control sync` collected and the store's passphrase: refused while the old one still answers or its VM runs, and the old VM is set not to start at boot (remove it yourself); a fleet of several hosts is rebuilt whole, each host's administrator signed in to and its pool's mark named, the old VM looked for on its own host; where it is on a host the rebuild does not reach, it is not checked, and the plan asks you to keep it down there: delete it, or never start it again. A host that does not answer, lost for good, is left behind once you type its name at the question: nothing is made or named there; once the controller answers, take it out of the fleet there. A host added since the controller was handed the fleet needs its token in the vault, or the rebuild is refused before anything is asked; one whose API or certificate changed under its name refuses the rebuild until it has the ones it had. Every device then comes back as it was at the export and is answered for its review alone: at the page revoke each device you revoked since and remove each passkey you removed (the computer that rebuilt it cannot be revoked until the review ends), then run `aw control reviewed` at that computer, and sign in to GitHub at the page again. No export carries your adopted machines' host keys, so the rebuilt controller reaches none of them until each is proved again: `aw control reviewed`, once it has ended the review, goes on to prove each machine that computer's `machines.yml` lists, its key line and marker as they are; one it cannot reach is named, and `aw control` run again goes on from it (run before the review, `aw control` changes nothing and names `aw control reviewed`). A machine only the export's `machines.yml` lists, adopted at another computer, is named by the rebuild: copy its entry into that computer's `machines.yml` before you end the review, or that run drops it from the controller's copy; the review's end proves it where that computer holds its host key, else names it, and `aw deploy <name>` at a terminal files its key before `aw control` run again proves it. The fleet the controller held comes back from the export too, not from this computer: its list of machines, the VMs it took and its hosts' keys as they were when the export was taken, and each VM's host key it had filed, so its status reads inside the VMs and its jobs there run as before; a host added since the hand-over goes with this computer's files of it, and one whose files this computer cannot read is left behind and said; the next `aw control` sends this computer's `machines.yml` where it differs from the export's; an export taken before the controller was handed the fleet is refused. On every other computer of the fleet, copy that computer's `state/controller/known_hosts` over its own, and its agents', for the new host key. Until the rebuild has joined the tailnet, this computer still reaches for the old controller's name and host key, so a rebuild stopped before that leaves a controller this computer does not reach, as every command then says: run the same `aw control --rebuild <export>` again, which goes on from where it stopped |
| The control VM is dead, and no new one is wanted | The controller answers nothing, so `aw control --retire` cannot hand the fleet back; whatever it changed since its last export is lost, with its devices, passkeys, approvals, audit trail and jobs' history | At the computer that made the controller, `aw init --import <export> --take-over`, with the last export `aw control sync` collected and the store's passphrase (so name `control_export_dir` and run `aw control sync` while the controller still answers, after the export the control VM makes once it is handed the fleet: the export `aw control` wrote before its hand-over is the fleet's own, sealed with its own passphrase, and the control VM's first export, made before the hand-over's end, carries no record of the fleet naming it; the take-over refuses both, saying so, and `aw control sync` says when the newest export it collects is that first one): refused while the controller answers, or where whether it does is not known. It shows each host's address and pinned certificate and where the control VM is, and asks you to type the control VM's ID: type it only where the control VM is dead, or its machine's owner stopped it for good, and never start it again. It then asks you to sign in to each host as its administrator, in turn; a host that does not answer, gone for good, is left behind once you type its name: nothing is asked of it again, its pool's mark and token stay as they are, and you take it out of the fleet with `aw host <name> --remove`. Where the control VM is on a host it reaches, the take-over is refused while that VM runs and sets it not to start at boot; on any other host, the ID you type is the only check, so stop it there first. It then fills the vault from the export, writes the record with no control VM, rewrites every pool's mark and makes each host's token again; at each host it names the VMs it puts your key on through Proxmox, and you type their names, each that runs restarting once. Where a VM is not keyed, it names that host's own `aw init --rekey <names> --host <host>`; run the take-over again to go on from where it stopped. Once each VM has booted, `aw control --retire` takes the dead controller's key out, deletes it where it is a control VM and makes this computer standalone. In a fleet of machines alone, with no Proxmox host, it signs in to no host and changes no pool's mark or token: where the controller runs on a machine of yours, only the ID you type says it is down, so stop it there for good first; it fills the vault, judges each adopted machine by its marker and writes the record, and `aw control --retire` then takes the dead controller's key out of each machine on its list, deletes its tailnet device, says what is left on its machine and makes this computer standalone, never asking again whether the controller is gone; where this computer keeps no record of the controller's machine, or that record no ID of its node, it deletes no device and says what to remove yourself |
| A control VM not made by `aw control` answers at its address with another host key | `aw control` stops before it reaches the VM, and nothing is changed | Where you made it again yourself, remove that address's line alone from `state/controller/known_hosts`, as the refusal names it (`ssh-keygen -R <address> -f <that file>`), and run `aw control` again. Never remove the file: its other lines are how this computer reaches the controller, and every later command is refused without it. A control VM that `aw control` clones again itself is pinned afresh |
| The control VM's name changes | Every passkey dies with the name | Free the old name in the tailnet before a control VM takes it again; else enrol each passkey again |

You can be locked out of the page; while the Proxmox administrator's login exists, outside the product, you are
never locked out of the fleet.

## Leaving a control VM

`aw control --retire` gives the fleet back to this computer and removes the control VM, in one command. Run it at
the computer that made the control VM, or the one that rebuilt it with `aw control --rebuild` (in "Locked out, and the
ways back" above), which keeps that computer for the retire's hand-back. It first signs in as each host's administrator to list the
fleet's VMs, then says its plan: what comes to this computer, each VM whose keys it gives back, what is lost with the
control VM (its devices, passkeys, approvals, audit trail and jobs' history) and what is deleted. Then it asks you to
type the fleet's ID; anything else stops it there, with nothing changed: the hosts were only read. The hand-back
waits for a person's approval at the controller's page, or at this terminal where `approvals_cli` names this computer.
The plan, each step's report and the error that stops a run are printed at the terminal as it goes, and kept in its
log. A fleet with Proxmox hosts needs your keys in `vm_ssh_public_keys`, in the fleet's `settings.yml` or the
controller's own (`aw settings vm_ssh_public_keys --value <value>` sets it there, through its approval), or the retire
is refused before anything is asked; a fleet of machines alone needs none.
Keep apart from this computer, with the recovery key, the export `aw control` wrote before its hand-over and the
scheduled exports `aw control sync` collects, until the retire has run.

It goes in this order, each step kept as done, so that a retire stopped anywhere goes on from there when you run it
again (it then says what is left, and asks for the fleet's ID again):

1. The control VM hands the fleet back: an export sealed to this computer's key to its saves, holding the fleet's
   secrets and the host key of every VM it made. Its secrets become the fleet's vault's: one the control VM took out
   (such as the Anthropic API key, which its setup removes) is taken out here too, and named. The vault, and its key,
   are made where there are none; a vault whose key is not found stops the retire, which names where it looks. Each
   VM's host key is filed in `~/.ssh/agent-warehouse.known_hosts` where none is filed. A key that differs from the one
   this computer pins for that VM, in that file or in the vault, of any type, stops the retire with nothing written,
   naming every VM whose key differs: a changed key is yours to look into, and this computer keeps the key it pins: a
   VM's host key is never replaced. Run the retire again, and it goes on with the control VM's keys for those VMs left
   aside, and says so. A VM whose key did change is made again, under a new identity.
2. Each VM is given your keys back, and this computer proves it logs in to each with them, so that a VM the control
   VM made after the hand-over is proved too; one it cannot log in to stops the retire before anything changes.
3. The control VM is held and its jobs drained; then the fleet's record, and every host's pool mark, say the fleet
   has no control VM.
4. The control VM's key is taken out of every VM, and with it each key whose every line there has no options and a
   comment naming this fleet and the control VM, found by the record's IDs. A key that also has a line of another
   form, which may be yours, keeps all its lines, said with where they are. The control VM's read account on each VM,
   `aw-reader`, is removed whole with its sudo rule and its key line. One that agent-warehouse did not make is left,
   and its VM stays on the list until you remove or rename that account there (or take the control VM's line out of
   its keys and `/etc/sudoers.d/90-aw-reader` out by hand). The GitHub login the control VM gave a VM's gh is taken
   out too, with its marker, and nothing is signed out on GitHub or revoked: `aw login <vm> --only github` signs that
   VM in again. The hop key's line on a host is not among them: its writer takes it out. A VM that is not
   reached, or whose read account or GitHub login is not removed, stays on the retire's list, said, until a run again
   goes on, and nothing below runs before the list is empty.
5. As each host's administrator, the same one `aw control` signs in as, asked once for the run and again only where a
   login runs out: the token the fleet runs on is made again, its new secret sealed in this computer's vault, and the
   status reads' token deleted, so that nothing the control VM held opens anything.
6. The control VM is deleted at its host, its protection turned off and stopped first, and its device deleted from
   your tailnet through Tailscale's API; where this computer kept no ID of the device, it is named for you to delete in
   your tailnet's admin console.
7. This computer forgets the control VM: its folder of the controller's address, keys and record goes. If you
   registered the agents' server with an agent device, `aw mcp` registers it again without one.

A fleet of machines alone, whose controller runs on a machine of yours (`aw control --on <machine>`), retires the same
way with no host to sign in to: its plan names each machine whose key goes, and says that no pool's mark or host's
token changes and nothing of the controller's machine is deleted. The machines take steps 3 and 4 as the VMs do, the
marker of each set to none; at step 6 the controller's device is deleted from your tailnet, and the retire names what
`aw control --on <machine>` left there: the controller's accounts, folders, units and packages, the key holder's store,
which holds the fleet's secrets sealed, the expired `aw-bootstrap` account, the apt sources it added, sshd's settings
for its own two accounts, and Tailscale. No `aw` run removes them: reinstall that machine's system to be rid of them.
A fleet with Proxmox hosts whose controller runs on a machine of yours is retired the same way at step 6. Since nothing
deletes the controller there, a retire whose telling it fails stops before step 5, and run again tells it first; so
does any retire of a fleet of machines alone, even from a computer that only joined its controller. If it can never be
told (its machine is gone, or this computer's device was revoked), type the controller's ID when the retire asks, as
your word that it is gone or stopped for good: the retire then goes on, and says that it was not told, so keep it
stopped until that machine's system is reinstalled.

A controller that is dead before the retire begins cannot hand the fleet back at step 1, so the retire stops there with
nothing changed, and names the way back: take the fleet over from the last export `aw control sync` collected, with
`aw init --import <export> --take-over` (in "Locked out, and the ways back" above), then run `aw control --retire`,
which goes on from the record the take-over wrote. Collect that export while the controller still answers.

Until the fleet's record says it has no control VM (step 3), `aw control --retire --give-up` gives the retire up: the
controller's hold is lifted, and it runs as before. Once the hand-back has released the controller's store to this
computer, the give-up holds it instead for a re-key, starting no job but an export: run `aw control rekey`, which reads
the controller's passphrase hidden, and approve the re-key at the page; the retire is then given up. A controller
rebuilt from an export after the release holds a new store key already, so its rebuilding computer's give-up alone
lifts the hold. Where the computer that holds the controller cannot go on (lost, or revoked),
`aw control --lift <computer>`, or Lift the hold on the page's Controller screen, lifts it at a person's approval,
without that computer's word; it is refused while a re-key is owed, and the page offers it only while it can be asked.
