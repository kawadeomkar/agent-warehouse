# 14. File map

Where things are in the repository. The first map is 3.0's: `aw`, the package it runs, the system layer it hands to
Ansible, and the repository's own tasks. The 2.x engine's files that are still in the tree follow it,
[until 3.0.0](#until-300-the-2x-engines-files), each under the change of the 3.0 plan that removes it.

```
ansible.cfg                       Ansible's settings for the runs the repository's tasks start and for the 2.x
                                  playbooks: the inventory, the stdout callback, YAML results (K27 rewrites it); the
                                  system layer's child gets its configuration from the engine (§7.27)
.logs/                            one log per run of the repository's tasks that ran Ansible, by tools/run-logged
                                  (git-ignored, 0700, pruned after 14 days); aw's own runs log in its state folder (§7.25)
.sessions/                        the Claude Code sessions aw destroy saved from each VM, by destroy_sessions_dir's
                                  default (git-ignored, 0700, kept until deleted)
.aw/                              aw's home in this checkout (§7.26): client.yml, fleet/, state/ and vault-key
                                  (git-ignored)
CLAUDE.md                         agent-facing operating rules: the tooling, the rules that cross areas, the
                                  conventions, and which file of .claude/rules/ holds each area's
README.md                         getting started; everything else is in docs/
CONTRIBUTING.md                   setting up, testing a change, the conventions, releasing
SECURITY.md                       the security policy: how to report, the scope, the known trade-offs
LICENSE                           MIT
release_signers                   the keys a release's signed tag is checked against, one allowed-signers line each,
                                  allowing git's namespace (lib/claude_vm/cli/release.py, §16.3)
Vagrantfile                       a real VirtualBox VM for just vagrant, with no real credentials; it converges
                                  configure.yml until K29 points it at what 3.0 has
docs/                             the wiki (docs/development/docs.md): getting-started/, guides/, reference/
                                  (generated in part), architecture/ (these pages), development/
docs/architecture/engine/         §16, a page a section, which §7's table links: 1-the-two-engines.md (the rule between
                                  the package's parts), 2-schema.md, 3-cli.md, 4-engine.md, 5-pve.md, 6-ssh.md,
                                  7-vendors.md, 8-runs.md, 9-fleet.md, 10-guest.md, 11-control.md (a subpackage each)
zensical.toml                     the wiki as a site: navigation, theme, GitHub-style anchors
justfile                          the repository's own tasks, never the product's: install, lint, test, docs, vagrant
                                  and clean (just help); the product's verbs are aw's (§13)
aw                                the launcher (§7.20): finds its checkout from its own path, runs tools/aw with the
                                  checkout's environment, and makes that environment and the git hook on first use,
                                  for aw install --lock and as aw install's step (install_env); managed_python, the
                                  one Python version uv installs, is set here (§13)
tools/docs.py                     just docs: the generated reference sections; templates/role.md.j2 for docsible
tools/templates/role.md.j2        the role pages' template, which docsible renders for tools/docs.py
tools/env-run                     run a tool from the project's environment (the git hooks) - yours, or the checkout's own - or --bin: its bin (the justfile); --data, --collections: the checkout's folder
tools/check                       the justfile's checks: the checkout, the run's host, the vaults, the collections,
                                  names, a project; K27 removes its parts that hold a name, a size, a repository list,
                                  a project or a session, and its settings, host, vault and lock parts
tools/git-hook                    the pre-commit git hook aw install puts in place: pre-commit from the committing
                                  checkout's environment
tools/run-logged                  run a command with its Ansible output logged to .logs/ (just vagrant, tools/live)
tools/live                        a repository task's command drawn as a part of one run, or passed through as it ran;
                                  the run's end from the task's trap (§7.8)
tools/mcp                         the agents' server aw mcp registers with Claude Code: lib/claude_vm/cli/mcp_serve.py,
                                  each tool a verb and each run aw run as a child (§7.12)
tools/aw                          aw, the program: this checkout's lib/ first on the path, then
                                  lib/claude_vm/cli/main.py (§7.20)
tools/aw-mcp                      the same server as tools/mcp under its earlier name, read verbs only; nothing
                                  registers or starts it
tools/comments                    just lint comments and the commit hook: each comment of a kind a check reads, the new
                                  engine's prose held to tests/unit/comments.json (docs/development/comments.md)
tools/stale_scripts.py            just install: the locked packages whose commands start another Python, to reinstall
tools/bytecode.py                 just install, aw install: lib/claude_vm compiled by the environment's Python, a module
                                  that does not compile named on one line
tools/unit_durations.py           tests/unit/durations.json from a run's JUnit report: what the unit tests' shards balance by
tools/molecule-lanes              just test molecule --jobs 4: the scenarios that many at a time, each in a log of its own
pyproject.toml, uv.lock           the pinned and locked Python tooling (§13); requirements.yml: the Galaxy collections
.ansible-lint, .yamllint          the linters' settings: ansible-lint's production profile, and yamllint, which skips
                                  what git ignores
.pre-commit-config.yaml           the hooks run on commit (tools/git-hook) and by just lint, outside ones pinned by commit
.gitleaks.toml                    what CI's secret scans of the tree and of the commits leave out, and the rules that
                                  refuse a Claude Code session named
.claude/settings.json             Claude Code's settings for every session in the checkout: no Read of a vault, an ask
                                  before a push, a pull request or a release (§10)
.claude/rules/                    each area's rules beside CLAUDE.md, which Claude Code loads when a file their paths:
                                  globs name is read or edited; with settings.json the only files under .claude/ that
                                  git and the tracked-file guard admit
  engine.md                       the deploy chain, a run, its locks and record, every ssh, the command line's checks
  proxmox.md                      what is the fleet's, the templates, a VM's creation, destroy, status, the client
  fleet.md                        the fleet's files, its hosts, the settings, the vault, what aw init writes
  guest.md                        what a machine installs, layer 2's steps, layer 1's play, child and roles
  signins.md                      the sign-ins to Claude, GitHub and Tailscale
  editors.md                      aw code, the managed SSH config and the repository sync
  agents.md                       the agents' server and its gates
  tests.md                        what a test never touches, the guards that hold it, the scenarios
  docs.md                         how a page of the wiki is written
  repository.md                   how every task of the justfile runs, the toolchain's traps, CI's scans
  until-3.0.0.md                  the 2.x engine's files, until K24 to K29 remove them
.gitignore, .editorconfig         what git leaves out - your settings, the vault, logs, the sessions saved - and how
                                  files end their lines

playbooks/
  system.yml                      the system play, which layer 1's child runs on one machine: a check that the
                                  connection is the one the engine wrote, the opening tasks, then common →
                                  vscode_server → dev_tools; under the tag image, an image's part instead: common's and
                                  dev_tools' image entries (§7.27, §16.10)
  generalize.yml                  the generalise play: a build machine made a machine of no one by
                                  tasks/golden_generalize.yml, once an image's steps have run on it (§16.10)
  library/                        the modules the helper carries to a machine and runs there by their own main
                                  (lib/claude_vm/guest/bundle.py, §7.27): claude_sessions_info, git_checkouts_info
                                  (reads, here and on the VM), claude_sessions_copy (the VM's copies, their four edits,
                                  the manifest); what aw code carries beside the sessions: claude_config_info (its
                                  reads) and claude_config_carry (its one writer on the VM, by the copy's rule under a
                                  manifest of its own); and the repository sync's git_sync_info (a checkout read at
                                  either end, and what a sync would carry from it) and git_sync_apply (the one writer
                                  in the VM's checkout: its branches, tags and tree by §7.18's rows) (§7.6)
  module_utils/                   what those modules import, sent with each: agent_warehouse.py, what they share - the
                                  session ID, the manifest, a transcript's line, a folder's folders, a version's order,
                                  whether a process is claude; git_checkouts.py, reading a checkout without changing
                                  it; git_sync.py, the repository sync's: which files git does not track may go, by
                                  git's own matcher, tier 0 held to tests/check_no_local_files.sh (§7.18);
                                  status_probe.py, what aw status reads inside a VM, sent over stdin (§7.7); K28 moves
                                  the folder into lib/claude_vm/guest/helper/
  templates/vm_session.md.j2      the session notes: a page about one VM, opened beside VS Code's Claude terminal
                                  (lib/claude_vm/engine/code.py)
  files/                          the helpers, copied to the VM unchanged and run there by the window's steps:
                                  VS Code's claude-terminal.sh (the Claude terminal), session-notes.sh and
                                  session_notes.py (the notes' live section); any editor's claude-start.sh (a
                                  Claude task's terminal, never a second claude on one conversation)
  tasks/golden_identity.yml       holds the machine at a golden template's build VM's address to being that VM, by its
                                  SMBIOS UUID, before anything changes it and before the scrub (§4.14)
  tasks/golden_generalize.yml     the scrub a golden template's build VM gets: its first boot checked, every identity
                                  deleted, nothing signed in left, cloud-init made to run afresh (§4.14)
  tasks/remote_tmp.yml            root's remote_tmp, made before a module makes it and warns (system.yml, generalize.yml)

roles/                            one role per concern, each with defaults/, meta/argument_specs.yml, molecule/
  common/                         OS baseline, user, sudo, keys, sshd hardening, PATH for ssh commands; tasks/apt.yml,
                                  timezone.yml, user.yml, sshd.yml, profile.yml, shared by main.yml and image.yml, what
                                  a golden template carries, and image_options.yml, the options it is built with (§7.13)
  vscode_server/                  sshd forwarding drop-in checked with sshd -T, inotify limit
  dev_tools/                      Node.js, Docker, gh, uv, Rust  (files/*.asc are vendored signing keys); tasks/image.yml
                                  and image_options.yml, what a golden template carries and is built with (§7.13)
  claude_code/                    native or npm install - the native one from Anthropic's signed release, by
                                  files/claude-code.asc (§7.15) -, settings.json, Remote Control and the path unit that
                                  starts it when a login lands; install.yml, the binary, which image.yml bakes into a
                                  golden template, and image_options.yml, the options it is built with (§7.13); K28
                                  leaves only the entry points layer 1 reaches, and the sign-in's and release's tasks
                                  go: login.yml, browser_login.yml, after_login.yml, home.yml, unit_absent.yml,
                                  release.yml, release_pause.yml, release_resume.yml
  tailscale/                      system.yml, layer 1's: the package alone (§16.10); files/tailscale.asc, the vendored
                                  signing key; K28 removes the 2.x tasks: ownership.yml, install.yml, state.yml,
                                  connect.yml (the key), settings.yml, report.yml, unmanaged.yml (off), login.yml and
                                  web_login.yml (the sign-in)

lib/claude_vm/                    the package (§7.10), and at its top the modules its parts reuse: records.py, every
                                  record's base, and wire.py, its one way out; refs.py, a VM and a command as data;
                                  proc.py, the processes under one, and their end; store.py, a file replaced
                                  atomically under a lock on its folder; wiring.py, the settings' wiring, which
                                  tools/docs.py renders and the system layer's variables are made by; plugin.py, what
                                  a filter adapter shares, and the check tools/aw, tools/mcp and tools/docs.py make
                                  of their package; init.py, the
                                  rules an answer to a fleet's first settings follows; text.py and desktop.py, what a
                                  machine printed made plain, and the page opener (§7.4); proxmox.py and checks.py,
                                  what Proxmox answers and what a VM or a person supplies (§7.1); sessions.py and
                                  claude_config.py, the session handoff's decisions (§7.6); catalogue.py, what the
                                  choices share (§7.11); golden.py, a golden template's key (§7.13); openpgp.py, a
                                  vendor's signature (§7.15); trust.py, the API's certificate (§7.16); route.py, how
                                  this machine reaches a host's VMs (§7.17); repo_sync.py, the repository sync's
                                  decisions (§7.18); secret.py (below); vault.py (K27, below)
lib/claude_vm/tui/                every live output (§7.8): live_region.py, the region drawn in place at the bottom of a
                                  terminal, all else above, and screen.py, its lines: styled segments, cut, aligned,
                                  coloured in one palette; choose.py, a question with a few answers asked as a menu
                                  picked with the arrow keys; typed.py, a line typed at a terminal for a verb that is
                                  no run, its wait never deaf to a Ctrl-C; status.py, aw status's report drawn;
                                  run.py (K27, below)
lib/claude_vm/status/             aw status's model and its run (§7.7): engine.py the run, reach.py and found.py what
                                  it reads, lines.py what a VM's sign-ins leave to do, model.py its model, hosts.py
                                  every host's run at once, a child each; settings.py (K27, below)
lib/claude_vm/run/                next_steps.py, NEXT STEPS from the reports' records, by VM and matter, as a run says
                                  them (§7.25); model.py and recipes.py (K27, below)
lib/claude_vm/ansible/            parts.py, a run in parts: the driver the repository's drawn tasks share, a command
                                  drawn as a part, the state between parts, the run's end (§7.8); engine.py (K27, below)
lib/claude_vm/editors/            the editors' windows as plans (§7.3): model.py, the records; family.py, the seam;
                                  common.py, what more than one family uses, the helpers' directory and the marker
                                  among it; vscode.py and zed.py, each family's plan of its window; registry.py, which
                                  every plan passes
lib/claude_vm/vpn/                the VPN's members as a plan (§7.11): model.py, family.py, common.py, tailscale.py
                                  and registry.py
lib/claude_vm/hosts/              the kinds of host and which host a run is against (§7.14): kinds.py, model.py and
                                  choose.py; layout.py, resolve.py and setup.py (K27, below)
lib/claude_vm/mcp/                the agents' server's parts (§7.12): config.py, environment.py, checkout.py,
                                  results.py, runs.py, jobs.py, cancels.py, confirm.py and server.py; recipes.py (K27,
                                  below)
lib/claude_vm/schema/             the command line as data (§7.19, §16.2), literals written by hand: patterns.py, the
                                  one home of the patterns, each with what a value may be in words and its examples,
                                  form, which says it, and full, which holds a value to one; words.py, the table: each
                                  verb's words, options, rules, handler, locks and agents' tools, the exit statuses,
                                  and each value's placeholder; check.py, the one check every entry runs on a verb's
                                  values; rules.py, the rules between options, each a function that says its
                                  sentence; printer.py, the printer of a command, the one way a line a person types is
                                  written, and said, the one way a sentence names a command
lib/claude_vm/cli/                aw, the program: the command line read against the table, help, the dispatch;
                                  main.py, the entry tools/aw runs; parse.py, the words read with argparse; habits.py,
                                  the command line's habits, which are no rule
                                  between options, deploy's question among them; before.py, RunWords, the run's own
                                  words; dispatch.py, a verb handed to its handler or refused; install.py, aw install
                                  in a checkout, the launcher's install_env as a run; release.py, a release's signed
                                  tag checked with git verify-tag; help.py, aw help's two
                                  levels from the table; reference.py, the command reference's tables from it;
                                  mcp_backend.py, the agents' tools' schemas and command lines, from the table;
                                  mcp_serve.py, the agents' server over the program, which tools/mcp starts;
                                  mcp_runs.py, its tools that change something, each aw <verb> --detach followed
lib/claude_vm/engine/             the workflows, one module a verb, in place of the playbooks; record.py, a VM's record,
                                  typed, read from its notes and written there under Proxmox's digest; certificate.py,
                                  the API's certificate worked out with no credential: an anchor where the computer's
                                  certificates do not verify the host, read over root SSH or vouched for by a person;
                                  template.py, the base template compared with what its settings would build, by GETs
                                  alone; golden.py, the golden image: selected by its key, built in a build VM, and
                                  collected by its age; init.py, init with nobody there: a whole fleet folder written, the vault sealed;
                                  fleet.py, the fleet as the engine reads it: a host's pool members as targets, what is
                                  refused, and the Owned of each a changing read may change; access.py, the one list of
                                  what init makes on a host, the check of each against what is there, and the script
                                  that makes them, rendered; create.py, a VM made or resumed: cloned, recorded, set,
                                  started, its host key filed; fleet_keys.py, each machine's host key kept in the
                                  fleet's vault and taken from it; configure.py, a VM configured, the frame: reached,
                                  its
                                  system layer run by layer 1, its home read, its stage written; deploy.py, deploy's
                                  handler; dry_run.py, deploy --check: what a deploy would change, read alone;
                                  destroy.py, destroy's handler: the names
                                  confirmed, each VM read again and deleted with its disks, its alias removed;
                                  release.py, a VM released from Claude Code, gh and Tailscale before its deletion,
                                  each step caught and said;
                                  confirm.py, the one validator of the names that confirm a deletion; report.py, what a
                                  run says of a machine and, straight after, its NEXT STEPS record; aliases.py, the
                                  managed SSH config: each VM's alias written, validated and swapped, the Include added
                                  once, the prune by origin; code.py, code's handler: one VM's window, its alias
                                  refreshed and the editor's plan applied in code's own directory on the VM;
                                  handoff.py, code's session handoff: this computer's recent Claude Code sessions
                                  copied to the VM, and --session's checkout fast-forwarded there; carry.py, code's
                                  carry beside them: the auto memory, instructions, settings, plugins, prompt history
                                  and extensions of this computer's Claude Code, each part behind its switch;
                                  repository.py, code's repository sync: what it carries from the folder aw was
                                  started in to the VM's checkout of the same repository, by git send-pack and
                                  git_sync_apply there, said;
                                  controller_writes.py, the one list of what the engine writes on this computer outside
                                  the checkout; mcp.py, aw mcp's handler: the agents' server registered with
                                  Claude Code, every value an argument; claims.py, a run's line on each VM it
                                  changes, written, met by machine_claims and cleared
lib/claude_vm/pve/                the typed Proxmox VE client, and the one table of each call's privilege; client.py,
                                  Proxmox, the one class that sends the token, and its reads and writes; answers.py,
                                  each answer's frozen record and its parsing function; pin.py, the connection the token
                                  goes on, verified against the host's anchor or the computer's certificate file;
                                  privileges.py, the table init grants from and the fake enforces; agent.py, a started
                                  VM's address from its guest agent, waited for; record.py, a VM's record as the text of
                                  its notes, parsed and rendered with nothing of the engine's but text.py; template.py,
                                  the base template judged from what was read of it, with no client, which deploy and
                                  status judge by alike; ownership.py, the one rule of what is the fleet's, which status
                                  judges by too, and the Owned every write of a VM takes, which it alone makes;
                                  script.py, the access script's fixed text, its shell and its Perl around the calls
                                  engine/access.py renders; commands.py, the base template's build as argument lists
                                  run over root SSH, each value held to its form, which runs nothing
lib/claude_vm/ssh/                the runner over OpenSSH: ssh as a child, host keys taken at first use, the control
                                  directory, the children a run holds; resolved.py, ssh -G of a configuration file, for
                                  the aliases
lib/claude_vm/vendors/            one HTTPS transport, Tailscale's calls, downloads held to a signature or a digest;
                                  transport.py, the one transport, over http.client: no redirect followed, no
                                  certificate variable read, a proxy only as an argument; proxy.py, the proxy
                                  from the environment it is given; trust.py, the computer's certificates,
                                  certifi's list with the file tls_ca_file names added, and the context made from them;
                                  keys.py, the vendored signing keys by their fingerprints; downloads.py, Claude Code's
                                  release and an Ubuntu image's digest, each held to its vendor's signature;
                                  tailscale.py, Tailscale's API: an OAuth client exchanged for an access token, and a
                                  device read and deleted by its node's ID
lib/claude_vm/runs/               a run's record and text log, the kernel's file locks, a detached run
lib/claude_vm/fleet/              a fleet's files: where they are, the hosts, the settings table, the secrets, its mark;
                                  paths.py, the one resolver of a fleet's home, its state folder and its key file;
                                  registry.py, the settings table, a typed row written by hand for each setting;
                                  overrides.py, the plain files of what a person sets, in three layers, and --set;
                                  passthrough.py, every typed role option no row names, passed through or refused;
                                  hosts.py, the hosts as a folder each, the current host, which one a run reaches,
                                  and host.yml's one writer, the anchor with it;
                                  files.py, the one maker of the fleet's folders, a link refused where one goes;
                                  record.py, fleet.json: the fleet's ID and every store's format number;
                                  mark.py, the pool's mark and the one rule a changing run reads it by;
                                  secrets.py, the vault's closed list of named secrets, each with its scope and kind;
                                  sealed.py, vault.age: the named secrets and the machines' SSH host keys in one
                                  age file, encrypted whole;
                                  vaultkey.py, the vault's key: made once in a file of this computer's own, or
                                  printed by the person's command, found in one order, and changed by --rotate;
                                  opened.py, a host opened from these files, its client among them, the
                                  one way every workflow and status open one
lib/claude_vm/guest/              inside a machine: the helper, the system layer's inputs, layer 2; layer1.py,
                                  one ansible-playbook for one machine, its configuration, inventory and
                                  environment made by the engine; variables.py, the play's variables as one
                                  JSON file, every string marked unsafe; events.py, its events read from the pipe
                                  and handed to the run's emit, every secret the run opened struck from them;
                                  ansible/callback_plugins/aw_events.py, its stdout callback, each event of the
                                  play a line of JSON on that pipe; ansible/lookup_plugins/aw_secret.py, the one
                                  lookup of its own, the become password asked of the run over a socket of the run's
                                  directory; system.py, the system play (playbooks/system.yml),
                                  its parts, and its variables' writer, which refuses what the run cannot serve;
                                  wiring.py, the play's variables for one machine, a pure function of the settings;
                                  desired.py, what a machine should be as a digest, the table of what the helper's
                                  present (helper/present.py) reads of it, and whether layer 1 runs;
                                  keys.py, one key taken off a machine's account by its fingerprint, through a
                                  one-task play of its own, plays/remove_key.yml; export.py, a save of what of a
                                  machine's Claude Code sessions exists only there, its tar received under bounds;
                                  image.py, what a golden image carries: its build's steps, the generalise play and its
                                  key; signin/tailscale.py, Tailscale's web login, one up an attempt, its page read once;
                                  signin/claude.py, Claude Code's, claude auth login held as the run's ssh child,
                                  and the person's part at this computer; signin/forward.py, its callback forwarded
                                  from this computer;
                                  bundle.py, the helper as one script for a machine's standard input; helper/main.py,
                                  its dispatcher, and its verbs present.py, clones.py and export.py; helper/basic.py,
                                  its stand-in of Ansible's AnsibleModule, by which the modules of playbooks/library/
                                  run by their own main; ansible/filter_plugins/aw_filters.py, the system play's
                                  filters; layer2/, the rest in plain code, a step a file of one shape (step.py):
                                  claude_install.py, claude_settings.py, github.py, clones.py, remote_control.py and
                                  tailscale.py (§7.27)
lib/claude_vm/control/            the add-on's, with a control VM only: nothing of the base writes here (§7.28)
lib/claude_vm/secret.py           the engine's Secret: a value shown as a mark wherever it is shown, never pickled
                                  or turned into JSON, read only by reveal() in the modules a test names (§16.1)

tests/
  check_no_local_files.sh         tracked-file guard (also runs in CI)
  unit/                           pytest (§11.1): the package's tests, test_aw_*.py, marked engine, with their kit,
                                  aw_kit.py, and their guards, test_aw_guards.py; the reused modules' tests; the
                                  repository's own - the justfile, the guard, tools/live's runs in parts (live_kit.py
                                  runs each at a terminal of its own; vt.py, a small terminal they read back through;
                                  interrupts.py, SIGTERM and SIGHUP taken as a Ctrl-C in every pytest process) - and
                                  the wiki (test_docs.py); the 2.x playbooks' and roles' tests, which go with their
                                  files; pve_schema.py, which holds the client's requests to Proxmox VE 9.2's schema
                                  (§11.4); comments.json, the count of prose tools/comments holds each file of the
                                  package's to
  molecule/                       shared fakes (§11.4): fake_pve_api.py, the PVE API and its guest agent;
                                  fake_qm.sh, fake_virt_customize.sh and fake_virt_cat.sh, the template's tools; fake_pve_cli.py,
                                  the host's commands tools/proxmox-access.sh runs; fake_github_api.py and
                                  fake_gh.sh; fake_claude.sh; fake_tailscale.sh and fake_tailscale_api.py;
                                  fake_anthropic_api.py, the Messages API for the real claude in configure;
                                  fake_downloads.py, a vendor's download server for the signed downloads' tests,
                                  over HTTP or, given a certificate, HTTPS.
                                  And the scenarios' shared task files: prepare_pve.yml and prepare_github.yml
                                  start the fake APIs, pve_vm.yml makes fixture VMs through the PVE one, and
                                  refused.yml runs a role where it must refuse and asserts why; and boot_wait.yml,
                                  the playbook every prepare.yml imports first, which waits for the containers' boot
molecule/
  system/                         the system play in a container, converged by its layer-1 child from
                                  converge.py, the scenario's driver, over the child's test-only connection; its
                                  side effect whether a configure leaves layer 1 out, by skip.py, then a key kept
                                  and one taken off by remove_key.py, through guest/keys.py;
                                  last, an image's system layer and the generalise play by image_build.py
.config/molecule/config.yml       driver, shared provisioner settings, the dependency step off
.config/ansible-lint-rules/       agent_warehouse_module_utils.py, no rule: puts playbooks/module_utils/ on the
                                  path in ansible-lint's own process, where its args rule imports the modules in
                                  playbooks/library/
.github/                          CI, releases and the sections of their notes (release.yml), the labels
                                  pull requests get from their titles, the docs site, the composite setup
                                  action, Dependabot (dependabot.yml) and the CODEOWNERS that asks for its pull
                                  requests' review
```

## Until 3.0.0: the 2.x engine's files

What 3.0 no longer runs, still in the tree while the changes before 3.0.0 remove it, in an order that keeps every
branch green; each heading names the change and what it removes. A file the 2.x engine shares with 3.0 is in the map
above, and says there what of it goes.

### K24: the sign-in, editor and destroy playbooks, their task files, the carry's files and their scenarios

```
playbooks/claude_login.yml        sign Claude in by the browser, VM by VM, then start Remote Control; bare, report
playbooks/github_login.yml        sign gh in by the device flow, VM by VM, then run github_projects; bare, report
playbooks/tailscale_login.yml     sign the VM in to Tailscale by its web login, VM by VM; bare, report
playbooks/login.yml               just login: discovery, then the three sign-ins above in deploy's order and by its
                                  rules
playbooks/destroy.yml             confirm, verify ownership, save each VM's own Claude sessions, release (Claude,
                                  GitHub, Tailscale), delete in parallel, forget each alias
playbooks/code.yml                refresh one alias, copy this machine's Claude sessions, write the editor's files (VS
                                  Code's workspace file, or Zed's task) and the session notes, open the window
playbooks/vars/vscode.yml         code.yml's VS Code variables: its helpers, and where the user's VS Code settings are
                                  (read, never written)
playbooks/vars/sign_in.yml        the rules the three sign-in plays share, written once: names given, one VM at a time,
                                  whether GitHub's and Tailscale's start or ask, a sign-in held back or left unasked
playbooks/tasks/vscode_check.yml  just code's VS Code on this machine: code on PATH, the Remote - SSH extension
playbooks/tasks/zed_check.yml     just code's Zed on this machine: the zeditor or zed on PATH that says it is Zed
playbooks/tasks/editor_open.yml   every editor's window, its plan applied: the directories, helpers and files on the VM,
                                  the window opened, what is said (lib/claude_vm/editors/, §7.10)
playbooks/tasks/vm_stop.yml       stops again a VM destroy started for its release and then is not deleting
playbooks/tasks/sign_in_failed.yml   a VM a sign-in did not sign in - not reached, or its sign-in failed - remembered,
                                  said and kept for NEXT STEPS (claude_login.yml, github_login.yml, tailscale_login.yml)
playbooks/tasks/sign_in_held.yml  GitHub's or Tailscale's sign-in held back for a VM, said and kept for NEXT STEPS
playbooks/tasks/session_read.yml  which of this machine's sessions go to which VM checkout; --session's checks
playbooks/tasks/repo_match.yml    the repository sync's match: the checkout just was started in and the VM's, read for
                                  their origins, inside session_read.yml before --session's refusals (§7.18)
playbooks/tasks/repo_read.yml     the repository sync's reads: what a sync would carry, and its estimate (§7.18)
playbooks/tasks/repo_write.yml    the repository sync's writes: git send-pack of this machine's refs, the apply on the
                                  VM, the report and its NEXT STEPS record (§7.18)
playbooks/tasks/session_write.yml rsync to the VM's mirror, the copies, --session's checks after the fetch and
                                  fast-forward
playbooks/tasks/claude_config_read.yml   what else of this machine's Claude Code goes to which VM checkout: auto memory,
                                  by origin
playbooks/tasks/claude_config_write.yml   rsync to the VM's second mirror, then claude_config_carry's writes there
playbooks/tasks/session_save.yml  destroy's save of what of a VM's Claude sessions is only there, into .sessions/
filter_plugins/editors.py         the adapter of lib/claude_vm/editors/registry.py: editor_open_plan, just code's window
                                  as a plan, and editor_servers, each editor's window as just status's probe knows it
                                  (§7.10)
filter_plugins/desktop.py         the adapter of lib/claude_vm/desktop.py: page_opener, the sign-ins' browser command;
                                  controller_run and its state, the run a Claude sign-in waits for (§7.4)
filter_plugins/claude_config.py   the adapter of lib/claude_vm/claude_config.py: claude_memory_plan, which memory folder
                                  goes to which VM checkout; claude_plugins_plan, which plugins the VM installs;
                                  claude_history_plan, the copied sessions' prompt history; claude_config_paths, the
                                  checkouts here to ask git about; claude_config_rsync, the files rsync sends (§7.6)
filter_plugins/sessions.py        the adapter of lib/claude_vm/sessions.py: claude_sessions_plan, which session goes to
                                  which VM checkout by origin, owner/repo of a remote URL here and of a GitHub one on
                                  the VM; claude_project_folder, Claude Code's folder for a path; claude_session_dirs;
                                  projects_dir, the projects directory on a VM; just_code_dir, just code's own directory
                                  on a VM; claude_sessions_saved, what of a VM's sessions destroy saves;
                                  claude_sessions_listed, how just code says the sessions it left out
molecule/provision/               provision.yml + discover.yml against the fake API
molecule/configure/               configure.yml end to end in a container (in both, group_vars/all/defaults.yml is a
                                  symlink to the real one; keep it a git checkout)
molecule/image/                   the golden image's build in a container, over configure's prepare
playbooks/library/claude_sessions_fetch.py   destroy's save: its tar from the VM, unpacked here as plain files and
                                  folders only
```

### K25: provisioning, discovery, the template plays and the two Proxmox roles

```
deploy.yml                        template (when missing) + provision + configure + the three sign-ins + the editor
playbooks/template.yml            one-time: build the cloud-init template (SSH to PVE)
playbooks/golden.yml              the template each new VM clones: a fresh golden of its key, else the base (§4.14)
playbooks/golden_build.yml        last of just deploy: builds a golden for the next VMs, deletes what earlier runs left
                                  (§4.14)
playbooks/provision.yml           three plays: register → create in parallel → publish
playbooks/discover.yml            find VMs by tag, resolve addresses via the guest agent
playbooks/configure.yml           discover, then common → vscode_server → dev_tools → claude_code → github_projects,
                                  then tailscale in a rescued block, then the Proxmox record of each Tailscale login,
                                  then an SSH alias per configured VM on the controller, and a last play failing what
                                  the rescue recorded
playbooks/tasks/cluster_vms.yml   one /cluster/resources listing, shared by the playbooks above
playbooks/tasks/vm_addresses.yml  each VM's config and agent reply, two requests to its own node
playbooks/tasks/vm_names.yml      refuses a VM name given that is a host of the inventory (pve, localhost) or cannot be
                                  its alias
playbooks/tasks/default_name_1x.yml   refuses a bare deploy or destroy while the default VM has its 1.x name alone
                                  (provision, destroy)
playbooks/tasks/vms_requested.yml the tagged VMs asked for and their addresses, those named after a host of the
                                  inventory left out and said, two of one name refused (discover, ssh_config)
playbooks/tasks/vpn_members.yml   a VPN's plan of who is on its network (lib/claude_vm/vpn/), its refusals first
playbooks/tasks/vpn_apply.yml     the plan applied: each VM's marks (configure.yml, tailscale_login.yml)
playbooks/tasks/vm_marks.yml      each VM's marks as tags in Proxmox, VM by VM, the one writer of one: that its
                                  Tailscale has had a login, so the vault's key is never sent to it again
roles/proxmox_template/           qm + virt-customize on the PVE node; tasks/golden_read.yml, golden_select.yml,
                                  golden_build.yml, golden_template.yml, golden_collect.yml and golden_discard.yml, a
                                  golden template's entry points, on this machine through the API (§4.14);
                                  tasks/image_signature.yml, the cloud image held to Ubuntu's signature of its checksum
                                  list, by files/ubuntu-cloudimage.asc (§7.15)
roles/proxmox_vm/                 the Proxmox API role (tasks/{main,present,absent}.yml, vars/main.yml)
```

### K26: first-run setup's playbooks, the SSH-config and route task files, the action plugins

```
tools/proxmox-access.sh           on the Proxmox host, as root: the API role, user, grants and token, what is missing of
                                  them
playbooks/init_settings.yml       just init's questions: the GitHub username, Tailscale, the host's address, the token,
                                  the offer to make it, its secret; the vault encrypted
playbooks/init_check.yml          just init's checks: the API and token, privileges, the template or root SSH, node,
                                  storage, bridge, a key
playbooks/inventory/init.yml      init_settings.yml's own inventory: the controller alone, no group_vars
playbooks/vars/init.yml           what init_settings.yml and init_check.yml share: init_ask, init_given, the files, the
                                  examples' placeholders, the reads of local.yml and the vault, the YAML validate
playbooks/ssh_config.yml          refresh every alias from the fleet; fleet-wide, prune the vanished
playbooks/action_plugins/ask.py   just init's questions: pause's prompt, a yes or no's or a choice's answers carried for
                                  the menu the live engine asks it as (§7.8)
playbooks/action_plugins/vm_route.py   the route to the VMs settled, and the hop's own ssh run here under hard limits:
                                  the login, one forward, the shared connection made sure of (§7.17)
playbooks/vars/controller_writes.yml   what the project writes on this machine outside the checkout: the one list the
                                  session notes show and the security model renders
playbooks/tasks/ssh_config.yml    one blockinfile block per VM in ~/.ssh/agent-warehouse.conf, Include once
playbooks/tasks/host_keys.yml     a VM's host key kept by address before 2.6, copied into
                                  ~/.ssh/agent-warehouse.known_hosts under the VM's identity, the user's own file only
                                  read (§4.8)
playbooks/tasks/vm_route.yml      how this machine reaches the VMs, settled once a run; through the Proxmox host, its
                                  login and one forward, each checked at most once (§4.15)
playbooks/tasks/vm_route_held.yml each VM a publisher added held to the route - the hop, or a jump of its own, never
                                  neither - then the shared connection made sure of (§4.15)
playbooks/tasks/init_ask.yml      one just init question: a value given, or asked, held to its kind, asked once more
playbooks/tasks/init_local_setting.yml   one setting written into local.yml in place of its commented example line
playbooks/tasks/init_choose.yml   one of just init's choices: a storage or bridge the node lists and the token can use
playbooks/tasks/init_access.yml   just init's offer: tools/proxmox-access.sh on the host over root SSH, shown, then run
                                  on y
playbooks/tasks/init_access_choose.yml   the offer's storage or bridge, among what the host lists to root
```

### K27: the Ansible live engine, the callback, the settings, hosts and vault adapters, the inventory

```
callback_plugins/agent_warehouse.py   the default output, the waits set apart, NEXT STEPS after the recap, just deploy
                                  drawn live (§7.5)
hosts/                            the checkout's hosts but the first, one folder each - hosts.yml,
                                  group_vars/all/local.yml and vault.yml - and current, the current host's name
                                  (git-ignored; just host, §7.14)
tools/status                      just status: the engine's command line (lib/claude_vm/status/engine.py, §7.7)
tools/host                        the checkout's hosts (tools/check host): the hosts core's one adapter, which prints
                                  the host of a run and the files it is read from, and performs just host's switch and
                                  removal and just init --host's files (lib/claude_vm/hosts/, §7.14)
tools/settings                    just settings: each setting's value and where it was set, from Ansible's own variables
                                  (§7.9)
inventory/hosts.yml.example       the only address anyone supplies
inventory/controller.yml          localhost, so it picks up group_vars/all
inventory/group_vars/all/defaults.yml   shared defaults + the role wiring
inventory/group_vars/all/local.yml.example   every setting, commented: the settings reference is rendered from it
inventory/group_vars/all/vault.yml.example   every secret, for the vault
lib/claude_vm/ansible/engine.py   the engine that draws a playbook run live: Ansible's events in, the region, the run's
                                  own words and the summary out; the stdout callback hands it every event (§7.5)
lib/claude_vm/run/model.py        a live run as stages, steps and tasks, and run/recipes.py, every command drawn live,
                                  declared (§7.5)
lib/claude_vm/tui/run.py          a live run drawn: its frame, a line per step, the summary (§7.5)
lib/claude_vm/status/settings.py  tools/status's settings, asked of Ansible (§7.7)
lib/claude_vm/hosts/layout.py     with resolve.py and setup.py: the inventory's hosts as files, a run's checks, init,
                                  the switch and the removal as plans (§7.14)
lib/claude_vm/mcp/recipes.py      the 2.x server's tools from just --dump (§7.12)
lib/claude_vm/vault.py            the 2.x vault read without Ansible: its names for the hosts' check, its values for
                                  tools/status (§7)
tools/templates/host/             the files a 2.x host's folder starts from
```

### K28: the guest roles' 2.x tasks, github_projects, and the filters made one small plugin

```
roles/github_projects/            tasks/auth.yml (gh sign-in, credential helper), clone.yml, login.yml (login_read.yml,
                                  login_report.yml), device_flow.yml (the sign-in); library/github_repos.py, the
                                  listing, and git_clone_many.py, the clones, several at a time, each whole or not at
                                  all (§5.6)
filter_plugins/proxmox.py         the adapter of lib/claude_vm/proxmox.py and checks.py, reading guest agent output:
                                  net_mac, guest_ipv4, guest_addresses; a VM's tailnet address: tailnet_ipv4; a refused
                                  token told from a slow boot: proxmox_access_denied; the managed SSH config:
                                  ssh_config_blocks, ssh_config_prune, ssh_alias_refusal; vms_not_named, the listing
                                  without a VM named like an inventory host; built_template, the template of that name
                                  in a listing; duplicate_names, the names two VMs of it carry; proxmox_tags, a VM's
                                  tags as a list
filter_plugins/golden.py          the adapter of lib/claude_vm/golden.py: toolchain_digest, what a golden template is
                                  built from, hashed, and golden_key, its key with a base's identity (§7.13)
filter_plugins/text.py            the adapter of lib/claude_vm/text.py: plain_text, what a VM printed made safe to
                                  quote; one_line, one line of it; full_stop, retry_line and and_list, the words
                                  messages are built with; banner, the block a prompt is set in; and plain_summary, a
                                  module's warnings and errors made plain, which the callbacks import
filter_plugins/status.py          the adapter of lib/claude_vm/status/lines.py: what the roles say of a VM's sign-ins
                                  (§7.7)
filter_plugins/settings.py        the adapter of lib/claude_vm/init.py and checks.py: init_answer, the rule each just
                                  init answer follows; with_setting, one written into YAML text; init_candidates and
                                  init_choose_rows, what the token can use among a node's storages or bridges;
                                  init_pick_question and init_pick, how one of them is asked for and what an answer
                                  picks; proxmox_name(s), a node's, storage's or bridge's name as Proxmox gives one; and
                                  of trust.py: proxmox_trust_pick and proxmox_trust_said, the certificate kept and why
                                  the others did not verify (§7.16)
filter_plugins/route.py           the adapter of lib/claude_vm/route.py: vm_hop, a VM's hop through the Proxmox host;
                                  ssh_jump and ssh_proxy_any, the proxy options among ssh arguments (§7.17)
filter_plugins/openpgp.py         the adapter of lib/claude_vm/openpgp.py: openpgp_verified, a vendor's detached
                                  signature checked with a vendored key, here (§7.15)
filter_plugins/repo_sync.py       the adapter of lib/claude_vm/repo_sync.py: repo_sync_match, one repository by origin;
                                  repo_sync_refs and repo_sync_sources, what a send carries; repo_sync_plan, what goes
                                  within the bound; repo_sync_said, the report, and repo_sync_next, its NEXT STEPS line
                                  (§7.18)
filter_plugins/vpn.py             the adapter of lib/claude_vm/vpn/: vpn_member_plan, the plan of who is on a VPN's
                                  network; tailscale_label and tailscale_sibling_labels (§7.11)
```
