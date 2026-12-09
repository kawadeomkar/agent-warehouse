---
paths:
  - "playbooks/**"
  - "roles/**"
  - "inventory/**"
  - "filter_plugins/**"
  - "callback_plugins/**"
  - "tools/**"
  - "/{justfile,deploy.yml,ansible.cfg,Vagrantfile}"
  - "lib/claude_vm/*.py"
  - "lib/claude_vm/{ansible,hosts,run,status,vpn}/**"
  - "lib/claude_vm/engine/controller_writes.py"
  - "/CLAUDE.md"
  - "tests/unit/test_{aw_layout,controller_writes,aw_layer1_play}.py"
---

The 2.x engine's files while they stay, and what binds the new engine to them. Each group goes with the card that
removes its files, and this file with the last. `CLAUDE.md`'s groups hold here too.

## Until 3.0.0: the 2.x engine's files

The 2.x engine's files - its playbooks but the layer-1 play's, `roles/proxmox_vm`, `roles/proxmox_template`,
`roles/github_projects` and `roles/claude_code`'s tasks, the inventory, `filter_plugins/`, `callback_plugins/`, its
tools and their tests - stay in the tree until the removal cards K24 to K29 take them out. The product runs none of them
but `playbooks/tasks/remote_tmp.yml`, which the layer-1 play imports, and the modules `guest/bundle.py` packs for `aw
code` from `playbooks/library/` and `playbooks/module_utils/`, which K28 moves. A group here binds such a file while it
stays and a change can still break a test, and goes with the card that removes it; the wiki's "Until 3.0.0" sections
describe the rest of them.

- **The layer-1 play opens with the guest play's tasks of the 2.x `playbooks/configure.yml`, held equal: a change to one
  is made in both.** Read
  [§16.10](../../docs/architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2) first. After
  its own check of the connection, `playbooks/system.yml` opens with them as they stand
  (`tests/unit/test_aw_layer1_play.py::test_the_opening_tasks_are_the_guest_play_s_own_as_they_stand`), until K25
  deletes `configure.yml`.
- **The list of what the product writes on this computer (`CLAUDE.md`'s) names each row of the 2.x list,
  `playbooks/vars/controller_writes.yml`, in that row's words.** Read [On the
  controller](../../docs/architecture/security-model.md#on-the-controller) first. Each row's `invariant` there is a phrase of
  `CLAUDE.md`, all nine in that group today, and
  `tests/unit/test_controller_writes.py::test_the_invariant_names_every_row` fails where one is gone; K26 deletes the
  list and the test.
