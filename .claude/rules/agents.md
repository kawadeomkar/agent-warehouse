---
paths:
  - "lib/claude_vm/mcp/**"
  - "lib/claude_vm/cli/mcp_*.py"
  - "lib/claude_vm/engine/mcp.py"
  - "tools/mcp"
  - "tests/unit/test_aw_mcp_*.py"
---

The agents' server, `aw mcp`: what it runs and the gates an agent's call passes. `CLAUDE.md`'s groups hold here
too.

## Invariants — do not break these

- **The MCP server runs `aw` and nothing else, configured by its arguments alone.** Read
  [Agents through MCP](../../docs/architecture/security-model.md#agents-through-mcp) first. `tools/mcp` runs `aw` as a child,
  a run as `aw <verb> --detach`; its schemas are the one table's, a call with any other argument is refused, each value
  reaches `aw` as one argument and never a shell, a run's environment is an allow list, nothing of the session's, and
  the server never exits at its start (`tests/unit/test_aw_mcp_server.py`). No tool takes or returns a secret; `destroy`,
  `settings_set`, `init` and `install` carry `requiresUserInteraction`, and `destroy` and `settings_set` run only with the
  dialog's code (`tests/unit/test_aw_mcp_confirm.py`).
- **An agent never chooses where a credential goes, what runs as root, or which VM and host a run implies.** Read
  [Agents through MCP](../../docs/architecture/security-model.md#agents-through-mcp) first. `settings_set` changes only the
  rows of `lib/claude_vm/mcp/confirm.py`'s `ALLOWED`: never the vault's key settings, `claude_code_version` only a
  channel or a version (`tests/unit/test_aw_mcp_confirm.py`). A creating `deploy` names its VMs, and with several hosts
  its host (`deploy_refusal`); a run starts only from `main` with no tracked change unless `aw mcp --any-branch`
  (`branch_refusal`; `test_aw_mcp_jobs.py`, `test_aw_mcp_register.py`); past `agents_vm_cap` none is made
  (`test_aw_mcp_cap.py`). What a VM printed reaches a result only through `visible_text`, under `LIMIT` characters
  (`tests/unit/test_aw_mcp_server.py`'s `test_a_log_comes_back_with_no_escape_sequence_or_bidi_character`).
