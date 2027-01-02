# 14. File map

Where things are in the repository. The first map is 3.0's: `aw`, the package it runs, the system layer it hands to
Ansible, and the repository's own tasks.

```
ansible.cfg                       Ansible's settings for the runs from the checkout: a developer's run of the layer-1
                                  play, the syntax check, ansible-lint and the guest roles' scenarios; no inventory, no
                                  callback of its own. The system layer's child gets its configuration from the engine
                                  (§7.27)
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
                                  the system play, playbooks/system.yml, through an inventory of the engine's form
docs/                             the wiki (docs/development/docs.md): getting-started/, guides/, reference/
                                  (generated in part), architecture/ (these pages), development/
docs/architecture/engine/         §16, a page a section, which §7's table links: 1-the-two-engines.md (the rule between
                                  the package's parts), 2-schema.md, 3-cli.md, 4-engine.md, 5-pve.md, 6-ssh.md,
                                  7-vendors.md, 8-runs.md, 9-fleet.md, 10-guest.md, 11-control.md (a subpackage each)
                                  and 12-handover.md (the control VM made, the fleet handed over)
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
tools/check                       the justfile's checks: the checkout, the task's start, the collections, the short
                                  set
tools/git-hook                    the pre-commit git hook aw install puts in place: pre-commit from the committing
                                  checkout's environment
tools/run-logged                  run a command with its Ansible output logged to .logs/ (just vagrant, tools/live)
tools/live                        a repository task's command drawn as a part of one run, or passed through as it ran;
                                  the run's end from the task's trap (§7.8)
tools/mcp                         the agents' server aw mcp registers with Claude Code: lib/claude_vm/cli/mcp_serve.py,
                                  each tool a verb and each run aw run as a child (§7.12)
tools/aw                          aw, the program: this checkout's lib/ first on the path, then
                                  lib/claude_vm/cli/main.py (§7.20)
tools/comments                    just lint comments and the commit hook: each comment of a kind a check reads, the new
                                  engine's prose held to tests/unit/comments.json (docs/development/comments.md)
tools/clean_state.py              just clean's part of the fleet's state folder: runs/prune.py's clean, under the
                                  fleet's lock (§16.8)
tools/stale_scripts.py            just install: the locked packages whose commands start another Python, to reinstall
tools/bytecode.py                 just install, aw install: lib/claude_vm compiled by the environment's Python, a module
                                  that does not compile named on one line
tools/unit_durations.py           tests/unit/durations.json from a run's JUnit report: what the unit tests' shards balance by
tools/molecule-lanes              just test molecule --jobs 4: the scenarios that many at a time, each in a log of its own
tools/formal.py                   just formal: TLC, pinned with its Java by SHA256, over each model of tests/formal/,
                                  each counterexample told as steps of the code, and the planted breaks (§16.11)
pyproject.toml, uv.lock           the pinned and locked Python tooling (§13); requirements.yml: the Galaxy collections
.ansible-lint, .yamllint          the linters' settings: ansible-lint's production profile, and yamllint, which skips
                                  what git ignores
.pre-commit-config.yaml           the hooks run on commit (tools/git-hook) and by just lint, outside ones pinned by commit
.gitleaks.toml                    what CI's secret scans of the tree and of the commits leave out, and the rules that
                                  refuse a Claude Code session named
.claude/settings.json             Claude Code's settings for every session in the checkout: no Read of a vault, an ask
                                  before a push, a pull request or a release (§10)
.claude/rules/                    each area's rules beside CLAUDE.md, which Claude Code loads when a file their paths:
                                  globs name is read or edited; with settings.json and the skills the only files under
                                  .claude/ that git and the tracked-file guard admit
  engine.md                       the deploy chain, a run, its locks and record, the command line's checks, the
                                  transport, ssh, the routes, aw code and the repository sync
  proxmox.md                      what is the fleet's, the templates, a VM's creation, destroy, init, status, the client
  guest.md                        what a machine installs, layer 2's steps and sign-ins, layer 1's play, child and roles
  control.md                      the controller's names, service, keys, jobs, grants and approvals
  fleet.md                        the fleet's files: its hosts and its settings
  tests.md                        what earns a test its place, what a test never touches, the fakes, the scenarios
                                  and xdist's groups
  docs.md                         how a page of the wiki is written
  repository.md                   how every task of the justfile runs, the toolchain's traps, CI's scans
.claude/skills/                   the project's skills, each a folder holding its SKILL.md alone, which Claude Code
                                  offers by its description
  verify-aw/                      the product driven as a person drives it, on a lane, against the fakes, its evidence
                                  kept: the aw command line, the controller's page, the system play (tests/verify/)
  verify-control-grants/          the controller's authorization checked whole against a spec written by hand
                                  (tests/unit/test_control_grants.py, §16.11): when a change touches it, the one
                                  command, how to read a failure, the bounds and the commit it was last held to
  verify-control-update/          the control VM's update against the jobs it runs, model-checked by TLC
                                  (tests/formal/ControlUpdate.tla, §16.11): when a change touches it, the one command,
                                  how to read a counterexample, the known findings, the bounds and the commit it was
                                  last held to
  verify-fleet-ownership/         who may change the fleet's machines through the hand-over, the take, the export, the
                                  retire, the take-over and the re-key, model-checked by TLC
                                  (tests/formal/FleetOwnership.tla, §16.11): when a change touches it, the one command,
                                  how to read a counterexample, the known findings, the bounds and the commit it was
                                  last held to
.gitignore, .editorconfig         what git leaves out - your settings, the vault, logs, the sessions saved - and how
                                  files end their lines

playbooks/
  system.yml                      the system play, which layer 1's child runs on one machine: a check that the
                                  connection is the one the engine wrote, the opening tasks, then common →
                                  vscode_server → dev_tools; under the tag image, an image's part instead: common's and
                                  dev_tools' image entries (§7.27, §16.10)
  generalize.yml                  the generalise play: a build machine made a machine of no one by
                                  tasks/golden_generalize.yml, once an image's steps have run on it (§16.10)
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
  claude_code/                    no tasks: defaults/ and meta/argument_specs.yml, the options layer 2's Claude steps
                                  are passed (lib/claude_vm/fleet/passthrough.py), and templates/, Remote Control's
                                  units, which lib/claude_vm/guest/layer2/remote_control.py renders (§16.10)
  tailscale/                      system.yml, layer 1's: the package alone, with install.yml and ownership.yml it
                                  includes (§16.10); files/tailscale.asc, the vendored signing key
  controller/                     the add-on's (§16.11): tasks/main.yml applies the plan its one lookup,
                                  lookup_plugins/controller_install.py, reads from lib/claude_vm/control/install.py;
                                  files/*.asc, copies of the tailscale and dev_tools roles' vendored keys

lib/claude_vm/                    the package (§7.10), and at its top the modules its parts reuse: records.py, every
                                  record's base, and wire.py, its one way out; refs.py, a VM and a command as data;
                                  proc.py, the processes under one, and their end; store.py, a file replaced
                                  atomically; __init__.py, what
                                  a filter adapter shares, and the check tools/aw, tools/mcp and tools/docs.py make
                                  of their package; init.py, the
                                  rules an answer to a fleet's first settings follows; text.py and desktop.py, what a
                                  machine printed made plain, the page opener and the run a sign-in waits for (§7.4);
                                  proxmox.py and checks.py,
                                  what Proxmox answers and what a VM or a person supplies (§7.1); sessions.py and
                                  claude_config.py, the session handoff's decisions (§7.6); catalogue.py, what the
                                  choices share (§7.11); golden.py, a golden template's key (§7.13); openpgp.py, a
                                  vendor's signature (§7.15); trust.py, the API's certificate (§7.16); route.py, how
                                  this machine reaches a host's VMs (§7.17); repo_sync.py, the repository sync's
                                  decisions (§7.18); account.py, the account's login shell as the account database
                                  names it, for the MCP server's runs and the install's PATH line (§16.3); secret.py
                                  (below)
lib/claude_vm/tui/                every live output (§7.8): live_region.py, the region drawn in place at the bottom of a
                                  terminal, all else above, and screen.py, its lines: styled segments, cut, aligned,
                                  coloured in one palette; choose.py, a question with a few answers asked as a menu
                                  picked with the arrow keys; typed.py, a line typed at a terminal for a verb that is
                                  no run, its wait never deaf to a Ctrl-C; status.py, aw status's report drawn;
                                  run.py, a run of tools/live's drawn: its frame, a line per step, the summary
lib/claude_vm/status/             aw status's model and its run (§7.7): engine.py the run, reach.py and found.py what
                                  it reads, lines.py what a VM's sign-ins leave to do, model.py its model, hosts.py
                                  every host's run at once, a child each; inputs.py, the run's words and each VM's view
                                  of the settings aw status works out; reach.py reads a machine as the read job's
                                  key too, sending what its line takes alone (guest/reader.py); held.py, what is held
                                  of the fleet's secrets, as a status read is told it, never a value (card L46j)
lib/claude_vm/run/                next_steps.py, NEXT STEPS from the reports' records, by VM and matter, as a run says
                                  them (§7.25); tools/live's run (§7.8): parts.py, a run in parts, the driver the
                                  repository's drawn tasks share, a command drawn as a part, the state between parts,
                                  the run's end; model.py, a run as stages, steps and tasks; recipes.py, just lint's
                                  and just test's runs, declared
lib/claude_vm/editors/            the editors' windows as plans (§7.3): model.py, the records; family.py, the seam;
                                  common.py, what more than one family uses, the helpers' directory and the marker
                                  among it; vscode.py and zed.py, each family's plan of its window; registry.py, which
                                  every plan passes
lib/claude_vm/vpn/                the VPN's members as a plan (§7.11): model.py, family.py, common.py, tailscale.py
                                  and registry.py
lib/claude_vm/hosts/              the kinds of host and which host a run is against (§7.14): kinds.py, model.py and
                                  choose.py
lib/claude_vm/mcp/                the agents' server's parts (§7.12): config.py, environment.py, checkout.py,
                                  results.py, cancels.py, confirm.py and server.py
lib/claude_vm/schema/             the command line as data (§7.19, §16.2), literals written by hand: patterns.py, the
                                  one home of the patterns, each with what a value may be in words and its examples,
                                  form, which says it, and full, which holds a value to one; words.py, the table: each
                                  verb's words, options, rules, handler, locks and agents' tools, the exit statuses,
                                  and each value's placeholder; check.py, the one check every entry runs on a verb's
                                  values; rules.py, the rules between options, each a function that says its
                                  sentence; printer.py, the printer of a command, the one way a line a person types is
                                  written, and said, the one way a sentence names a command; switches.py, the
                                  switch-off list, the settings an agent gives for one run, each to the value that
                                  does less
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
                                  status_given.py, the add-on's: the status read job's child, one host's settings and
                                  token read from its standard input, the engine run with --emit as the read job's
                                  key (§16.11);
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
                                  changes, written, met by machine_claims and cleared; adoption.py, a listed
                                  machine's one decision before any change: its marker by how the run was asked;
                                  runlocks.py, the run locks a run holds on the machines it changes, each taken at its
                                  decision and held to the run's end (L20e)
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
                                  run over root SSH, each value held to its form, which runs nothing; access.py, the
                                  add-on's: an administrator's login and the calls init makes with that authority;
                                  storage.py, the add-on's: the seed route's files, put and held to their SHA-256 on
                                  the host, and a VM created with its disk imported from one; outside.py, the add-on's:
                                  the administrator's calls on the control VM, outside the pool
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
                                  device read and deleted by its node's ID; github.py, GitHub's REST API: the account a
                                  token belongs to, an account's repositories with their pages, the rate limit
lib/claude_vm/runs/               a run's record and text log, the kernel's file locks, a detached run
lib/claude_vm/fleet/              a fleet's files: where they are, the hosts, the settings table, the secrets, its mark;
                                  paths.py, the one resolver of a fleet's home, its state folder and its key file;
                                  registry.py, the settings table, a typed row written by hand for each setting;
                                  overrides.py, the plain files of what a person sets, in three layers, and --set;
                                  passthrough.py, every typed role option no row names, passed through or refused;
                                  hosts.py, the hosts as a folder each, the current host, which one a run reaches,
                                  and host.yml's one writer, the anchor with it;
                                  machines.py, machines.yml, the machines the owner lists by hand, held
                                  to their shape and never written;
                                  files.py, the one maker of the fleet's folders, a link refused where one goes;
                                  record.py, fleet.json: the fleet's ID and every store's format number;
                                  mark.py, the pool's mark and the one rule a changing run reads it by;
                                  mode.py, the mark's copy into fleet.json, and the line a read says where
                                  the record is behind it;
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
                                  keys.py, a person's keys read as sshd reads them, and what bars one from being
                                  taken off (deploy --remove-key, through keylines.py); export.py, a save of what of a
                                  machine's Claude Code sessions exists only there, its tar received under bounds;
                                  image.py, what a golden image carries: its build's steps, the generalise play and its
                                  key; signin/tailscale.py, Tailscale's web login, one up an attempt, its page read once;
                                  signin/claude.py, Claude Code's, claude auth login held as the run's ssh child,
                                  and the person's part at this computer; signin/forward.py, its callback forwarded
                                  from this computer; signin/keeper.py, the add-on's: Claude's sign-in kept waiting
                                  on the machine past the run, in a transient unit of systemd's or on a pipe, by the
                                  helper's signin-* (helper/signin.py);
                                  reader.py, the add-on's: the read job's key on a machine, an adopted machine's gate
                                  and a VM's held probe through sudo -n, their lines and sudoers rule, and what a read
                                  sends to either (L14);
                                  marker.py, a machine's adoption marker: its lines, and its read, write and
                                  remove by the helper's verbs in helper/marker.py and helper/marker_read.py, its
                                  read; runlock.py, the add-on's run lock on a machine held for a run (L20a);
                                  keylines.py, an account's key
                                  lines on a machine, listed by fingerprint and removed by key, by the helper's
                                  verbs in helper/keylines.py and helper/keylines_read.py, its reading half;
                                  account.py, the add-on's: an adopted machine's automation account aw-auto, made,
                                  its keys made exact, its sessions ended and removed whole, by the helper's
                                  verbs in helper/account.py (L20d);
                                  bundle.py, the helper of helper/ (below) as one script for a machine's standard
                                  input;
                                  ansible/filter_plugins/aw_filters.py, the system play's
                                  filters; layer2/, the rest in plain code, a step a file of one shape (step.py):
                                  claude_install.py, claude_settings.py, github.py, clones.py, remote_control.py and
                                  tailscale.py (§7.27)
lib/claude_vm/guest/helper/       the helper's files, programs for a machine that the engine never imports (§16.10):
                                  main.py, its dispatcher, and its verbs present.py, held.py (the probe as the
                                  reader's key runs it, its input held), clones.py, export.py,
                                  signin.py, marker.py, keylines.py, runlock.py (the add-on's run lock) and
                                  account.py (the add-on's automation account, as root);
                                  keylines_read.py, the key lines' reading
                                  half, which the keylines verbs, the account's and status's probe carry; marker_read.py, the
                                  marker's read, which the marker verbs and status's probe carry; walk.py, the
                                  walk from / to a folder of root's, which the marker's verbs and run-hold carry;
                                  basic.py, its stand-in of Ansible's AnsibleModule, by which aw code's modules
                                  beside it run by their own main (§7.6): claude_sessions_info, git_checkouts_info
                                  (reads, here and on the VM), claude_sessions_copy (the VM's copies, their four
                                  edits, the manifest); what aw code carries beside the sessions: claude_config_info
                                  (its reads) and claude_config_carry (its one writer on the VM, by the copy's rule
                                  under a manifest of its own); and the repository sync's git_sync_info (a checkout
                                  read at either end, and what a sync would carry from it) and git_sync_apply (the
                                  one writer in the VM's checkout: its branches, tags and tree by §7.18's rows); what
                                  those modules import, packed as ansible.module_utils: agent_warehouse.py, what they
                                  share - the session ID, the manifest, a transcript's line, a folder's folders, a
                                  version's order, whether a process is claude; git_checkouts.py, reading a checkout
                                  without changing it; git_sync.py, which files git does not track may go, by git's
                                  own matcher, tier 0 held to tests/check_no_local_files.sh (§7.18);
                                  status_probe.py, what aw status reads inside a VM (§7.7); vm_session.md.j2, the
                                  session notes, a page about one VM opened beside VS Code's Claude terminal
                                  (engine/code.py)
lib/claude_vm/control/            the add-on's, with a control VM only: nothing of the base writes here (§7.28);
                                  ruff.toml, its ruff: every name the repository bans but its own group's packages;
                                  names.py, every name it gives a controller (its accounts, units, sockets, directories,
                                  a peer's roles), spelled there once; bootstrap.py, aw control at a computer: the
                                  control VM cloned outside the pool and its host key pinned; service/api.py, the service's API, one JSON-RPC
                                  request a line, its one dispatch, which the page calls too, and its table of errors;
                                  service/main.py, the service's one process on the two sockets systemd hands it;
                                  service/saves.py and client/saves.py, the sessions a destroy sealed, waiting on the
                                  controller and collected at a computer (L23);
                                  service/backup.py and job/backup.py, the scheduled export of the controller's
                                  store, sealed to the saves' keys and collected by control sync (L24);
                                  service/retention.py, the daily sweep that keeps the service's store to a size,
                                  its audit trail folded behind a checkpoint (L24c);
                                  service/retiring.py, the retire's hold: an export, the holder's hand-back and key job admitted, nothing else (L25a);
                                  its lift, and the sign-ins waiting cancelled (L62);
                                  service/page/, the page: its guard, session, stream, templates and screens, a new VM's and the runs';
                                  its shell (shell.py, shell.js), when a job's stream is silent (stream.js),
                                  search and its palette (search.py, palette.js), the inbox's screen (inbox.py) and the dialogs (dialog.js);
                                  service/setup.py, the first run's task list the page draws at /setup (L40);
                                  service/credentials.py, a fleet secret replaced at the page behind its approval (L39);
                                  service/capacity.py, each host's room from the status read's newest documents (B5);
                                  updater/updater.py, root's one program the service may ask, on the distribution's
                                  python3 with the standard library alone: a signed release installed beside the last,
                                  and the weekly patch of its Python; upkeep.py, the firewall's table and the upkeep's
                                  units and files;
                                  keys/, the key holder: its verbs by peer, a job's grant, the input shelf, the release
                                  log, its store of secrets each sealed alone, the relay in front of OpenSSH's agent,
                                  which holds the fleet key, and the machine slot that opens it at its start; job/, a
                                  job's unit: its two unit files, the one process that redeems its grant, the program
                                  after its stop that writes its exit record, and the kinds of work, github.py the
                                  renewal of the owner's GitHub login and its delivery; github_app.py, the GitHub App's
                                  token minted for one machine's repositories (L29); github_manifest.py, the App made by
                                  GitHub's manifest flow, a start and a complete, its ID and key kept (L29b, L49); status_read.py, the status read
                                  job: its work, row, lock, grant and documents (L14), and the operation status, which
                                  answers a client from them (L21b); images.py, the golden image built and collected by
                                  jobs of their own on the scheduler's rows; verbs.py, the base's deploy and destroy run
                                  as jobs by the engine's own code (L21a, L21c); opening.py, their host and the images'
                                  opened from what the service hands a job and the key holder, never a vault (L46k);
                                  and drawn.py, a run's drawing carried to the client as events; install.py, the whole install the controller's role applies,
                                  as data; keys/main.py, the key holder's process on its two sockets; service/kick.py,
                                  the kick unit's one call; client/, the command line as the controller's client (L21):
                                  remote.py, a verb asked and followed; transport.py, the one ssh connection a call;
                                  follow.py, a job followed; state.py, the controller's folder; status.py, status drawn
                                  from the controller's documents (L21b); app.py, the GitHub App's page on this
                                  computer's loopback, its redirect handed to the complete (L49); released.py, a
                                  listed machine released at this computer, then the controller told (L44);
                                  adopting.py, a deploy's new listed machine adopted and handed over here (L44b);
                                  hold.py, the retire's hold asked until the controller's jobs end (L25a);
                                  handback.py, the retire's import of the hand-back and this computer standalone
                                  again (L63); retire_hosts.py, the retire as each host's administrator: the mark,
                                  the tokens, the control VM's removal (L25b, L63); retire_run.py, control --retire
                                  at the computer: the plan, the fleet's ID typed, the run over each host, the
                                  give-up and rekey (L25c); take_over.py, init --import --take-over: a dead
                                  controller's fleet taken back from its last export (L25d); retire_machines.py,
                                  the adopted machines' share of both (L25e)
lib/claude_vm/secret.py           the engine's Secret: a value shown as a mark wherever it is shown, never pickled
                                  or turned into JSON, read only by reveal() in the modules a test names (§16.1)

tests/
  check_no_local_files.sh         tracked-file guard (also runs in CI)
  ruff.toml                       the tests' ruff: the repository's settings, with only the add-on's banned names
  unit/                           pytest (§11.1): the package's tests, test_aw_*.py and the add-on's test_control_*.py,
                                  marked engine, with their kit, aw_kit.py, and their guards, test_aw_guards.py; the
                                  reused modules' tests; the repository's own - the justfile, the guard, tools/live's
                                  runs in parts (live_kit.py runs each at a terminal of its own; vt.py, a small terminal
                                  they read back through; interrupts.py, SIGTERM and SIGHUP taken as a Ctrl-C in every
                                  pytest process) - and the wiki (test_docs.py); the 2.x playbooks' and roles' tests,
                                  which go with their files; pve_schema.py, which holds the client's requests to Proxmox
                                  VE 9.2's schema (§11.4); comments.json, the count of prose tools/comments holds each
                                  file of the package's to
  formal/                         TLA+ models, each step quoting the code it stands for, which tools/formal.py checks
                                  (§16.11): ControlUpdate.tla, the control VM's update against the jobs it runs
                                  (tests/unit/test_control_update_model.py holds its quotes to the code), and
                                  FleetOwnership.tla, who may change the fleet's machines through the hand-over, the
                                  take, the export, the retire, the take-over and the re-key
                                  (tests/unit/test_fleet_ownership_model.py; formal_kit.py reads both models' quotes)
  browser/                        the browser job (docs/development/testing.md): the controller's page in a real Chromium
                                  at a phone's, a tablet's and a computer's widths, served in-process by served.py:
                                  test_page_on_a_phone.py, every screen and behaviour, under rules.js below 768 px and
                                  shape.js from it, and test_push_on_a_phone.py, the worker's push; axe.min.js,
                                  axe-core vendored whole, its SHA-256 held by tests/unit/test_control_phone.py;
                                  verify_page.py, the verify-aw skill's page journeys over served.py, run on a lane,
                                  their evidence kept
  verify/                         the verify-aw skill's helpers (.claude/skills/verify-aw/SKILL.md): drive.py, run on a
                                  lane, aw's journeys through tools/aw against the fake PVE API with the kit's
                                  stand-ins first on PATH, its doctor, cleanup and evidence; fetch, run here, the
                                  evidence brought back from a lane and read for addresses before it is kept
  verify/features/                the skill's feature map: README.md, its index; init.md, deploy.md, status.md,
                                  destroy.md and page.md, one a feature, each its journey's steps and gotchas
  molecule/                       shared fakes (§11.4): fake_pve_api.py, the PVE API and its guest agent;
                                  fake_qm.sh, fake_virt_customize.sh and fake_virt_cat.sh, the template's tools; fake_pve_cli.py,
                                  the host's commands the access script runs; fake_github_api.py and
                                  fake_gh.sh; fake_claude.sh; fake_tailscale.sh and fake_tailscale_api.py;
                                  fake_downloads.py, a vendor's download server for the signed downloads' tests,
                                  over HTTP or, given a certificate, HTTPS.
                                  And the scenarios' shared task files: refused.yml runs a role where it must refuse and asserts why; and boot_wait.yml,
                                  the playbook every prepare.yml imports first, which waits for the containers' boot
molecule/
  system/                         the system play in a container, converged by its layer-1 child from
                                  converge.py, the scenario's driver, over the child's test-only connection; its
                                  side effect whether a configure leaves layer 1 out, by skip.py, then the keys the
                                  list does not name kept by a converge;
                                  last, an image's system layer and the generalise play by image_build.py
  marker/                         the new engine's adoption marker as root in a container: driver.py, the helper's
                                  marker verbs run there through docker exec, race.py, readers racing two writers,
                                  and swap_race.py, two roots racing on the compare-and-write and a killed write
  keeper/                         the add-on's keeper of Claude's sign-in in a transient unit, as root in a container
                                  that boots systemd: driver.py, the helper's signin verbs and keeper.py's writer run
                                  there through docker exec against the engine's stand-in claude
  account/                        the add-on's automation account aw-auto as root in a container that boots systemd,
                                  against a real sshd, sudo and userdel: driver.py, the helper's account verbs run
                                  there through docker exec and the container's own ssh, X73's five items
  job/                            the add-on's job unit in a container that boots systemd: driver.py, the card's units,
                                  two jobs started by service.py through the service's starter, work.py, each job's
                                  work there, one of them trying the other's folder
  controller/                     the add-on's controller role converged in a container that boots systemd: driver.py
                                  lays a release there and checks the accounts, folders, tree, units, sockets, sshd,
                                  the updater's key files and the kick live
  on/                             aw control --on run whole from a container standing in for the computer, at a
                                  pseudo-terminal: driver.py lays it, the controller's machine and three adopted
                                  machines in containers that boot systemd, the release's repository and the tailnet
                                  stood in, then checks M-4's and X72's cases (the second machine off, the third
                                  refusing the controller's login, the run again) and the controller's machine as the
                                  controller scenario checks its own
.config/molecule/config.yml       driver, shared provisioner settings, the dependency step off
.github/                          CI and the engine's tries, releases and the sections of their notes
                                  (release.yml), the labels pull requests get from their titles, the docs site, the
                                  composite setup action, Dependabot (dependabot.yml) and the CODEOWNERS that asks
                                  for its pull requests' review
```
