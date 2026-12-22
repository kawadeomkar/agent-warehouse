---
paths:
  - "lib/claude_vm/fleet/**"
  - "tests/unit/test_aw_{fleet,vault,settings,report}*.py"
  - "lib/claude_vm/control/client/settings.py"
---

The fleet's files: its hosts and its settings. `CLAUDE.md`'s groups hold here too.

## Invariants — do not break these

- **A host is a folder of the fleet's files, and nothing of one host's reaches another.** Read
  [§16.9](../../docs/architecture/engine/9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)
  first. Each host is `fleet/hosts/<name>/`, read by `lib/claude_vm/fleet/hosts.py`; its `host.yml` holds no field of
  one computer's and is written by `hosts.write` alone (`tests/unit/test_aw_fleet_hosts.py`,
  `test_aw_fleet_host_writer.py`). A host's own file never supplies another (`test_aw_fleet_overrides.py`), a name
  another host's alias records is refused (`test_aw_fleet.py`); the line that names a VM is `CLAUDE.md`'s.
- **`aw settings` reads without changing anything, but for the one value `--value` writes or `--reset` takes out, and
  never prints or writes a secret.** Read
  [§4.17](../../docs/architecture/lifecycle.md#417-aw-vault-and-aw-settings-the-fleets-files) first. Every setting is a row of
  one typed table, `lib/claude_vm/fleet/registry.py`, and a value is held to its row's type and written in the file its
  row's home names. A secret is the vault's, its row said set or not set and never its value; a name the vault holds, a
  value that holds a secret the vault holds and one that opens a template are refused, the value never said back
  (`tests/unit/test_aw_settings_verb.py`).
