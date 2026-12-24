"""The add-on: everything that exists only with a control VM, its services and its page. The base, the command line
alone, writes nothing here (docs/architecture/engine/11-control.md §16.11).

It may import the rest of the new engine, and is the one subpackage that may import pydantic; of
lib/claude_vm/'s own modules only those it needs. Nothing outside control/ imports it: cli/dispatch.py loads
control/client/remote.py by name, as it loads a verb's handler, where the fleet's record names a controller.
"""
