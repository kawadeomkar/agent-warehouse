---
paths:
  - "tests/**"
  - "molecule/**"
  - "roles/*/molecule/**"
  - "tools/aw"
---

Every test: what earns a test its place, what a test never touches, the scenarios and xdist's groups. `CLAUDE.md`'s
groups hold here too.

**What earns a test its place.** A test holds behaviour a person, an agent or an operator can observe: it fails when
that behaviour breaks, and passes through a rename, a restructure, a reorder or a reworded message nobody reads
([§11.1](../../docs/architecture/testing.md#111-unit--just-test-unit)). These rules bind every file of `tests/`, the
engine's and the rest, and a reviewer holds a change to them.

- **A static rule is configuration, not a test.** What may import, call or start what is `pyproject.toml`'s: ruff's
  banned names (`TID251`, an owner's line marked `# noqa: TID251` so that RUF100 refuses the mark it no longer needs,
  never a file exempt whole; `tests/ruff.toml` for the tests, `lib/claude_vm/control/ruff.toml` for the add-on),
  import-linter's contracts between the modules of
  `lib/claude_vm` (`[tool.importlinter]`), both run by `just lint python`, or Pyrefly's types; what a test's process
  may write, start or bind is `engine_guard`'s (`tests/unit/aw_kit.py`), an audit hook once it installs one. Until that
  lands, the scanners that stand in for it stay, and no new one is written. A road a reviewer finds is closed by
  narrowing the API - an argument made keyword-only, one chokepoint - never by a new row in a scan. A checker holds
  only the roads it is seen to fail on: Pyrefly passes a required keyword once a default is added to it or the call
  carries it through `**`, so a scan that holds such a rule stays, with a planted case of each road the checker
  misses. A name reached by `getattr` and a string, which ruff's banned names pass, is no road: code is read.
- **A scanner that must stay keeps one planted case of each road it walks, and no list of spellings beyond them.**
  Each word or form it is written to catch is a road of its own: a pattern that loses one alternative passes every
  row but that one's.
- **No test copies a product table**, a file list, hashes, exact argv or a list of the standard library's modules.
  The invariant over the table is the test: no two options share a spelling, every verb that changes something locks.
- **A sentence is asserted only where its wording is the contract**: a line the wiki quotes, a NEXT STEPS or retry
  line a person types back, an MCP result, an exit status. Anywhere else the test asserts the outcome.
- **An invariant names the mechanism that holds it and its test**: every group of a rules file names a test file or a
  scenario, and that test holds behaviour someone can observe, run against the real code, not a scan of its source.
- **A fix adds at most one test, which fails before the fix on what a user sees.** A seam between modules is crossed
  through both real sides: where the fault sat behind a stand-in, the stand-in is made stricter, never stubbed again.
  A fixture is made by the real producer - a step's settings, a record, a status read - never by hand.
- **A review finding is a row of a property or a table that exists**, not a new walk of one example.
- **A fake does what the real system does on a bad normal day** - the listing's lag, a slow task, its checks on - and
  a test that needs it kinder turns that off by name.
- **One process per exit path, not per row.** A table of refusals, sentences or values runs in the test's own process,
  against the function the verb calls; one run through `tools/aw` holds each distinct exit. A test that starts
  something has at most three cases and no stacked parametrize, unless a comment beside each further case names the
  fault only it catches.
- **No test waits for a product constant at its real value**: it sets the grace, poll or deadline small through the
  seam the module has, and waits for an event by a short poll, never a `sleep` past 0.1 s. A race hunt runs its full
  count on CI's schedule and a small one on each push.
- **A ratchet names the card or release it ends at, and goes then**; a test that compares the new side with the old
  goes with the old side.
- **A change says what its tests cost**: the worker-seconds its new and changed tests add, from `--durations=0` over
  the files it touches, on a lane; past 30, it says why.

Scenarios are slow and disk-hungry. Run the ones your change touches, one at a time, rather than
`just test`, until you are ready to finish; `--jobs N` runs them N at a time on a machine with the room.

`common`, `vscode_server`, `dev_tools`, `tailscale`, `controller` and the `configure` and `system` scenarios install
packages inside the container and need working Docker DNS. `proxmox_vm`, `proxmox_template` and the `provision` scenario talk only to
local fakes, so they still run when the network is down — if apt fails to resolve a mirror, that is the machine, not the
change.

## Invariants — do not break these

- **Tests never open the developer's browser, touch their clipboard, or read their terminal.** The sign-ins open a page
  and give GitHub's code to a clipboard from the engine's own process, which in an engine test is the test's (the
  opener is `CLAUDE.md`'s), where `engine_guard`'s stand-ins (below) stand first; a test that sees a page opened puts
  recorders of its own first (`test_aw_signin_github.py`'s `desktop`). A test types at a pseudo-terminal of its own
  (`harness._at_a_pseudo_terminal`, as `tests/unit/test_aw_ask.py` does). Read
  [§11.1](../../docs/architecture/testing.md#111-unit--just-test-unit) first.
- **Tests never touch a real Proxmox, GitHub, Tailscale or hypervisor.** `tests/molecule/` holds the fakes
  ([§11.4](../../docs/architecture/testing.md#114-the-fakes--testsmolecule)): a stateful PVE API with pools, ACLs, tokens
  and a guest agent, `qm`, `pveum`, `virt-customize`, `virt-cat`, GitHub's API over local bare repositories,
  Tailscale's API, `gh`, `tailscale`, the vendors' download servers signed by keys of the tests' own, and a Messages
  API; `tests/unit/aw_machine.py`'s stand-in machines and `aw_signins.py`'s `claude` and `gh` stand in for a machine.
  `engine_guard` (below) refuses the network past loopback (`tests/unit/test_aw_guards.py`). Extend a fake rather
  than reaching for the network.
- **Tests never read or write the developer's `~/.claude`.** Read
  [§11.1](../../docs/architecture/testing.md#111-unit--just-test-unit) first. The autouse `aw_home` gives every test a `HOME`,
  XDG folders and an `AGENT_WAREHOUSE_HOME` of its own (`tests/unit/test_aw_guards.py`). `aw code`'s handoff, carry and
  sync run with `CLAUDE_CONFIG_DIR` and the stand-in VM's home in the test's own directory and git with
  `GIT_CONFIG_GLOBAL=/dev/null`, which the guard in `tests/unit/test_aw_handoff.py` holds; `aw mcp` registers with a
  stand-in `claude` (`tests/unit/test_aw_mcp_register.py`). `aw_home` is never session-scoped.
- **Tests never write into the developer's `~/.ssh`.** Read
  [§11.1](../../docs/architecture/testing.md#111-unit--just-test-unit) first. The managed SSH config, the product's
  known-hosts file and the person's own `~/.ssh` are under the test's own `HOME` (`aw_home`, above), and the `ssh` an
  engine test meets is `engine_guard`'s failing stand-in (below) unless the test puts its own first:
  `tests/unit/test_aw_guards.py` holds both.
- **Tests never read or write the developer's fleet folder.** Read
  [§16.9](../../docs/architecture/engine/9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)
  first. Every test's home is its own (`aw_home`, above), and the session fails on a change to a fleet folder of the
  developer's; which module names the folders and reads the key is `CLAUDE.md`'s. `tests/unit/test_aw_fleet_paths.py`
  holds it.
- **Tests never touch the login keychain, an engine test's own process is guarded as a run is, and a test reaches
  `tools/aw` only through its kit.** Read [§11.1](../../docs/architecture/testing.md#111-unit--just-test-unit) first.
  `tests/unit/aw_kit.py`'s `engine_guard` holds every `engine` test: failing stand-ins first on `PATH`, `BROWSER` one of
  them (the desktop's openers and keychains, `gh`, `ssh` and more), one reached failing the test, no network past
  loopback, and `GIT_CONFIG_NOSYSTEM=1`, which an `env=` built from nothing names or is listed. A test never sets
  `PATH`, `HOME`, `BROWSER`, `AGENT_WAREHOUSE_HOME` or an `XDG_` variable (`first_on_path`), reaches `tools/aw` by
  `run_aw` alone, names a wider fixture in `WIDER_THAN_A_TEST`; which modules call `Secret.reveal()` is `CLAUDE.md`'s.
  `test_aw_fleet_vaultkey.py` and `test_aw_guards.py` hold it (`test_an_env_from_nothing_names_git_config_nosystem`).

## Things that have bitten this repo

- **pytest-xdist's groups are the marks `tests/unit/conftest.py`'s hook puts on.** xdist 3.8.0 read them in its own
  `pytest_collection_modifyitems`, and a hook run after it marked nothing: loadgroup quietly became plain load,
  rebuilding every module fixture test by test (37.5 minutes against 9.8). 3.9.0 reads them from the final items in
  `pytest_collection_finish` and keeps the group off the id; the hook stays `tryfirst` so that pytest's `-m` sees the
  tests it marks `engine`. pytest is held at 9.1.1 (Dependabot's `ignore`): 9.2's `nodeid` no longer reads the
  `@<group>` xdist 3.8.0 wrote. `EACH_WORKER` names the cheap module fixtures made on each worker
  ([§11.1](../../docs/architecture/testing.md#111-unit--just-test-unit)).
  `test_shards.py` holds both, and `test_xdist_puts_each_group_on_one_worker` fails if it recurs.
