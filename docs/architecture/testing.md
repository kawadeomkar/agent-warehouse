# 11. Testing architecture

Three tiers. **No test ever talks to a real Proxmox, a real GitHub, a real Tailscale, or a real
hypervisor** - nor this machine's own `tailscale`, `gh` or `claude`, which the unit harness stands in for
with ones that fail the test if they are called.

- **The unit suite, on the fakes** (§11.1). `aw`'s tests, `tests/unit/test_aw_*.py`, marked `engine`, drive the
  program and its workflows against the fakes of §11.4 - the Proxmox API with its guest agent, Tailscale's API, a
  vendor's download server - with real children: an `sshd` of the test's own on loopback, a real `ssh`, the system
  layer's `ansible-playbook`. The reused modules' tests and the repository's own
  run beside them.
- **On Ubuntu and on macOS** ([§12](ci.md)). CI runs the whole suite on Ubuntu in six shards, one of them again on the
  floor's Python, and the engine's tests in two halves on a hosted macOS runner, on the floor's Python and the
  default, and on Ubuntu on the floor's: the one place macOS runs the suite, where a test says by name what macOS does
  otherwise than Linux. A half GitHub finds no hosted runner for is run again by a re-run, twice at most; a macOS half
  that got none is named in the run's summary and passes `CI result` unrun (the owner's word of 2026-12-24), and an Ubuntu one fails it by its
  name, never as a test's failure.
- **The scenarios that remain** (§11.2, §11.3). Molecule converges, in a container standing in for a machine, the
  system layer that `aw` hands to Ansible: the `system` scenario, `playbooks/system.yml` run by its layer-1 child, and
  the role scenarios of the roles it runs, `common`, `vscode_server`, `dev_tools` and `tailscale` (`claude_code` holds
  no task since K28, and so no scenario). The 2.x playbooks' scenarios, `provision`, `configure` and `image`, went with
  K24, and the 2.x roles', `proxmox_vm`, `proxmox_template` and `github_projects`, with their roles (K25, K28).
  `just vagrant` (§11.5) converges a real VirtualBox VM, by hand alone.

## 11.1 Unit — `just test unit`

`just test unit` runs it on pytest-xdist, a worker per CPU (`-n auto`; CI says 4, its vCPUs), with `--dist
loadgroup`. `tests/unit/conftest.py` marks the tests that reach a module-scoped fixture of this project's - a
whole playbook run - directly or through the fixtures they ask for, with that fixture's group, so it is made once,
on one worker; two such fixtures one test reaches are one group, and every other test goes to whichever worker is
free. A test that asks for a fixture by name does so through a `fixture` parameter naming it, which the hook reads;
a module with any other `request.getfixturevalue` stays one group, since no static look finds what it asks for. A
module's `EACH_WORKER` names the fixtures cheap enough to make again on each worker that needs one - a fake server
no test reads back from, inventories nothing writes - which join nothing. xdist 3.9.0 turns the marks into groups
from the final items, in `pytest_collection_finish`; 3.8.0 did it in its own `pytest_collection_modifyitems`, and a
hook run after it marked nothing and rebuilt the fixtures test by test. The hook is `tryfirst` so that pytest's `-m`
sees the tests it marks `engine`. Grouped by module until 2026-11, a shard's
last minutes were one worker's: one module alone held one for 500 s. pytest 9.2's `nodeid` no longer
reads the `_nodeid` that xdist 3.8.0 wrote a test's `@<group>` onto, which made loadgroup plain load again (3.9.0 keeps
the group off the id), so pytest is held at 9.1.1 by an `ignore` in `.github/dependabot.yml`, and `test_shards.py`'s
`test_xdist_puts_each_group_on_one_worker` fails if a pytest or xdist stops grouping. Plain `pytest` runs one test at a
time, for one test or one file. `just test unit --shard <i>/<n>` runs one of n shards, each group whole in one,
balanced by `tests/unit/durations.json` (`tools/unit_durations.py`, from each shard's report as CI runs them); CI
runs six, `CI result` fails unless all six passed, and `test_shards.py` holds that the shards together collect
every test exactly once.
A property in place of a table of examples is Hypothesis's (`@given`), under the one profile `tests/unit/conftest.py`
loads for every run: derandomised, so a developer's run and CI's draw the same examples and a property that fails
fails again on the same draw; no example database, so no run replays another's, and what Hypothesis writes whatever
the database (its cache of a module's constants and its charmap) goes in a folder of the process's own under the
temporary directory, removed when it ends, never `.hypothesis/` in the checkout; no deadline, which a loaded worker
would miss. The rows a review named stay beside it as `@example`s.
Every child a test signals or types Ctrl-C at starts with SIGINT,
SIGQUIT and SIGHUP at their defaults (`harness._default_signals`), since a suite started with `&` or under
nohup has them ignored; and a pseudo-terminal's reader reads to its end after the run exits
(`harness._drain`), since on a loaded machine its last bytes arrive late, up to the test's deadline. Keys typed
at a pause go in once it has held the terminal in raw mode for 10 ms, looked at every 20 ms while they wait, since
pause flushes the input just after it sets raw mode and then waits in silence; a `vars_prompt`'s, read by `input()`
in canonical mode (a step marked `canonical`), as soon as it asks. Every fake API a test starts binds a port the
system picks and prints it (`harness._start`), so no port is probed, freed and then taken by another worker's fake;
and starts with `socket.getfqdn` answering at once (`harness.FAKE_START`): for the fake Proxmox's `0.0.0.0`, macOS
spent five seconds on it. An HTTP server a test makes in its own process, and the stand-in `claude`'s listener, is
`tests/unit/servers.py`'s, which binds with no lookup of its address's name: `http.server`'s own bind spent about
17.5 s a server on it on macOS's runner. `test_aw_guards.py` refuses the standard library's classes that bind so
(`http.server.HTTPServer` and its subclasses) and its functions that make one (`wsgiref`'s `make_server`) where a
module of `tests/unit/` names one or imports one by name, through a plain name a module is kept in too; a name built at
run time, or a module handed on any other way, no scan sees. A test never puts a descriptor at a number it picked, nor
closes or wraps one: it copies descriptors to free numbers with `harness.placed`, which fails the test whose block closed
a copy and closes none of them then, since a pytest worker holds numbers for its other tests, a job's lock among them,
which every later spawn of the worker reads (`children._refuse_locks`), so that a closed one fails each with "Bad file
descriptor". `test_aw_guards.py` refuses `os.dup2`, `os.closerange`, and an `os.close`, `socket.socket(fileno=...)`,
`os.fdopen` or `open` of an integer written down, a sum with one, or a name bound to one in its function or module,
but where `BY_HAND` names the test with why. And no test leaves a job's or a run's lock held in its process: an autouse
fixture of `tests/unit/conftest.py`, `no_lock_left`, closes and forgets each one a test left and fails the test.
A run a test gives up on - a timeout, a Ctrl-C, a failure on the way -
is ended whole (`harness._end`): its process group, and every process found under it before any is signalled
(`lib/claude_vm/proc.py`), each stopped first and the table read again for what was forked meanwhile, since ansible-core's task worker detaches into a session of its own
(`WorkerProcess._detach`: `setsid`, stdio on `/dev/null`) - a SIGINT or SIGTERM the playbook sends on to it
itself, a SIGKILL or a SIGHUP it does not - and the group's SIGKILL alone left the task in flight behind,
reparented to PID 1 and idle for good, 46 of them after a suite that hung; though not an async job's wrapper,
which daemonises itself and leaves. The interrupts are held off while a tree is read and signalled, and a table
that cannot be read is a warning, the group still ended. And every pytest process, the
controller's and each worker's, takes SIGTERM and SIGHUP as a Ctrl-C (`tests/unit/interrupts.py`, installed by
`conftest.py`): `tools/live` sends its part's group one when `just test` is killed or its terminal closes, CI's
cancel sends one, and Python's default ended the worker at once, its run and that run's tree left behind. Once
only, since a second - a hangup moments after a kill - would end the harness's kill half way; and one ignored
on the way in stays ignored, so a suite under nohup still survives its terminal closing.

`just test engine` runs the engine's tests alone ([§7](custom-code.md)): every test of a file `tests/unit/test_aw_*.py`,
or the add-on's `tests/unit/test_control_*.py`, which `conftest.py`'s hook marks `engine` before xdist's hook and
pytest's `-m` see the tests, selected with `-m engine` on the same workers and groups as the unit part. They run no
playbook of their own and take about a quarter of an hour; `just test unit` still runs them with the rest.
`just test engine --shard <i>/<n>` runs one of n shards of them: the shard is chosen over every unit test first, as the
unit part's is, and the engine's are kept of it. Their kit is `tests/unit/aw_kit.py`, which `conftest.py` registers.

CI's `engine` job runs them on macOS too, and where macOS does otherwise than Linux the test says so by name. A socket
bound and never listening is refused at once on Linux and dropped in silence on macOS, so the transport's test of a port
nothing answers expects there what the transport says of a silent one, no connection within its limit, and tries a port
bound and closed beside it there alone, which both refuse; a listener whose accept queue is full is silent on Linux too.
A test macOS fails for a cause not yet known is marked an expected failure there alone, its reason naming the card that
finds the cause, strict where it failed in every run, so that a pass fails the mark, and narrowed with `raises=` to a
subclass of `AssertionError` the test raises where it sees that failure, so that any other fails it; one macOS fails
for a cause found and not yet fixed is marked the same way, its reason naming the card that fixes it. The harness's
reader of a pseudo-terminal (`harness._at_a_pseudo_terminal`) keeps its side of the terminal open, as a person's shell
keeps theirs, until the run has ended and what the terminal holds is read: on macOS a terminal's last close throws away
what its reader has not taken yet, where Linux keeps it for the reader, so a reader behind at the run's end once got
none of a run's words there. `tests/unit/test_aw_cli_rules.py` holds the reader behind at the end.

`just test --short` is the short set, for a change that touches no file of `main`'s but `CLAUDE.md`, `.claude/rules/`,
`docs/` and `zensical.toml`, the pages' navigation, which a new page needs a line of and whose one test is in the set: while the two
engines share one suite, a change of the new engine's own files. `tools/check short` compares the tree it runs in - the
work tree, and what git neither tracks nor ignores - with the tip of `base-first`, the branch the new engine is built
on, and refuses by name each path that differs and that `main` has, a deleted or renamed one too; a new file in a
folder Ansible reads whole, `roles/`, `playbooks/`, `callback_plugins/`, `inventory/`,
`molecule/` or `tests/molecule/`, which the guards of that folder would read, none of them in the set (that a
request carrying the token follows no redirect, that a task rendering a token is `no_log`, that a line naming a VM
names its host, that each helper is in an editor's list), so that a change that adds one, the new engine's own
included, runs the whole set; and a test file of `tests/unit/` that is no engine file (pytest's `test_*.py` or
`*_test.py`), which the set would not run. It reads git's lists with `-z`, so that a name git would quote, with a
control character, a quote or a backslash in it, is held to the same rules, a control character in it shown as `?`. It
compares the tree rather than `base-first...HEAD`, since a machine sent a worktree's files over a checkout of `main`
has none of the branch's commits, and it refuses where either branch is not there, never passing a change it could not
read. Then it lints, as the gate does, and runs in one pytest the engine's tests and the other tests
that read the tree (`-m "engine or tree"`): those `conftest.py`'s `TREE` names, which its hook marks `tree`, whose
result a new file or a changed page can change - the pages and their links, the anchors of the patterns, the
tracked-file guard, the file map, the commands named, the package's imports, the ratchets, the key files, the shards,
CI's workflows, the list of what the project writes on this machine (every place that writes, `CLAUDE.md`'s words for
each, the security model's table), and the tests that read every tracked file or every file of `tests/unit/`: the live
output's variable, the facts read and a run's own `ansible.cfg`, a golden template turned on,
the MCP server's package reading the environment, and the launcher `aw`'s
Python. `TREE` was found by planting the faults such a change can make and running
the whole suite over them once, and the launcher's test by reading: `test_aw_guards.py`'s `FOUND` keeps the tests each
fault failed, and the launcher's under what found it, and fails where one of them is not marked, where an entry of
`TREE` names no test, or where it holds none of `FOUND`'s. It takes minutes where the unit suite takes over half an
hour. What it gives up: a test outside the engine's that the set leaves out and that such a change breaks - one that runs a
playbook, say, through a hook or fixture of `tests/unit/aw_kit.py`, which every test loads - fails only where the whole
suite runs, `just test unit` or CI's shards, and is found there among the changes since; it then joins `TREE`. A
branch stacked on another that has not reached `base-first` yet differs from its tip in the other's files too, and is
refused for those of `main`'s: where its own change, against the branch below it, touches none, it runs what the set
runs without the check, `just lint` and then
`tools/env-run pytest tests/unit -m "engine or tree" -n auto --dist loadgroup`.

The trials of the runs layer, `tests/unit/test_aw_trials.py`, are marked `trial`, and `conftest.py`'s hook leaves
each out of every run, before any `-m` or shard reads them, unless `--trials` names a folder for their findings: they
are experiments run on the built code, with real children ([Testing](../development/testing.md#the-trials-of-the-runs-layer)),
and no shard, no `-m engine` and no gate runs one (`tests/unit/test_aw_guards.py` holds it).

Most of the engine's code runs in the test's own process, so that process is guarded as a run is.
`engine_guard`, a fixture of the kit's that no test asks for, holds every test the `engine` marker selects, and no
other, from setup to teardown: `HOME` and the XDG folders in the test's own home, the directory `aw_home` names
`AGENT_WAREHOUSE_HOME`, and `XDG_RUNTIME_DIR` a folder at 0700 beside it (`aw_kit.runtime`), where `aw vault`'s
document goes; `vault_verb.SHM` a folder of the test's own (`aw_kit.shm`), and `vaultkey.undumpable` a stand-in that
records each caller and never lowers the process's core limit or takes its dumpable flag, so that the next test's
children start as the machine would start them; a run of `aw vault` through the kit has its `SHM` the same folder
(`OWN_SHM`) and, where its test gives none, its `TMPDIR` one of the test's own (`aw_kit.temporary`), and so has one a
program of the test's own starts inside a kit's run, a stand-in editor's put say, by `aw_kit.nested_aw`'s argv, so that
its sweep lists and deletes nothing of the machine's own; failing stand-ins first on `PATH`, for a browser opener, a clipboard and this machine's
`tailscale`, `gh` and `claude` (`harness._desktop`), and for its `ssh`, `ansible-playbook` and login keychain, macOS's
`security` and Linux's `secret-tool` (`harness._refused`), with `BROWSER` one of them; `GIT_CONFIG_NOSYSTEM`, as every
command of a stand-in machine has it, since macOS's git names the login keychain's credential helper, `osxkeychain`, in
a system config (Xcode's in a file of its own, which `GIT_CONFIG_SYSTEM` leaves read) and runs it for every credential
it is handed: a test that lifts it fails as its call ends, a run's `env=` never sets it but as itself, a mapping a
test builds from nothing for a process of its own names it or stands with why in `FROM_NOTHING`, and no test file
but an engine test's hands git a credential (`tests/unit/test_aw_guards.py`); every variable removed but
`harness.PASSED_ON`'s names, the locale's, the kit's own and pytest's `PYTEST_CURRENT_TEST`; and `socket.getaddrinfo`
and a socket's `connect` refused for anything over IP that is not loopback, with a sentence that names the fakes. Once
the test ends, a stand-in that was reached or a connection that was refused fails it, even where the code swallowed
the refusal. Then it ends, by its pid, every process still in a session the stand-in `ssh` started a machine's
command in ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)), which a real
`sshd` would have left running, so that no test leaves one on the computer. A stand-in machine's login shell, the sign-ins' `bash -lc`, reads
the machine's own profile alone, never this computer's /etc/profile, whose `path_helper` on macOS puts Homebrew's folder, and the
developer's own `claude` and `gh`, ahead of the machine's; where it still finds `claude`, `gh` or `tailscale` outside the
test's own directory, it runs nothing and the test fails (`tests/unit/test_aw_machine.py`). The stand-in `ssh` refuses every other road to a
login shell - a shell named by its path, or `sh`, `dash`, `ksh` or `zsh`, with `-l` or `--login` - and any interactive
shell, which would read this computer's profile or rc, so a machine's one login shell is the `bash` its `PATH` finds. A command's interpreter by its path, `/usr/bin/python3` (the helper's), is the machine's own `python3`, the test's Python, since macOS's is 3.9, under the helper's floor; and a machine's `setsid` stands for util-linux's, which macOS lacks (`tests/unit/aw_machine.py`). The guard is `PATH`'s: a program started by its absolute path, such as `/usr/bin/security`, is not caught,
and neither is a local socket reached by its path. The network refusal is the test process's alone: for a child it
starts, only the fakes hold it. The fixture `home` makes that home, for a test that writes there. The guard's changes
are a `MonkeyPatch` of its own, undone at its own teardown, so a test's `monkeypatch.undo()` leaves them in place, and
`aw_home` sets `AGENT_WAREHOUSE_HOME` the same way. As a test's call ends, before its own `monkeypatch` is undone, and
again at its teardown, a `PATH` that finds this machine's own programs ahead of the stand-ins fails it: a folder of the
test's own programs, a stand-in `ssh` say, goes first in its own process by `engine_guard.first_on_path(dir)`, held to
the test's own directory as a run's `first_on_path=` is. Every test, an engine test's or another, leaves the one
table of verbs, `words.VERBS`, as it found it, its rows and their order: one that left it changed - a row taken out by
`monkeypatch.delitem`, whose undo puts it back at the table's end, say - fails once its own fixtures have ended, the
table put back first, so that it alone fails and never a later test in its process that reads the table's order, as
help's listing does (`aw_kit.table_left`). pytest makes a fixture wider than one test before the guard
holds and ends it after the guard lets go, so every such fixture of an engine file is named, with why, in
`test_aw_guards.py`'s `WIDER_THAN_A_TEST`. One such is `worker_fleet`, in each module that makes a fleet with
`tests/unit/fleet_fixture.py`'s `whole_fleet`, itself or through `test_aw_create.py`'s `_making` or
`test_aw_destroy.py`'s `_fleet`: a folder of the worker's, empty, where the first test that asks has the
fleet made by `aw init --no-prompt` against a fake of its own, under that test's guard, the fake ended there. Every
later first fleet of that module on that worker is that fleet copied into the test's own home, new files and never a
link, with the test's values written in through each store's one writer (the fake's port and the node's certificate,
a new fleet ID marked on the test's own fake's pool, the fake's token sealed in the vault) and in init's job record
and log by their text; init writes nothing to the host, so the test's fake, its certificates and its request log stay
its own. It is made once a module a worker, not once a worker: a session-scoped fixture would join each module's tests
into one xdist group, and `EACH_WORKER` takes only a module-scoped fixture of the module's own. A second host's call
runs `aw init` as before, and so does each test of a module where a few tests alone make a fleet: there the
worker's first fleet, an init of its own, would cost what the copies save. Another autouse fixture of `conftest.py`'s,
`drainwatch`, fails any test, of either suite, that makes a draining change of a pseudo-terminal's settings
(`TCSADRAIN`, `TCSAFLUSH`) in its own
process while the master it opened holds output nothing reads: macOS waits there until the master has read it all,
where Linux returns at once, so such a test would hang on macOS alone. It looks on Linux only: on macOS `FIONREAD` on
a master counts what its slave has not read, never the slave's output. Each master the test opens is watched by its
terminal's name, and a change that still finds output unread after two seconds, which another thread reading it
would have taken, is the failure. What macOS writes there and Linux does not is made too: an end of input (Ctrl-D) typed
at the master while the terminal is canonical and echoes is echoed as `^D` on macOS alone, so on Linux the watch writes
that echo at the slave, as macOS makes it: decided by the mode the moment it is typed, and written before it. It then gives back the hold of the terminal `tui/live_region.py` keeps for the
process, which a region a test started and never finished would leave to the next test.

A test reaches `tools/aw` through the kit alone. `run_aw` runs the program under `python -I` in an environment built
from `harness.PASSED_ON`'s names and the home's, never the test's whole one, with the same stand-ins first on `PATH`,
each of which fails the test once reached (`harness._fail_if_the_desktop_was_reached`); with `/dev/null` on its stdin
unless the test gives a file or text, and a process group of its own, ended whole on a timeout. A test's `env=` never
sets `PATH`, `HOME`, `BROWSER`, `AGENT_WAREHOUSE_HOME` or an `XDG_` variable, which would lift a guard unsaid: a program
of the test's own, a stand-in `ssh` say, goes first on `PATH` by `first_on_path=(dir, ...)`, a folder of the test's own
directory, ahead of the stand-ins, which stay. An `aw` command a test file names, in a NEXT STEPS line say, is held to
the one table of verbs and options by `test_commands.py`, so a made-up option fails the suite. `aw_at_a_terminal` runs
it at a pseudo-terminal of its own, and with `layer1=Layer1(play, connections)` with its system play swapped for a play
of the test's own and each machine reached over F3's test-only local connection, patched in by the kit's own start
(`SWAPPED`) before the program runs as itself, so that a Ctrl-C reaches layer 1's child through the run's own ladder,
and with its `markers` each listed machine's marker read and written in a folder of the test's own that stands for
`/`; `run_aw(layer1=...)` is the same run with no terminal, and `nested_aw(layer1=...)` its argv for a shell's own; `run_launcher` runs the launcher at the checkout's top, `aw`, by its path in the
same environment: this checkout's with the suite's own Python as `PYTHON` and never asked to install, or a copy of it in
a checkout the test made; `imports_of` lists the modules a run loaded (`-X importtime`), or with `module=` what
importing that one module of the checkout's `lib/` loaded, and `searched_for` is the canary search for a canned secret
in what a run left, which fails when it read nothing.

pytest over `tests/unit/`, file by file:

- **The package** (`test_claude_vm.py`): `lib/` holds `claude_vm` alone; every core module imports in a fresh
  `python -I` of its own without loading `ansible`, `yaml`, `asyncio` or `subprocess` (`proc.py` alone loads
  `subprocess`), and the package itself imports none of
  its modules; each record refuses a field its annotation cannot hold (`True` as an `int` among them), `plain`
  copies Ansible's values into exact types, `to_wire` puts `format_version` and `kind` first; an adapter's filter
  imports its module only when called and refuses another checkout's `claude_vm`, known by file, not by spelling;
  a replace through `store.py` keeps the file's mode;
  and every file of the system layer's filter folder (`lib/claude_vm/guest/ansible/filter_plugins/`) is an adapter
  that loads nothing of the core when loaded, each of its filters the core's function of that name; every filter a
  role, a play or a scenario calls is Jinja's, Ansible's or that adapter's, and each of the adapter's is called
  (`test_aw_filter_scan.py`).
- **The engine's guards** (`test_aw_guards.py`): every test of a `test_aw_*.py` or `test_control_*.py` file, collected
  as the suite collects it, is marked `engine` and set up with `conftest.py`'s own `aw_home`, made for it alone, and a
  2.x file's tests are not marked; in a pytest of its own, an engine test that runs `ssh` by name meets the stand-in and
  fails, one that reaches past loopback fails though it swallowed the refusal, a variable the session set is gone, and a
  test outside the engine's keeps it, its `PATH` untouched; in the test's own process `Path.home()` is its home without asking for
  `home`, the stand-ins are first on `PATH`, only the listed names are left, a lookup or connection past loopback is
  refused and one to a server on loopback is not; no test file starts `tools/aw` but through the kit, each file read as
  a syntax tree for a call that starts a program, the suite's own launchers among them, given a string, a path built of
  `tools` and `aw`, or a name bound to one, and for an argv written out whose program is Python and a later word of
  which names `tools/aw`, whatever takes it, a stand-in's plan among them (one a comparison reads aside); each stand-in
  is first on a run's `PATH`, and one that was reached fails the test; a run inherits the listed names alone, a test's
  `env=` cannot lift a guard, and `first_on_path` goes ahead of the stand-ins and keeps them, for a run and in the
  test's own process, and takes only a folder of the test's own directory; in a pytest of its own, a `PATH` a test set,
  by its `monkeypatch` or by hand, fails it, and its own `monkeypatch` undone leaves the guard whole; every fixture of a
  `test_aw_*.py` or `test_control_*.py` file wider than a test is named in `WIDER_THAN_A_TEST`, by a syntax-tree scan;
  and `imports_of` refuses a module's name that is no dotted name, in its own sentence, before anything runs. A `Secret`
  (`lib/claude_vm/secret.py`) never shows its value in a `repr`, a `str`, an f-string, `format`, `%` or a log line,
  pickle and JSON refuse it, and a copy is itself; only the modules `REVEALS` names, the transport and the SSH runner,
  read `reveal`, called or kept as an attribute, or named to `getattr` or `methodcaller`. And every pytest a test of the
  suite starts, an engine test's or another, is started through `harness.pytest_command`, which gives it no cache
  and `--basetemp`, a new folder made in the test's own, blocks the cache by both its names, and refuses a folder in the
  checkout however it is reached and words that name a `--basetemp`, an `@file` of words or the cache. A syntax-tree
  scan of every test file sees the helper's own start and refuses the others it can see: a call that starts a program
  named pytest; an argv written out whose program is pytest or that runs it after a bare `-m`; a command line in a
  string, on any line of a script, that runs `-m pytest` or whose program is pytest, bare or quoted, first or after a
  line break, `;`, `&`, `|`, `(`, a backtick, `{`, `!`, a shell's bare `-c`, or `if`, `elif`, `while`, `until`, `then`,
  `do`, `else`, `exec`, `env`, `nohup`, `nice`, `command`, `env-run`, `time`, `xargs` or `timeout`, each with its
  options; `pytest.main`, `pytest.console_main`, `run_module` of pytest and pytester's runs, in the test's own process
  or a `-c` program's; and a `--basetemp` or cache word past the helper. Its known limits, which it does not see: a
  shell's `-c` joined to other flags (`bash -lc`, `sh -ec`); `-m` joined to flags or with its module quoted (`-Im
  pytest`, `-m "pytest"`); `main` imported from pytest, or pytest imported under another name; a wrapper it does not
  name (`setsid`, `stdbuf`, `uv run`); a program in a variable; a redirect before the program (`exec >log pytest`); a
  program's name built in pieces, or passed to a helper of another file that does not name pytest; and `just test` run
  by a test. A pytest left to the temporary folder every pytest of the account shares cleans it as it ends, beside every
  other test's child, and a race lost there adds a warning to its summary; and pytest deletes the folder `--basetemp`
  names as it starts.
- **Filters** (`test_filters.py`, `test_vscode_filters.py`, `test_desktop_filter.py`,
  `test_text_filter.py`): the guest-agent readers, `guest_ipv4` among them refusing anything that
  does not parse as one IPv4 address, the managed SSH config's blocks, VS Code's settings reader (since 1.1
  its plan's own `vscode_setting`, not a filter, though its test file keeps the name), the sign-ins'
  `page_opener`, `plain_text`, and
  `banner`'s block.
- **`aw status`** (`test_status.py`, `test_status_vms.py`, `test_status_hosts.py`, `test_status_settings.py`,
  `test_status_work.py`, in this process; `test_aw_status_read.py`, `test_aw_status_roles.py`,
  `test_aw_status_route.py`, `test_aw_status_live.py`, `test_aw_status_pool.py`, `test_aw_status_hosts.py` and
  `test_aw_status_inputs.py`, aw status run over a fleet folder the test makes): the report's filters on canned
  reads - every value one line of plain text over a corpus of hostile ones, the drift between a VM and its settings,
  the twelve buckets of a day at Proxmox VE 9's resolution and 8's, the ranking and exit code, every line within 100
  columns, of a report holding every state at once, whose every command the one table accepts; statically, what the
  engine can do held to reads. Its screen, driven in process at a stand-in terminal, and aw status at a pseudo-terminal
  of the test's own, read back through `tests/unit/vt.py`, a small terminal: a window the report fits, in colour, one
  short and narrow, a resize each way, Ctrl-C, a dumb terminal and a pipe, the screen and its scrollback ending in
  exactly the finished report, what the run prints once it has last erased its live region (status keeps no log);
  the resize and Ctrl-C runs have the fake Proxmox hold an answer until the test has acted, since a Linux pty takes
  the rest of a run's output without blocking it, and the run could end before the frame it acts on is read. A run that fails part way ends its probes and exits at once. Inside the VMs:
  the probe on fixture trees, in this process (`test_status_vms.py`), each editor's windows by the rows' matches, a
  process under the first it meets, and its editors held to the core's `ProcessMatch` field for field; statically,
  every program it runs one of its fixed list of reads and every file it opens opened to read; aw status over stand-in
  machines its VMs report (`tests/unit/aw_machine.py`), the probe run with the gh and tailscale fakes, a stand-in
  `systemctl` and a fixture tree, every file of each machine unchanged after and the fakes' logs holding only reads,
  status's host key options first on each VM's ssh, then the person's `vm_ssh_options`, and a changed host key said
  for what it is (`test_aw_status_read.py`); what it says of each state held equal to `status_roles.json`, the 2.x
  roles' answers on the same states in check mode, frozen at their last commit, since no role runs them after K28,
  but for a login gh holds whose check failed, said as refused or not checked where the roles said signed out (F15)
  (`test_aw_status_roles.py`); the options as `ssh -G` resolves them; through the
  Proxmox host, a stand-in hop's login, forward and refusals (`test_aw_status_route.py`). A Ctrl-C at the main
  thread as each ssh of the hop's starts, and a run's end as a probe's connection starts, each ssh ended before the
  run ends at once. Every status run in a test goes through the kit, its home the test's own, with an ssh stand-in
  first on its PATH (`aw_machine.py`'s, or `fleet_fixture.refusing_ssh`), so none reaches a VM or this machine's ssh;
  an engine file's (`test_aw_*.py`) own subprocess of status's handler, as the failing-part-way run is, is held by
  `engine_guard`, which guards its process as a run is. WORK
  (`test_status_work.py`): the checkouts' `work` over real throwaway repositories - a worktree under
  `.claude/worktrees/` and one outside the projects directory, a branch with no upstream, a detached HEAD with commits
  of its own, a stash, untracked files - every file of them, `.git` included, as it was after. Each editor's windows
  are counted under the editors list's keys,
  `vscode_windows` kept as 1.0 has it, and the ACCESS line names the editor that is set.
- **What every live output draws with** (`test_live_region.py`, `test_screen.py`, `test_vt.py`): the
  region against a stand-in `Display` - what is printed above it, a frame cut to the screen, a pause and a
  vars prompt each with the screen to themselves, the route, a screen too small, the echo off on a
  pseudo-terminal of the test's own, and from an interactive shell (`harness._in_a_shell`, a bash at a
  pseudo-terminal with job control, its history in the test's folder) a Ctrl-Z and a `Ctrl-\` leaving nothing
  typed on the shell's line or in its history - whose `display`, `prompt_until`, `do_var_prompt` and lock it holds to
  ansible-core's; `Output`, the colour and the words printed to the screen and the log; the lines' cut,
  alignment, palette, bars and durations, none under an hour wider than five characters; and `vt.py`, the small
  terminal the live tests read back through, reading status's and deploy's streams the same cut anywhere. Every
  test that runs something at a terminal opens it through `harness._at_a_pseudo_terminal`, and every live test
  through `tests/unit/live_kit.py`, which gives each run a `HOME` of its own.
- **The live output** (`test_run_view.py`, `test_lint_live.py`, `test_test_live.py`): the model, fed
  as `run/parts.py` feeds it through lint's and test's declarations, with the time given - a running and a failed
  run's frame, colour only when asked for, no line wider than the terminal at any of ten widths, a frame folded to
  its height and what is to come said on one line, the line per step and stage, the summary's head and what failed,
  the title to the run's end, a percentage that never falls and none while a listed stage has no size.
  Then the callback for real: a stand-in deploy, its playbooks named as the real ones, at a pseudo-terminal of the test's own, read back through
  `vt.py` (which counts a frame's wrapped lines, the titles and the bells): the region drawn and
  nothing of it left, with Enter pressed mid-run, the plan and a long report whole, a fact a VM forged unused,
  the switch not inherited, the prompt whole and answered, the diffs of `--check`, 50 by 12, 200 by 60 and a
  resize, Ctrl-C; a failure in a rescue, a loop's failed item, a crashed module and a long output's end said; a
  failure a rescue takes through an import or include dim, and one a rescue filtered out by `--tags` said; a
  failure raised again drawn under its cause, a report's lines kept, NEXT STEPS line for line the stream's; a
  task's file the one the import nearest the play names;
  the log every line the stream logs, in order; a line per step through a pipe; `-v`, no variable and no log
  streamed; and no other tracked file naming the variable.
  `test_lint_live.py` runs the real `just lint` at a pseudo-terminal with `test_justfile.py`'s stand-in linters:
  each check to come until it runs, its last line, no counts, the `CHECKS` table; a check that fails, its end whole, its
  exit code the run's and the checks it left unrun named; and a just that is not the pinned one, its check left out
  and the run done. `test_test_live.py` runs the real `just test` with `test_justfile.py`'s stand-ins, but for the
  real pytest with `tests/unit/live_pytest.py` over a few tests of its own and a stand-in Molecule that says its
  matrix and actions: lint as the run's first stage, every stage to come listed, pytest's count, each scenario a
  step, every line in the run's log, each role's scenario named there and its run titled with the words typed; a
  test that fails, above as it fails by its whole ID and listed, and the stage it left unrun named; a converge that
  fails, its task and Ansible's words above while Molecule cleans up, and why it failed at the end, and an
  idempotence test that fails, the task that changed at the end, each in Molecule 26's order; a deprecation said and
  Molecule's routine notices left in the log; a part whose lines no reader knows ended by its exit code; the lines
  Molecule's own logger writes, which the reader must know; and the plugin writing nothing without its file, and
  ending a test whose xdist worker crashed.
- **The editors' plans** (`test_editor_conformance.py`): every family conforms to the seam and every row of
  `claude_editors` parses; every family's plan of every window case passes the registry, its launch never ZFS's `zed`;
  a refusal leaves nothing beside it; a foreign Zed task file is left and said, and none is written at a helper path a
  task cannot be handed as it is; VS Code opens its workspace, or the bare folder, over the alias, and a row of its
  family whose window starts no Claude terminal writes nothing; the paths are written and launched as `aw code` builds
  them, and with nothing written the window opens whatever `editor_files_dir` names; no write leaves `aw code`'s
  directory or goes into the folders YAML writes itself; each of the registry's rules bites, alone, on a plan built to
  break it; the inputs and rows are held to their types, a row's window match naming its program first; each row's
  match goes to `aw status`'s probe as its fields alone, through `editor_servers`, which `cli/status_inputs.py` calls.
- **Processes** (`test_processes.py`): `lib/claude_vm/proc.py` listing a grandchild in a session of its own
  and ending it with its parent, where a kill of the group left it reparented; a child of pytest's own group
  ended alone, never the group, and a root in the group of the ender's parent ended alone, nothing above the ender
  stopped; a process moved into a run's group spared by `end_under`'s reads; a pid remembered by its start signalled
  only while the process of that start is
  at it, never once another has it; what a root long gone left ended by each process's start, never by the root's
  pid; a root exited, a zombie or reaped, its group still ended - its children moved
  on the moment it exited, and a zombie no longer answers for its group; a table that cannot be read said, the
  group still ended; a kill that stops the tree first, so a worker forked in a session of its own while the tree is
  ended goes with it, its stop sent to what a read named alone, so a member leaving the root's group mid-end is never
  left stopped, and each member of the root's group named by a read with what is under it, so one that calls
  `setsid` after, or a root's exited child forking workers that do, is killed by its pid; none of it left stopped,
  nor killed twice, where a read of the rounds fails or raises, the kill's thread cannot start, a raise comes
  before it has, as it starts or while the caller waits on it, or a `Ctrl-\`
  comes between the stop and the kill; under a run, a worker its parent left found by the mark it carries, with what is
  under it, the mark's value the run's own; a SIGTERM end that stops nothing and reads the table once; an end's one read
  of the table and the environments (macOS's `ps -E`) split as the table alone; `harness._end` on a real playbook with a
  task in flight, its detached worker gone with it;
  `interrupts.install` leaving a SIGHUP ignored on the way in, nohup's, as it is, and its handler raising once;
  and a pytest run with `interrupts.py`'s conftest sent SIGTERM and SIGHUP to its whole group mid-task - one
  process, and a controller with two xdist workers each holding a playbook - ending as interrupted with every
  playbook and its task's worker gone.
- The **tracked-file guard** (`test_tracked_files.py`), both ways.
- **The CI gate** (`test_ci.py`): `CI result` needs every job of `ci.yml` but the canary, runs `if:
  always()` joined with the area stack's gate, and no job of the gate may `continue-on-error`; its script, run as
  GitHub runs it, passes a success or a skip and fails a failure or a cancel, but for the `engine` job, which it reads
  by half from the run's jobs, its latest attempt's, every half the matrix makes (the count it is handed, held to the
  matrix's): each has run and passed. A macOS half GitHub found no runner for (cancelled with no step run) passes,
  named in the run's summary and as a warning (the owner's word of 2026-12-24, "Name it, don't fail"); an Ubuntu one
  fails it, named as an error, as do a half that ran and failed or was cancelled at its limit, one that ended with no
  step but not cancelled (it did not start), a reading short of a half, and, in a cancelled run, a half no runner
  took, worded as the run's cancelling; the reading, run on jobs as the API lists them through a stand-in `gh`, says
  how each half ended. **The engine's tries**: `tries.yml`, on `workflow_run` when a run of CI ends, re-runs a failed
  run's failed jobs at its first or second attempt when each is a half with no runner or `CI result` and the run is
  the newest of its concurrency group, so that a re-run's job takes the cancelled one's place among the commit's
  checks; its script, run through a stand-in `gh`, re-runs no run with another failure, a half cancelled at its limit
  or one a later run of its concurrency group superseded, says a refused re-run as a warning, and it checks nothing
  out, reads the run's branch from its environment alone and starts no line with a job's name.
  In every workflow a status function (`always()`, `success()`,
  `failure()`, `cancelled()`) is called in an `if:` alone, where GitHub reads one: anywhere else it refuses the whole
  workflow, so the gate's verdict learns of a cancelled run from a step `if: cancelled()` that sets `CANCELLED` in the
  job's environment. Every job's `if:` is the gate
  (`!(startsWith(github.head_ref, 'stack/') && startsWith(github.base_ref, 'stack/') && github.event.pull_request.head.repo.full_name == github.repository)`),
  joined after its own condition where it has one, and each is read as GitHub reads it for a pull request of the
  repository's own from `stack/` onto `stack/` (no job runs), one from `base-first`, one from `stack/` onto `main`,
  one from another branch onto `stack/` and a fork's from `stack/` onto `stack/` (every job runs), a push, the
  weekly run and a manual run ([§12](ci.md)). Every Molecule scenario names the one image pinned by digest, the shared configuration none, and the canary runs that image's repository at `:latest`. The
  `engine` job runs `just test engine` in two halves on a macOS runner named by its version, never `macos-latest`, on
  `requires-python`'s floor and the setup action's default Python, and on the other jobs' Ubuntu on the floor alone,
  since the `unit` shards run the same tests there on the default, which the test holds too. It is held whole: no
  key but its name, the gate, runner, limit, matrix and five steps (the third pulls the guest helper's floor
  on Linux; the fifth runs `tests/unit/test_processes.py` on macOS in the first half, `proc.py`'s tests, which no
  engine file holds), so no other `if:` skips it and no `env:` narrows it; its limit is its row's system's, 35 minutes on
  macOS and 25 on Ubuntu, about twice what a half should take there, never one number for both; and above the jobs,
  the workflow's own `env:` holds the two colour variables alone, it has no `defaults:`, and its `on:` takes every
  pull request.
- **The shards** (`test_shards.py`): `--shard` collected as each CI shard collects it - three
  shards that between them run every test exactly once, and the tests that share a fixture's run in one; the shard
  function, over any units and count, gives each unit one shard and keeps the loads within a unit's weight; every test
  of the engine's files, and no other, is marked `engine`; every name an `EACH_WORKER` lists a module-scoped fixture of
  its own module.
- **The sign-ins, destroy and code** (`test_aw_signin_claude.py`, `test_aw_login.py`, `test_aw_destroy.py`,
  `test_aw_release.py`, `test_aw_code.py`): each through `aw`; the modules the helper packs, the save's unpack and the
  notes in `test_aw_carry.py`, `test_aw_handoff.py`, `test_aw_export.py` and `test_aw_session_notes.py`.
- **Layer 2's steps** (`test_aw_claude_settings.py`, `test_aw_github_credential.py`, `test_aw_clones.py`,
  `test_aw_claude_install.py`, `test_aw_tailscale.py`): Claude Code's settings and Remote Control, GitHub's credential,
  the clones, Claude Code's install and Tailscale, each on stand-in machines; `test_tailscale.py` holds the role's
  `system` entry, and `test_harness.py` the harness's own guards.
- **The repository sync** (`repo_sync_cases.py`, run by `test_aw_repo_sync.py`): the match by origin and its one line, said only for a run
  started in another repository; send-pack's lines from this machine's refs alone, a name that could be read as another
  line or an option left out; the bound, git objects and files, the changes all or none; the selection over a made-up
  checkout of 22 files, file by file at any depth by git's own matcher, `.worktreeinclude`, and tier 0 held to
  `tests/check_no_local_files.sh` over 41 names and its count of patterns; the estimate, a VM's commit this machine
  lacks left out. Then the send and the apply against scratch repositories, every row of the branch table - a branch
  never pushed, one amended and one reset back here, one the VM is ahead on and one it committed to aside, a branch a
  worktree there has out or bisects, a run that sent and died before its apply, a shallow clone's refusal (exit 1 from
  git 2.56, 255 from 2.43) - `send-pack` writing nothing here and running no hook, the ignored files written only
  where the VM has none of its own, removed only from the same folder, kept out of `git status` by the exclude block,
  never through a link; the changes not committed, unstaged, the VM's own keeping its tree, a run stopped part way
  finished by the next; and the apply's fixed git verbs. `test_aw_repo_sync.py` runs aw code's reads and writes,
  `--session` through the sync, and `test_aw_guards.py` holds that no run carries the developer's repository.
- **The fleet's locks** (`test_aw_locks.py`): two runs on two machines side by side, a second run on one machine
  refused at once naming the first and leaving no job, a run naming no machine refused while either runs; a run whose
  kind is `none` (`--check`) takes no lock; a holder killed outright holds nothing; a lock file never removed, moved
  or written over; `exclusive` and the runs refuse each other. `just clean` refuses while the fleet's lock is held,
  keeps every lock file, walks no link below the state folder and keeps a job made a moment ago (`test_justfile.py`).
- **The agents' server's runs** (`test_aw_mcp_jobs.py`, `test_aw_mcp_cap.py`, `test_aw_mcp_login.py`): each run tool
  starts `aw <verb> --detach` and returns when a page waits, `job` reading on from there to the run's end; a job
  outliving its call and its server; `cancel` stopping a run this server started, and refusing a terminal's and another
  server's by name; the cap on the VMs agents' runs may create, refused before any job is made; GitHub's one-time code
  handed in the tool's result and in no file of the run's.
- **The agents' server's confirmations** (`test_aw_mcp_confirm.py`): `destroy`, `release` and `settings_set` ask in a
  dialog that wants a code with the names, and nothing runs for a decline, a cancel, a generic hook's answer or other
  words, and a release of a VM is the run's refusal with the `destroy` line;
  `init` and `install` ask in Claude Code's own prompt; the settings an agent may ask for are the settings table's
  column `agent`.
- **The agents' server** (`test_aw_mcp_tools.py`, `test_aw_mcp_server.py`, `test_aw_mcp_register.py`): every verb a
  tool or a reason in the table, every option of a tool's verb one fate, each schema valid and its patterns the
  table's; the server driven over stdio by the SDK's client against a checkout of its own and a stand-in `aw` - a
  run's environment the allow list, its standard input `/dev/null`, a session of its own, a refusal per call and never
  an exit; `aw mcp`'s registration with a stand-in `claude`, never the real one or `~/.claude.json`.
- **`aw init`'s answers** (`test_settings_filter.py`): `lib/claude_vm/init.py`'s rule for each kind of answer, the
  accepted ones in their normal form and what each refuses, and a value written into YAML text in place of the example's
  line, read back whole.
- **The fake Proxmox's harness**: running a fake on a loopback port, the fake Proxmox and its certificate
  (`_fake_pve`), `_pve`, a VM made in it (`_pve_vm`), its request log
  (`_pve_requests`) and the fleet `aw status`'s tests read (`fake_fleet`) live in `tests/unit/harness.py`, shared by
  every module that runs against the fake; each file keeps its own `fake_pve` fixture.
- **The Proxmox API's certificate** (`test_proxmox_trust.py`):
  `lib/claude_vm/trust.py` against made-up PKIs served on loopback, checked strictly, as every Python the project
  runs on checks: the certificate that makes the API verify picked from this machine's store, the host's CA and its
  node's own certificate, a CA without key usage refused, a key or a block that is no certificate never kept, and
  what the address presents told from the host's own. The HTTP client the modules use verifying against the file kept, and `aw status` saying a
  certificate that changed; every API request that carries the token following no redirect is
  `test_aw_pve_reads.py`'s and `test_aw_transport.py`'s.
- **Patterns and units**: `test_anchors.py` (every pattern that holds a value to a shape - in a `match`, `search` or
  `regex` test, in Python, or in a `*_pattern` variable - ends at `\Z`, never a `$` a trailing newline gets past, a `$`
  last in a closing group included; the values a VM or a setting supplies refuse one; and no Jinja string literal of
  a file Ansible reads holds a backslash written once but `\n`, `\t` or a quote's where
  Ansible decodes it - a conditional's, `break_when`'s and `debug`'s `var` among them, a `{% %}` block's or a template
  file's, never one inside `{{ }}`, whose backslashes Ansible's lexer escapes first - the rule held to Ansible's own
  templar), `test_remote_control_unit.py` (Remote Control's service unit, rendered in process by layer 2's
  `render`, byte for byte the text 2.5 shipped for a VM's values, kept verbatim in `tests/unit/units/`, since a service unit that changed is restarted; a value systemd would split or expand quoted as systemd reads it;
  the path unit is not held, since a changed one is only reloaded, while the service is stopped).
- **Smaller ones**: `test_var_names.py` (no task var
  named like a register or fact, in any playbook or role), `test_cloud_init_wait.py` (a first boot
  that failed is said with what failed and how to build the VM again), `test_gathered_facts.py` (no
  tracked file reads a fact by its top-level name, and every `ansible.cfg` a run reads, the tests' own
  through `harness.ansible_config`, leaves facts out of the top level), `test_remote_tmp.py` (with
  pipelining, `tasks/remote_tmp.yml` makes the `remote_tmp` the run is configured with before a module
  would make it and warn, and the guest play, which runs modules as root, imports it before its roles),
  `test_ansible_config.py` (pipelining for the local connection too, and no inventory
  plugin that runs code), `test_galaxy_install.py` (a failed Galaxy request is retried, and every dependency of
  a pinned collection is pinned), `test_pins.py` (the VM's uv never older than the controller's), and
  `test_sudo.py` (passwordless sudo off takes away cloud-init's rule as well as the role's, keeps a new
  cloud-init instance from writing it again, takes the user out of the groups that reach root, and every play
  becomes root through `/usr/bin/sudo` with the VM's password).
- **`just clean`** (`test_justfile.py`): in a checkout the test makes, the fleet's ended jobs and status cache
  removed, a job whose lock is held, the lock files (the same inodes), the vault's two key files, `client.yml` and the
  fleet's folder kept byte for byte through `clean`, `clean logs` and `clean env`, and another checkout's `.aw` below
  the top never entered; the whole refused, nothing removed, while a run holds the fleet's lock, and a run that locks
  started meanwhile refused; with no Python environment, the rest cleaned and the state folder said left. In this
  process, a link at `.aw/state`, `.aw/state/jobs` or `.aw/state/locks` into the fleet's folder walks nothing and
  removes nothing there (a linked locks folder said in one line), and a free job made a moment ago is kept.
- **The justfile** (`test_justfile.py`): the real `just`, at least the pinned version, run against
  stand-ins - on macOS under `/bin/bash`, 3.2, so the scripts keep to what it has. Statically, over `just
  --json`: no recipe has a dependency (which `JUST_NO_DEPS` would skip), no assignment starts a program,
  nothing is unstable and no `.env` is read, every public recipe has a `[doc]` and every parameter its
  help and a literal pattern, the VM recipes share one name pattern, no parameter is named like an
  assignment, `self` passes on every setting, and its
  `minimum-version`, `just_pin` and CI's `JUST_VERSION` are one version, every SHA256 of the setup action beside
  it; each refusal of a Python below the floor names the ansible-core minor `pyproject.toml` pins as its reason, and
  ruff, as `pyproject.toml` sets it, says a helper defined twice in a module (F811); the action's step run for each runner's system against a stand-in `curl` and `tar` - each system's archive
  held to its own SHA256 by the step's own comparison with `shasum -a 256`'s digest, beside a `sha256sum` that only
  records its words, since the step asks none and any call of it shows in the calls each run is held to, never
  unpacked when it is not that one or when its pin is empty or a digit short, and a runner with no
  archive pinned failed before anything is downloaded. Run: the vault and collections
  checks, each before any playbook, and the rules with `JUST_NO_DEPS` set; a run from another checkout
  refused, and run from a subdirectory, from the checkout spelt in another case and from a copy inside
  another work tree; every VM recipe passing its names as one JSON extra-var and none
  without, refusing a name outside its characters (quotes, `$(...)`, `{{ }}`, a newline, non-ASCII, a
  leading `-` or `.`) before anything runs, and `deploy`'s question for a stage where the names go,
  each answer run as if typed and none taken without a terminal, but none for a recipe's name (`test`); `code` one VM, its
  `--project` after `tools/check project` and its `--session` after `tools/check session`, each as its own
  JSON extra-var, refused outside its characters and never run as code, and taken by `code` alone; each
  stage, `--check`, the sign-ins and `--start` running their
  playbooks, `deploy` alone exporting the live output's title, an option before or after the names, and anything a recipe does not take - an unknown option,
  a stage, a setting, make's `TAGS=` - refused; `--tags` beside names and refused without them, with the
  stages that have none, and outside the six roles; `just` and `just help` listing every recipe and
  option, every word a `*` parameter (never `NAME=''` in the listing) and a second word after a recipe
  that takes one refused, never run as a recipe; each run logged to its own file, never named after a VM, `LOG_DIR=` off, an `ANSIBLE_LOG_PATH`
  of your own kept, old logs pruned and nothing else; a run with no terminal turning the desktop steps
  off, and Ctrl-C that the playbook survives ending the run well, `init`'s first playbook included, on
  the five recipes whose playbooks prompt, which carry `[continue]` (and the control: without it, just exits
  130); `vault`, `install` (the lock into
  `PYTHON`'s environment, or the checkout's own made with uv when none is brought, `--lock` alone, the
  stale-script repair, a Python that is no virtualenv refused by every recipe, the collections in the
  checkout's own folder, and `just clean env` deleting only that folder), and `init` from the questions to the checks - the `.vault_pass` its questions
  just made found, the values given as one JSON extra-var, a relative secret file where `just` was
  started, and the token secret refused in every spelling without being said; an exported name changing
  nothing; `tools/env-run`, which every local hook runs through, and its `--bin`; `vagrant`, `lint` (its
  parts, each linter's failure failing it, and the hooks skipping what lint runs itself), `test` (lint
  through `self` only without parts, each part, every role scenario, `--role`, and a failing part ending
  the run) and `docs`.
- **The commands named** (`test_commands.py`): every `just` command the playbooks, roles, wiki,
  README, CLAUDE.md, CI and the justfile's own messages tell a person to type, read with a placeholder
  where Jinja, an f-string or a shell variable splices a value in, is one the justfile takes, over `just
  --json` - the settings before it the justfile's, its options the recipe's own and their values ones they
  take, no `NAME=value` after the recipe, no misspelt part, no second recipe chained to it - and no misspelt recipe
  is left outside the pages that tell the history, nor make's spelling of an option (`TAGS=`) on a line
  that does not say whose it is.
- **The wiki** (`test_docs.py`): the generated pages current, and the wiki whole and the same on GitHub as on
  the site; [This wiki](../development/docs.md#what-the-tests-hold) lists each check.
- **What a release must keep** (`test_persisted_names.py`): the names runs have left on the VMs, on the Proxmox host
  and on this machine - tags, markers, drop-ins, the managed SSH config's blocks, the files `aw code` keeps on a VM -
  each held whole, as a variable's value or its exact line, so a new name that contains the old one fails too.

### A golden template's tests

`test_golden.py` holds each `image` entry point to what it may read (a static walk of every expression it reaches, over
the real roles, each literal read as Ansible reads it), and the digest to what it hashes, and runs the generalise play
and its check of which machine it is on against a stand-in machine; `test_aw_engine_golden.py` the record, the base's
identity, the choice of template and the build against the fake Proxmox; `test_proxmox_golden.py` each check of
`proxmox.py`'s helpers the engine calls (which golden a VM clones, which build VMs are left over, which goldens are
collected, what a person's own template lacks), case by case. A guard holds `proxmox_template_golden` off everywhere
else.

## 11.2 Role scenarios — `just test role`

One Molecule scenario per role at `roles/<name>/molecule/default/`, inheriting the driver from
`.config/molecule/config.yml`, which turns pipelining on as `ansible.cfg` does: without it each task put its
module into the container, ran and removed it one `docker exec` at a time, and the ten scenarios took 16%
longer. Each names its own platform, a container named after the role, since Molecule replaces a list rather
than merging it - and the fake APIs a port of their own - so that `just test --jobs 4` can run them, and the
playbook scenarios, that many at a time (`tools/molecule-lanes`, the longest first): every scenario took 28
minutes one after another on an 8-core runner, and 7.5 four at a time, the provision scenario (gone with K24) alone the floor. The
shared file turns Molecule's dependency step off: `just install` puts the collections in and `just test` checks
them first (`tools/check collections`). Each runs create → prepare → converge → **idempotence** → side_effect →
verify → destroy.

Every scenario, the playbook scenarios too, waits for its containers to boot before a module runs in them. A
container runs systemd as PID 1, and Molecule's create returns as soon as it has started, before the boot is over.
That boot empties `/tmp` (`systemd-tmpfiles-setup.service`, from `D /tmp` in the image's
`/usr/lib/tmpfiles.d/tmp.conf`, Ubuntu's and Debian's alike), where a module's payload is unpacked and read from while
the module runs: on a busy CI round five scenarios lost their first module's payload that way, `FileNotFoundError` for
its zip, then `No start of json char found`. So each `prepare.yml`, the first playbook after create in every
scenario's sequence, imports `tests/molecule/boot_wait.yml` first. It is
one play that gathers no facts. Its `raw` task, which sends no payload, asks `systemctl is-system-running --wait`
again each second until it says `running` or `degraded`, 120 s at most: at the very start of a boot systemctl cannot
reach systemd yet, or says `offline`. Then an assert names any container that did not boot and what systemd said. A
container already booted costs it a fraction of a second. `test_ci.py` holds every scenario to it, and runs the
wait's script against a stand-in `systemctl`.

A role scenario's side effect runs the role where it must refuse through one task file,
`tests/molecule/refused.yml`: the role inside a `block`/`rescue`, then an assert that the failure was
the role's, at the task named where one is, with a message that matches every pattern the case gives.

`vscode_server`'s side effect takes the forwarding away three ways, each in a drop-in of its own,
runs the role over it, asserts the failure names the setting and the file, and removes the drop-in
whatever happened: `AllowTcpForwarding no` sorted before the role's drop-in, `DisableForwarding yes`,
and a `Match User dev` block sorted last that limits forwarding to the remote direction - the case a
global `sshd -T` cannot see. Where `/proc/sys` is writable (the container is privileged, and the run
is told that no virtualisation type is a container's) it runs the role with the watch limit one above
the kernel's: the run writes the file and applies it; the kernel's own put back by hand stays through a
second run, which writes and applies nothing; and the kernel's own is left whatever happened. Then it
runs the role switched off and asserts both files are gone, and
switched on again for verify, which reads the drop-in, the sysctl file and `sshd -T` (forwarding on,
converge's keepalive values in effect).

`dev_tools`' converge installs one global npm package, `cowsay`, which verify runs, and its
idempotence run installs nothing again. The side effect runs the node tasks over it named alone and at
the version npm lists, and asserts npm was asked to install neither.

`tailscale`'s scenario runs two VMs - one that never had Tailscale and one where it was installed and
signed in by hand - with the real package and daemon, log upload off, and the stand-in `tailscale` in front
of it from `prepare` on. Molecule's `check` stage runs converge in check mode before converge, as every
VM meets the first `aw deploy --check` after the upgrade. The side effect sets back a hostname changed behind the
role's back with one `set`, turns Tailscale off twice (removed once, then nothing) and on again, and makes
`pkgs.tailscale.com` unreachable: the install fails at the package, the repository comes back out, `apt`
still works, and turning Tailscale off removes what the failed run left. Verify reads the conffile -
`PORT` kept beside the role's `FLAGS` - the daemon's flags and the drop-in in effect, finds the key in no
file (searched for with the needle on stdin, since sudo logs a command's environment), no connection of
`tailscaled`'s, and the hand-installed VM as it was.

`common`'s prepare installs stand-ins for four of the units `common_masked_units` names - a running
service and a waiting timer, a listening socket and its service, and snapd with no snap installed - takes
away the image's own apt cleanup (`docker-clean`), and leaves a package in apt's download cache. Verify
finds the stand-ins masked and stopped, none of them failed, no mask made for the two units the container
never had, and no package left in the cache, `sl`, which converge installs, included. The side effect
finds nothing in the timer's journal about a failure (converge stopped it before it masked it), masks the
timer while it waits, which fails it, gives snapd a snap and runs the masking again: the timer is cleared
and snapd is left running.

The same scenario installs a stand-in for a service a user adds to `common_enabled_services`, and one
for `qemu-guest-agent` in `/etc/systemd/system`, not bound to the guest-agent port as the package's unit
is. Converge starts the first and, with no port in the container, leaves the agent stopped; the side
effect finds it stopped, gives the role a stand-in for the port and runs its services again, and verify
finds both running.

The side effect then puts a line of the user's own into `/etc/tmux.conf` and runs the tmux tasks with
`common_tmux_settings: []`, which takes the block out and leaves that line alone, then as converge ran them.
Verify finds the block back beside the user's line, the file still 0644, and a tmux of its own loading the
file with no error and each setting in effect, the user's among them.

Last, the side effect adds the person's keys over a keys file that holds more, through a `~/.ssh` that is a link
to a folder of the user's open to all: both lines of the listed key, the first with options in front and another
comment, become the listed form, the line of a key not on the list is kept (directly before one of them, which a
pattern that reached over a line's end would take in) and so is a line of the key commented out, a real key's line
becomes its listed form, whose options hold a backslash, as written, the folder the link names is made 0700 and the
file 0600, the user's, and a second run changes nothing. Converge lists that real key too, whose base64 holds `r`,
`n` and `+`. A
listed key that is no public key is refused, and so are an item of two lines, one commented out and a key listed
twice. Then `~/.ssh` is put back as converge left it, for verify to find the listed key there.

`proxmox_vm`'s scenario is the interesting one: it runs against the fake PVE API and asserts the VMID
came from Proxmox (9001, the next free one) and that the address came from the VM's own NIC —
`192.0.2.51`, not `172.17.0.1`, which would mean the docker bridge was picked up. It asserts the
exact clone, config, resize, start, shutdown and delete requests, the deletes in a destroy pass of
its side effect. That side effect also proves the ownership guards: an untagged VM and the template are refused by both provisioning and
deletion without a single config write reaching either, and a VM left tagged but unconfigured — what
an interrupted run leaves — is repaired; and a minimum memory of 0, or one above the memory, is refused
before any request is made, while converge's 2048 reaches the settings call as `balloon`.
`proxmox_template`'s side effect runs the role against a
VMID the fake `/etc/pve/.vmlist` places on a second node and asserts the refusal names that node and
that no build started.

## 11.3 The playbook scenario — `just test system`

| Scenario | What it proves |
|---|---|
| `system` | the engine's system play, `playbooks/system.yml`, against a container standing in for a machine, converged by its layer-1 child as the engine starts one, never by Molecule's own Ansible: `just test system` ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)) |
| `marker` | the engine's adoption marker as root: the helper's `marker-read`, `marker-write` and `marker-remove` run on a container standing in for a machine through the helper's script, as the engine sends it: `just test marker` ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2), "An adopted machine's marker") |
| `keeper` | the add-on's keeper of Claude's sign-in in a transient unit, as root: the helper's `signin-start`, `signin-end` and `signin-watch` and `keeper.py`'s writer run on a container that boots systemd, against the engine's stand-in `claude`: `just test keeper` ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2), "The keeper's unit") |
| `account` | the add-on's automation account `aw-auto` as root: the helper's `account-make`, `account-keys`, `account-end` and `account-drop` run on a container that boots systemd, against a real `sshd`, `sudo`, `logind` and `userdel`, through `docker exec` and through the container's own `ssh`, experiment X73's five items end to end: `just test account` ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2), "The adopted machine's automation account") |
| `job` | the add-on's job unit under the systemd of a container that boots it: the card's own unit text, `main.py` and `exit.py`, and the service's starter as the service's account, two jobs at once, each in its unit, neither reaching the other's folder: `just test job` ([§16.11](engine/11-control.md#1611-control--what-exists-only-with-a-control-vm)) |
| `controller` | the add-on's controller role, `roles/controller/`, converged on a container that boots systemd, against a release laid there: the accounts, folders, tree, files and every unit of `names.UNITS` as `lib/claude_vm/control/install.py` makes them, then the sockets, `sshd`, the updater's key files, the kick, a job asked of the service and three updates live, the last refused, and `control`'s hand-over steps, each stopped or refused and run again, over a tailnet stood in: `just test controller` ([§16.11](engine/11-control.md#1611-control--what-exists-only-with-a-control-vm)) |
| `on` | `aw control --on <machine>` run whole, as the person runs it, from a container standing in for the computer at a pseudo-terminal, against a fleet with no Proxmox host: the controller installed on a container that boots systemd from a release of its own repository and signed tag, its secrets stored, the tailnet joined and this computer enrolled through stand-ins, the passkey registered through the controller scenario's browser stood in, and three adopted machines handed over, one of them off and one refusing the controller's login, both finished by the run again, M-4's and X72's cases checked on each, and the controller's machine as the `controller` scenario checks its own and still the person's: `just test on` ([§16.11](engine/11-control.md#1611-control--what-exists-only-with-a-control-vm)) |

K24 deleted the `configure`, `image` and `provision` scenarios with the 2.x plays they ran; the engine's own tests
carry what they held.

A scenario of `molecule/` leaves no volume behind. The image declares `/run`, `/tmp` and `/sys/fs/cgroup` as volumes,
so each container a scenario makes has an anonymous volume at each that no tmpfs or bind mount there replaces, and
the docker driver's destroy keeps them unless the platform sets `keep_volumes: false`: each run left them dangling on
its lane. Every platform of every scenario here sets it, and destroy removes them with their containers, and nothing
else: a volume no run of the scenario made is never touched. `tests/unit/test_aw_guards.py` holds each
`molecule/*/molecule.yml` to it. The role scenarios of §11.2 do not set it.

The `system` scenario runs no play of Molecule's own on its container. Its `converge.yml` is one task on this machine,
`molecule/system/converge.py`, which makes a job and its run's directory in a fleet home of the scenario's own,
writes the play's variables through `lib/claude_vm/guest/system.py`, files a made-up key under the machine's identity
(layer 1 asks for one, and the test-only connection never reads it), and starts layer 1's child through `layer1.run`
with its test-only connection, `community.docker.docker` to the container, and the folder of collections the
scenario's own Ansible was given, which the configuration names in place of its empty one (the product's needs none,
[§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)). The task is changed exactly
when the play changed something, so that the idempotence stage holds the second converge to no change; `verify.yml`
reads the driver's record of each converge, the first having changed the container, then what the three roles left
there. Between them, `side_effect.yml` first holds whether a configure leaves layer 1 out: `molecule/system/skip.py`
asks the helper's `present` on the container through `docker exec`, as a converge's end and then the next configure
ask it, and `guest/desired.py`'s `decide` starts no child; with a package of `common`'s taken off by `apt-get`, it
names the package, and the driver's converge that follows puts it back. Then another release's helper put at the
installed helper's path is replaced by the next converge, a change, and `verify.yml` holds the file to the digest the
driver's record names, root's with its folder, mode 0755 (card F9). Then it holds the person's keys
([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2), "A person's keys"): two keys the list does
not name put on the account, one commented out too and two lines of the second whose comment or forced command names the
listed key, are kept by a third converge that changes nothing; taking a key off is the key lines' verbs' (card J19),
held by `tests/unit/test_aw_keylines.py` and `tests/unit/test_aw_keys.py` on real files, F30's stand-in machines and,
on a lane, a real `sshd`. Last, `verify.yml` builds an image's system
layer on the container ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2), "An image"): a
login of each kind the scrub deletes (a gh login it refuses, as the image scenario held until K24) and a host key put there,
`molecule/system/image_build.py` runs the system play under the tag `image` and then `image.generalize` whole, told the
machine is a container and its run given the test-only docker connection as `converge.py` gives the system play's, and
no host key, no login and no identity is left.

The `marker` scenario runs no play on its container either: `molecule/marker/driver.py`, run here with Molecule's
Python, runs the helper's script for each of the marker's verbs in the container through `docker exec`, as root or as
the account `nobody`, and reads each answer as the engine reads one (`lib/claude_vm/guest/marker.py`'s `read_outcome`
and `changed_outcome`). Its converge writes the marker, the task changed exactly when the verb says it changed it, so
that the idempotence stage holds a second write of the same bytes to none. `verify.yml` runs root's half of
`tests/unit/test_aw_marker.py`, which a test's own account cannot make: the folder made root's at 0755 and the marker
root's at 0644 under a umask of 0077, read back as the account; a link at the name replaced, its target's bytes and
time kept; a FIFO replaced; a directory refused, written or removed; a link's remove refused; a character device, a
block device and root's 0600 marker unreadable to the account; and `molecule/marker/race.py`, the helper's own
`marker.py` and its reading half `marker_read.py` copied in, two writers replacing the marker as fast as they can while
the account reads it by `marker_read.py`'s read, aw status's probe's too, no read
seeing anything but one marker whole or the name replaced between its look and its open, and no temporary file left.
Root's half of `tests/unit/test_aw_marker_swap.py` follows (card L20): `marker-look`, `marker-swap` and `marker-drop`
on the walk from the container's own `/`, each read as `seen_outcome` and `swapped_outcome` read one: a swap over no
marker making the folder and the marker root's under a umask of 0077, root's token the account's read's, a swap or a
drop with a stale token refused with the token now there, a link at the name kept by a drop and replaced by a swap, and
a `/var/lib` others may write, a folder another account owns, a link and a file in the folder's place each refused by
all three verbs with nothing written; then `molecule/marker/swap_race.py`, two processes as root released at one
moment to swap with the one token both read, 300 times over a marker and 300 times with no folder, exactly one
changing the marker and the other refused with the winner's token each time (X75's B2 and B5), and a plain write
killed by SIGKILL before its rename, whose temporary file the next swap sweeps while a live writer's is kept (C1).
It runs on the one image of every scenario; `MOLECULE_IMAGE` runs it on Ubuntu 22.04's or Debian 12's.

The `keeper` scenario runs no play on its container either: `molecule/keeper/driver.py`, run here with Molecule's
Python, makes the account and gives it the engine's stand-in `claude` (`tests/unit/aw_signins.py`, beside
`tests/unit/servers.py` and `tests/molecule/fake_claude.sh`, copied in), the converge changed exactly when the account
was made. Its `verify.yml` runs the keeper's cases in a transient unit, the helper's script run as root through
`docker exec` and `keeper.py`'s `UNIT_WRITER` as root with the code on its standard input, each answer read as
`keeper.py` reads it: the start, the attempt's folder and files root's and the account's group's at their modes, the
short page claude printed and the full one with its port, read back from the record; the unit `Type=exec`, its network
not sandboxed, claude the account's with the pipe as its input, and its port reached from the machine; a second start
refused while the first waits, naming it; a code accepted, judged by claude's words read through the output held open
after the cleanup removed it; a refused code ending the attempt at once, nothing asked again; the whole code asked again
only while claude still runs; then, on that attempt, a code given with another invocation refused (3), `in` swapped
for another pipe held open by a reader of the scenario's refused as not claude's input (5), and a `signin-end` with
another invocation refused, each with nothing written, claude asked nothing and the unit as it was; then `signin-end`
stopping it; the runtime limit ending an attempt and a late code refused; a `signin-watch` and a `signin-end` after that
end telling the login file as it was at the start (dated 2000) from one written since with the same date, and from none;
the browser's return to the callback, held to the attempt's port and state by `keeper.callback`, read by `signin-watch`;
a name already taken told by the unit loaded after `systemd-run`, and another failure of it by its own words; and after
each, no unit loaded, no folder and no process of the account. It runs on the one image; `MOLECULE_IMAGE` runs it on
Ubuntu 22.04's (systemd 249) or 26.04's (259).

The `account` scenario runs no play on its container either: `molecule/account/driver.py`, run here with Molecule's
Python, installs `sshd`, `sudo` and `logind` in its prepare, with sshd's per-source penalties off where OpenSSH has them
(9.8 and later: the cases' refused logins, all from one address, would shut out the logins after them), with three keys
of root's (the person's, a controller's, an old one's) and two accounts of the owner's that take the person's key, one
with `sudo` and one without; its converge runs `account-make` as root with the person's key, changed exactly when the
verb changed anything, so that the idempotence stage holds the second to none. Its `verify.yml` runs X73's items, each
answer read as `lib/claude_vm/guest/account.py` reads it: the account's entry, its password field `*`, its rule `0440`
passing `visudo -c` and read by `sudo -l`; item 1, a copy of the person's key planted in `authorized_keys2` removed when
the keys are made the controller's over every file `sshd -T` names, the person then refused; item 2, the person's
connection opened before, with an `ssh -L` forward a connection runs through, ended by `account-end` run from the
controller's own session, which stays, with what that session started (in the background, through `setsid`, as root
through `sudo`, and one ignoring SIGTERM), and then, after the account logged in from two fixed client ports and out,
the controller's session ended as root while the owner's own login from the first port and another service's connection
from the second stay, then the controller's login served by an `sshd` the owner started by hand in their own session
ended while that session and that `sshd` stay, then the controller's login ended while the owner's from the very same
client endpoint, to another of the machine's addresses, stays; then, beside both keys, a login of the person's gone
whose `closing` logind session runs on with a `setsid` job and a root one through `sudo`, both ended; an `sshd` started
from a login of the person's that serves the owner and a kept login of the controller's, refused whole (`shared`) from
that kept login's side and as root, then, the kept one gone, refused still from a login below that `sshd` and from what
a login of it left behind (`setsid -f`, its `ssh` gone), and ended as root, the person's login and that `sshd` gone
while the owner's stays; a login of the person's gone that left an `sshd` of its own and two jobs in its `closing`
session refused (`shared`) from the controller's login below that `sshd`, then ended as root with all it left; and the
ending run without `CAP_SYS_PTRACE` refused (`unseen`) with the person's session left; item 3, the person's keys put
back beside the controller's and the person's login proved, then the person's alone and the controller's sessions ended;
item 4, an owner's account without `sudo` changing nothing and one with it taking the account over; item 5, a drop
stopped by a unit that starts the account's processes again leaving it expired with no rule and no key, which
`account-make` then makes whole, then `account-drop` refused from the account's own session, then, through the owner's
`sudo`, its grant taken first and its processes ended, a root one a login left through `sudo` too, while three logins of
the owner's that each hold a process of the account's (`sudo -u`, `sudo -iu`, `su -`) stay whole, the account, group,
home and rule removed and its files swept from `/tmp`, `/var/tmp` and `/dev/shm`, nothing of its uid left anywhere, and
the next account made taking the freed uid with nothing of it; last, an account of the name the product did not make
refused by name by `account-make` and `account-drop` alike, nothing of it changed; and `control --on`'s `aw-bootstrap`
made by `bootstrap-make` through the owner's `sudo`, the computer's key in and root with no password, made again
changing nothing, and kept out once the hand-over's expiry is set (card L20g). CI runs it on the one image and again on
Ubuntu 26.04's (systemd 259, whose logind names every session `c<N>`, and OpenSSH 10), pinned by digest;
`MOLECULE_IMAGE` runs it on another systemd.

The `job` scenario runs no play on its container either. `molecule/job/driver.py`'s setup makes the service's and the
jobs' accounts, the jobs' folder theirs at the mode the starter asks (`aw-service:aw-job` 2700), uv's own CPython of
this checkout's version, installed first where uv has none, with the few packages the job's modules import and its
`lib/` (the image's own Python is older than the floor; uv's build carries its own libraries, where this checkout's
interpreter may not run in the container: CI's, from `actions/setup-python`, finds its `libpython` only through
`LD_LIBRARY_PATH` and needs the runner's newer OpenSSL), and the card's units as `lib/claude_vm/control/job/units.py`
writes them, a drop-in giving the template
`molecule/job/work.py` to run, the card's `main.main` with the scenario's three kinds of work and the add-on's own
deploy; the converge is changed exactly where anything it writes differs from what is there (a copy, a unit, the
folder's mode, the accounts). `verify.yml` runs `molecule/job/service.py` as the service's account: it makes each job's
folder as the jobs' hook makes one and starts it through `starter.Units`, first a job that holds until its stop, with a
child of its own, a file in its `/dev/shm` and a run's directory made by `tempfile`, whose runtime directory the service
reads while it runs (0700, the jobs' account's, on a tmpfs, and the holder's `TMPDIR`, `HOME` and the run directory's
parent; a core of the holder or its child keeps no memory), then one that tries the holder's folder by every road a job
has to it, through `..` from its own descriptor (list, append, create, replace, rename and remove, and the same through
an `O_PATH` open of `..`), through the holder's `/proc/<pid>/fd`, through the holder's runtime directory (read and
written, and not seen), through the holder's child's `/proc/<pid>/root` and `environ` (which only `PrivateUsers=`
refuses), through the holder's `/dev/shm` file and `/run/lock`, and through a child of its own reading its
`/proc/<pid>/fd`, each refused while its own write goes through, and says each in an event (`/run` is a tmpfs there, as
on a machine, since systemd removes a unit's runtime directory from no other file system). Then the holder is cancelled,
and both units gone, the starter writes each record; then a job writes a file in its temporary directory and ends itself
with SIGKILL, and its runtime directory is gone with its unit; last, a job whose folder is the service's but whose
`inputs.json` is the jobs' account's must refuse its start, and one `deploy`, the add-on's own kind of work, runs to its
end. Root then reads each folder: each job started and wrote its own record and the result its unit left, the holder's
ended as cancelled by the scenario and the trier's as succeeded and the killed job's as failed, the deploy's as failed
saying the service handed it no fleet's record, so no host is opened (`opening.UNHANDED`, card L58), the holder's and the killed job's
folders hold their inputs, the starter's `unit.json`, the record and the events alone, the jobs' folder what it held,
and no runtime directory is left. A job that refuses its start in its unit (review 481's first finding), a jobs' folder
its group can search (its second), a job left dumpable, `PrivateUsers=` dropped, `/run` or `/dev/shm` left shared,
another job's runtime directory in sight, a job's `HOME` off its runtime directory, a core that keeps a job's memory, a
runtime directory kept after its unit, inputs of the job's own account taken, or a service outside the jobs' group fails
it.

The `on` scenario runs `aw control --on <machine>` whole against the built command (card L20i), in experiment M-4's and
X72's style: five containers that boot systemd stand in for the computer, the controller's machine and three adopted
machines, on a network of the scenario's own, the computer and the controller's machine on a tailnet of their own too (a
container for the computer, since the person's `ssh` reads the files of the account's own home, never `HOME`'s).
`molecule/on/driver.py` lays each machine's `sshd`, the person's account on the controller's machine with a `sudo` that
asks their password, the owner's on each adopted machine with its marker naming the fleet and no controller and its key
file in X72's shapes (a laptop's line with options, no newline at the end; on the second a link into `~/dotfiles`, 0644
in a `~/.ssh` of 0755), and the third's `sudo` asking the owner's password, which the fleet's vault holds
(`vm_password`), and its `sshd` reading no key file for a login from the controller's machine (`AuthorizedKeysFile none`
in a `Match Address` block: the hand-over's line goes on the file `sshd` reads for the computer's connection, and the
controller's proof is refused, M-4's C5f's end), and the computer: the person's account and key, uv's CPython with this
environment's packages, a fleet of `machines.yml` and a vault alone made by the product's writers, and this checkout
laid as an installed release, whose `release.json` names a repository on the controller's machine,
`tests/molecule/fake_github_api.py` serving there over HTTPS a tag signed by a key of the run's own. The tailnet's
stand-ins are the controller scenario's (`fake_tailscale.sh` as `tailscale`, `tailscaled` masked) and so are the browser
and its passkeys (`PAGE`), through whose page the run's link is opened from the computer's node and a phone's:
`molecule/on/driver.py` loads `molecule/controller/driver.py` and runs its functions, so `on` runs that file too, and
`tests/unit/test_ci.py` fails on a name of it `on` reads that it no longer defines. The converge stops the second
machine and runs the command at a pseudo-terminal (`docker exec -t`), each question answered as it is asked (one no
answer is laid for ends the run after 900 s, its transcript kept as it grows). `verify.yml`: the first run ended saying
the second and third machines are left, the first handed over (its marker naming the controller, its key file the old
bytes, a newline, then the controller's line, the record's key for it, and the read job's (card L84,
`reader.adopted_line` of the record's probe key, pinning this release's probe, naming the owner and `~/projects`), each
the bytes the product writes, its mode kept), the second as it was byte for byte, the third's proof undone (its key file
the old bytes, owner and mode, its marker as it was), the record naming the controller and handing the second and third
over, the person's own key still in on the first and third, the bootstrap account closed and no firewall or unattended
upgrades put on the person's machine; then the owner edits the controller's line on the first, the second is started,
the third's `sshd` and `sudo` put back (a machine whose `sudo` asks a password is never handed over: `machine.prove`
runs `sudo -n true`), and the run again asks nothing, finishes the second (its link, its target's mode and its folder's
kept) and the third, each with the old bytes and the two lines, finds the first's edited line by its key and writes
nothing there, the person's own key still in on all three, and the record hands nothing over. After each run the
controller's machine is checked as
the `controller` scenario checks its own (its accounts, folders, files, unit texts and inputs, under `own`, every unit
it starts active and systemd holding each text as written) and as still the person's: their login to it from the
computer works, and `sshd -T`'s password lines for it are as the prepare found them. Each run's words are read whole,
their whitespace one space (`_words`, card L86): the first names the two machines left as two, in `STILL`'s own sentence
of `--on`'s line, and never as one, the record's controller as the hand-over's, this computer's key removed with no
cloud-init, and the plan's second copy, way back and export with no host; the run again names the vault as the
import's alone. Neither says the pool's whence or mark, Proxmox, `control --rebuild`, a host's sign-in, cloud-init
writing back, a count of nought of VMs or hosts, or the VMs handed (`NOT_THERE`).

The `controller` scenario converges the add-on's role, `roles/controller/`, on a container that boots systemd. Its
prepare lays a release there with `molecule/controller/driver.py`: uv's own CPython of this checkout's version, as the
`job` scenario's, as the release's environment, with the packages the add-on's programs import, at their start or in a
function (a guard in
`tests/unit/test_control_updater.py` fails on one it lacks), its `lib/` and its signers file, and the agents' bridge as
an empty bridge. The converge runs the role as the computer runs it, and the idempotence step runs it again unchanged.
The side effect is a run that stops part way (review 523's M1): with `sshd` holding a drop-in of a release before and a
drop-in sorting first that sets a look-up program, a run naming the owner's interface writes its files and stops at its
`sshd` assert; that drop-in removed, each unit file and the ARP setting left as a stop after their writes leaves them,
the next run writes nothing new yet must apply all of it. `verify.yml` runs the driver's checks as root: each account,
group and member as `names.py` gives them; each folder's, the tree's and each file's owner and mode, nothing of the tree
writable by another; each unit file equal to `install.units`; each started unit and OpenSSH's agent active and each
socket at its owner and mode; `names.INPUTS` root's and holding the inputs the role gave its plan; the firewall's table
loaded with the owner's interface and `nftables.service` not enabled; systemd holding no older text of a unit and each
release service started after its unit's write; `arp_ignore` on the bridge; the jobs' slice bounded at
`units.SLICE_MEMORY_MIB` and a job's unit at `OOMPolicy=kill`, as systemd reads them; X10's F lists in what `sshd -T -C`
applies to the bridge's and the jump's accounts. Then live: the updater, asked as the service's account, writes the
bridge's key
line into the file `sshd` reads, its check read from the tree; `ssh` as the bridge's account is admitted by the real
`sshd` and its forced program ends 0 with a JSON-RPC 2.0 line, the service's refusal of a device no store holds (the
attach itself is the live tries'); root is refused by the updater; emptied, the file refuses the same key; polkit lets
the service's account stop a job's unit and refuses its restart, a stop of another unit or of an instance out of form,
and a job's stop; a job's account writes neither the key holder's state nor the jobs' folder, and the updater refuses a
check from a tree its group can write; the key holder answers `status` to the service's account; and the service, killed
past its start limit until both sockets are failed, is brought back by the kick alone (X31). Then the updater updates
twice in a row, each time to a release the driver signs in a repository in the container, its tree and signers file
its own, which the updater fetches and builds itself, its uv from PyPI as the lock holds it and the packages through
it, the interpreter uv's own CPython of this checkout's version, laid among the Pythons under its folder's name,
uv's key for it, the one name uv finds a managed Python by, so that uv downloads none; the second from the release the
first built, by the road a mark an update cut short leaves. A job the service's own starter asks for the moment the
first update's link moves is refused as a busy controller (X21). After each, every unit is the new release's plan, the
tree's files, the `.pth` and the signers file are its, the service and the key holder run from its folder, the job
socket listens again, and the second prune takes the first release alone. A third, to a release whose install adds a
file, is refused before its mark, naming the files and `aw control`: nothing is switched, the file is not written, the
release it fetched is removed, and every unit still runs from the second. That release is then installed as `aw
control`'s step 4 installs one, over the bootstrap account's SSH, and run again changes nothing.

Over the same SSH, each step sent as `bootstrap.handed` sends it (card L18k), the hand-over runs on a fleet the driver
makes on the lane's machine as a person makes one, with `aw init --no-prompt` and its export sealed with a passphrase,
against `fake_pve_api.py` run in the container as a transient unit, in a network namespace of its own behind a veth
that a NAT table of the driver's own reaches at the container's address (so no load of the controller's firewall comes
between the Proxmox host and the computer, card L18m), its certificate one of `tests/unit/pki.py`'s naming
the container's address, the engine's pool, role, user and token made in it as `harness.fake_fleet`'s engine makes them,
and the host's read-only token as `control` makes it (cards L18k and L18l). Each step is stopped part way and refused,
and run again. The store is stopped by a token the key holder refuses, made and that token not kept; refused a
passphrase that does not open it; then opened by its own and given both tokens. The tailnet, against
`fake_tailscale.sh` as `tailscale` (a copy of its state in a private `/tmp` for the service's guard, which cannot write
there), asks for a key where none is given, says a key Tailscale refuses with nothing joined, joins with a tagged key and
stops where Serve is refused, and run again serves the page once. After it the steps go as `control`'s do, over the
tailnet: the computer's own node is a network namespace behind a veth that is the control VM's `tailscale0`, which the
controller's firewall reads as the tailnet's. The computer's step is refused over the LAN, whose address is no node;
stopped by the service not reached, its API socket and unit stopped, nothing written; then writes the computer's row
from its node. The name's refuses a name of no full name's form; is stopped part way by a task of the release's role
failing once (polkit's rule's file made a folder); then installs the release again under the tailnet's full name. The
first passkey's link is at that name and refused for another node; the wait refuses more approvers than it takes; a
browser and its passkeys stood in, sending what Serve forwards (the peer's address and the page's host) to the page's
socket, are refused at another host by the guard, then enrol the computer's passkey by the link with the code the step
said; the wait stops with one approver; a phone (a node in `whois`) is added on the page, approved by the computer's
passkey, and joins by its link from its own node and enrols its passkey; run again, the step says signed and two
approvers sign. The saves refuse a key out of form, keep nothing without the recovery key, then keep both. The import
asks the export's passphrase where none is given, refuses one not the export's with nothing imported, is stopped part
way by the key holder not reached, its socket closed (no fleet folder in the service's state folder; the import's
staging is left there, and the run again sweeps it), and after the store run again writes the fleet into the service's
state folder, the service's, holding the pool's fleet; run again it holds it already.
No scenario stands a fleet in by a hook: the release's site-packages hold no `.pth` but
`install.LIB_PATH`, and its interpreter finds no `sitecustomize` or `usercustomize`; and in every file git holds under a
scenario's folder the one `.pth` named is the job scenario's line of its `lib/`, with no `runpy` or `__import__`
(`tests/unit/test_control_install.py`). The service, restarted under its unit as the role installs it (no drop-in,
`RestrictSUIDSGID=yes`), runs its own status read (`status.read`, made due) on that fleet: the job's folder the jobs'
group's at 1770 with its inputs, its record `succeeded`, and `status`, asked by a computer's device through the bridge,
answered from that job's document with the host read through the fake: its report's Proxmox read with no reason unread
and its version the one the driver set, since a read that never reached Proxmox succeeds too, saying why (X30's B0,
which lost every job to the service's setgid chmod; the container has a cgroup namespace of its own, without which the
key holder refuses the job's grant). Then a computer's device asks the controller through the bridge to deploy a VM
whole, which waits for no approval, and follows its job to its end (card L59d): the clone is made from the
fake's template, which the driver leaves as this engine's build does, started, and its address read from the fake's
guest agent; a stand-in of cloud-init writes the keys the clone's cloud-init drive held when the fake answered its start
(its `cloudinit` values, never keys the configuration gained after) as its account's and starts an `sshd` at that
address in the jump case's network namespace; the job's first use files the VM's host key with the key holder and logs
in with the fleet key through the relay. The job ends `succeeded`; the VM is a running member of the pool, its record
`provisioned` and `keyed`, with no console password; its first boot's keys are the fleet key's line alone, in the
product's form naming the fleet and the controller, as the scenario's fleet has no person's key and no `vm_password`,
and its account the one the fleet names; and the key holder's known-hosts file holds the VM's host key under its
identity. The job then configures the VM and passes the editor's stage, where it names the computer's `aw code` line and
opens nothing. The deploy and the destroy run twice: on the fleet as it was imported, which names no automation account,
so `vm_user` holds the fleet key, and once the driver has named a `vm_automation_user` in the service's fleet, which
alone holds it then. Three steps of `engine/configure.py` are stood in by lines the driver puts at the end of the
running release's file and takes off after: the system play, by the one thing of it these cases rest on (`vm_user`'s
account, with no key), layer 2's steps and the converge's digest, which reach Ansible and the vendors. The rest is the
product's, and so is what it makes on a VM for its read (card L93): its account `aw-reader` with the probe key the key
holder made, its rule as `visudo` and `sudo -l` read it and its one key line each the product's word for word; the
driver puts the installed helper beside them, as configure's system layer installs it. The VM's `sshd` logs to a file of
its own at `VERBOSE`, and after the deploy, and again after the destroy, the driver reads from it the account and the
key of every login, and the account of each that ended with no key let in: each is that account's by the fleet key, or
`aw-reader`'s by the probe key. On the second VM a login as `vm_user`, as the editor's stage and the destroy's save each
made one on a live controller, is refused and fails the scenario, with a key to offer or none. Once a status read
listing the VM has landed, within ten minutes and with nothing of the store written (the service knows the machines a
request names from its newest read; card L88, review 728's L2), and then, the status read's row made due again in the
store, a read started after that helper was put there has landed, its report reads inside the second VM, with no line of
it unread (card L93, review 739's M1); a destroy of that VM asked the same way, its name typed, waits for an approval,
which the computer's passkey kept from the passkeys step gives on the page; its job then ends `succeeded` (review 713's
M-b): the VM gone from the fake, its host key unfiled from the key holder, its release logging out the VM's own
Tailscale node (a mount namespace of the stand-in's own gives it that node, its sudo rule and no `tailscaled` unit) and
never the control VM's, its device left to delete by hand as the fleet holds no API credential, and the person's alias
left for their next `aw code` (`aliases.ELSEWHERE_ALIAS`); then the helper's `reader-drop`, which the retire's step 8
runs on each VM, run as root removes `aw-reader`, its home and its rule, read back so, and run again finds none (review
730's H1). Last, the hand step, its updater waiting first for the status read the destroy's end and the service's
restart make due (card L88a; the driver waits for no job, its checks of an update's and an install's words taking off
the sentence such a wait says first, `_unwaited`),
is refused at an address no interface holds, the updater refusing it with the mark, the key and the account as
they were; stopped by `usermod` refusing the expiry, the controller marked handed over and the key file removed; run again,
its ssh is refused by the key, `KEY_GONE`'s road, and the updater's next start expires the account. Review 605's M1, the
PAM order: the key a new cloud-init instance writes back to the expired account is taken by `sshd` and the session ended
by PAM's account step, `ssh` exiting 255 with no "Permission denied" and the step not run, and the updater's next start
removes the key (`updater.closed`). Port 22 answers the lane's machine on the LAN before the last step and not after it,
and the computer's node on the tailnet after it. Then `aw control` itself runs whole on that fleet (card L18m), from a
copy of the checkout laid as an installed release (its https repository checked for its form alone), in the computer's
network namespace at a pseudo-terminal that answers every question (the administrator's login, making the control VM,
the export's and the store's passphrases, HTTPS, the tailnet key, the passkey's link, the recovery key), against the
control VM as a new one but for its release (its service's and key holder's state, its hand-over and its bootstrap key
gone, its sudo rule where cloud-init writes it, beside another account's, its tailnet node never joined): step 4 finds
the newer `0.0.3-scenario` the install case left running and changes nothing. The fake's template is seeded usable, so
the template stage clones it; cloud-init's part (the key in the
`authorized_keys` of the account the clone's `ciuser` names, which must be `aw-bootstrap`, then BOOT_FINISHED for the
guest agent to read) is stood in once the clone's configuration holds the key. The page's stand-in enrols the
computer's passkey by the link shown, whose host must be the control VM's tailnet name, and adds the phone while
`control` waits for its second approver. The run must end with the computer's fleet record and the pool's mark at the
fake naming the controller, the service's imported fleet this one and its own ID that controller, two approvers, the
bootstrap key gone from the computer and closed on the control VM, no sudoers file naming `aw-bootstrap` (the other
account's rule kept, `visudo -c` passing, and `control` saying it removed the rule from cloud-init's file), and the
LAN's SSH closed; a fault in the record's
write or in the pool's mark is caught. The computer's paths to the control VM there are the namespace's veth, as a
namespace reaches the container's own address no other way; it dials the LAN address from an address of its own
outside the tailnet, so a step after the tailnet's dialled at the LAN address is refused by whois as a real one is.

## 11.4 The fakes — `tests/molecule/`

| Fake | Stands in for | Notes |
|---|---|---|
| `fake_pve_api.py` | the Proxmox REST API | TLS, token auth, stateful VMs, a guest agent, a request log; on request, a cluster listing that lags a start or stop, as a real one does; for `aw status`, each VM's live figures, a day of `rrddata`, `pending`, the agent's `get-osinfo` and `get-fsinfo`, and the storages' fill and disks; pools, users, roles, ACL entries and tokens made through Proxmox's own routes, a VM's configuration written only with the digest a read gave and locked while its clone or deletion runs, a race's loser failed in its task as Proxmox fails it, and tasks by UPID that run, end and fail on cue, for the engine |
| `fake_qm.sh` | `qm` on the PVE node | stateful, one config file per VMID, logs every invocation |
| `fake_pve_cli.py` | `pveum`, `pvesh`, `pveversion`, `hostname` and `id` on the PVE node | for 2.x's access script: the roles, users, ACLs and tokens in one file, answering the calls the script makes as a Proxmox VE 9.2 host was seen to - a refusal for what exists, the version's own guest-agent privilege - with every call logged and a write refused on cue; and, for the engine's `init`, what its script runs there, as Proxmox VE 9's source answers it: a pool made with its comment, given another by `pveum pool modify --comment` and read with it by `pvesh get /pools` (with `--poolid`, or the deprecated `pools/<pool>`, its members too), an ACL entry for a token (`pveum acl modify --tokens`), a token made with `--privsep 1` and its secret made again (`pveum user token modify --regenerate`, the one change of a token it takes), a token deleted with its ACL entries, and a role's privileges, a user's and a token's comment and a token's `privsep` read back. It prints what Proxmox prints: `pvesh` compact JSON, and `pveum`'s answers the bordered table its text format draws, as a host was seen to draw it, unless `--output-format json` asks for JSON. A token is found by its user and its name, so two users' tokens of one name stay apart; a user's and a token's ID are held to Proxmox's patterns, and an ACL entry's path is normalised and refused where Proxmox refuses it; a comment is kept only where it is not empty, as Proxmox reads `user.cfg` again at every call; an option is read as its command line reads one, a boolean given bare and any other taking the next word; and a refusal is Proxmox's sentence whole, a parameter's 400 before anything else and its lock's label where Proxmox refuses inside it. An option a command does not take here, every `pvesh` read's included, is refused as an unsupported call, never ignored. One call at a time holds the state, by a lock beside it, and writes it only where it changed it, whole, so a read writes nothing (`tests/unit/test_aw_fake_pve.py`) |
| `fake_virt_customize.sh` | `virt-customize` | so `proxmox_template` runs in a container; its log at `FAKE_VIRT_CUSTOMIZE_LOG` where a test names one |
| `fake_virt_cat.sh` | `virt-cat` | the image's `os-release`, Ubuntu's unless a test says otherwise, from `FAKE_VIRT_CAT_OS_RELEASE` where a test names the file |
| `fake_github_api.py` | the GitHub REST API | serves local bare repositories, in paginated responses; `/user` and `/user/repos` answer a token, private repositories included; each repository's branches, none for a never-pushed one or a fresh one - listed as GitHub lists a repository created with no commit, with a push time and a size of 0, and served as a bare repository with no commit; `POST /credentials/revoke` takes credentials unauthenticated and refuses an authenticated call, as GitHub does, and `/fake/revoked` lists what it took, so a test can hold that nothing reaches it; `/rate_limit`, the caller's core budget in GitHub's shape, 5000 with a token and 60 without, every request but that one counted; `/fake/asked`, every request made of it, with its version header and the login its token belongs to; `/repos/<owner>/<name>`, a repository the caller is shown; with `--app`, an App's ID and its public key, a GitHub App installed on every repository, as X15 met it: its installation to the App's JWT alone, a token minted for an hour narrowed to the repositories named and the permissions asked (422 for one the installation lacks, or a permission beyond the App's `contents: write` and `metadata: read`), which reaches those alone (404 elsewhere, 403 at `/user`), and `/installation/repositories`; git's fetch and push over smart HTTP, the token as Basic's password, a push refused 403 for a token without `contents: write` (a fetch and a clone taken with `contents: read`, as X15's read token cloned), and else `git upload-pack` or `git receive-pack` on the bare repository; with `--manifest` beside it, a code and the App's private key, the manifest flow that made it: `POST /settings/apps/new` sends the browser back to the manifest's redirect with the code and the state it was given, and `POST /app-manifests/<code>/conversions` answers the App, its key included, once, 404 for another code or the code again; plain HTTP, or with `--tls` and a certificate and its key HTTPS, its next pages linked over HTTPS too, for the engine's client, whose transport takes an `https://` address only |
| `fake_tailscale_api.py` | Tailscale's API | the OAuth client exchange, and a device looked up and deleted by node ID, each device with the name it was started with; 403 and 404 on cue, and with `--delete` a `DELETE` answered 503 or with no answer, the device deleted or kept; `/fake/deleted` lists what went, `/fake/asked` every request made of the API; plain HTTP, or with `--tls` and a certificate and its key HTTPS, for the engine's client, whose transport takes an `https://` address only |
| `fake_gh.sh` | `gh` | the auth commands only, installed ahead of the real one on PATH; one login per user, in a file under HOME, with every call logged; a login whose check never reached GitHub, and one GitHub refused, as gh 2.103.0 reports them, and one whose check ran out of time (gh's state `timeout`), a token GitHub revoked among those (a line of the file `FAKE_GH_REVOKED` names, which the engine's stand-in gh, `tests/unit/aw_signins.py`, writes where its logout revokes, as gh 2.106.0's does without `--no-revoke`); `fake-page` in its state directory makes the device flow name a page that is not GitHub's, and `fake-quit` end unapproved right after naming it; where `FAKE_GITHUB` names a folder that stands for GitHub, GitHub as X34 met it: an expiring login, refreshed by `auth token` within ten minutes of its recorded expiry, a refresh ending the old token at once, a spent refresh token refused and the credential deleted, a token dead past eight hours, and `git` (a link of that name) exiting 128 on a dead token |
| `fake_tailscale.sh` | `tailscale` | output that is Tailscale's own, as the research and a Headscale run recorded it, for the commands the role runs, against a node whose state is files under HOME: `status --json` and `debug prefs` shaped as a Running and a signed-out node really print, a join with a canned key on stdin, a refused or slow key, the web login's page and an approval that lands after `up` has exited (by the clock, `approve-after`, or at the Nth status read after the page, `approve-at-read`, which no loaded machine can outrun; `up-waits` shortens `up`'s own wait), `NeedsMachineAuth`, a taken name, `NoState` reads after a start, logout resetting the prefs, a node ID (`node-id`), `serve --bg`, `serve status --json` in Tailscale's shape and `serve reset`, Serve refused (`serve-refused`), and with `real-daemon` an answer only while the real daemon's socket exists; a key is never written, and `calls.log` shows `KEY` in its place |
| `fake_downloads.py` | Claude Code's and Ubuntu's download servers | static files under a directory, every request logged: a release laid out as Anthropic lays one out (the channels, a manifest and its detached signature, the binaries) and an image beside its checksum list and Ubuntu's signature of it, each signed by a key `tests/unit/signing.py` made, never a vendor's; plain HTTP, or with `--tls` and a certificate and its key HTTPS, for the engine's verified downloads, whose transport takes an `https://` address only |
| `fake_claude.sh` | `claude` | `auth status` and `auth login` as probed against Claude Code, the page's line 2.1.333's (X26) and its words 2.1.296's: the page on a line of its own, the `Paste code here if prompted >` prompt, then `Login successful.`, `Login failed: ...` or `Invalid code` for the line read from stdin, writing `~/.claude/.credentials.json` on success; given `BROWSER`, it hands it the page that redirects to its own callback on `127.0.0.1` and takes a code from there as from stdin; `auth logout`; `fake-refusal`, `fake-no-page`, `fake-gone` and `fake-foreign-page` in its state directory make it refuse in other words, print an error in place of the page, exit before reading a code, or hand its browser a page that is not Claude's |

`fake_pve_api.py` is deliberately faithful where fidelity has caught bugs:

- `normalise_tags()` stores tags the way PVE does — `;`-joined, lowercased, deduplicated, sorted.
  Echoing the request back verbatim hid the `,` vs `;` difference from every test.
- The agent refuses `AGENT_READY_AFTER = 2` polls **per VM**. With a single global counter the first
  VM absorbed every refusal and the second's first poll succeeded, so a fleet never exercised the
  wait loop more than once. A test that is not about the wait turns it off
  (`PUT /api2/json/fake/agent-ready-after?polls=0`).
- `agent_interfaces()` always reports `lo`, a `docker0` bridge the role must ignore, and the VM's own
  `eth0` — which is what makes the "address came from the right NIC" assertion meaningful. What an agent
  reports is the VM's to choose, so a test plants it in its place with
  `PUT /api2/json/fake/agent-answer?vmid=&result=<JSON>` (no `result`: as before), as the VM's root would make it say.
- 401 replies have an empty body, as the real API does.
- Failures carry Proxmox's reason phrase — `VM 4013 is not running` for a stopped VM's agent,
  `QEMU guest agent is not running` while it boots (`VM_NOT_RUNNING` and `AGENT_NOT_RUNNING`, the first
  of which the engine's client tells a stopped VM by) — because proxmoxer copies it into the error
  message that callers pattern-match. A VM whose configuration turns no guest agent on (no `agent`, or
  `enabled=0`) has every agent call refused first with `No QEMU guest agent configured` (`NO_AGENT`), as
  Proxmox refuses it before whether the VM runs; every VM the fake makes takes the template's `agent`.
- `/cluster/resources` leaves `tags` out for an untagged guest, as PVE does. Sending `tags: ""`
  hid that `claude_vm_tagged` needs `selectattr('tags', 'defined')`.
- A second node, `pve2`, is listed as offline and holds an unrelated VM (8000, below the template so
  `/cluster/nextid` is unaffected); every request to it gets a 595, as pveproxy returns for a node it
  cannot reach. `PUT /api2/json/fake/nodes/pve2?status=online` - not a PVE endpoint - brings it back:
  its guests are then listed with their names and as stopped, the way Proxmox lists guests on a node
  that has just come back, which is the only way the "nothing is pruned while a node is down" path
  can be shown to recover. `?status=offline&named=1` keeps it down with its guests' names and template
  flags still listed, as in the five minutes before the cluster drops a silent node's statistics.
- A config write carrying `fake-verbatim-tags` keeps its tags as sent, for the comma-joined fixture.
  It is not a PVE parameter.
- Each node lists its storages for VM disks and its bridges, each only where the token may see it -
  `Datastore.Audit` or `AllocateSpace`, `SDN.Audit` or `Use` - as Proxmox filters them: `local-lvm` and
  `vmbr0` on `pve` until `PUT /api2/json/fake/storages?node=&storages=<name>:<type>,...` or
  `/fake/bridges?node=&bridges=` replaces them, and `PUT /api2/json/fake/vm-node?vmid=&node=` moves a VM, the
  template included, to `pve2` once it is up; per-VM requests are served on the node the VM is on.
- `GET /access/permissions` answers each token's privileges by path, the privilege's name as the key and
  its propagate flag as the value, as Proxmox does: what `PUT /api2/json/fake/privileges?token=&path=&privs=`
  set (`VM.Clone:0` granted without Propagate), else the whole role 2.x's access script
  made, with the guest-agent privilege of the version `/version` reports - 8.2.4 until
  `PUT /api2/json/fake/version?version=` changes it - and for the `noagent` token, without it.
- Pools are also made, read, changed and deleted through Proxmox's own routes, as pve-manager's `PVE/API2/Pool.pm`
  answers them: `POST /pools` with a comment, `GET /pools` (with `poolid` and `type`, a pool's members), `PUT /pools`
  (`vms`, `storage`, `delete`, `allow-move`, every one checked before any is written), `DELETE /pools?poolid=` of an
  empty pool, and the deprecated `/pools/<poolid>` forms; a refusal is a 500 with Proxmox's sentence after its label.
  A pool a guest is a member of exists made or not, as before; the fake refuses a VMID it holds no guest for, which
  Proxmox's source would take (experiment 6 put no such VMID in a pool), since it keeps a guest's pool on the guest.
- Users, roles, ACL entries and tokens are made as pve-access-control's API answers: `POST /access/users`,
  `POST /access/roles`, `PUT /access/roles/<roleid>` (`append=1` adds, else replaces), `PUT /access/acl` (no
  groups), and `POST /access/users/<userid>/token/<tokenid>`, with `privsep` 1 unless given, answering `info`, `value` and `full-tokenid`; `PUT` on the same path changes it, and with
  `regenerate=1` makes a new secret, the old one refused from then on; `DELETE` takes the token alone, its ACL
  entries kept in `user.cfg` but left out of `GET /access/acl`, as `parse_user_config` leaves them out, and dropped by
  the next write under `/access` or `/pools` that takes (`GET /api2/json/fake/stored-acl` lists what is stored). Such
  a token is accepted with its own secret
  alone, until its `expire`, and `GET /access/permissions` answers it from the ACL entries as Proxmox computes them:
  the deepest entries of the path win, one above it only where it propagates, and `NoAccess` among them stands alone;
  a pool member (a storage of every pool that holds it) takes the roles held on its pools without propagate, never
  over a `NoAccess` of its own path, and a pool's `NoAccess` leaves it nothing; with `privsep=1` the token's own
  entries are cut to what its user holds. The roles Proxmox has from the start are there to grant and never made
  again: `NoAccess`, and those of `fake_pve_cli.py` (`PVEAuditor`); a role takes only the privileges Proxmox VE 9
  defines, as that stand-in knows them, the rest refused with Proxmox's sentence; and a made token's clone into a pool
  that does not exist is refused, as `check_pool_exist` refuses it. The fake's own tokens are answered by the table and the
  whole role as above. `harness.fake_fleet(engine=True)` makes the engine's pool, its role holding what the
  engine's one table of privileges needs on a pool (`lib/claude_vm/pve/privileges.py`'s `needed`), its user and its
  one token, and `harness.engine_token` gives the token's ID and secret; `harness.engine_grant` grants it what `init`
  grants beside the pool; with `certificate`, a node's certificate and key of `tests/unit/pki.py`'s, the fake serves
  that, which a client can verify, in place of one of its own.
- Everything a made token asks is answered as one of the fake's own tokens is, nothing refused for lack of a privilege, until
  `PUT /api2/json/fake/enforce?on=1` (`fake_fleet(enforce=True)`; no scenario turns it on): then each request of a
  made token is held to the engine's table, which the fake reads from the checkout's `lib/` and keeps no copy of, as
  Proxmox checks each call. It is refused, a 403 with Proxmox's words, where the token lacks on its path the privilege
  a row of its call names - the path the request's path names, or its parameters (a clone's pool, its new VM's own path
  by its `newid`, and its storage, or with none its source's disk's), or its VM's configuration (a clone's bridges, its
  source's network cards'; the storage of the disk a resize grows) - decided by the same function that answers
  `GET /access/permissions`. Where a
  row names either of two privileges, any held lets it through, and the words name both, `|` between them, as
  Proxmox's `check_any` says them (a node's storages, `Datastore.Audit` or `Datastore.AllocateSpace`; a node's
  bridges, `SDN.Use` or `SDN.Audit`); where it names either of two paths, a
  clone's `VM.Allocate` on the pool it names or on its new VM's, either lets it through, and the words are Proxmox's
  bare `Permission check failed`, as the `or` of two declared checks raises it. A configuration's write is held key by
  key: each key it sends or deletes to the privilege of the row that covers it, a key sent with an empty value too, as
  Proxmox checks every key of the form, so a token holding `VM.Config.Options` writes the record's keys and no other,
  and a key no row covers is refused; before any key, and before `no options specified`, the write is held to the
  table's row of no keys, any of the eight `VM.Config.*` on the VM (`CONFIG_ANY`), as the host made it. A clone that
  names no
  storage, or a linked one, is held on every storage its source's disks are on, a CD-ROM's aside; a resize's storage
  is checked in its task, which fails with the 403's status and words, as Proxmox's worker checks it. A task's owner
  reads it with no privilege; a listing (the cluster's, a node's storages and bridges, a storage's disks, each by its
  VM: the fake's `LISTINGS`) shows each entry only where the token holds what each of its rows names on it, a node's
  figures only so,
  and a guest's pool only where its pool's row is held. A call no row names, a
  key, or a `GET` row that neither the request's path nor its parameters place and whose route lists no entry of its
  kind, which nothing would check, is refused the same way and recorded in the state directory's `unmatched.log`, and
  `fake_fleet(enforce=True)` fails the test at its end on one: so a call the client adds without its row fails its own
  test. Each row a request was decided by - held on a path, read by a listing for its entries, or needing nothing - is
  recorded in `decided.log`, by its index in the table, which the client's both-ways test holds every row to;
  `tests/unit/test_aw_fake_pve.py` holds the log itself, whole, request by request, so a row logged and not decided fails.
  A declared check is answered as Proxmox answers it, 403 first, before the parameters are verified and before the
  request goes to its node, so a request to a node that is down gets its 595 only past its declared check (the
  source's reading: experiment 6's host had one node). What Proxmox checks in a method's code instead (a configuration
  write's keys, a clone's and a resize's storage and bridges, another's task) is a 403 here where Proxmox's schema
  would answer a 400 first; the client refuses a malformed name before sending it. A request for an object that does
  not exist is answered as Proxmox answers it, the privilege checked first there too; a pool read by its `poolid` asks
  `Pool.Audit` on the pool (experiment 6a), so one that does not exist is the 403 on its path to a token without it
  there, as the deprecated `GET /pools/<pool>`'s declared check answers it, and `500 pool '<pool>' does not exist` only
  past that; the pools listed with no `poolid`, which the engine never asks, are those the token holds the same row on,
  read as a listing (`LISTINGS`); a request to a node the cluster does not have is the
  403 on that node's path, to a token without `Sys.Audit` there. The path is read as Proxmox's router reads one, decoded whole, then split, an empty part dropped,
  and a form, a body's or a query's, as `decode_urlencoded` reads one: its fields split on `&` or `;`, each value cut
  at its next `=`; `delete=0` deletes nothing, as `update_vm_api` reads it. A linked clone that names a storage is
  `clone_vm`'s 500, `parameter 'storage' not allowed for linked clones` (`LINKED_STORAGE`), the source's reading.
- Whatever enforcement says, a made token is answered two refusals of Proxmox's own that the fake's own tokens are not:
  `/cluster/resources` asked for a type its schema does not hold - `pool`, which an answer names but a request may not
  ask for - is a 400 with the schema's words under the parameter's name (`ENUM_REFUSED`), and a configuration's `PUT`
  or `POST` that sends no key and deletes none, `digest` aside, is `update_vm_api`'s 500, `no options specified`
  (`NO_OPTIONS`). `aw status` asks for `?type=pool`, and is answered the pools as before; `?type=sdn` is `[]`
  to every token.
- What experiment 6 found on a Proxmox VE 9.2 host (card A21) the fake answers a made token:
  `401 Authentication failed!`, its body empty, for a wrong secret, a token past its `expire` or its user's, and a user
  disabled (`PUT /access/users/<userid>` with `expire` or `enable`), and `401 No ticket` with no token; a made token's
  every call on tokens is the bare 403, and its `GET /access/permissions` for another `userid`, its own user's too, the
  403 on `/access`. A role takes the 47 privileges VE 9.2 defines, as `fake_pve_cli.py` lists them; `NoAccess` and
  `Administrator` are there and never made again, and a role ID starting `PVE` in any case is a 400. An ACL path Proxmox
  does not know, a token ID its pattern refuses, a pool ID with a space or a `:`, and `GET /pools` with `type` and no
  `poolid` are the schema's 400, each under its parameter; a nested pool under no parent is `create_pool`'s 500; the
  deprecated `POST /pools/<pool>` is 501; `GET /pools?poolid=` is answered to a token holding `Pool.Audit` on the pool, with every member; an empty
  `comment` removes the key. A deleted VM's ACL entries go with it. Every refusal's body says its words again as its
  `message`, a 400's `Parameter verification failed.`. A deletion of a running VM is refused at the call; a start of a
  running VM fails in its task, and a start, a stop, a shutdown and a resize of a locked VM fail in theirs; a resize
  sent a stale digest fails in its task. A VM with no `agent` key is `No QEMU guest agent configured` to every agent
  call; one whose agent is off is the stopped VM's words, or, running, `QEMU guest agent is not running`.
  `PUT /api2/json/fake/rrd-missing?vmid=` has a VM's `rrddata` answer the 500 a new VM's does.
- `GET /nodes/<node>/status` answers a node's CPU threads, memory and uptime as Proxmox VE 9 does, to a token
  `PUT /api2/json/fake/privileges` granted `Sys.Audit` on the node (under enforcement, a made token holding it there),
  and 403 to any other.
  `PUT /api2/json/fake/redirect?location=` has the next request that carries a token answered with a redirect there,
  once: a client that followed it would carry the token to another address.
- A VM's configuration is written as qemu-server's `PVE/API2/Qemu.pm` writes it. A `PUT` or `POST` of it that sends
  `digest` is refused, nothing written, unless that is the digest its `GET` gives now; one that sends none is taken, as
  before, and `digest` is never kept. Before anything else, as Proxmox's schema does, one whose `sshkeys` is not of
  Proxmox's urlencoded format once the form is decoded (`URLENCODED`: a bare `%` taken, a `+` or a space refused; what
  2.x's `proxmox_kvm` sent, `quote(keys, safe="")`, passes), whose description is past 8192 characters, or whose
  `digest` is past 40, is refused, nothing written. A `POST`'s task checks the digest and the lock again when it ends,
  as Proxmox's worker does under the VM's lock, and fails, writing nothing, where a write made since changed the one or
  set the other: the `PUT` made in between stands. A description is read back without its trailing white space, as
  Proxmox reads one. A clone takes `description` over its source's, `pool`, which it joins when its task ends, `storage`
  (one its node has) and `target` (another node, where the disk's storage is shared there:
  `PUT /api2/json/fake/storages` marks one with `:shared`). It is refused, its 500 now with Proxmox's words, onto a VMID
  this node's VM holds, whether or not the token sees that VM; onto one a container or another node's VM holds it passes
  the call, whose check reads this node's files alone, and fails in its task. A clone's description has no limit. Until
  its task is first polled, or ends, a clone's new VM holds Proxmox's placeholder alone (`CLONE_PLACEHOLDER`, under
  `lock: clone`), then the configuration sent, still locked; sent no description, a clone takes its source's notes and
  tags, as the host's did, and `PUT /api2/json/fake/clone-inherits?tags=&description=` stops it taking either. While a
  clone or a deletion runs, the VM's configuration holds `lock` (`clone`, `destroyed`), and a configuration write to it,
  `PUT` or `POST`, is refused as locked (update_vm_api's check_lock): for a clone's new VM the source's reading, as no
  case of experiment 6 wrote to one while it was cloned (`locks/new-vm-during-clone` met only 403s, `locks/during-clone`
  wrote to it once the clone had ended). A configuration write to a clone's source waits for the clone to end, on the
  file lock its worker holds, and is then taken, the host's (`locks/during-clone`: the source's `PUT`, 200 once the
  clone ended, 1.2 s after it was sent; a `POST`'s the source's reading): the fake ends the clone's task first. A start
  or resize of a cloning VM fails in its task as locked, as `locked/backup`'s did (the source's reading: experiment 6
  started and resized no VM under a clone). Each refusal's status and words are constants at the top of the fake, each
  with the case of experiment 6 it holds or the reason the host did not settle it.
- Where Proxmox takes two calls and fails the loser in its worker, the fake can too: `PUT /api2/json/fake/clone-race`
  has the next clone onto a VMID this node's VM holds, and the next configuration `POST` with a stale digest, pass the
  call as a race's loser did, answer a UPID and fail in the task, changing nothing - the clone with the lock's timeout
  while the winner's clone runs, its log saying `trying to acquire lock...` first, else that the file exists; the
  `POST` with the digest's refusal, after `trying to acquire lock...` and ` OK`. Each is armed unless
  given 0 (`clone=0`, `config=0`, which also disarms one armed before), and spent once it has changed an outcome. The
  fake answers one request at a time, which is what makes each check and the write after it atomic; a test whose first
  request stalls half sent while a second waits holds that.
- Every call that answers a UPID makes a task of it, its UPID as Proxmox makes one (its type, its VM, a clone's source,
  the token's full ID) and its status every field Proxmox gives, recorded in the state directory's `tasks.json` with its
  type, the token that made it and its VM, and what the call changes is changed when the task ends, but for a clone's
  VM, there from the call and locked until then. A task ends at once, so its callers see it stopped at their first
  poll, until `PUT /api2/json/fake/task-polls?polls=N` has those made after it answer running to N polls first;
  `PUT /api2/json/fake/task-end?upid=` ends a running task nobody polls, or with no `upid` every one, as its worker ends
  on the host whether or not anyone asks, so a run killed during a clone can be shown;
  `PUT /api2/json/fake/task-fail?error=&type=` has the next task end with that error, changing nothing (a failed clone
  leaves no VM), and its log, which `tasks/<upid>/log` gives as Proxmox numbers its lines, end `TASK ERROR:` and the
  error; `PUT /api2/json/fake/task-warn?warning=&type=` has the next task log those warnings, one a line, and end a
  success, as Proxmox counts it, its change made: its exit status `WARNINGS: <n>`, its log each as `WARN:` and then
  `TASK WARNINGS: <n>` (`TASK_WARNINGS_STATUS`, `TASK_WARN`, `TASK_WARNINGS`, from Proxmox's source: no task of
  experiment 6 ended so). A log's `limit=0` gives it whole, and each answer its `total`. The fake's own tests
  and the scenarios that run it hold it.
- A call whose answer is outstanding, as a slow host's is: `PUT /api2/json/fake/hold?suffix=&methods=&param=` has the
  next request of those methods (`PUT` by default) to a path ending with `suffix`, carrying `param` where one is given,
  done as any other and its answer held back: the fake writes `held` in its state directory once the request is done,
  its method and path in it, and answers when the test makes `release` there (60 s at most), removing both. Holds armed
  one after another are taken in order, each looked for once the one before has held its request, so that a test lets
  one call through and holds the read after it. Since the fake answers one request at a time, nothing else is answered
  meanwhile; a run stopped while the answer is held is what `tests/unit/test_aw_create.py` shows with it.
- What `aw status` reads is shaped by that version, as Proxmox VE's own: from 9 the listing carries
  `memhost` and `rrddata` the `pressure*` fields, and a day is 1440 points; on 8 it is 70. A clone's config
  carries the template's meta `ctime`, as a real one does; its disk's `ctime` in the storage's content is when it
  was made, which `PUT /api2/json/fake/disk-ctime?vmid=&ctime=` backdates. No change waits for a restart, and
  every VM's root disk is 11 GiB used of 31.

The fake answers what the engine's Proxmox client asks; whether a real host would take it is Proxmox's own
schema's to say. `tests/unit/pve_schema.py` holds every request the client sends in a test of its own files
(`tests/unit/test_aw_pve_*.py`) to Proxmox VE 9.2's schema, whatever transport the test gave it, a stand-in's included:
it records at `Proxmox._deliver`, past the client's own refusals and before anything is sent. It fails the test that
sent one the schema does not define: its path (a `{name}` of the schema standing for one segment that is not empty, a
literal one first), its method, each parameter (a name and a number with no leading zero, such as `ipconfig7`, read as
the schema lists it, `ipconfig[n]`, and held to the most `n` where the schema's description says "(n is 0 to N)": where
it says none, as for `ipconfig[n]`, any index passes), and each value to its parameter's `maxLength` (`digest` is 40
characters; a configuration write's `description` 8192, a clone's unbounded). The schema is an extract of the API
viewer's file, apidoc.js in the `pve-docs` package, version 9.2.21 (4,736,596 bytes, 481 paths), which a host also
serves under its pve-docs/api-viewer/ to a request that carries no token: `tools/env-run python tests/unit/pve_schema.py
<apidoc.js>` writes it beside the script as pve_schema.json, fetching nothing, and `.gitignore` keeps it out of git, as
`tests/check_no_local_files.sh` does past a `git add -f`, since Proxmox's schema is not committed here. Where the
extract is absent the recorder holds nothing, and its own tests (`tests/unit/test_aw_pve_schema.py`) that read it are
skipped by its mark, `NEEDS_EXTRACT`, whose reason names the extract and the script.

Beside these, the `proxmox_template` scenario serves a "cloud image" locally, with a real `SHA256SUMS`
file, and a fake `/etc/pve/.vmlist` that places a VMID on a second node. The `tailscale` role scenario
installs the real Tailscale package and daemon - log upload off from its
first start - with the stand-in `tailscale` in front of it, `fake_tailscale.sh`, which each scenario that runs
the role installs in its `prepare.yml`, so no test reaches a Tailscale service.
Every scenario and both unit harnesses turn `login_desktop` off, so no test opens this machine's
browser or touches its clipboard.

## 11.5 Vagrant — `just vagrant`

The system play, `playbooks/system.yml`, against a real VirtualBox VM, through an inventory of the form the engine
writes (`test_justfile.py` holds it), with Tailscale's install keyless and its logs off. Not part of CI. The box is
pinned to one version (`config.vm.box_version`), and Vagrant's share of the project folder at `/vagrant` is off: in a
checkout it would hand the VM, which runs an agent with sudo, `.vault_pass` and the vault, and the files this machine
runs next. `test_justfile.py` holds both.

## 11.6 Which scenarios need the network

`common`, `vscode_server`, `dev_tools`, `tailscale`, `controller` (its updates' uv from PyPI), `on` (the release's
install from PyPI and apt's packages) and the `system` scenario install packages inside the container and need working
Docker DNS. `proxmox_vm` and `proxmox_template` talk only to local fakes and still run offline.

The packages are real downloads, so those scenarios need internet access. A daemon cannot run in the test
container, so the `dev_tools` scenario installs the Docker Engine but does not start it.
