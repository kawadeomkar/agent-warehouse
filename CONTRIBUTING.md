# Contributing

Thanks for taking a look. This project is `aw`, a program that makes Proxmox VMs and sets them up for development
with Claude Code. Anything environment-specific - a Proxmox address, a GitHub username, a token - belongs in the
fleet's home, `.aw/`, which git ignores, never in a commit.

## Setup

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13.4 or newer (`brew install uv`, or its
standalone installer), [just](https://github.com/casey/just) 1.59 or newer (`brew install just`, or `cargo install
just`, from its own releases), and Docker Engine for the Molecule scenarios. Python comes with uv, or bring a
virtualenv of Python 3.13+ of your own (`PYTHON=`).

```bash
just install  # aw install (the locked packages, the git hook), then the Galaxy collections Molecule needs
just test     # lint (syntax and hooks included), unit tests, every Molecule scenario
```

`just` is the repository's own task runner, for working on the code; the product's command line is `aw`
([Commands](docs/reference/commands.md)). `just install` runs `aw install`, which puts the versions `uv.lock` locks
into the project's environment - a virtualenv of yours (`PYTHON=`, or `python3` here when it is one), or else the
checkout's own, outside the checkout - and installs git's pre-commit hook; then it fills the Galaxy collections the
Molecule scenarios use into the checkout's own folder. Run it again after a pull. A checkout that only runs the tests
needs no fleet: `aw init` is for deploying. Run every tool through `just`, or `tools/env-run <tool>` as the git hook
does, never from `PATH`. How the environment is chosen and where it lives: [Toolchain](docs/architecture/toolchain.md).

The pins live in `pyproject.toml`: the program's own in `[project]`, the linters' and tests' in the `dev` group. After
changing one, run `just install --lock` and commit `uv.lock` with it; `just lint` fails on a lock that no longer
matches. `uv lock --upgrade-package <name>` moves one locked package without touching a pin. Dependabot proposes the
weekly updates itself.

## Testing a change

`just lint` runs every linter, and `just test` runs it, then the unit tests and every Molecule scenario: the gate CI
runs. Each takes a part - `just lint python`, `just test unit`, `just test engine`, `just test --role common` - and
[Testing](docs/development/testing.md) lists them all, with what each runs. `just test --short` is the quick set for a
change to no file but `CLAUDE.md`, `.claude/rules/`, `docs/` and `zensical.toml`. Every run of these is also written
to `.logs/`, git-ignored and refused by the tracked-file guard, since logs name hosts and addresses. `just clean`
removes what can be made again - the fleet's ended jobs and status cache, the run logs, the caches and the built site -
and never the vault's key, `client.yml` or the fleet's folder; it is refused while a run holds the fleet's lock.
`just vagrant` runs the system play end to end on a VirtualBox VM, outside CI.

Every role of the system layer has a Molecule scenario, and a change to a role should keep its scenario passing -
including the idempotence stage, which reruns the converge and fails on any changed task.

The engine's tests, `tests/unit/test_aw_*.py` and the add-on's `test_control_*.py`, share `tests/unit/aw_kit.py`: the
`home` fixture for the test's own fleet home, and `run_aw` or `aw_at_a_terminal` for `tools/aw`, whose run inherits only
the variables it names and fails its test if it calls a browser opener, a clipboard, or this machine's `ssh`,
`ansible-playbook`, `tailscale`, `gh`, `claude` or login keychain. `tests/unit/test_aw_guards.py` refuses a test that
runs `tools/aw` any other way. The test's own process is guarded too, whatever its `monkeypatch` undoes: never set
`PATH` there, and put a stand-in of your own first with `engine_guard.first_on_path(dir)` (or `first_on_path=(dir, ...)`
for a run), a folder of the test's own directory. A fixture wider than one test runs outside that guard and is refused
unless `WIDER_THAN_A_TEST` names it with why, and an `aw` command a test names is held to the one table of verbs and
options (`tests/unit/test_commands.py`).

Tests never talk to a real Proxmox, a real GitHub, a real Tailscale or a real hypervisor: `tests/molecule/` holds a
fake or a stand-in for each, listed in
[docs/architecture/testing.md](docs/architecture/testing.md#114-the-fakes--testsmolecule). If your change needs a new
external interaction, extend a fake rather than reaching for the network.

Secrets in tests are canned and searched for. A secret the engine holds is a `Secret` (`lib/claude_vm/secret.py`),
shown only as a mark and read by `reveal()` in the modules `test_aw_guards.py`'s `REVEALS` names, and every secret a
run opens is struck from its events, its record and its log. Each credential's test greps every event, file of the
run and call of its stand-ins for every canned one: `tests/unit/test_aw_github_credential.py`,
`tests/unit/test_aw_tailscale.py`, `tests/unit/test_aw_signin_claude.py` and `tests/unit/test_aw_layer1_become.py`,
each with the kit's `searched_for`, which fails a search that read nothing. A step that handles a new secret gets a
canned value and a place in those searches.

## Conventions

- **Commits** follow [Conventional Commits](https://www.conventionalcommits.org/): `feat(engine): ...`, `fix: ...`,
  `docs: ...`, `test: ...`, `ci: ...`, `build: ...`, `chore: ...`. Write the message body to explain *why*; the diff
  already shows what.
- **The Python that runs on your computer** goes in `lib/claude_vm/`, the one package, the engine in its
  subpackages: `schema/` the one table of verbs and options, `cli/` the program, `engine/` one module a verb, `pve/`
  the Proxmox client, `ssh/`, `vendors/`, `runs/`, `fleet/` and `guest/`
  ([§7](docs/architecture/custom-code.md), and a page of §16 for each part). Nothing outside `claude_vm/guest/ansible/` and
  `claude_vm/run/parts.py` imports `ansible`, and no module imports `yaml`, `asyncio` or `subprocess` when it is
  imported; a record is a frozen `Checked` dataclass and leaves the package only through `to_wire`
  ([§7.10](docs/architecture/custom-code.md#710-libclaude_vm--the-package-its-rules-and-the-modules-at-its-top)).
  What runs on a VM never imports it: the helper the engine sends on standard input at each run
  (`lib/claude_vm/guest/helper/`) carries the modules it needs, standard library only. `tests/unit/test_claude_vm.py`
  and the import contracts of `pyproject.toml`'s `[tool.importlinter]` (`just lint python`) hold these.
- **A command a sentence names is a `Line`**, filled by the one printer of a command
  (`lib/claude_vm/schema/printer.py`), never written as text, so every command a person reads is the program as it
  was started ([§16.2](docs/architecture/engine/2-schema.md)).
- **A setting** is a row of `lib/claude_vm/fleet/registry.py`, written by hand as literals - its type, its default,
  its home, its description - and `lib/claude_vm/guest/wiring.py` says which role variable it reaches
  ([§6](docs/architecture/variables.md)). A secret is a name in `lib/claude_vm/fleet/secrets.py`, never a setting.
- **Role variables** are prefixed with the role name (`common_user`, `dev_tools_node_major`). ansible-lint enforces
  this. Every variable needs a default in `defaults/main.yml` and an entry in `meta/argument_specs.yml`, with
  `no_log: true` if it can hold a secret. `defaults/main.yml` is the one place a default is written: the entry carries
  no `default:`, which Ansible never applies and the role's page fills from `defaults/main.yml`, unless the default
  there is an expression, when it says what that falls back to.
- **Task names** in an included task file are prefixed with the file name: `- name: node | Install Node.js`.
- **Documentation** lives in the wiki in `docs/`, and changes in the same pull request as the behaviour it describes.
  Its reference pages are generated: edit their sources - which [docs/development/docs.md](docs/development/docs.md)
  lists - and run `just docs`, which the commit hook runs too.
- **A comment of the engine's is a pointer or a directive**: `# §16.6`,
  `# test: tests/unit/test_aw_comments.py::test_each_allowed_kind_is_let_through`,
  `# upstream: owner/repo#N`, or a tool's directive with its rule's code; a docstring says the contract in 5 lines at
  most. Any other comment is prose, held to `tests/unit/comments.json`'s count, which only goes down; a workaround's
  comment is refused everywhere. [Comments](docs/development/comments.md) has the kinds and where each content goes;
  `just lint comments` runs the check.
- **The engine's code is typed**: `just lint types` holds it to Pyrefly's strict preset, configured in
  `pyproject.toml`'s `[tool.pyrefly]`. A new file passes from its first commit; a file of the exemption list there
  leaves it, and `EXEMPT` in `tests/unit/test_aw_types.py`, in the change that makes it pass, and none joins it
  ([Toolchain](docs/architecture/toolchain.md)).
- **Idempotence** is not optional. A task that reports `changed` on a second run will fail CI.
- **A pattern that holds a value to a shape ends at the end of the text**: `\Z`, or Python's `fullmatch`, never `$`,
  which also matches just before a newline that ends the text, so `'^[a-z]+$'` takes `"web\n"`. Ansible's `match`,
  `search` and `regex` tests and Python's `re.match` and `re.search` all take it so, and some of these values a VM
  supplies. Only a pattern read over a text's lines (`re.M`, `multiline=True`, `(?m)`) and lineinfile's `regexp`
  end with `$`. A pattern that must hold the whole value is anchored at both ends: one with no end anchor holds only
  its start. The command line's patterns are `lib/claude_vm/schema/patterns.py`'s. `tests/unit/test_anchors.py` holds
  every pattern written in a test, in Python or in a `*_pattern` variable.
- **Where Ansible decodes a literal, a backslash meant as one is written twice**: `when: x is match('^[a-z]+\\Z')`,
  which reads as `^[a-z]+\Z`. Ansible evaluates a conditional (`when`, `changed_when`, `failed_when`, `until`,
  `assert`'s `that`, `loop_control`'s `break_when`, `debug`'s `var`) as Jinja does, and Jinja decodes a string literal
  as Python's `unicode-escape` does; so too in a `{% %}` block and in a template file. There a backslash written once
  is Python's escape: a known one becomes another character with no warning (`'\n'` a newline, `'\1'` U+0001, `'\b'` a
  backspace, `'\x41'` an `A`), and one Python does not know (`'\Z'`) is kept, with a warning that such sequences will
  not work in the future. A dot needs none as `[.]`. Inside `{{ }}` of a value, Ansible's own lexer escapes the
  backslashes first, so a literal there reads as written: `'^[a-z]+\Z'`, and `'\1'` a backreference. Write them as the
  YAML scalar hands them on: four times, not twice, in a double-quoted one, which reads two as one.
  `tests/unit/test_anchors.py` reads every literal of the files Ansible reads as Ansible decodes it, a rule it holds to
  Ansible's own templar, and fails a decoded literal whose single backslash is anything but `\n`, `\t` or a quote's.

## Adding a role

A role is a part of the system layer, the play `playbooks/system.yml` that layer 1 runs inside each VM
([§16.10](docs/architecture/engine/10-guest.md)).

1. `roles/<name>/` with `defaults/main.yml`, `meta/main.yml`, `meta/argument_specs.yml` and `tasks/`.
2. The role in the play, `playbooks/system.yml`, and in its parts, `PARTS` in `lib/claude_vm/guest/system.py`, in the
   play's order; each variable of its specification in `lib/claude_vm/guest/wiring.py`'s table, with where its value
   comes from (`tests/unit/test_aw_guest_wiring.py` holds the two equal); and its name among the roles `aw deploy
   --tags` takes, `CONFIGURE_ROLES` in `lib/claude_vm/schema/rules.py`.
3. A Molecule scenario at `roles/<name>/molecule/default/` - it inherits the driver and the provisioner's settings
   from `.config/molecule/config.yml`, and names its own platform, copied from another role's `molecule.yml` with the
   container named after the role: Molecule replaces a list rather than merging it. Add the role to the `justfile`'s
   `scenario_roles` and to the matrix in `.github/workflows/ci.yml`. The one required check is `CI result`, which
   needs every job, so a job added or renamed changes no setting ([CI](docs/architecture/ci.md)).
4. Add it to the role table in `docs/reference/roles/README.md` and to the `nav` in `zensical.toml`, and run
   `just docs`, which writes its reference page from its files.

## Adding a member to a choice

The editor and the VPN are choices: a setting naming one member of a list
([§7.11](docs/architecture/custom-code.md#711-the-choices-the-editor-and-the-vpn)). A new editor or VPN is:

1. Its value among the setting's choices, in its row of `lib/claude_vm/fleet/registry.py`.
2. Its code: an editor's family plan (`lib/claude_vm/editors/<family>.py`), held by the editors' registry; a VPN's
   family (`lib/claude_vm/vpn/<family>.py`), held by the VPNs' registry, and its role of the system layer (Adding a
   role, above).
3. Its cases in the choice's conformance tests (`tests/unit/test_editor_conformance.py`, `tests/unit/test_choices.py`),
   and its guide in `docs/guides/`.
4. `just docs`, and the guide in `docs/README.md` and `zensical.toml`.

## Pull requests

CI runs lint, the unit tests, every Molecule scenario, and the engine's tests on Ubuntu and on macOS, plus a
dependency review. No job uses a secret, so the full suite runs on pull requests from forks - please keep it that way
and do not add a job that needs one.

Before opening a PR, run `just test` - in full on a throwaway VM rather than the computer that holds your fleet's
vault and its key, since its scenarios run what they download as root in privileged containers
([Testing](docs/development/testing.md)) - and check that nothing environment-specific slipped in: CI fails if a fleet
home (`.aw/`), a vault (`*.age`), its key (`vault-key`) or a `hosts.yml` is ever committed.

**PR titles** start with a bracketed tag that says what kind of change the PR is, then a short imperative summary:
`[feat] create VMs by name, find them by their record, and let DHCP address them`, `[fix] ...`, `[cleanup] ...`,
`[docs] ...`, `[test] ...`, `[ci] ...`, `[build] ...`. The tag is the same vocabulary as the commit types, in brackets
rather than with a colon, so the PR list reads as a changelog; pick one tag for the PR as a whole, and keep the
summary in the same voice as the commit subjects (what the change does, not what you did).
`.github/workflows/labels.yml` labels each PR from its tag - `enhancement`, `bug`, `cleanup`, `documentation`,
`test`, `ci` or `build` - and labels it again when the title changes, and a release's notes list each PR under its
label: the title is what the release notes say. It runs on `pull_request`, since GitHub no longer starts
`pull_request_target` on a public repository unless an Actions policy allows it, so a PR from a fork, whose token
cannot write, is not labelled: its run says so in one notice naming the label the title's tag gives, and the
maintainer adds it by hand.

## Releasing

A release is an annotated tag on `main`, named `vMAJOR.MINOR.PATCH` by [Semantic Versioning](https://semver.org), and
signed by the owner with the SSH key `release_signers` names: `aw install` checks that signature with git before it
installs a release ([§16.3](docs/architecture/engine/3-cli.md)). What a version number promises about is the
project's interface, and only that:

- the verbs of `aw` - `init`, `install`, `vault`, `deploy`, `code`, `login`, `status`, `settings`, `destroy`,
  `release`, `host`, `logs`, `cancel`, `control`, `mcp` and `help` - with their words and their options, `--set`, `-v`
  and `--detach` among them, the option given before the verb, `--attended`, and the exit statuses they document;
- the fleet's files and their shapes: `client.yml`, this computer's own; the fleet's folder, `fleet/`, with its
  `settings.yml`, `fleet.json` and `vault.age`, and each host's folder, `fleet/hosts/<name>/`, with its `host.yml`,
  `settings.yml` and the API's certificate anchor; the vault's key file, `vault-key`, beside them, or in the installed
  program's data folder; where each lives, `.aw/` in a checkout, or the
  installed program's folders ([§16.9](docs/architecture/engine/9-fleet.md)); and what the fleet keeps on each
  Proxmox host, the pool's mark and the record in each VM's notes;
- the settings of the table of settings (`aw settings --all`, [Settings](docs/reference/settings.md)), each with its
  type and its home, `run_forks` and `run_lock` among them, and the names of the vault's secrets;
- the role names `aw deploy --tags` takes: `common`, `vscode_server`, `dev_tools`, `claude_code`, `github_projects`
  and `tailscale`;
- what is read from the environment: `AGENT_WAREHOUSE_HOME`, `AGENT_WAREHOUSE_VAULT_KEY_FILE`,
  `AGENT_WAREHOUSE_TOKEN_SECRET`, `LOG_DIR`, `LOG_RETENTION_DAYS` and, in a checkout, `PYTHON` and `UV`;
- the path of the helper `aw code` writes on a VM for any editor's Claude task, which a task of your own may run
  ([Zed](docs/guides/zed.md)): `helpers/claude-start.sh` in `aw code`'s own directory there,
  `<projects>/.agent-warehouse/helpers/claude-start.sh` by default, run as `bash <path>` with no arguments;
- the JSON `aw status --json`, `aw settings --json` and `aw host --json` print, to which a release may add keys but
  never removes or renames one. `aw host --json` begins with `format_version` and `kind`: `format_version` is
  major.minor, a reader takes any 1.x and ignores the keys it does not know, and a 2.0 would come only with a major
  release. `aw status` exits 0 where nothing is wrong, 1 for a problem, 2 where something could not be read and 3
  where the read itself failed, `--json` or not. A command line that `aw` refuses before it reads anything prints an
  error on standard error and nothing on standard output, `--json` or not, and exits 1.

The repository's own tasks, the recipes of `just` - `install`, `lint`, `test`, `formal`, `docs`, `vagrant` and
`clean` - the role variables no setting names, the wording of what any command prints, a run's record and text log, and
the agents' tools are not part of it, and may change in any release. A release that removes or renames part of the
interface, or changes what an existing setup does, takes a new major version; one that only adds, a minor version; one
that only fixes, a patch. A hyphen makes a prerelease, which GitHub never marks the latest release: `v3.0.0-rc.1`.

Once CI has passed on the `main` commit you are releasing, tag it, signed, check the signature as the release
workflow and `aw install` check it - against the tag's own `release_signers`, as a first install does, and against the
file of the release before it (`v3.0.1` here), as an upgrade from it does - and push the tag:

```bash
git switch main && git pull --ff-only
git tag -s v3.1.0 -m "A summary of the release, above its notes"
git -c gpg.format=ssh -c gpg.ssh.program=ssh-keygen -c gpg.ssh.allowedSignersFile="$PWD/release_signers" \
  -c gpg.program=/usr/bin/false -c gpg.openpgp.program=/usr/bin/false -c gpg.x509.program=/usr/bin/false \
  verify-tag v3.1.0
before=$(mktemp) && git show v3.0.1:release_signers > "$before"
git -c gpg.format=ssh -c gpg.ssh.program=ssh-keygen -c gpg.ssh.allowedSignersFile="$before" \
  -c gpg.program=/usr/bin/false -c gpg.openpgp.program=/usr/bin/false -c gpg.x509.program=/usr/bin/false \
  verify-tag v3.1.0
git push origin v3.1.0
```

The release before is the newest older release published on GitHub from `main` (`gh release list`); where a candidate
came between, check the last final release's file the same way too. `git tag -s` signs with the key git's
`user.signingkey` names under `gpg.format=ssh`, which must be one of `release_signers`' lines; `git verify-tag`, run
from the checkout's top, says `Good "git" signature for releases@agent-warehouse` where it is, and exits 1 where it is
not: then delete the tag (`git tag -d <tag>`) and sign it again with that key.
[Installing aw](docs/getting-started/install.md) writes the signers line out for a first install, which a person takes
from the page and never from the tag: a change of key changes the page in the commit of its second release, below
(`tests/unit/test_docs.py` holds the two equal), and the release a first install takes, the page's `tag=` line and the
lines it shows, is changed to the new tag on `main` before it is tagged. `.github/workflows/release.yml` then publishes
the release: the tag's message first, then the PRs merged since the previous release, in the sections
`.github/release.yml` makes of their labels. A release is made by that workflow alone, from a pushed tag, never by hand
on GitHub: the workflow reads every release published from `main` as one an upgrade may start from. It refuses a
lightweight tag, a name that is not a version, a commit `main` does not have, a tag whose last armoured block is not an
SSH signature, a tag `git verify-tag` does not take against `release_signers` at the tagged commit, at the release
before it or at the final release before it, and a signed tag whose own object names another tag (an older release
pushed under a new version's name), before it publishes anything; delete such a tag (`git push origin :refs/tags/<tag>`,
then `git tag -d <tag>`) and tag again.

**A change of key takes two final releases.** `aw install` checks a new release against the `release_signers` of the
release that runs, never the new one's ([§16.3](docs/architecture/engine/3-cli.md)), so the release workflow checks each
tag against `release_signers` at its commit, as a first install does, and at the release before it, the newest older
`v*` tag on `main` with a published GitHub release, by Semantic Versioning (a prerelease below its release), as an
upgrade from that release does; and every tag, a candidate too, at the newest older final release, which plain
`aw install`, taking no prerelease, upgrades from, and `aw install --version` takes a candidate from. The first release
of the change is a final one: it names both keys in `release_signers` and is signed by the old key; the next names the
new key alone and is signed by the new key, and its commit changes the signers line
[Installing aw](docs/getting-started/install.md) writes. A program of a release before the change refuses the second
release, so the second release's message names the way past it, which the page's "Later installs" gives:
`aw install --version` with the first release's tag, then `aw install`. `tests/unit/test_aw_release_signers.py` and
`tests/unit/test_docs.py` hold the file to one key and the page to it: the first release's commit lets them take both
keys, the second's holds them to the new one.
