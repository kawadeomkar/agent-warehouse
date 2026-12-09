---
paths:
  - "lib/claude_vm/engine/{code,handoff,carry,aliases}.py"
  - "lib/claude_vm/editors/**"
  - "lib/claude_vm/cli/started.py"
  - "lib/claude_vm/repo_sync.py"
  - "lib/claude_vm/sessions.py"
  - "tests/unit/test_aw_{code,handoff,carry,repo_sync,aliases}*.py"
  - "tests/unit/test_repo_sync.py"
---

`aw code` and the editors: the managed SSH config, the window, the sessions handed over, the carry and the
repository sync. `CLAUDE.md`'s groups hold here too.

## Invariants — do not break these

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
  `refs/agent-warehouse/sent/`; there `git_sync_apply` alone writes, by fixed verbs (`test_repo_sync.py`): a branch
  moves only where the VM added nothing, uncommitted changes go all or none, an ignored file only where the VM has none
  or the sync's own, no tier 0, no link followed. Nothing it meets fails the run; it is said (`test_aw_repo_sync.py`).
