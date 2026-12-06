# 16.11 `control/` — what exists only with a control VM

`lib/claude_vm/control/` is where the add-on goes: everything that exists only with a control VM, its services and its
page.
The base, the command line alone, writes nothing here. It may import the rest of the new engine, and it is the one
subpackage that may import pydantic. Nothing outside it imports it. Its packages are the dependency group `control`
of `pyproject.toml` (fido2, segno, Starlette and uvicorn; [§13](../toolchain.md)). No install of the base brings fido2
and segno, and every other subpackage imports without them; Starlette and uvicorn come with the `mcp` group too. No
module outside `control/` and the add-on's own tests imports one of the four, or `control/` itself
(`tests/unit/test_aw_guards.py`).

Every name the add-on gives a controller is spelled once, in `lib/claude_vm/control/names.py`: the accounts of its five
programs (the service, which holds the page, the API, the scheduler, the approvals and the notifications; the job; the
key holder; the bridge; and the jump, with root for the updater), the two groups of the sockets more than one account
connects to (the API's, for the bridge and the jobs; the key holder's, for the service, the jobs and the bridge), its
units, its sockets, its directories and files, the roles a peer can have, and the kinds of job that renew GitHub's login
and read the machines' status. A directory a unit makes is there also in the form its unit's line takes (relative to
/run, /var/lib or /var/cache), a socket and a file also by its own name, and `in_unit` writes a path with systemd's
specifier. Every account, group and unit begins with `aw-`, the prefix needrestart's override for the product's units is
to match. The module imports the standard library alone, so that the bridge's programs and the updater read it with no
package of a release installed. No other file of `control/`, and none of the controller's role, spells a name of it,
whole, in a unit's form, by its prefix, or in a file's own name. And a name of it is used only whole: nothing that holds
a letter, and no other of its names, is joined to one, by `+`, `/`, `%`, `format`, an f-string or a path's join in code,
or by `~`, `+`, a joining filter or text against `{{ }}` in a template or a unit file; every piece a caller needs is a
name of its own (`tests/unit/test_control_names.py`).
