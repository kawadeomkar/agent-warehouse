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
  - "/justfile"
  - "tests/unit/test_justfile.py"
  - "tests/unit/test_aw_{fleet,login}.py"
  - "lib/claude_vm/fleet/opened.py"
---

The new engine's own rules that bind every workflow: the `deploy` chain, a run, its locks and its record, the command
line's checks and the live view. `CLAUDE.md`'s groups hold here too.

## Invariants — do not break these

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

## Architecture, and why it looks like this

- **With no names a deploy makes the default VM, and a VM goes on only where its last link went well.** Read
  [§4.7](../../docs/architecture/lifecycle.md#47-aw-deploy-the-whole-chain) first. A bare `aw deploy`, `--only provision`
  and `aw destroy` with no names take `vm_default_name`; `--only configure`, `--only ssh-config` and `aw status` take
  every member of the pool, and `aw login` reads how every VM is signed in. In the chain a VM whose provision or
  configure failed goes no further and the run exits 2 (`tests/unit/test_aw_fleet.py`, `tests/unit/test_aw_deploy.py`).
  The sign-ins go one machine after another, and a failed sign-in never ends a deploy: it is said in its turn with the
  line that signs it in later, and only the work after it is raised at the end (`tests/unit/test_aw_login.py`,
  `test_aw_deploy.py`).

## Things that have bitten this repo

- **Every value typed on the `aw` line is checked before anything runs, and no check can be switched off.** The one
  table (`lib/claude_vm/schema/words.py`) and its patterns are a check's only home: the parser refuses an option a verb
  does not have and a word past what it takes, the rules between options run after the patterns in the row's order, and
  no refusal says back a word of free text or a value that may be a secret; `just` runs the repository's tasks alone
  ([§16.2](../../docs/architecture/engine/2-schema.md#162-schema--the-command-lines-patterns-and-its-table-of-verbs-and-options)).
  `test_aw_cli_rules.py`, `test_aw_schema.py` and
  `test_justfile.py::test_just_with_no_word_lists_the_repository_s_tasks_alone_and_names_aw`.
