"""A fleet's files and its state: where they are, the hosts as folders, the typed table of settings and its overrides,
the one encrypted file of secrets, the fleet's ID and mark, and a host opened from them (
§16.9).

It imports schema/, vendors/proxy.py (the one check of the setting network_proxy) and vendors/trust.py's refusal of a
file of certificates, pve/ for the client a host is opened with (opened.py), and of lib/claude_vm/'s own modules only
those it needs; nothing of engine/, cli/ or control/, and no pydantic. Imported by cli/, engine/, runs/ and guest/, and
opened.py, a host opened, by status too once card G16 reads the pool through it; none of lib/claude_vm/'s own modules
imports it.
"""
