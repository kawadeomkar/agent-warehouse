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
  - "/CLAUDE.md"
  - "tests/unit/test_justfile.py"
  - "tests/unit/test_aw_{fleet,login}.py"
  - "lib/claude_vm/fleet/opened.py"
  - "lib/claude_vm/fleet/editor.py"
  - "lib/claude_vm/fleet/mark.py"
  - "tests/unit/test_control_take.py"
  - "tests/unit/test_anchors.py"
  - "tests/unit/test_aw_controller_writes.py"
  - "lib/claude_vm/vendors/**"
  - "lib/claude_vm/{repo_sync,sessions}.py"
  - "lib/claude_vm/editors/**"
  - "lib/claude_vm/guest/helper/{git_sync_apply,claude_config_carry,claude_sessions_copy}.py"
  - "lib/claude_vm/control/{bootstrap,client/transport}.py"
  - "lib/claude_vm/control/{job/reach,client/code,client/jump,machines}.py"
  - "lib/claude_vm/{guest/layer1,status/reach,control/updater/updater}.py"
  - "lib/claude_vm/pve/{client,pin}.py"
  - "tests/unit/test_aw_{transport,vendor_trust,pve_reads,aliases,code,carry,handoff}.py"
  - "tests/unit/test_{aw_repo_sync,aw_fleet_overrides}.py"
  - "tests/unit/repo_sync_cases.py"
---

The new engine's own rules that bind every workflow: the `deploy` chain, a run, its locks, its record and its
processes, the command line's checks and its printer, and the live view; the transport and `ssh`, the route and the
managed SSH config, `aw code` and the repository sync. `CLAUDE.md`'s groups hold here too.

## Invariants — do not break these

- **The list of what the product writes on this computer (`CLAUDE.md`'s) names each row of the 2.x list, in that row's
  words.** Read [On the controller](../../docs/architecture/security-model.md#on-the-controller) first. The nine are
  the first rows of `lib/claude_vm/engine/controller_writes.py`, each named in `CLAUDE.md`'s group, and
  `tests/unit/test_aw_controller_writes.py::test_claude_md_s_group_names_each_of_2x_s_rows_in_its_words` fails where
  one is gone.

- **Every live output draws through one region and one way of drawing.** Read
  [§7.8](../../docs/architecture/custom-code.md#78-libclaude_vmtui--every-live-output) first.
  `lib/claude_vm/tui/live_region.py`'s `LiveRegion` draws what `tui/screen.py` builds, never a second region, palette or
  cut; a run is drawn by `lib/claude_vm/runs/view.py` from its events, no line wrapping at 80 or 100 columns, and `tui/`
  imports nothing of `runs/` (`tests/unit/test_aw_run_view.py`). Each question of a run goes through
  `lib/claude_vm/runs/ask.py` (of a verb that is no run, `tui/typed.py`), never `/dev/tty`, `getpass` or a thread, a
  hidden answer a `Secret`; what was typed and not read is thrown away, and a Ctrl-C or a Ctrl-Z puts the terminal's
  settings back as found (`tests/unit/test_aw_ask.py`).
- **`aw deploy` is drawn live, and nothing a person must read is drawn only there.** Read
  [What `aw deploy` shows](../../docs/guides/runs.md#what-aw-deploy-shows) first. Every event of a run reaches its text
  log, line for line and in order (`tests/unit/test_aw_logs.py`); what a VM said is drawn as one line of plain text;
  reports, failures and NEXT STEPS are said above the region for good, whole, a report wrapped and never cut, and a
  refusal the person chose is said as their answer, never as a failure (`tests/unit/test_aw_run_view.py`); so is a wait
  for you, its page on its own line, GitHub's code kept on the region's line (`tests/unit/test_aw_live_waits.py`).
  Piped, or with `-v`, nothing is drawn, and nothing in `runs/` writes an escape sequence or reads `/dev/tty` itself
  (`tests/unit/test_aw_live.py`).
- **One run that changes something at a time on each machine, from a terminal or MCP.** Read
  [§4.16](../../docs/architecture/lifecycle.md#416-a-run-one-process-its-job-its-locks-and-its-end) first. Every such run takes
  the kernel's file locks in the state folder's `locks/`, all or none, never waited for: the fleet's, shared, and one for
  each machine it names, the fleet's exclusive where it names none and for every run under `run_lock: fleet`; another
  run's lock refuses the run, naming it. No lock keeps a pid or reads a process, none is taken over or cleared, and no
  child is handed one (`tests/unit/test_aw_locks.py`); which verbs take which is one table
  (`tests/unit/test_aw_lock_sets.py`).
- **Every command line the new engine prints, and every command a sentence of it names, is the printer's.** Read
  [§16.2](../../docs/architecture/engine/2-schema.md#162-schema--the-command-lines-patterns-and-its-table-of-verbs-and-options) and
  [§16.3](../../docs/architecture/engine/3-cli.md#163-cli--the-aw-program) first.
    - A line is `lib/claude_vm/schema/printer.py`'s `line` or `argv`, from the one table; a sentence names a command as
      a `Line`, through `said`, never as text. A printer's line is never extended, cut or edited (`+`, `%`, `join`,
      `print`, a `write` it does not end, a field after it, a slice, `textwrap`'s `fill`); `'\n'.join` keeps it. A form
      (`<name>`) is never the command to run; every caller says `refused`. `tests/unit/test_aw_cli_printer.py` holds it;
      no scan sees an attribute, another module's function, a list or a mapping handed on or `getattr`: a reviewer does.
- **A job's state is derived from its record and its own kernel lock, never stored.** Read
  [§16.8](../../docs/architecture/engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run) first.
    - `lib/claude_vm/runs/job.py`'s `create` takes `flock` on the job's lock before `job.json` is written and keeps it
      for the life of the process that made the job; `state` asks the lock before it reads the record. `lost` is never
      written, no module of `runs/` decides a state from a pid, a process's start or the process table, and a `Secret`
      is refused before a record or an event is written. `tests/unit/test_aw_job.py` holds it.
- **Every process a run starts carries the job's marker, but a shared SSH master and a child meant to outlive its run;
  no child is handed a lock.** Read
  [§16.8](../../docs/architecture/engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run) first.
    - A child is started by `lib/claude_vm/runs/children.py`'s `start` alone, never `Popen`, `create_subprocess_exec`
      or another of Python's ways, but the person's editor for `settings edit` and `vault` (`fleet/editor.py`,
      `STARTERS`), in the foreground, holding no lock; one meant to outlive its run is `outlive`'s, a detached run
      `start_detached`'s and a guard `start_guard`'s, unmarked. `close_fds` is always `True`, a lock's descriptor is
      refused before a child starts, and nothing forks without an exec (`tests/unit/test_aw_children.py`).
- **Where the route goes through the Proxmox host, every connection to a VM goes through the host's sshd, and never
  falls back to dialling the VM.** Read [§4.15](../../docs/architecture/lifecycle.md#415-through-the-proxmox-host-the-route)
  first. A run settles its route once, in `engine/routes.py` alone, from `vm_ssh_route` in this computer's `client.yml`
  for the host, never a fleet's or another host's (`test_aw_fleet_overrides.py`): each VM's own `ssh` is asked which
  proxy it takes, any other refused before anything connects (`held`; `way`: the product's words), nothing a VM sends
  decides it, the runner dials no target the route did not make, every harness pins `direct` (`test_aw_routes.py`). The
  masters' directory is refused as `Unsafe` (a link, another account's, writable by its group or others); the hop's
  `ssh` pins `ForwardX11=no`, `PermitLocalCommand=no`, `ClearAllForwardings=yes` first (`test_aw_ssh_connections.py`).
- **The managed SSH config gets a block only for a name and an address of one plain word, and never a looser check.**
  Read [§4.8](../../docs/architecture/lifecycle.md#48-the-ssh-aliases-and-the-known-hosts-file) first.
  `lib/claude_vm/engine/aliases.py` writes nothing where a name or an address is not one plain word (a `ProxyCommand`
  after an address passes `ssh -G` and runs here), an identity is not this product's, a name is one `ssh` would take
  for another host or one the person's own config or another host's block has, or `claude_ssh_options` sets what the
  block writes itself, host-key checking among it; `ForwardAgent` is `no` unless `claude_ssh_forward_agent`; each text
  is checked by `ssh -G` before it is written (`tests/unit/test_aw_aliases.py`).
- **`aw code` writes in one directory of its own on the VM, the sessions, the carry, the repository sync and one
  fast-forward aside, and never answers VS Code's, Zed's or Claude Code's security questions.** Read
  [§4.9](../../docs/architecture/lifecycle.md#49-aw-code-one-vms-window-with-the-sessions-and-the-repository) and
  [In the editor](../../docs/architecture/security-model.md#in-the-editor) first. That directory (`<projects>/.agent-warehouse`)
  is refused inside a checkout, through a link or outside the projects directory before anything is written; every
  command `lib/claude_vm/engine/code.py` runs is one of its named reads and writes, and a new one fails by name; it reads
  `task.allowAutomaticTasks`, never writes it, and sets no trust (`tests/unit/test_aw_code.py`). The sessions, the carry
  and the sync are held by `tests/unit/test_aw_handoff.py`, `test_aw_carry.py` and `test_aw_repo_sync.py`.
- **The repository sync carries the checkout `aw` was started in to its VM, and never overwrites what the VM made.**
  Read [§7.18](../../docs/architecture/custom-code.md#718-libclaude_vmrepo_syncpy-and-git_sync_info--the-repository-sync)
  first. The source is `cli/started.py`'s folder, only with `--project` or `aw code --session`: one repository by
  origin, not by its name, nothing written here. Each ref is named in full and held (`_REF_NAME`, a full-hex commit) and
  goes by `git send-pack`, never `git push`, to a VM folder of one plain absolute path, into
  `refs/agent-warehouse/sent/`; there `git_sync_apply` alone writes, by fixed verbs (`repo_sync_cases.py`): a branch
  moves only where the VM added nothing, uncommitted changes go all or none, an ignored file only where the VM has none
  or the sync's own, no tier 0, no link followed. Nothing it meets fails the run; it is said (`test_aw_repo_sync.py`).
- **One transport sends every HTTPS request of the engine, follows no redirect, reads no certificate variable, and
  takes a proxy only as an argument.** Read
  [§16.7](../../docs/architecture/engine/7-vendors.md#167-vendors--one-https-transport-tailscales-calls-verified-downloads) first.
    - `lib/claude_vm/vendors/transport.py` alone imports `http.client` or wraps a socket; it builds no context, and a
      3xx is an answer. A `Secret` goes only in a header's or a form's value, revealed in `_plain` alone, no error says
      a header's value or a peer's words, and a proxy the setting names carries no user or password.
    - Only the modules `CONTEXTS` names make a TLS context or set its checks, from `certifi` and `tls_ca_file`, never
      the system's store (`DEFAULT_STORE`). `tests/unit/test_aw_transport.py` and `test_aw_vendor_trust.py` hold it.
- **One class sends the Proxmox token, on a connection whose certificate verified.** Read
  [§16.5](../../docs/architecture/engine/5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges) first.
    - `lib/claude_vm/pve/client.py`'s `Proxmox` alone writes the `PVEAPIToken` header, its secret a `Secret` revealed
      in the transport; no method returns it, and no error says it (Proxmox's words are `Secret.struck` first).
    - It goes only on `lib/claude_vm/pve/pin.py`'s connection: the host's anchor where it keeps one, else the
      computer's certificates; always checked, with no unchecked mode, and no context logs its keys (`SSLKEYLOGFILE`).
      A certificate that is not the host's is `Unverified`, nothing sent. `tests/unit/test_aw_pve_reads.py` holds it.
- **Every `ssh` the new engine starts carries `BatchMode=yes` and names the machine by its identity.** Read
  [§16.6](../../docs/architecture/engine/6-ssh.md#166-ssh--the-runner-over-openssh) first. `lib/claude_vm/ssh/runner.py`
  builds every line from a `Target`, each value held first, its options ahead of the person's `vm_ssh_options`, which
  give `StrictHostKeyChecking` only as `yes` and none of `REFUSED_OPTIONS` or `UNDOING_OPTIONS`. `accept-new` only for a
  first use, into a scratch file, and for the Proxmox host, into the person's own `known_hosts`; a key is filed only by
  `lib/claude_vm/ssh/hostkeys.py`, and kept in the fleet's vault (`engine/fleet_keys.py`), by no address, replacing a
  listed machine's alone, on a `y`. A secret reaches a child on standard input alone, and after a 255 (`Unreachable`) a
  command that changes something reads the machine again first (`test_aw_ssh_runner.py`, `test_aw_hostkeys.py`).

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

- **`$` lets a trailing newline through.** A pattern that holds a value to a shape ends with `\Z` or is used with
  `fullmatch`: `'^[a-z]+$'` takes `"web\n"` under Python's `re.match` and `re.search` and Ansible's `match`, `search`
  and `regex` tests, and a VM supplies some of these values. The command line's patterns carry no anchor and are held
  whole by `full` (`lib/claude_vm/schema/patterns.py`); only a pattern read line by line (`re.M`, `(?m)`, lineinfile's
  `regexp`) ends with `$` ([§11.1](../../docs/architecture/testing.md#111-unit--just-test-unit)). `tests/unit/test_anchors.py`
  scans every pattern of a test, of Python or of a `*_pattern` variable, and `test_aw_schema.py` holds `full`.
- **Every value typed on the `aw` line is checked before anything runs, and no check can be switched off.** The one
  table (`lib/claude_vm/schema/words.py`) and its patterns are a check's only home: the parser refuses an option a verb
  does not have and a word past what it takes, the rules between options run after the patterns in the row's order, and
  no refusal says back a word of free text or a value that may be a secret; `just` runs the repository's tasks alone
  ([§16.2](../../docs/architecture/engine/2-schema.md#162-schema--the-command-lines-patterns-and-its-table-of-verbs-and-options)).
  `test_aw_cli_rules.py`, `test_aw_schema.py` and
  `test_justfile.py::test_just_with_no_word_lists_the_repository_s_tasks_alone_and_names_aw`.
- **One mode for a fleet at a time, by the mark** (`fleet/mark.py`'s `may_change`), the computer keeping no vault once
  the controller runs it. Read [§16.12](../../docs/architecture/engine/12-handover.md) first (`test_control_take.py`).
