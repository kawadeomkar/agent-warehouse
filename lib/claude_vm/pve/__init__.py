"""The typed client of the Proxmox VE API, the one table that names each of its calls' privilege, which init grants from
and the permission check reads, a VM's record as the text of its notes, the base template judged from what was read of
it, the one rule of what is the fleet's with the types every write of a VM takes, in plain code that status may
import, and the access script's fixed text, which runs Proxmox's command line on a host as root
(docs/architecture/engine/5-pve.md §16.5).

It imports vendors/ for its one HTTPS transport, schema/, and of lib/claude_vm/'s own modules only those it
needs; nothing of engine/, cli/ or control/, and no pydantic. Imported by engine/ and the rest of the new engine that
asks Proxmox; none of lib/claude_vm/'s own modules imports it.
"""
