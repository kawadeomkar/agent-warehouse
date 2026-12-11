"""The runner over OpenSSH: ssh as a child under hard limits, a machine's host key taken at first use and filed under
its identity, one shared control directory, and the ssh children a run holds (docs/architecture/engine/6-ssh.md §16.6).

It imports schema/, and of lib/claude_vm/'s own modules only those it needs; nothing of
engine/, cli/ or control/, and no pydantic. Imported by engine/, guest/ and the rest
of the new engine that reaches a machine; none of lib/claude_vm/'s own modules imports it.
"""
