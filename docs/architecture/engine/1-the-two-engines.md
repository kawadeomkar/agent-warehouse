# 16.1 The rule between the two engines

The new engine was built beside the 2.x playbooks, and a rule kept the two apart while both were in the tree: nothing
of the 2.x side imported the new subpackages or named `tools/aw`, and the new engine reused only the modules of
`lib/claude_vm/` a list named, each with why. Cards K24 to K29 deleted the 2.x side, and K29 the test of
that rule with its last files. What is left of it:

- **Each subpackage says what it holds and what it imports.** Its `__init__.py`'s docstring names the subpackages it
  imports, and what it never does (Ansible, which the engine runs only as a child process; pydantic, but in `control/`).
  `tests/unit/test_aw_packages.py` holds only that each is a package whose docstring speaks of what it imports (the
  word "import"), not what the docstring names, which a review reads; and the import cost test to walking every one. Only the files
  `tests/unit/test_aw_ansible_imports.py` lists import `ansible`.
- **No package 3.0 removed, and no pydantic.** No module of the subpackages, `secret.py` or `tools/aw` imports `proxmoxer` or `requests`, which leave with the 2.x playbooks, or `httpx2`, which only the MCP
  SDK brings (the test reads those four; `tools/mcp`, the server `aw mcp` registers, is not among them); only `control/` imports pydantic, which the base does not use. `tests/unit/test_aw_guards.py` holds it.
  Of the product's own dependencies `certifi` is imported by `vendors/trust.py` alone, and of the standard library
  `urllib.request` by `vendors/proxy.py` alone (16.7).

`tools/aw` is the program, on the model of `tools/mcp`. Run as `python -I`, it puts this checkout's `lib/` first on
`sys.path`, checks with `claude_vm.own` that the `claude_vm` imported is this checkout's, and runs
`lib/claude_vm/cli/main.py`'s `main` with its own path first and then the words typed, which 16.3 reads. A person
starts it with the launcher at the checkout's top, `aw` (16.3). `--version` alone answers with one line, `aw from the
checkout <path>`. The path is worked out from `tools/aw`'s own path and from nothing else, and a checkout has no
version number of its own. A Ctrl-C that reaches `main`, at deploy's question or in a verb that does not end it itself
(the take-over's first reach, card L43's finding 36), ends the run cancelled, exit 130, with nothing more said and no
traceback (`tests/unit/test_aw_cli_printer.py`).

Beside the subpackages, `lib/claude_vm/secret.py` holds what the engine wraps a secret in as soon as it reads one: a
`Secret`, which `repr`, `str`, an f-string, `format` and a log line show as a mark, which refuses to be pickled or
turned into JSON, and whose plain value only `reveal()` reads, at the one place that sends it on.
`tests/unit/test_aw_guards.py` holds the modules that call `reveal()` to its `REVEALS`, each with the reason it sends
the secret on: the transport (16.7), for a request's header or form, and the SSH runner (16.6), for a child's standard
input. The engine's tests, `tests/unit/test_aw_*.py` and the add-on's `test_control_*.py`, run alone
with `just test engine`, are kept off this machine in their own process as a run of `tools/aw` is, and reach `tools/aw`
only through their kit ([§11.1](../testing.md#111-unit--just-test-unit)).
