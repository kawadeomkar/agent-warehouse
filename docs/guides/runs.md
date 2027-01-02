# During a run

## What `aw deploy` shows

At a terminal, `aw deploy` draws the run in a few lines at the bottom of the screen, redrawn in place: a row for each
stage, and under the stage under way its steps and what each VM is doing now.

```
agent-warehouse  deploy alpha beta gamma · started 09:30

 ✓ template                                                                                   0.7 s
 ✓ provision     alpha ✓ · beta ✓ · gamma ✓                                                    58 s
 ⠴ configure     alpha ⠴ · beta ○ · gamma ⠴                                                    0:20
     ✓ reach              alpha ✓ · beta ○ · gamma ✓                                          4.2 s
     ⠴ system layer       alpha ⠴ · beta ○ · gamma ⠴                                           0:18
         ⠴ Install baseline packages                                         alpha  0:17
         ⠴ Refresh apt cache                                                 gamma  0:14
     ○ Claude Code
     ○ Claude Code's settings
     ○ Remote Control
     ○ GitHub's sign-in
     ○ checkouts
     ○ Tailscale's package
     ○ Tailscale
     ○ home
     ○ SSH alias
 ○ sign in
 ○ editor

⠴ 1:18 · stage 3 of 5 · .logs/20261025-093000-deploy.log
```

- **Stages**: deploy's five - template, provision, configure, sign in and editor - each with its mark and its time,
  and a sixth, the golden template, last, where `proxmox_template_golden` is on. With more than one VM, a stage of
  each VM's work says where each VM is (`alpha ✓ · beta ⠴ · gamma ○`), or how many have finished where they do not
  fit. A stage that has steps draws them under it while it runs, each VM's mark on each: provision's (the clone, its
  settings, the disk, the start, the address, the host key), configure's (from reaching the VM through the system
  layer, Claude Code, the checkouts and Tailscale to its SSH alias), the sign-ins (Claude, GitHub, Tailscale) and the
  editor's (finding the VM, reaching it, the sessions, the folder, the window). A step the run will not run is never
  drawn as one to come: one its options leave out (configure's start without `--start`, the key without
  `--remove-key`, the parts `--tags` leaves out) is not drawn at all, and one a VM does not need (the clone of a VM
  there already, the start of a running one) is drawn `–` once the run knows, and left out of the summary.
  `--only provision` or `--only configure` runs one stage, drawn as its steps.
- **The work under way**: each VM's latest line of work under the stage or step it is in - a task of the system layer,
  a step of a sign-in - with the time since it began. A VM that waits for another run (the template being built, the
  next free VM ID) says so there, with what it waits for.
- **Above it, for good**: what the run reports, whole, under the VM it is about - each VM's address, a page to
  approve, a warning, a failure with where it happened, why, and where the log has the rest - and each time it starts
  to wait for you, what it waits for, whole, with the page on a line of its own (GitHub's sign-in says its code there
  too). The region's line for the wait says what to do in a few words, GitHub's code among them, the VM and the
  clock.
- **The footer**: the run's clock, the stage it is at, `waiting for you` while it waits for you, `stopping` once you
  stopped it, and the run's log.
- **The tab's title** says where the run is (`deploy alpha · waiting for you`, and at the end done, failed, stopped or
  declined). The terminal's bell rings when the run starts to wait for you and when it ends.

When the run ends, the region gives way to a summary. Its first line says how the run ended: `done in 2 min 26 s`,
done with the VMs that failed named, `failed` and where, or stopped and where. Then each stage's time, with its steps'
times and your own time in them; what each VM's reports said, a line each, the whole of them being above; and the
totals and the log. NEXT STEPS follows it.

```
agent-warehouse  deploy alpha · done in 2 min 26 s · 09:32

STAGES          TIME
 ✓ template    0.7 s
 ✓ provision    56 s    clone 18 s · settings 0.4 s · resize 0.6 s · start 2.1 s · address 31 s
                        host key 4.2 s
 ✓ configure    1:10    reach 1.2 s · system layer 40 s · Claude Code 12 s
                        Claude Code's settings 0.8 s · Remote Control 1.5 s · GitHub's sign-in 0.5 s
                        checkouts 4.0 s · Tailscale's package 6.0 s · Tailscale 3.0 s · home 0.4 s
                        SSH alias 0.2 s
 ✓ sign in      13 s    Claude 13 s
 ✓ editor      5.0 s    find the VM 1.0 s · reach it 3.0 s

ALPHA
 alpha is up at 192.0.2.61
 Claude Code 2.1.308
 signed in as you@example.com

THIS MACHINE
 Opening the editor

1 machine · 0 failed · log .logs/20261025-093000-deploy.log
```

The other runs that change a VM are drawn the same way, from the stages each is made of: `aw login`, the sign-ins alone;
`aw code`, the editor's steps; `aw destroy`, its check and each VM's deletion; and `aw init`. `aw install` declares no
stages and draws nothing live. Without a terminal - output piped into a file, CI - a run prints what it reports, a line
as each step and stage ends (`✓ configure / system layer` and its time), a line as each wait begins, and the summary.
With any `-v` it draws nothing and prints each thing the run does as a line of its own, the system layer saying more on
each VM the more `v`s there are (up to `-vvvvv`), and NEXT STEPS at the end.

## What a run asks of you

A run asks you something only at its own terminal, one question at a time, and the drawing steps aside while you
answer: a choice is a menu picked with the arrow keys, which opens on the answer that changes nothing, so Enter or
Esc there leaves things as they are - but for two, which open on yes: `aw init`'s "Use ...?" where the host lists
one node, storage or bridge alone, and GitHub's sign-in where Claude's just signed in and `github_login_auto_start`
is off. A code you paste is not echoed. What a run may ask:

- **Claude's code**, where the sign-in page cannot hand the sign-in back to the VM by itself: the run says the page,
  and you paste the code it shows.
- **Whether to sign a VM in now**, to GitHub or Tailscale, where `github_login_auto_start` or
  `tailscale_login_auto_start` is false.
- **The deletion**, `aw destroy`'s `CONFIRM DELETION` block ([Destroying VMs](destroy.md)).
- **What a first deploy needs**, `aw init`'s questions, each in a `USER INPUT REQUIRED` block.

A page to approve in your browser - Claude's, GitHub's device code, Tailscale's - opens by itself, and while the run
waits for it the stage's row says what it waits for and since when, the footer says `waiting for you`, and the bell
rings:

```
 ⏸ sign in      Approve the sign-in in your browser · alpha · 0:28
     ⏸ Claude                                                                                  0:30
```

A run with no terminal - started with `--detach`, piped from `/dev/null`, or by an agent - asks nothing: it takes
each question's safe answer, says on standard error that it did not ask and what it took, and names in NEXT STEPS the
command that does what was left. It opens no page either, unless it is given `--attended 1` before the verb (someone
is at this computer's screen, as the agents' server says for an interactive Claude Code session): then the pages open
and the sign-ins run, and only the asking stays off.

At the end, after the summary, NEXT STEPS lists what is still left to do on each VM - a sign-in you skipped or that
failed, a VM the run could not reach, a VM left stopped - each with the command that does it, whole on one line to
copy however your terminal wraps it, and only what the run did not settle. Nothing is printed when nothing is left.

```
################################################################################
##  NEXT STEPS
################################################################################
aw login alpha --only github
```

With a control VM, `aw login <name>` signs each VM in to Claude through the controller, one after another: it prints the
sign-in page and carries on by itself once your browser comes back to this computer, where the run is not itself over
SSH; while it waits you can paste the code the page shows instead, or press Enter for the paste's prompt, and where the
browser cannot come back it asks for the code at once, and NEXT STEPS lists the VMs left signed out as above. Each VM's
Tailscale sign-in follows, where Tailscale is on: its page opens in your browser here, and each Enter asks the
controller once whether it is signed in (`--only tailscale` asks it alone). Then the controller's GitHub token is given
to the VMs named, each said; where the controller keeps no GitHub login yet, `--only github` signs it in first, its code
and GitHub's page shown here, and otherwise it is left under NEXT STEPS. `aw login --only github` with no name signs
the controller alone in the same way, and where GitHub still takes its login says so and starts nothing; while an
earlier sign-in waits with its terminal closed, it names that run, whose `aw logs <id> --follow` shows the code. Enter alone at Claude's code cancels that VM's
sign-in and goes on to the next, and Ctrl-C, there or while it waits on the controller, lets what the controller is
doing for that VM end, cancels its sign-in and stops the run; Ctrl-C again while it cancels stops the run at once, the
cancel going on there. A sign-in that could not be cancelled is said so, and ends by itself at its deadline. It asks
each VM named, even one signed in already: Enter alone keeps that VM's login.

## Stopping a run

Ctrl-C stops a run: it says it is stopping, lets what it started end for up to 30 seconds, and ends `cancelled`, with
exit status 130; a step under way on a VM may still finish there. A second Ctrl-C ends it at once, with everything it
started. Closing the terminal, or a kill, ends it at once, and its record says `cancelled`, with the signal as why.
A run killed outright (`kill -9`) leaves no end in its record, and reads `lost`.

From another terminal, `aw cancel` stops a run by its job's ID, as Ctrl-C at its own terminal would, and says how it
ended:

```bash
aw cancel                      # the one run under way, whoever started it
aw cancel 3f9a0c1e7b2d4a58     # one run, by its job's ID
```

With no ID it stops the one run under way, naming its command and what started it - a terminal, `--detach` or an
agent - since it may not be yours; with several under way it lists each with the line that stops it. A second
`aw cancel` is a second Ctrl-C. A run that has ended is said so, and nothing is changed.

## A run is a job

Every run that changes something is a job, with an ID of sixteen hex digits and a folder of its own: `job.json`, its
record, and its text log. The record holds the command, what started it, the host and the VMs it names, the locks it
holds, what it waits for, NEXT STEPS, each VM's outcome and the stage it reached, and at the end how it ended
(`succeeded`, `failed`, `cancelled`, or `declined` where your answer ended it) and why. A job's state is read from its
record and from whether its run still holds the job's own lock: `running`, `cancelling`, how it ended, or `lost`, a
run that ended without saying how - killed outright, or the computer turned off - whose VMs may have been changed after
its log's last line.

The jobs are kept in the state folder: `.aw/state/jobs/` in a checkout, `~/.local/state/agent-warehouse/jobs/` for the
installed program. `aw logs` lists them, newest first:

```
JOB               STATE      STARTED              LENGTH  COMMAND             LOG
3f9a0c1e7b2d4a58  running    2026-10-25 09:41:07  2m13s   aw deploy beta      /home/you/agent-warehouse/.logs/20261025-094107-deploy.log
8d21e0b4c97a3f65  succeeded  2026-10-25 09:30:00  2m21s   aw deploy alpha     /home/you/agent-warehouse/.logs/20261025-093000-deploy.log
```

```bash
aw logs                               # every job, newest first
aw logs 3f9a0c1e7b2d4a58              # one job's log
aw logs 3f9a0c1e7b2d4a58 --follow     # its log, then each line it adds until it ends, then its outcome
aw logs 3f9a0c1e7b2d4a58 --save       # where its log is kept on this computer
```

`--follow` reads the log as it grows, from any terminal, and at the end says the job's outcome and each VM's, by name;
Ctrl-C ends the following, never the run.

## Run logs

Every job writes a plain-text log as it goes, one line for each thing the run does or says, each with its time, so a
run can be read back after the terminal has scrolled away or the window is gone, or followed from elsewhere. Its first
line names the job and its command:

```
2026-10-25 09:41:07 aw: job 3f9a0c1e7b2d4a58: aw deploy beta
2026-10-25 09:41:07 stage: template
2026-10-25 09:41:08 stage: template · outcome=done
2026-10-25 09:41:08 stage beta: provision
2026-10-25 09:42:09 report beta: beta is up at 192.0.2.52
```

In a checkout the logs are in `.logs/`; for the installed program, in the state folder's `logs/`
(`~/.local/state/agent-warehouse/logs/`). A run the agents' server starts names the fleet's folder itself, so its log
goes to the state folder's `logs/` even in a checkout (`.aw/state/logs/`), beside its job. Each is named after when the
run started, its verb, and the part it was narrowed to: `20261025-094107-deploy.log`,
`20261025-094510-deploy-configure.log`. A log is made readable only by you, in a folder only you can enter, and is never
written through a link. It names the Proxmox host and every VM by address, never a secret: in a checkout `.logs/` is
git-ignored, and refused by the tracked-file guard even with `git add -f`.

When a run starts, logs and job folders older than 14 days are deleted (`LOG_RETENTION_DAYS=<days>` keeps them for
another number of days), never a job whose run still holds its lock. `LOG_DIR`, exported or before `aw`, moves the
logs for a run: `LOG_DIR=/some/where aw deploy alpha`. `LOG_DIR=` keeps no log for a run at a terminal, and for a
detached run keeps it in the job's own folder, since nobody could follow it otherwise. A `LOG_DIR` that is a link, or
lies inside another fleet's folders, is refused with a sentence that says why, and the run goes on with no log. In a
checkout, `just clean logs` deletes the logs in `.logs/`, and not those in `.aw/state/logs/`, which the prune alone
removes.

## A run in the background

`--detach` starts a run in a session of its own: `aw deploy`, `aw login`, `aw code`, `aw destroy`, `aw init` and
`aw install` take it. The run is checked and refused at once where it would be refused at a terminal; then, once it is
under way and holds its locks, the command prints its job's ID and the two lines that follow it and stop it, and
returns:

```bash
aw deploy alpha --detach
# 3f9a0c1e7b2d4a58
# aw logs 3f9a0c1e7b2d4a58 --follow
# aw cancel 3f9a0c1e7b2d4a58
```

The run goes on after the terminal, the SSH session or the agent that started it has gone, writing its log as it goes.
It has no terminal, so it asks nothing, and opens pages only with `--attended 1` (above). It stops on its own at its
limit, counted while the computer is awake, and its record then says it failed at its limit: for `aw deploy`, `aw login`
and `aw destroy`, the setting `run_detached_limit`, in minutes, 120 unless it says otherwise (0 for none); for
`aw code`, `aw init` and `aw install`, which take no limit from the setting, always 120 minutes. On Linux, where logind
ends a session's processes when the session ends, the command says so: the run then ends when you log out or that SSH
session closes.

## The locks

A run that changes a VM holds that VM's lock while it runs, so runs on different VMs go side by side - two deploys of
different VMs in two terminals, or an agent's beside yours - and one VM is changed by one run at a time. The lock is
the VM's by its host and its name, which exist before the VM does, so a deploy that makes `alpha` and a run that
configures it are kept apart from the start. Nothing waits for a lock: a second run on a VM another run is changing is
refused at once, before it does anything, naming the run that holds it and the line that stops it:

```
error: alpha on pve is held by job 3f9a0c1e7b2d4a58, `aw deploy alpha`, started Sun Oct 25 17:41:07 2026 UTC: `aw cancel 3f9a0c1e7b2d4a58` stops it
```

A run with no VM to lock holds the whole fleet - `aw deploy --only template`, or `--only configure` or
`--only ssh-config` naming no VM - and so do `aw init`, `aw install`, a switch or a removal of `aw host`, and
`aw vault --rotate`: each is refused while any run that changes something is under way, and while it runs every
such run is refused. A bare `aw deploy`, `aw destroy` or `aw code` names the default VM, `vm_default_name`, and
locks that VM alone. `aw deploy --check`, a bare `aw login`
(the report of who is signed in), `aw status`, `aw settings` and `aw logs` change no VM and hold no lock. Where two
runs need the same short step - the next free VM ID, a template being built or cloned - the second waits for the
first and says so on its row. The locks are the kernel's: they go with the run's process however it ends, so there is
never a lock left to clear.

### One run at a time

The stricter choice is one run that changes something at a time, whatever it names, as one lock for the whole fleet:

```bash
aw settings run_lock --value fleet     # kept for this computer; machine puts each VM's lock back
```

A second run is then refused while one runs, naming it and the line that stops it, as above.

## Options every run takes

`deploy`, `code`, `login`, `destroy` and `init` each take `-v`, `--set` and `--detach`; `aw install` takes `--detach`
alone.

- **`-v`**, up to `-vvvvv`, says more of what the system layer does on each machine, and shows the run as a stream of
  lines in place of the drawing (above).
- **`--set <name>=<value>`** gives one setting a value for this run alone, held to its type as
  `aw settings <name> --value` holds it, once for each setting and never a secret; `aw status` takes it too. The run's
  record keeps the value. A deploy is the exception for the
  [switch-off list](agents.md#a-vm-with-nothing-of-yours-on-it): a person's deploy keeps one of it given `false` on the
  VM for its later runs, and given `true` turns it back on, and with no control VM keeps `vpn=none` on a VM it creates
  until given `vpn=tailscale`; an agent's gives only those off, kept only on a VM an agent made, and `vpn=none` only
  for a VM it creates.
- **`run_forks`**, a setting kept for this computer, is how many VMs one run reaches at once - cloned, booted and
  configured side by side - 20 unless it says otherwise. The VMs begin in the order given, each as soon as another
  ends, and one VM's failure ends no other's: `aw deploy alpha beta gamma --set run_forks=1` takes them one at a time.

## See also

- Settings: [Commands](../reference/commands.md) for `aw logs`, `aw cancel` and each verb's options, and
  [Settings](../reference/settings.md#common) for `run_lock`, `run_forks`, `run_detached_limit` and the sign-ins a
  run starts
- How it works: a job, its record and text log, the locks, a detached run and the drawing in
  [§16.8](../architecture/engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run), and the
  run logs in [the security model](../architecture/security-model.md#run-logs)
