---
paths:
  - "lib/claude_vm/guest/**"
  - "lib/claude_vm/vendors/{downloads,keys}.py"
  - "lib/claude_vm/openpgp.py"
  - "playbooks/{system,generalize}.yml"
  - "roles/**"
  - "molecule/**"
  - ".config/molecule/**"
  - "/ansible.cfg"
  - "tests/molecule/boot_wait.yml"
  - "tests/unit/test_aw_{layer1,layer2,claude,github_credential,clones,downloads,desired,variables}*.py"
  - "tests/unit/test_{pins,filters,gathered_facts,galaxy_install}.py"
  - "/pyproject.toml"
  - "/justfile"
  - "tools/{check,env-run}"
  - "tests/unit/test_{anchors,ci,justfile}.py"
  - "tests/unit/test_aw_engine_template.py"
  - "lib/claude_vm/engine/template.py"
  - "lib/claude_vm/pve/template.py"
  - "lib/claude_vm/checks.py"
  - "lib/claude_vm/runs/{attached,children}.py"
  - "playbooks/tasks/{remote_tmp,golden_generalize,golden_identity}.yml"
  - "tests/unit/harness.py"
  - "lib/claude_vm/proc.py"
  - "tests/unit/test_{aw_attached,processes}.py"
  - "tests/unit/interrupts.py"
  - "lib/claude_vm/engine/{code,golden}.py"
  - "lib/claude_vm/cli/status_inputs.py"
  - "lib/claude_vm/engine/{signin_tailscale,signin_claude,signin_github,configure}.py"
  - "lib/claude_vm/control/{client/login,job/signin,service/signins}.py"
  - "tests/unit/test_aw_{signin,tailscale}*.py"
---

What layer 1 gives a machine: its play, its child and the roles, and Ansible's traps; the sign-ins, and what a vendor
signs. `CLAUDE.md`'s groups hold here too.

## Invariants — do not break these

- **Idempotence.** Molecule's idempotence stage converges layer 1 twice, in every role scenario and `molecule/system`,
  and fails on any `changed` task
  ([§11.3](../../docs/architecture/testing.md#113-the-playbook-scenario--just-test-system)). Each step of
  layer 2 decides from what it reads on the machine, so a second run applies nothing
  (`tests/unit/test_aw_claude_install.py`, `test_aw_claude_settings.py`, `test_aw_github_credential.py`,
  `test_aw_clones.py`).
- **What a machine installs that its vendor signs is held to the signature, checked on this computer.** Read
  [§16.7](../../docs/architecture/engine/7-vendors.md#167-vendors--one-https-transport-tailscales-calls-verified-downloads)
  first. `lib/claude_vm/vendors/downloads.py`, the one module that reaches `openpgp`, gives Claude Code's release only
  once Anthropic's signature of its manifest verifies, and the default cloud image's digest only from Ubuntu's signed
  `SHA256SUMS`; a custom `proxmox_template_image_url` with no `proxmox_template_image_checksum` of its own is refused
  (`tests/unit/test_aw_engine_template.py`); only `vendors/keys.py` names a key file. Layer 2 runs that exact release's
  own `install`, never a channel's or the installer script, and holds the binary and `~/.local/bin/claude`'s target to
  the digest (`tests/unit/test_pins.py` the keys; `test_aw_downloads.py`, `test_aw_claude_install.py` the checks).
- **An API key and Remote Control are mutually exclusive.** `ANTHROPIC_API_KEY` outranks the claude.ai login in Claude
  Code's credential precedence, and only that login can establish a Remote Control session, so no flag is added for it:
  `lib/claude_vm/guest/layer2/remote_control.py`'s `remote_control_wanted` decides once, the definition `aw status`
  reads too; not wanted, each unit installed goes, the path unit first. Both directions converge: `claude_settings.py`
  removes a key no setting manages now, and eligibility rejects any `apiKeySource` in `claude auth status`. The path
  unit is `PathChanged=`, never `PathExists=` (`tests/unit/test_aw_claude_settings.py`). Read
  [§16.10](../../docs/architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2) first.
- **The GitHub sign-in converges both ways, the listing uses whatever token the machine holds, and an eleventh device
  flow is asked about.** Read
  [§16.10](../../docs/architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2) first.
  `lib/claude_vm/guest/layer2/github.py`'s `decide` goes by digests, never a token's prefix: a login made by hand stays,
  the token only listing there, and a cleared token signs out only the login `~/.config/agent-warehouse/gh-login` names;
  nothing is revoked, and no event carries it (`tests/unit/test_aw_github_credential.py`). Past GitHub's ten
  device-flow logins a flow starts only on a yes (`guest/signin/github.py`'s `count`; `test_aw_signin_github_count.py`),
  and the Claude terminal `aw code` opens is held to the same count (`engine/code.py`'s `github_decided`).
- **Claude's sign-in comes back over a forward, or takes a pasted code, and is an `ssh` child the run holds.** Read
  [§16.10](../../docs/architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2) first.
  `lib/claude_vm/guest/signin/claude.py` holds `claude auth login` under the sign-ins' `WRAPPER`, which ends claude's
  whole group however the channel ends; nothing is written on the machine for it, and no pid is kept (X26). The forward
  (`forward.hold`) is one `-L` per loopback family with `ExitOnForwardFailure`, made only under `login_desktop`, for a
  full page of Claude's (`PAGE_PATTERN`), with a browser here and the run not over SSH; else the paste. The code is a
  `Secret` on the run's redaction list, sent on the child's standard input alone and struck from all it says
  (`tests/unit/test_aw_signin_claude.py`, `test_aw_signin_forward.py`).
- **Tailscale's auth key joins a VM once, only the Tailscale the product installed is changed, and choosing no VPN
  never removes it.** Read
  [§16.10](../../docs/architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2) first.
  `lib/claude_vm/guest/layer2/tailscale.py`'s `decide` sends the key, on standard input alone, only from a settled
  `NeedsLogin` with no `HaveNodeKey`, on a VM whose record says it never had a login (its `joined`, never the VM's
  word), never to a node with a login (tailscale#19501), and never again in a run after an `up` that ended
  `Unreachable`. A Tailscale or a login its markers do not name is reported and left; `vpn` off logs nothing out and
  removes nothing (`tests/unit/test_aw_tailscale.py`, `test_aw_signin_tailscale.py`).

## Inside layer 1

The rules that bind the system layer: the layer-1 play (`playbooks/system.yml`, `generalize.yml`), its child
(`lib/claude_vm/guest/layer1.py`) and the roles it runs. Ansible runs nowhere else in the product; the become by path is
the group below that opens "Every become".

- **Layer 1 is held to state modules, and reaches nothing of this computer.** Read
  [§16.10](../../docs/architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2) first. The play
  first refuses a connection a vars file, extra variable or vars plugin changed, by `ansible_inventory_sources`
  (`test_aw_layer1_play.py`). Every task `system.yml` or `generalize.yml` reaches is a converging `ansible.builtin`
  module or a command `REASONS` lists; none sets an `ansible_` variable, delegates, runs, writes or asks of a path here,
  or looks up past `LOOKUPS`; an `Unfollowed` is followed, never passed (`test_aw_layer1_ratchet.py`). A role's filter
  goes in `guest/ansible/filter_plugins/`, the child in its run's folder (`test_aw_layer1.py`). `guest/desired.py`'s
  `TABLE` holds each row's files' SHA-256: read a changed file's row again, then move its hash (`test_aw_desired.py`).
- **Assert what `sshd` will apply to the editor's connection, not the file written.** Read
  [§5.7](../../docs/architecture/roles.md#57-vscode_server--what-an-editors-remote-server-needs-on-the-host) first. Layer
  1's `roles/vscode_server` reads `sshd -T -C` for the VM user's own connection (`sshd_match_spec`), since a plain
  `sshd -T` skips `Match` blocks, and restarts nothing before the check: add no `flush_handlers`. Each drop-in stays
  with its owner: `10-` and `15-` are `common`'s, `20-` is `vscode_server`'s. The `vscode_server` scenario's side
  effect and `tests/unit/test_filters.py`'s `TestSshdMatchSpec` hold it.
- **ansible-core 2.22**: a non-boolean conditional is a fatal error, not a warning. The role scenarios
  (`roles/common/molecule/default` and the rest) and `molecule/system` run the roles' conditionals on 2.22.1, the
  version `pyproject.toml` pins, which no unit test holds
  ([§11.2](../../docs/architecture/testing.md#112-role-scenarios--just-test-role)).
- **A conditional decodes a string literal's escapes; `{{ }}` does not.** Ansible evaluates `when`, `changed_when`,
  `failed_when`, `until` and `assert`'s `that` as Jinja does, which decodes a literal as Python's `unicode-escape`, as a
  `{% %}` block and a template file do: `'\1'` is U+0001 and `'\b'` a backspace, with no warning, so a backslash meant
  as one is written twice (`'^[a-z]+\\Z'`). Inside a value's `{{ }}` a literal reads as written
  ([§11.1](../../docs/architecture/testing.md#111-unit--just-test-unit); CONTRIBUTING.md has the rule).
  `tests/unit/test_anchors.py` fails a single backslash but `\n`'s, `\t`'s or a quote's where Ansible's templar decodes.
- **A gathered fact is `ansible_facts['architecture']`, never `ansible_architecture`.** ansible-core 2.24 stops
  injecting facts as top-level variables, and layer 1's `layer1.cfg`, `ansible.cfg`, Molecule's shared config and every
  `ansible.cfg` a unit test writes (`harness.ansible_config`) set `inject_facts_as_vars = false`, so the top-level name
  is undefined here ([§16.10](../../docs/architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)).
  `tests/unit/test_gathered_facts.py` scans every tracked file for one and holds the settings, `layer1.cfg`'s by
  `tests/unit/test_aw_layer1.py`.
- **Every checkout on a machine shared `~/.ansible/collections`**, so one worktree's install put an older pin back
  under every other. The product's play needs no Galaxy collection: layer 1's child searches no folder of collections
  but an empty one of its run. The repository's tasks (Molecule, lint's Ansible parts) load the checkout's own
  (`tools/env-run --collections`) and stop at `tools/check collections`, naming `just install`, while one differs from
  its pin ([Toolchain](../../docs/architecture/toolchain.md)).
  `test_aw_layer1.py::test_the_run_s_configuration_names_no_folder_of_collections_but_a_test_s_own` and
  `test_justfile.py::test_every_recipe_that_runs_ansible_stops_at_collections_that_are_not_the_pins`.
- **`-e key=value` splits on whitespace, and Ansible renders any string it is handed as a template.** Layer 1's
  variables reach the play only as `-e @<file>`, one JSON file `lib/claude_vm/guest/variables.py` writes, every string
  marked unsafe, with no `ansible_` name and no name the play does not take
  ([Inside layer 1](../../docs/architecture/failure-modes.md#inside-layer-1)). `test_aw_variables.py`, and
  `test_aw_layer1.py` for the child's words.
- **A play's `vars:` apply to the tasks it delegates**: a delegated call to a vendor's API once ran on the VM,
  credential included. Nothing layer 1's play reaches runs or writes on this computer: no `delegate_to`, `local_action`
  or `connection` keyword, but the lookups listed
  ([§16.10](../../docs/architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)).
  `test_aw_layer1_ratchet.py::test_nothing_the_play_reaches_runs_or_writes_on_this_computer_but_the_lookups_listed`.
- **A Ctrl-C that lands while Ansible forks a worker is lost** (ansible/ansible#87812): ansible-core's handler runs in
  logging's after-fork hook, which prints its KeyboardInterrupt as "Exception ignored" and goes on. Layer 1's child has
  a session of its own, so a terminal's Ctrl-C reaches the run alone, whose ladder hands it on to the child's group
  ([§16.8](../../docs/architecture/engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)); a test
  that interrupts a play sends it while a task waits and nothing forks, its child started through
  `harness._default_signals`. `test_aw_layer1.py::test_sigint_to_the_child_s_group_ends_it_and_proc_end_leaves_no_process`.
- **ansible-core's task worker detaches: a SIGKILL or SIGHUP to a play's group leaves the task in flight.**
  `WorkerProcess._detach` `setsid`s the forked worker, so a group's SIGKILL left it reparented to PID 1, idle for good.
  A tree is ended whole, found by `ps` before anything is signalled (`lib/claude_vm/proc.py`): a cancelled layer-1 call
  ends its child so, a run ends its own with `proc.end_under` at every end, and so does `harness._end`; every pytest
  process takes SIGTERM and SIGHUP as a Ctrl-C, once (`tests/unit/interrupts.py`;
  [§11.1](../../docs/architecture/testing.md#111-unit--just-test-unit)). `test_processes.py`, `test_aw_attached.py` and
  `test_aw_layer1.py::test_a_call_cancelled_ends_the_child_with_its_tree_and_what_left_it`.
- **A scenario's container is still booting when Molecule's create returns.** The boot empties `/tmp`, where a
  module's payload is unpacked, and five scenarios once failed at their first fact gathering. Every scenario's
  `prepare.yml` imports `tests/molecule/boot_wait.yml` first: no facts, and a `raw` `systemctl is-system-running
  --wait`, asked again while systemd cannot answer
  ([§11.2](../../docs/architecture/testing.md#112-role-scenarios--just-test-role)). `test_ci.py` holds every scenario to it.
- **Every become, layer 1's, layer 2's and status's probe's, is root through `/usr/bin/sudo`, and the python it starts
  is the VM's `/usr/bin/python3`, each by its path.** Read [§5.3](../../docs/architecture/roles.md#53-common--os-baseline)
  first. The VM user's PATH starts with `~/.local/bin`, where a `sudo` or a `python3.13` of the user's own would run as
  root, handed every module's arguments and the password: `lib/claude_vm/guest/layer1.py`'s `PYTHON` and `SUDO`,
  `lib/claude_vm/guest/remote.py`'s `SUDO` (layer 2's, configure's, destroy's) with `guest/bundle.py`'s `PYTHON`,
  `engine/golden.py`'s copy, and `lib/claude_vm/cli/status_inputs.py`'s `BECOME_EXE` and `PYTHON`.
  `tests/unit/test_aw_layer1.py::test_both_layers_become_root_through_sudo_and_run_python_by_their_paths` holds them.
- **ansible-core 2.22 masks every secret it registered, as a substring, in all it prints**: a value a lookup gave
  `register_secret` (the become password, over `aw_secret`) and each value a module's `no_log` argument received print
  as `$REDACTED$`, inside other words too. Layer 1's callback masks every string so before the run strikes its own
  secrets, so a search for a secret a play printed looks for the mask as well
  ([§16.10](../../docs/architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)).
  `test_aw_layer1_become.py::test_a_task_that_prints_the_password_has_it_struck_from_every_event_and_the_text_log`.
