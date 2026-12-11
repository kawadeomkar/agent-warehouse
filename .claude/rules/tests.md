---
paths:
  - "tests/**"
  - "molecule/**"
  - "roles/*/molecule/**"
---

Every test: the scenarios and xdist's groups. What a test never touches is `CLAUDE.md`'s, whose groups hold here
too.

Scenarios are slow and disk-hungry. Run the ones your change touches, one at a time, rather than
`just test`, until you are ready to finish; `--jobs N` runs them N at a time on a machine with the room.

`common`, `vscode_server`, `dev_tools`, `claude_code`, `github_projects`, `tailscale` and the `configure` and
`system` scenarios install packages inside the container and need working Docker DNS. `proxmox_vm`,
`proxmox_template` and the `provision` scenario talk only to local fakes, so they still run when the network is down —
if apt fails to resolve a mirror, that is the machine, not the change.

## Things that have bitten this repo

- **pytest-xdist's groups are made in xdist's own `pytest_collection_modifyitems`.** The hook in
  `tests/unit/conftest.py` that marks them stays `tryfirst`: after xdist's it marked nothing, and loadgroup quietly
  became plain load, rebuilding every module fixture test by test (37.5 minutes against 9.8). pytest is held at 9.1.1
  (Dependabot's `ignore`): 9.2's `nodeid` no longer reads the `@<group>` xdist 3.8.0 writes. `EACH_WORKER` names the
  cheap module fixtures made on each worker ([§11.1](../../docs/architecture/testing.md#111-unit--just-test-unit)).
  `test_shards.py` holds both, and `test_xdist_puts_each_group_in_its_tests_ids_and_on_one_worker` fails if it recurs.
