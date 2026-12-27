# 13. Toolchain

Everything is pinned in `pyproject.toml`, locked with every package it pulls in (version and hash) in
`uv.lock`, and lives in the project's environment, which `tools/env-run` decides: a virtualenv of yours when
you bring one (`PYTHON=`, or `python3` as the shell finds it in the checkout when that is a virtualenv), and
otherwise the checkout's own. The launcher `aw` tells the same answer itself for an activated virtualenv, starting no
Python for it ([16.3](engine/3-cli.md#163-cli--the-aw-program)). Where `aw` or just was started in another repository -
through an alias such as `alias warehouse='just --justfile ~/agent-warehouse/justfile'`, from a project's own folder -
`python3` on `PATH` is never looked at: with that project's virtualenv active it is that project's, and an install
would put Ansible into it. The environment is then `PYTHON`'s, which such an alias can name
(`... justfile PYTHON=<yours>/bin/python`), or the checkout's own. Where just was started is `STARTED_IN` (the folder
it was started in, unless the command line names another), read as one word by `tools/check started` and handed to
`tools/env-run --started=<word>` by every recipe's `find_bin`; `just install` starts `aw install` there.

`aw install` is the launcher's `install_env`, the same step the launcher takes on its first use. It runs
`uv sync --locked`, which refuses a lock that no longer matches `pyproject.toml`: into one of yours `--inexact`, with
Python downloads off, so the versions the lock pins go in and nothing else of the environment is removed; into the
checkout's own, which the first run makes, `--managed-python --python 3.14` (`managed_python`, set in the launcher
`aw` and named by CI's setup action too, held to one by `tests/unit/test_justfile.py`'s
`test_the_managed_python_is_one_version`), on a Python uv downloads, exactly the lock's. Either sync takes the add-on's
group `control` too, which a release's `aw install` never does. Either sync has uv write the
bytecode of every package in the environment, the person's own packages too, and removes nothing for it
(`UV_COMPILE_BYTECODE`), and `tools/bytecode.py`, run by the environment's Python, compiles the checkout's
`lib/claude_vm`, which the environment's packages do not hold, failing the install on a module that does not compile,
named on one line: so no command after an install pays for compiling (experiment X69: with no bytecode, four of `aw`'s
quick reads were over their tenth of a second). After a pull, the first run compiles the modules the pull changed,
unless an install is run first. The floor is `pyproject.toml`'s `requires-python`, Python 3.13, which the program `aw`
and ansible-core 2.22 need: `aw install` refuses a virtualenv of yours below it before uv starts, in one sentence that
names the floor and the two ways out - a virtualenv of 3.13 or later, or none, so that the checkout's own is made - and
`tools/env-run --bin` and a tool's run refuse it in the same sentence (`--which` only names it); ruff checks `lib/`
against it (`py313`). CI runs on 3.14, and on 3.13 one shard of the unit suite and the engine's tests ([§12](ci.md)).
`aw install --lock` writes the lock after a pin is edited, installing nothing.

That environment lives in the checkout's folder outside it,
`${XDG_DATA_HOME:-~/.local/share}/agent-warehouse/checkouts/<folder>-<cksum of its path>`
(`tools/env-run --data`), never a `.venv` in the checkout, so a worktree or a second clone has its own; and the Galaxy
collections, which only the repository's tasks load - Molecule's scenarios and lint's Ansible parts - live in the same
folder for every checkout (`tools/env-run --collections`, exported as `ANSIBLE_COLLECTIONS_PATH` by every recipe,
through the justfile's `find_bin`), so one checkout's install never changes another's. `just clean env` deletes that
folder, and the one 1.x kept under `claude-on-proxmox/` rather than `agent-warehouse/` (`tools/env-run --legacy-data`).
After `aw install`, `just install` runs `ansible-galaxy` with `--no-cache`: its response cache writes an empty entry
before each request to Galaxy, and the retry after one that failed (a 502, a timeout) reads that entry and stops with
`Missing expected 'results' in ansible-galaxy cache` (ansible-core 2.22), so one bad answer from Galaxy failed the
install. It installs only when `tools/check collections` finds a collection not at its pin: for collections that all
are, ansible-galaxy says `Nothing to do` and advises a `--force` of its own, which `just install` does not take, so the
recipe says they are current instead. Dependabot's uv ecosystem moves the pins and the lock. uv writes the path the
environment was synced by into the first line of every command it installs, and a sync that installs nothing rewrites
none, so before the sync `tools/stale_scripts.py` names each package the sync installs (the lock's, reached from the
project and its default groups) with a command that starts a Python outside the environment's `bin` - by a `.venv` link
into it, as `make venv` left them - and the sync reinstalls those, then checks that none is left. Every recipe runs the
tools from that environment's `bin`, never from `PATH`, and refuses a Python that is not a virtualenv (`tools/env-run
--bin`), whose scripts directory would be a system-wide one; the git hooks and the Vagrantfile find it the same way,
through `tools/env-run`. The git hook `aw install` puts in place is `tools/git-hook`, never the one `pre-commit install`
writes, which names the Python that installed it in the hooks folder every worktree of a clone shares: `tools/git-hook`
names none, so each checkout commits through its own environment; where git's `core.hooksPath` is set, `aw install` puts
none there and says how to. The program's own pins are `[project]`'s dependencies, the linters' and tests' the `dev`
group, and the wiki's the `docs` group; `aw install` installs all three. The add-on's own, the group `control`, is none
of `default-groups`: a checkout's `aw install`, and with it `just install`, CI's setup and the lanes, names it, so the
add-on's tests that verify an approval run in every environment that lands one, and a release's `aw install`, which
syncs no default group, never does; one lock holds it beside the rest. The
add-on's seed ISO's writer, pycdlib, is one of `[project]`'s dependencies, never a group's, so every install that runs
the engine has it, a release's and the updater's among them (`tests/unit/test_aw_guards.py`). The
versions are the ones
`pyproject.toml` pins - this page names what each tool is for, so that a bump cannot leave it stale:

| Tool | For |
|---|---|
| ansible-core | the system layer, run by the engine as a child over `playbooks/system.yml` and the roles ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)) |
| ansible-lint, yamllint | `just lint`, with ruff |
| ruff | Python lint and format; no name but `_` is one kept unused on purpose (`dummy-variable-rgx`), so F811 says a helper defined twice in a module |
| pyrefly | `just lint types`, the one type checker: its `strict` preset at the floor's Python, 3.13, configured in `pyproject.toml`'s `[tool.pyrefly]` alone, over every file the comment rule calls the engine's (the ten packages of `lib/claude_vm/` that [§7](custom-code.md) lists, `lib/claude_vm/secret.py`, `tools/aw` and `tools/comments`) and the reused modules that pass, now `lib/claude_vm/store.py`, `__init__.py`, `catalogue.py`, `wire.py`, `openpgp.py`, `proc.py`, `sessions.py`, `claude_config.py`, `checks.py`, `trust.py`, `init.py`, `text.py`, `desktop.py`, `golden.py`, `route.py`, `proxmox.py`, `run/next_steps.py` and the folders `status/`, `tui/`, `mcp/`, `hosts/`, `editors/` and `vpn/`, a list that only grows. A new file is held from its first commit, a file `.gitignore` names too (`use-ignore-files = false`), and one with no `.py` is an include of its own; `tests/unit/test_aw_types.py` asks Pyrefly which files it reads. Only Pyrefly's own `# pyrefly: ignore[...]`, naming its error, silences a finding (`enabled-ignores`): the same test refuses `# pyrefly: ignore-errors`, an ignore that names no error and `@no_type_check` in a held file. The files that failed when the gate came are its `project-excludes`, a list that only shrinks: a file leaves it, and `EXEMPT` in `tests/unit/test_aw_types.py`, in the change that makes it pass. Pinned exactly: a new release may find what the last did not, and the kinds of finding Pyrefly 1.5 added are set in `[tool.pyrefly.errors]`: an error where every finding was fixed, so none comes back, or off with its reason beside it |
| molecule, with molecule-plugins' Docker driver and the `docker` package | the role and playbook scenarios |
| pytest | `just test unit` |
| pre-commit | the hooks run on commit, and the file checks CI runs with them |
| pyrage | `aw`'s vault, one age file of named secrets encrypted whole ([§16.9](engine/9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)); a `[project]` dependency |
| certifi | `aw`'s certificates for the vendors, certifi's list named by its path ([§16.7](engine/7-vendors.md#167-vendors--one-https-transport-tailscales-calls-verified-downloads)); a `[project]` dependency, pinned at the version `requests` brought before it left the runtime dependencies with K25 (it stays in the lock through the dev group's `docker` and `molecule-plugins`) |
| docsible | `just docs`: each role's reference page - its variables, internal values, tasks and a flowchart of each task file |
| Zensical | the wiki in `docs/` built as a site (`just docs serve`, `just docs build`) |
| Markdown, pymdown-extensions | the site's rendering and its heading anchors, kept the ones GitHub makes |
| markdown-it-py | the pages rendered as GitHub does, for the test that compares the two |
| fido2, segno, Starlette, uvicorn | the add-on's group `control` ([§16.11](engine/11-control.md)): approvals and the page's login, the QR code, and the page's service. fido2 and segno come with that group alone; Starlette and uvicorn, pinned at the versions the MCP SDK brings, come with every install that has the `mcp` group too. No module outside `lib/claude_vm/control/` and the add-on's own tests imports one of the four or `control/` itself (ruff's banned names), and every other subpackage of the new engine imports without fido2 and segno (`tests/unit/test_aw_guards.py`). Dependabot moves the four in a group of their own. In the one lock the group's pins hold the base's: fido2 2.3.0 requires cryptography below 54, so the base's cryptography (ansible-core's) stays below 54 until fido2 moves; it is held lower still, at 50.0.2 by `[tool.uv]`'s `constraint-dependencies` and Dependabot's `ignore`, since 51 warns that DSA is deprecated on every start of ansible-playbook and in ansible-lint (ansible-core 2.22's `_ssh_agent` imports it), until a release of either takes the warning away (`tests/unit/test_justfile.py` holds it); and an MCP SDK that raises its floor of Starlette or uvicorn past the pins waits for the `control` group's pull request to move first |
| pycdlib | a `[project]` dependency: the seed ISO of a base template built through the API, written to the same bytes for the same inputs (`lib/claude_vm/engine/seed.py`); a pure-Python wheel with no dependencies, licensed LGPL-2.1-only and taken for that route alone, which only `build` imports |
| uv | installing into your environment (`aw install`, which `just install` runs) and the lock (`aw install --lock`); one of the two tools on `PATH` by design, and pinned in the `dev` group for CI |

**just**, the other tool on `PATH`, runs the repository's own tasks (`justfile`): install, lint, test, docs, vagrant
and clean. The product's verbs are `aw`'s alone ([Commands](../reference/commands.md)).
It is yours to install, as uv is, 1.59.0 or later, from its own releases - Homebrew, `cargo install just`,
or the release archive checked against its `SHA256SUMS`; not PyPI's `rust-just`, a third party's own build
of it. The justfile's `set minimum-version` refuses an older one. CI installs upstream's archive for the
runner's system, x86_64 Linux's or arm64 macOS's, each checked against its own SHA256 in
`.github/actions/setup/action.yml`, at the version written there as `JUST_VERSION`, in the justfile's
`minimum-version` and as its `just_pin`; `test_justfile.py` holds the three to one, and every SHA256 in
the action beside that one version. Dependabot moves neither file, so moving to a new `just` is by hand:
the three versions, and the two archives' lines of the new release's `SHA256SUMS`, the
`x86_64-unknown-linux-musl` one as `JUST_SHA256` and the `aarch64-apple-darwin` one as `JUST_SHA256_MACOS`. The justfile's format is checked
(`just lint just`) only by the pinned version, which `just lint` says when it skips it.

The uv every VM gets is the `dev_tools` role's own pin (`dev_tools_uv_version`, with each architecture's
SHA-256), which Dependabot does not read. It moves with the `uv` pin in `pyproject.toml`: never older than it,
which `tests/unit/test_pins.py` holds, so a Dependabot bump of the controller's uv fails that test until the
VM's follows, its digests taken from the release's `.sha256` files.

**Before the ansible-core pin moves**, these tests pass on the new version, each holding something of Ansible's that
no documentation promises: `tests/unit/test_aw_variables.py`, the system play's variables file, every string
marked unsafe, read by Ansible's own loader - whose decoder is `ansible._internal`'s - and by a real `ansible-playbook`
([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)).

Collections, which the repository's tasks load and `aw` never does: `community.docker` and `ansible.posix`, pinned
to exact versions in `requirements.yml`, with `community.library_inventory_filtering_v1`, which
`community.docker` depends on with a range: unlisted, it would install whatever Galaxy published last.

> **Molecule resolves `ansible-playbook` from `PATH` and only appends the virtualenv**, so the
> environment's `bin` must be **prepended** or a different ansible-core is silently used. `just test`
> does this; a hand-rolled `molecule test` does not.

`ansible.cfg` is the configuration of the runs the repository's tasks start and of the 2.x playbooks; the system
layer's child runs with the one the engine writes, and never reads it. It sets the directory inventory, `roles_path`, the local `filter_plugins`, YAML callback
output, `profile_tasks`, `forks = 20`, pipelining, and `StrictHostKeyChecking=accept-new`. Pipelining is under
`[connection]`, so it holds for the modules run on this machine too, which carry the Proxmox token and the
Tailscale API's credential: set for ssh alone, each of those was written into `~/.ansible/tmp` before it ran.
Only the `yaml` and `ini` inventory plugins are enabled - `inventory/` and init's inventory, and the one Vagrant
writes - never `script`, which runs any executable file in the inventory folder, nor `auto`;
`tests/unit/test_ansible_config.py` holds both. There is
deliberately no fact cache: the roles read only a few gathered facts, the one gather per configure run
costs seconds in a run that takes minutes, and a cached entry keyed by inventory name outlived the VM it
described, so a VM rebuilt under the same name within the hour was configured with the old VM's
`distribution_release` and `architecture`. Gathered facts are read only as `ansible_facts['<name>']`:
`inject_facts_as_vars = false`, set in Molecule's shared config too, stops Ansible copying each to a
top-level `ansible_architecture`, as ansible-core 2.24 will, so a read of one fails now rather than on
that upgrade; `tests/unit/test_gathered_facts.py` scans for one on a path no scenario takes. `forks`
is the number of VMs configured at once - `configure` is SSH to the fleet - so it is set above the default and
`ANSIBLE_ARGS="-f N"` raises it for a larger fleet. Pipelining sends each module over stdin, so a
module that transfers no file gets no per-task temporary directory, and the ones `copy` and `template`
make belong to the connecting user, made without become: the first module running as root that needs
one creates root's `remote_tmp` itself and warns that it did - `get_url` building the template on a new
Proxmox host, `deb822_repository` in `dev_tools` on a new VM. So the system play makes
it first (`playbooks/tasks/remote_tmp.yml`), as that warning asks, at the `remote_tmp` the run is
configured with. Setting `inventory_ignore_extensions` *replaces* Ansible's default ignore list rather
than extending it, so the value in `ansible.cfg` re-lists the defaults worth keeping and adds
`.example`; drop one and a stray `hosts.yml.bak` would be parsed as inventory.

Linting is the ansible-lint **production** profile with `args`, `empty-string-compare`,
`no-log-password`, `no-same-owner`, `name[prefix]` and `yaml` additionally enabled.
