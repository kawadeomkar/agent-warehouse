---
paths:
  - "lib/claude_vm/fleet/**"
  - "lib/claude_vm/engine/init.py"
  - "tests/unit/test_aw_fleet_*.py"
  - "tests/unit/test_aw_{vault_verb,settings_verb,engine_init}.py"
  - "lib/claude_vm/cli/status.py"
  - "lib/claude_vm/runs/{ask,children}.py"
  - "lib/claude_vm/runs/attached.py"
  - "lib/claude_vm/engine/certificate.py"
  - "lib/claude_vm/schema/printer.py"
---

The fleet's files on this computer: its hosts, the settings, the vault and its key, and what `aw init` writes.
`CLAUDE.md`'s groups hold here too.

## Invariants — do not break these

- **A process that holds the opened vault dumps no core, and no ending of `aw` alone leaves its document in a file.**
  Read [§16.9](../../docs/architecture/engine/9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)
  first. `fleet/vaultkey.py`'s `undumpable` (core limit none, and on Linux not dumpable) runs before the key is looked
  for or made, and first in `init`; the document goes in the person's runtime folder, and a guard
  (`children.start_guard`) deletes its folder once `aw` is gone, a SIGKILL included; a Ctrl-\ at the verb's own
  questions is a Ctrl-C. `tests/unit/test_aw_vault_verb.py` holds it.
- **`aw init` writes only what is still unset, only at a terminal or as given, and the vault only sealed.** Read
  [§4.12](../../docs/architecture/lifecycle.md#412-aw-init-the-fleet-and-what-it-makes-on-the-host) first.
  `lib/claude_vm/engine/init.py` asks, through `runs/ask.py` alone, only where a value is unset; a value given that
  differs from the one set fails naming both, and writes nothing. It writes through the fleet's writers alone, every
  secret into the vault, one file sealed whole; the token's secret (`--token-secret-file` or
  `AGENT_WAREHOUSE_TOKEN_SECRET`) and Tailscale's auth key never come from the command line, and a word after the options
  is refused unsaid; no request carries the token before the certificate is settled
  (`tests/unit/test_aw_engine_init.py`).
- **`aw settings` reads without changing anything, but for the one value `--value` writes or `--reset` takes out, and
  never prints or writes a secret.** Read
  [§4.17](../../docs/architecture/lifecycle.md#417-aw-vault-and-aw-settings-the-fleets-files) first. Every setting is a row of
  one typed table, `lib/claude_vm/fleet/registry.py`, and a value is held to its row's type and written in the file its
  row's home names. A secret is the vault's, its row said set or not set and never its value; a name the vault holds, a
  value that holds a secret the vault holds and one that opens a template are refused, the value never said back
  (`tests/unit/test_aw_settings_verb.py`).
