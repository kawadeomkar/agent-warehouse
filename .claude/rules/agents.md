---
paths:
  - "lib/claude_vm/mcp/**"
  - "lib/claude_vm/cli/mcp_*.py"
  - "lib/claude_vm/engine/mcp.py"
  - "tools/mcp"
  - "tests/unit/test_aw_mcp_*.py"
  - "tools/aw-mcp"
---

The agents' server, `aw mcp`: what it runs, `aw` alone, and what it is configured by. `CLAUDE.md`'s groups hold here
too.

## Invariants — do not break these

- **The MCP server runs `aw` and nothing else, configured by its arguments alone.** Read
  [Agents through MCP](../../docs/architecture/security-model.md#agents-through-mcp) first. `tools/mcp` runs `aw` as a child,
  a run as `aw <verb> --detach`; its schemas are the one table's, a call with any other argument is refused, each value
  reaches `aw` as one argument and never a shell, a run's environment is an allow list, nothing of the session's, and
  the server never exits at its start (`tests/unit/test_aw_mcp_server.py`). No tool takes or returns a secret; `destroy`,
  `settings_set`, `init` and `install` carry `requiresUserInteraction`, and `destroy` and `settings_set` run only with the
  dialog's code (`tests/unit/test_aw_mcp_confirm.py`).
