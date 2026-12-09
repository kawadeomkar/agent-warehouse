---
paths:
  - "lib/claude_vm/engine/**"
  - "lib/claude_vm/runs/**"
  - "lib/claude_vm/ssh/**"
  - "lib/claude_vm/schema/**"
  - "lib/claude_vm/cli/**"
  - "lib/claude_vm/tui/**"
  - "lib/claude_vm/route.py"
  - "/aw"
  - "tools/aw"
  - "tests/unit/test_aw_{cli,schema,job,children,lock,live,logs,run_view,ask,routes,ssh,hostkeys,report,deploy}*.py"
---

The new engine's own rules that bind every workflow: the `deploy` chain, a run, its locks and its record, every
`ssh` and route, the command line's checks, NEXT STEPS and the live view. `CLAUDE.md`'s groups hold here too.

## Invariants — do not break these

- **Where the route goes through the Proxmox host, every connection to a VM goes through the host's sshd, and never
  falls back to dialling the VM.** Read [§4.15](../../docs/architecture/lifecycle.md#415-through-the-proxmox-host-the-route)
  first. A run settles its route once, in `lib/claude_vm/engine/routes.py` alone, from `vm_ssh_route` as this
  computer's `client.yml` keeps it for the host, never a fleet's file or another host's (`test_aw_fleet_overrides.py`):
  each VM's own `ssh` is asked which proxy it takes, any other refused before anything connects, nothing a VM sends
  decides it, the runner dials no target the route did not make, every harness pins `direct` (`test_aw_routes.py`).
  The masters' directory is refused as `Unsafe` (a link, another account's, writable by its group or others); the hop's
  `ssh` pins `ForwardX11=no`, `PermitLocalCommand=no`, `ClearAllForwardings=yes` first (`test_aw_ssh_connections.py`).
- **Every live output draws through one region and one way of drawing.** Read
  [§7.8](../../docs/architecture/custom-code.md#78-libclaude_vmtui--every-live-output) first.
  `lib/claude_vm/tui/live_region.py`'s `LiveRegion` draws what `tui/screen.py` builds, never a second region, palette or
  cut; a run is drawn by `lib/claude_vm/runs/view.py` from its events, no line wrapping at 80 or 100 columns, and `tui/`
  imports nothing of `runs/` (`tests/unit/test_aw_run_view.py`). Each question of a run goes through
  `lib/claude_vm/runs/ask.py` (of a verb that is no run, `tui/typed.py`), never `/dev/tty`, `getpass` or a thread, a
  hidden answer a `Secret`; what was typed and not read is thrown away, and a Ctrl-C or a Ctrl-Z puts the terminal's
  settings back as found (`tests/unit/test_aw_ask.py`).
- **`aw deploy` is drawn live, and nothing a person must read is drawn only there.** Read
  [What `aw deploy` shows](../../docs/guides/runs.md#what-aw-deploy-shows) first. Every event of a run reaches its text log,
  line for line and in order (`tests/unit/test_aw_logs.py`); what a VM said is drawn as one line of plain text; reports,
  failures and NEXT STEPS are said above the region for good, whole, a report wrapped and never cut, and a refusal the
  person chose is said as their answer, never as a failure (`tests/unit/test_aw_run_view.py`). Piped, or with `-v`,
  nothing is drawn, and nothing in `runs/` writes an escape sequence or reads `/dev/tty` itself
  (`tests/unit/test_aw_live.py`).
- **One run that changes something at a time on each machine, from a terminal or MCP.** Read
  [§4.16](../../docs/architecture/lifecycle.md#416-a-run-one-process-its-job-its-locks-and-its-end) first. Every such run takes
  the kernel's file locks in the state folder's `locks/`, all or none, never waited for: the fleet's, shared, and one for
  each machine it names, the fleet's exclusive where it names none and for every run under `run_lock: fleet`; another
  run's lock refuses the run, naming it. No lock keeps a pid or reads a process, none is taken over or cleared, and no
  child is handed one (`tests/unit/test_aw_locks.py`); which verbs take which is one table
  (`tests/unit/test_aw_lock_sets.py`).
- **A job's state is derived from its record and its own kernel lock, never stored.** Read
  [§16.8](../../docs/architecture/engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run) first.
    - `lib/claude_vm/runs/job.py`'s `create` takes `flock` on the job's lock before `job.json` is written and keeps it
      for the life of the process that made the job; `state` asks the lock before it reads the record. `lost` is never
      written, no module of `runs/` decides a state from a pid, a process's start or the process table, and a `Secret`
      is refused before a record or an event is written. `tests/unit/test_aw_job.py` holds it.
- **Every `ssh` the new engine starts carries `BatchMode=yes` and names the machine by its identity.** Read
  [§16.6](../../docs/architecture/engine/6-ssh.md#166-ssh--the-runner-over-openssh) first. `lib/claude_vm/ssh/runner.py`
  builds every line from a `Target`, each value held first, its options ahead of the person's `vm_ssh_options`, which
  give `StrictHostKeyChecking` only as `yes` and none of `REFUSED_OPTIONS` or `UNDOING_OPTIONS`. `accept-new` only for a
  first use, into a scratch file, and for the Proxmox host, into the person's own `known_hosts`; a key is filed only by
  `lib/claude_vm/ssh/hostkeys.py`, and kept in the fleet's vault (`engine/fleet_keys.py`), by no address, replacing
  nothing. A secret reaches a child on standard input alone, and after a 255 (`Unreachable`) a command that changes
  something reads the machine again first (`test_aw_ssh_runner.py`, `test_aw_hostkeys.py`).

## Architecture, and why it looks like this

- **With no names a deploy makes the default VM, and a VM goes on only where its last link went well.** Read
  [§4.7](../../docs/architecture/lifecycle.md#47-aw-deploy-the-whole-chain) first. A bare `aw deploy`, `--only provision`
  and `aw destroy` with no names take `vm_default_name`; `--only configure`, `--only ssh-config` and `aw status` take
  every member of the pool, and `aw login` reads how every VM is signed in. In the chain a VM whose provision or
  configure failed goes no further and the run exits 2 (`tests/unit/test_aw_fleet.py`, `tests/unit/test_aw_deploy.py`).
  The sign-ins go one machine after another, and a failed sign-in never ends a deploy: it is said in its turn with the
  line that signs it in later, and only the work after it is raised at the end (`tests/unit/test_aw_login.py`,
  `test_aw_deploy.py`).
- **NEXT STEPS is recorded by each report, never read off what was said.** Read
  [§16.4](../../docs/architecture/engine/4-engine.md#164-engine--the-workflows-one-module-a-verb) first.
  `lib/claude_vm/engine/report.py`'s `say` is the one way a workflow or a layer-2 step tells a person something: its
  `report` event, then straight after it that machine's and matter's `next` record, `""` once nothing is left. Never
  decide from a message's text. `tests/unit/test_aw_report.py` scans `engine/` and `guest/` for any other way.

## Things that have bitten this repo

- **Every value typed on the `aw` line is checked before anything runs, and no check can be switched off.** The one
  table (`lib/claude_vm/schema/words.py`) and its patterns are a check's only home: the parser refuses an option a verb
  does not have and a word past what it takes, the rules between options run after the patterns in the row's order, and
  no refusal says back a word of free text or a value that may be a secret; `just` runs the repository's tasks alone
  ([§16.2](../../docs/architecture/engine/2-schema.md#162-schema--the-command-lines-patterns-and-its-table-of-verbs-and-options)).
  `test_aw_cli_rules.py`, `test_aw_schema.py` and
  `test_justfile.py::test_just_with_no_word_lists_the_repository_s_tasks_alone_and_names_aw`.
