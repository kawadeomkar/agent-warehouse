---
paths:
  - "tests/**"
  - "molecule/**"
  - "roles/*/molecule/**"
  - "lib/claude_vm/{desktop,runs/ask}.py"
  - "lib/claude_vm/fleet/{paths,vaultkey}.py"
  - "tools/aw"
---

Every test: what a test never touches, the scenarios and xdist's groups. `CLAUDE.md`'s groups hold here too.

Scenarios are slow and disk-hungry. Run the ones your change touches, one at a time, rather than
`just test`, until you are ready to finish; `--jobs N` runs them N at a time on a machine with the room.

`common`, `vscode_server`, `dev_tools`, `tailscale`, `controller` and the `configure` and `system` scenarios install
packages inside the container and need working Docker DNS. `proxmox_vm`, `proxmox_template` and the `provision` scenario talk only to
local fakes, so they still run when the network is down — if apt fails to resolve a mirror, that is the machine, not the
change.

## Invariants — do not break these

- **Tests never open the developer's browser, touch their clipboard, or read their terminal.** The sign-ins open a page
  and give GitHub's code to a clipboard from the engine's own process, which in an engine test is the test's: only
  under `login_desktop`, only the vendor's own page, by `lib/claude_vm/desktop.py`'s `page_opener`, where
  `engine_guard`'s stand-ins (below) stand first; a test that sees a page opened puts recorders of its own first
  (`test_aw_signin_github.py`'s `desktop`). A question is asked only at a terminal the run holds (`runs/ask.py`'s
  `terminal()`), and a test types at a pseudo-terminal of its own (`harness._at_a_pseudo_terminal`, as
  `tests/unit/test_aw_ask.py` does). Read [§11.1](../../docs/architecture/testing.md#111-unit--just-test-unit) first.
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
  first. Only `lib/claude_vm/fleet/paths.py` names a fleet's folders and `AGENT_WAREHOUSE_HOME`, and only it and
  `fleet/vaultkey.py` the key file, which a module reads only where `READ_THE_KEY` says why; a home is the installed
  program's by the file system's identity (`paths.inside`), never its text; outside `fleet/` nothing removes what
  reaches the key, and each change that removes files holds it byte for byte. Every test's home is its own
  (`aw_home`, above), and the session fails on a change to a fleet folder of the developer's.
  `tests/unit/test_aw_fleet_paths.py` holds it.
- **Tests never touch the login keychain, an engine test's own process is guarded as a run is, and a test reaches
  `tools/aw` only through its kit.** Read [§11.1](../../docs/architecture/testing.md#111-unit--just-test-unit) first.
  `tests/unit/aw_kit.py`'s `engine_guard` holds every `engine` test: failing stand-ins first on `PATH`, `BROWSER` one of
  them (the desktop's openers and keychains, `gh`, `ssh` and more), one reached failing the test, no network past
  loopback, and `GIT_CONFIG_NOSYSTEM=1`, which an `env=` built from nothing names or is listed. A test never sets
  `PATH`, `HOME`, `BROWSER`, `AGENT_WAREHOUSE_HOME` or an `XDG_` variable (`first_on_path`), reaches `tools/aw` by
  `run_aw` alone, names a wider fixture in `WIDER_THAN_A_TEST`; only `REVEALS`'s modules call `Secret.reveal()`.
  `test_aw_fleet_vaultkey.py` and `test_aw_guards.py` hold it (`test_an_env_from_nothing_names_git_config_nosystem`).

## Things that have bitten this repo

- **pytest-xdist's groups are made in xdist's own `pytest_collection_modifyitems`.** The hook in
  `tests/unit/conftest.py` that marks them stays `tryfirst`: after xdist's it marked nothing, and loadgroup quietly
  became plain load, rebuilding every module fixture test by test (37.5 minutes against 9.8). pytest is held at 9.1.1
  (Dependabot's `ignore`): 9.2's `nodeid` no longer reads the `@<group>` xdist 3.8.0 writes. `EACH_WORKER` names the
  cheap module fixtures made on each worker ([§11.1](../../docs/architecture/testing.md#111-unit--just-test-unit)).
  `test_shards.py` holds both, and `test_xdist_puts_each_group_in_its_tests_ids_and_on_one_worker` fails if it recurs.
