"""The new engine's workflows, one module a verb: what a run of deploy, destroy, login, status, code and the rest does,
in the command's own process, in place of the playbooks (docs/architecture/engine/4-engine.md §16.4).

It imports the clients (pve/, ssh/, vendors/), runs/, fleet/, guest/ and schema/, and of lib/claude_vm/'s own modules
only those it needs; never cli/, control/ or pydantic, and Ansible itself only as a child process. Imported by cli/,
only when a verb that changes something is dispatched; the clients never import it, nor does any of lib/claude_vm/'s own
modules.
"""
