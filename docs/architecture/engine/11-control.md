# 16.11 `control/` — what exists only with a control VM

`lib/claude_vm/control/` is where the add-on goes: everything that exists only with a control VM, its services and its
page.
The base, the command line alone, writes nothing here. It may import the rest of the new engine, and it is the one
subpackage that may import pydantic. Nothing outside it imports it. Its packages are the dependency group `control`
of `pyproject.toml` (fido2, segno, Starlette and uvicorn; [§13](../toolchain.md)). No install of the base brings fido2
and segno, and every other subpackage imports without them; Starlette and uvicorn come with the `mcp` group too. No
module outside `control/` and the add-on's own tests imports one of the four, or `control/` itself
(`tests/unit/test_aw_guards.py`).
