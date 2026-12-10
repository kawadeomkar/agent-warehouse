---
paths:
  - "playbooks/**"
  - "roles/**"
  - "tools/**"
  - "/{justfile,ansible.cfg,Vagrantfile}"
  - "lib/claude_vm/*.py"
  - "lib/claude_vm/{hosts,run,status,vpn}/**"
  - "lib/claude_vm/engine/controller_writes.py"
  - "/CLAUDE.md"
  - "tests/unit/test_{aw_layout,aw_controller_writes,aw_layer1_play}.py"
---

The 2.x engine's files while they stay, and what binds the new engine to them. Each group goes with the card that
removes its files, and this file with the last. `CLAUDE.md`'s groups hold here too.

## Until 3.0.0: the 2.x engine's files

The 2.x engine's files - its playbooks but the layer-1 play's, its tools and their tests - stay in the tree until the
removal cards K24 to K29 take them out (K27 took the inventory and the callback; K28 the guest roles' 2.x tasks,
the role github_projects and the filter adapters). The product runs none of them but `playbooks/tasks/remote_tmp.yml`,
which the layer-1 play imports, and the modules `guest/bundle.py` packs for `aw code` from `playbooks/library/` and
`playbooks/module_utils/`, which K28 moves. A group here binds such a file while it stays and a change can still break a
test, and goes with the card that removes it; the wiki's "Until 3.0.0" sections describe the rest of them.

- **Nothing of the 2.x side reaches the new engine but what `ALLOWED` names, and the new engine reuses only what
  `REUSED` names.** Read [§16.1](../../docs/architecture/engine/1-the-two-engines.md#161-the-rule-between-the-two-engines)
  first. No file `TODAY` lists (the `justfile`, `ansible.cfg`, `playbooks/`, `roles/`, `tools/` and the rest) or 2.x
  module of `lib/claude_vm/` imports the new subpackages or names `tools/aw`, but `ALLOWED`'s, each with why (the
  wiki's readers of the tables, `tools/mcp`, two status lines, and the roles' one filter adapter, which `ansible.cfg`
  and the scenarios name). The new engine imports of the rest of `lib/claude_vm/` only `REUSED`'s modules, and those
  only `REUSED`'s or `REACHED`'s, never Ansible. `tests/unit/test_aw_layout.py` holds both; K29 deletes it and this
  group, with the last of the 2.x side.
- **The layer-1 play opens with the guest play's tasks of the 2.x `playbooks/configure.yml`, held equal: a change to one
  is made in both.** Read
  [§16.10](../../docs/architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2) first. After
  its own check of the connection, `playbooks/system.yml` opens with them as they stand
  (`tests/unit/test_aw_layer1_play.py::test_the_opening_tasks_are_the_guest_play_s_own_as_they_stand`), until K29
  deletes `configure.yml` with the Vagrantfile that runs it.
- **The list of what the product writes on this computer (`CLAUDE.md`'s) names each row of the 2.x list, in that row's
  words.** Read [On the controller](../../docs/architecture/security-model.md#on-the-controller) first. The nine are
  the first rows of `lib/claude_vm/engine/controller_writes.py`, each named in `CLAUDE.md`'s group, and
  `tests/unit/test_aw_controller_writes.py::test_claude_md_s_group_names_each_of_2x_s_rows_in_its_words` fails where
  one is gone.
