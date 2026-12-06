# 16.11 `control/` — what exists only with a control VM

`lib/claude_vm/control/` is where the add-on goes: everything that exists only with a control VM, its services and its
page.
The base, the command line alone, writes nothing here. It may import the rest of the new engine, and it is the one
subpackage that may import pydantic. Nothing outside it imports it. Its packages are the dependency group `control`
of `pyproject.toml` (fido2, segno, Starlette and uvicorn; [§13](../toolchain.md)). No install of the base brings fido2
and segno, and every other subpackage imports without them; Starlette and uvicorn come with the `mcp` group too. No
module outside `control/` and the add-on's own tests imports one of the four, or `control/` itself
(`tests/unit/test_aw_guards.py`).

Every name the add-on gives a controller is spelled once, in `lib/claude_vm/control/names.py`: its seven accounts and
their two groups, its units, its sockets, its directories and files, the roles a peer can have, and the job kind that
renews GitHub's login. A directory a unit makes is there also in the form its unit's line takes (relative to /run,
/var/lib or /var/cache), a socket and a file also by its own name, and `in_unit` writes a path with systemd's
specifier. Every account, group and unit begins with `aw-`, the prefix needrestart's override for the product's units
is to match. The module imports the standard library alone, so that the bridge's programs and the updater read it with
no package of a release installed. No other file of `control/`, and none of the controller's role, spells a name of
it, whole, in a unit's form, by its own name joined to another, by its prefix, or in a file's own name
(`tests/unit/test_control_names.py`).
