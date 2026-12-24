"""The vendors' side of the new engine: one HTTPS transport, which the Proxmox client uses too, the vendors' one
certificate file, Tailscale's and GitHub's calls, and downloads held to their vendor's signature or digest
(docs/architecture/engine/7-vendors.md §16.7).

It imports schema/, and of lib/claude_vm/'s own modules only those it needs; nothing of
engine/, cli/ or control/, and no pydantic. Imported by pve/, engine/ and the rest of
the new engine that calls out; none of lib/claude_vm/'s own modules imports it.
"""
