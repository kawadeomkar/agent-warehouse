"""The typed client of the Proxmox VE API, the one table that names each of its calls' privilege, which init grants from
and the permission check reads, a VM's record as the text of its notes, the base template judged from what was read of
it, the one rule of what is the fleet's with the types every write of a VM takes, in plain code that status may
import, and the access script's fixed text, which runs Proxmox's command line on a host as root
(docs/architecture/engine/5-pve.md §16.5).

It imports vendors/ for its one HTTPS transport, schema/, and of today's lib/claude_vm/ only what
tests/unit/test_aw_layout.py's REUSED names; nothing of engine/, cli/ or control/, no pydantic, and never today's
claude_vm.ansible. Imported by engine/ and the rest of the new engine that asks Proxmox; nothing of today's product
imports it.
"""
