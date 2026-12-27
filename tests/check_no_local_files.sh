#!/usr/bin/env bash
# Fail if any environment-specific or secret file is tracked by git.
#
# .gitignore stops the accident; this stops `git add -f`. The two must agree,
# so every pattern here has a counterpart in .gitignore. Reads paths on stdin
# when given --stdin, which is how tests/unit/test_tracked_files.py exercises
# it without touching the repository.
#
# The rules match at any depth. Ansible loads group_vars/ and host_vars/ beside
# every inventory source and beside every playbook - those in playbooks/ -
# and -i accepts a hosts file from anywhere. Anchoring
# the rules to inventory/ and the root to spare a Molecule fixture once let
# playbooks/group_vars/all/vault.yml and inventory/prod/hosts.yml through, so
# tracked fixtures are exempted by name in `allowed` instead.
set -euo pipefail

patterns=(
  # Real inventories: a hosts file wherever -i may point, and under inventory/,
  # which Ansible parses recursively, file by file, any hosts file or directory
  # (backups included), any .ini, and the community.proxmox plugin's
  # *proxmox.yml at any depth: inventory/prod/proxmox.yml is loaded like
  # inventory/prod/hosts.yml, and carries the Proxmox URL and usually the token.
  '(^|/)hosts\.(ya?ml|json|ini)$'
  '^inventory/(.+/)?hosts([./]|$)'
  '^inventory/(.+/)?[^/]+\.ini$'
  '^inventory/(.+/)?[^/]*proxmox\.ya?ml$'
  # Anything named local*, vault* or secret* in a group_vars tree, whatever its
  # extension: Ansible loads extensionless files there too, and a plaintext
  # vault.yml.bak leaks as surely as vault.yml. A leading dot too: just
  # settings' scratch file, an editor's swap file.
  '(^|/)group_vars/(.+/)?\.?(local|vault|secret)[^/]*(/|$)'
  # host_vars/ holds nothing but per-host data - the Proxmox host's address, or
  # overrides for one VM - and no host is ever committed to an inventory.
  '(^|/)host_vars/'
  # The names this project gives local and secret values, which vars_files,
  # include_vars and -e @file can load from anywhere. Exact names outside
  # group_vars/, because "local" also begins ordinary files such as locale.yml.
  '(^|/)(local|secrets?|vault[^/]*)\.(ya?ml|json)$'
  # The checkout's hosts but the first, one folder each (just host): a host's
  # address, its settings and its vault, and hosts/current. Whatever a folder
  # holds, and the folder of that name only at the top, where just looks for it.
  '^hosts/'
  # The new engine's home in a checkout (lib/claude_vm/fleet/paths.py): the
  # fleet's hosts, settings and encrypted secrets, the key that opens them, the
  # computer's own settings and the state of its runs, which name every machine
  # by address. At any depth, as .gitignore has it.
  '(^|/)\.aw/'
  # The new engine's key and its encrypted files, wherever a fleet's home lies:
  # the key that opens the vault, by its name, and any age file (vault.age).
  '(^|/)vault-key$'
  '\.age$'
  # The certificate just init trusts the Proxmox API's by, beside each host's
  # hosts.yml: it names the host and its address.
  '(^|/)proxmox-trust\.pem$'
  # The extract of Proxmox's API schema tests/unit/pve_schema.py makes: Proxmox's
  # own, never committed (§11.4).
  '^tests/unit/pve_schema\.json$'
  # Credentials.
  '(^|/)\.vault_pass'
  '(^|/)\.env'
  # Run logs: the justfile writes every Ansible run to .logs/, and Ansible's
  # output names the Proxmox host and every VM by address.
  '(^|/)\.logs/'
  '\.log$'
  # Claude Code sessions just destroy saved from a VM: transcripts hold
  # whatever their tools printed, secrets included.
  '(^|/)\.sessions/'
  # just status's report of a run, which names every VM by address.
  '(^|/)\.cache/status/'
  # The state a run drawn in parts keeps between its parts: its reports name every VM by address.
  '(^|/)\.cache/live/'
  # The run lock, a process of this machine's, and the MCP server's jobs: what each run printed names the VMs by
  # address.
  '(^|/)\.cache/run\.lock$'
  '(^|/)\.cache/mcp/'
  # A certificate just init checked a run against without keeping it: it names the Proxmox host's address.
  '(^|/)\.cache/init/'
  # A build VM's host key, by its address, while a golden template is built.
  '(^|/)\.cache/golden/'
  # Claude Code's files of one person's, at any depth: the local settings, which hold the rules a person approved, a
  # session's worktrees, each a checkout of its own, the scheduled tasks' lock (scheduled_tasks.lock) and whatever
  # else it writes there. The project's .claude/settings.json and its rules, .claude/rules/*.md, are exempted below.
  '(^|/)\.claude/'
  # Working documents beside the wiki: a plan, a review or a smoke runbook
  # names the Proxmox host and the VMs. The wiki itself is exempted below.
  '^docs/'
)

# Tracked files a rule above matches that hold no real values.
allowed=(
  # A committed template.
  '\.example$'
  # Molecule scenario fixtures. They point the scenario at its own container
  # and local fakes, and only Molecule loads them.
  '^molecule/[^/]+/host_vars/[^/]+\.ya?ml$'
  # A vars file that happens to be named proxmox.yml. Ansible skips group_vars/
  # when it walks an inventory directory, so the plugin never reads one from
  # there. Exactly that name: this list is applied before the rules above, so
  # a wider match here would also exempt a vault-proxmox.yml.
  '(^|/)group_vars/(.+/)?proxmox\.ya?ml$'
  # The wiki: its home page, its pages in the folders .gitignore re-includes,
  # and its stylesheet. Pages and stylesheets only, so a vault.yml dropped in a
  # wiki folder is still caught.
  '^docs/README\.md$'
  '^docs/(getting-started|guides|reference|architecture|development)/.+\.md$'
  '^docs/stylesheets/[^/]+\.css$'
  # Claude Code's files of the project's, at the checkout's top: its settings, and each area's rules (CLAUDE.md), a
  # file of their folder's own, never one of a folder in it, nor one whose name starts with a dot (.env.md, which the
  # secrets' rules above refuse); and each skill, its SKILL.md alone, in a folder of its own whose name starts with
  # no dot.
  '^\.claude/settings\.json$'
  '^\.claude/rules/[^./][^/]*\.md$'
  '^\.claude/skills/[^./][^/]*/SKILL\.md$'
)

# Folders of the rules above that no exemption reaches: a template's name (.example) is no reason to commit a file of
# the fleet's home, a run's log, another host's folder, a saved session or a cache of reads, which .gitignore ignores
# whole, at any depth it does; nor a template in host_vars/, where only a scenario's own YAML is taken back.
whole=(
  '(^|/)\.aw/'
  '(^|/)\.logs/'
  '^hosts/'
  '(^|/)\.sessions/'
  '(^|/)\.cache/(status|live|mcp|init|golden)/'
  '(^|/)host_vars/[^/]*\.example$'
)

pattern=$(IFS='|'; echo "${patterns[*]}")
exempt=$(IFS='|'; echo "${allowed[*]}")
folders=$(IFS='|'; echo "${whole[*]}")

if [ "${1:-}" = "--stdin" ]; then
  files=$(cat)
else
  files=$(git ls-files)
fi

# What a rule names, in the order given; less what an exemption takes back, of the paths in none of whole's folders.
named=$(printf '%s\n' "$files" | grep -E "$pattern" || true)
exempted=$(printf '%s\n' "$named" | grep -Ev "$folders" | grep -E "$exempt" || true)
leaked=$(printf '%s\n' "$named" | grep -vxF -e "$exempted" || true)

if [ -n "$leaked" ]; then
  printf '%s\n' "$leaked"
  echo "::error::These files hold environment-specific or secret data and must not be committed."
  exit 1
fi
