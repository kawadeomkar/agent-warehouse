# 16. The engine that replaces the playbooks at 3.0

Today the engine is the `justfile`'s recipes over bash over `ansible-playbook`. The one that replaces it at 3.0 is
being built beside it, in this repository: one program, `aw`, whose engine is plain Python in the command's own
process on this machine, with Ansible kept only for the system layer inside a machine. Until the cutover nothing a
person sees changes. Every command is still `just`'s, the playbooks, roles and recipes stay and keep passing their
tests, and the new code is reached through `tools/aw` alone. Verbs do not move to it one at a time: the two engines
record what a VM is and what the settings are in different ways, and a VM one of them made must never be changed by
the other. So the cutover moves every verb at once.

This section describes the new engine's code as it is in the repository, and grows with it, a page for each of its
sections, in `docs/architecture/engine/`: the rule between the two engines first, then one for each subpackage, which
says what goes there until the change that builds a part writes how it works on that page. The package's own rules,
from [§7.10](custom-code.md#710-libclaude_vm--the-controllers-python-as-one-package), hold here as everywhere in
`lib/claude_vm/`: importing a module loads none of `ansible`, `yaml`, `asyncio` or `subprocess`, and a
package's `__init__.py` imports nothing. Its code is held to [the comment rule](../development/comments.md): a
comment is a pointer to a section, a test or an upstream issue, or a tool's directive, and a docstring the contract;
what prose it still holds is counted in `tests/unit/comments.json`, and the count only goes down.

| § | Section |
|---|---|
| [16.1](engine/1-the-two-engines.md) | The rule between the two engines |
| [16.2](engine/2-schema.md) | `schema/` — the command line's patterns and its table of verbs and options |
| [16.3](engine/3-cli.md) | `cli/` — the `aw` program |
| [16.4](engine/4-engine.md) | `engine/` — the workflows, one module a verb |
| [16.5](engine/5-pve.md) | `pve/` — the typed Proxmox client and the one table of privileges |
| [16.6](engine/6-ssh.md) | `ssh/` — the runner over OpenSSH |
| [16.7](engine/7-vendors.md) | `vendors/` — one HTTPS transport, Tailscale's calls, verified downloads |
| [16.8](engine/8-runs.md) | `runs/` — a run's record and text log, the locks, a detached run |
| [16.9](engine/9-fleet.md) | `fleet/` — the fleet's files, the settings, the secrets and the fleet's mark |
| [16.10](engine/10-guest.md) | `guest/` — the helper, the system layer's inputs, layer 2 |
| [16.11](engine/11-control.md) | `control/` — what exists only with a control VM |
