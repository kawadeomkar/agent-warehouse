# 16.1 The rule between the two engines

The rule is one-way, and `tests/unit/test_aw_layout.py` holds both halves of it.

- **Nothing of today's product reaches the new engine.** No file of the `justfile`, `deploy.yml`, `ansible.cfg`, the
  `Vagrantfile`, `playbooks/`, `roles/`, `filter_plugins/`, `callback_plugins/`, `inventory/` or `tools/` (but
  `tools/aw` itself, and `tools/comments`, which names the new engine's files to hold them to the comment rule),
  and no module of `lib/claude_vm/` outside the new subpackages, names `tools/aw` or imports a
  module of the new engine. A Python file is read as a syntax tree: its imports, the relative ones resolved, the
  strings it holds, and the module it hands to `plugin.filters`, each placed at the function or class of the file's
  top level that holds it, or at the file where none does. Any other file is read as text, so `ansible.cfg`, which
  every run of today's reads, never names the new engine's Ansible folder: only the configuration the engine writes
  for its own Ansible child does. Before the cutover the test's allow list holds three functions of one file, the
  readers behind `tools/docs.py`'s `--from-table` (the one table, the settings table and the engine's list of what
  it writes on the computer), each importing the new engine inside itself; a naming anywhere else in the file fails,
  so `just docs`, which runs it without the switch, loads none of it. The cutover makes those readers the default
  and fills the rest of the list.
- **The new engine reuses only what it names.** Of today's `lib/claude_vm/`, the new subpackages and `tools/aw` import
  only the modules and packages in the test's `REUSED`, each with the reason it is reused, at the top of a file or
  inside a function. `records` and `refs` are not among them, since the table of verbs and the printer of a command
  take their place; nor is `ansible`, today's engine of playbooks, nor the rest of `run`. A change that needs another
  module adds it to `REUSED`, with its reason, in the same commit. Never a module that imports Ansible when it is
  imported.
- **What it reuses brings in only what is named too.** The test follows the imports of every module `REUSED` names,
  and of what those import in turn, all the way down, at the top of a file or inside a function. Each module it
  reaches is in `REUSED`, or in a second list, `REACHED`, with the reason it is brought in. Today `REACHED` holds five
  modules the new engine's own code never imports: `records` and `refs`, on which `catalogue`, `editors`, `hosts`,
  `status` and `vpn` build their records; `run.model` and `run.recipes`, which `tui.run` draws; and `vault`, an
  ansible-vault file read without Ansible, which `hosts` and `status`'s settings read. None of them is `ansible`, by any
  road.
- **No package the cutover removes, and no pydantic.** No module of the new subpackages, `secret.py`, `tools/aw` or
  `tools/aw-mcp` imports `proxmoxer` or `requests`, which leave with today's product, or `httpx2`, which only the MCP
  SDK brings; only `control/` imports pydantic, which the base does not use. `tests/unit/test_aw_guards.py` holds it.
  Of the product's own dependencies `certifi` is imported by `vendors/trust.py` alone, and of the standard library
  `urllib.request` by `vendors/proxy.py` alone (16.7).

`tools/aw` is the program, on the model of `tools/mcp`. Run as `python -I`, it puts this checkout's `lib/` first on
`sys.path`, checks with `plugin.own` that the `claude_vm` imported is this checkout's, and runs
`lib/claude_vm/cli/main.py`'s `main` with its own path first and then the words typed, which 16.3 reads. A person
starts it with the launcher at the checkout's top, `aw` (16.3). `--version` alone answers with one line, `aw from the
checkout <path>`. The path is worked out from `tools/aw`'s own path and from nothing else, and a checkout has no
version number of its own.

Beside the subpackages, `lib/claude_vm/secret.py` holds what the engine wraps a secret in as soon as it reads one: a
`Secret`, which `repr`, `str`, an f-string, `format` and a log line show as a mark, which refuses to be pickled or
turned into JSON, and whose plain value only `reveal()` reads, at the one place that sends it on.
`tests/unit/test_aw_guards.py` holds the modules that call `reveal()` to its `REVEALS`, each with the reason it sends
the secret on: the transport (16.7), for a request's header or form, and the SSH runner (16.6), for a child's standard
input. The engine's tests, `tests/unit/test_aw_*.py` and the add-on's `test_control_*.py`, run alone
with `just test engine`, are kept off this machine in their own process as a run of `tools/aw` is, and reach `tools/aw`
only through their kit ([§11.1](../testing.md#111-unit--just-test-unit)).
