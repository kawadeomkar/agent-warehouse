# 6. Variable architecture

What a person sets is one typed table of settings, its values kept in three files of literals; what a VM is given is
made from those by the engine, and nothing between the two is templated. The mechanism, row by row, is
[§16.9](engine/9-fleet.md) (the table, the overrides and the options passed through) and
[§16.10](engine/10-guest.md) (the play's variables).

## 6.1 The settings: one table, three homes

`lib/claude_vm/fleet/registry.py` holds one typed row for every setting a person may write, written by hand as
literals: its name; its type (`bool`, `int`, `str`, `path`, `list[str]`, `dict`, `size` or `text`) and its choices; its
default, a literal, or one of the module's functions where it is worked out from something else
([§6.3](#63-values-the-engine-works-out)); its scope and its home; the group it is listed with, a role's, `common` or `connection`;
its description; whether its value may hold a secret; and whether an agent may ask to change it. Nothing generates the
table, and nothing is generated from it into a tracked file but the settings reference, which `just docs` writes
([Settings](../reference/settings.md)): `aw settings` reads it, and so does every workflow.

A row's **scope** is `global`, `host` or `machine`, and its **home** is the one file it is read from:

| Home | File | Holds |
|---|---|---|
| the fleet's | `fleet/settings.yml` in the fleet's folder | every row the fleet shares; one of scope `machine` under its map `machines`, by `<host>/<machine>`, never at its top level |
| a host's | `fleet/hosts/<name>/settings.yml` | a row each host sets for itself, which no other host reads |
| this computer's | `client.yml` | every row of home `client` (this computer's own: its editor, its sign-ins, its runs, its SSH), at its top level; one of scope `host` under its map `hosts`, by the host's name, never at its top level (`claude_ssh_host_domain`, `vm_ssh_route`, `ssh_identity_file`); `vm_ssh_options`, of scope `machine`, at its top level for every machine or under its map `machines`, by `<host>/<machine>`, for one, the map first |

So another computer that copies the fleet's folder takes the fleet's settings and the hosts', and reaches the VMs its
own way. `aw settings <name>` shows each row's home and scope. A fourth home, `run`, is no file: a value given with `--set` for one run alone, which a row that may hold a
secret never takes. A setting in a file that is not its home is refused by name, with its line and where it belongs.

A value is the run's where `--set` gives one, else its home file's, else the table's default:
`lib/claude_vm/fleet/overrides.py`'s `resolve` gives each with the layer that set it (`default`, `fleet`, `host`,
`client` or `run`), which `aw settings` shows. Each file is a YAML mapping of names to values and nothing else: no
expression, no anchor or alias, no key given twice, an integer read in decimal as typed text is, and each value held to
its row's type, choices and form in a file as when it is typed. `aw settings <name> --value <value>` writes one value
into its home's file, under that file's lock and only while the file is the one it read; `--reset` takes it out.

**The secrets are no settings.** They are named secrets in the fleet's vault, one file encrypted whole (`aw vault`),
handed to a run by name and struck from everything the run says ([§4.17](lifecycle.md#417-aw-vault-and-aw-settings-the-fleets-files)).

**A VM's own choices are its record's**, in its notes in Proxmox: its list of repositories, its size, whether its
Tailscale had a login ([§3](README.md#3-the-identity-model)). They are no setting, and no file of this computer holds
them.

**A role's option, passed through.** Every typed option of the roles that no row names may be set under the role's own
name, at the top of the fleet's `settings.yml` or with `--set`, held to its role's own `meta/argument_specs.yml` and
handed to the role variable of the same name unchanged (`lib/claude_vm/fleet/passthrough.py`): no row is made for it,
so the role's specification is the one source of its type, its choices and its description. An option a row's setting
reaches is set through that row alone; one that would hold a secret, one each machine or each run sets for itself, and
one that is the engine's (the host's connection, the ownership tags, a VM's own repositories) are refused by name, each
with why. `aw settings` lists each option beside its role's rows.

## 6.2 From a setting to a role's variable

Layer 1 hands the system play one variables file and an inventory of one host, and nothing else: no `group_vars`, no
`host_vars`, no variable of the play's templated from another. `lib/claude_vm/guest/wiring.py` is the one table of
where each variable of the play's roles comes from: for each role in the play's order, each variable of its argument
specification, with a source of one of four kinds, written by hand as plain data:

| Source | What it is | For example |
|---|---|---|
| `setting` | a row of the table, by its name | `common_user`, `vscode_server_user` and `dev_tools_user` are `vm_user`'s; `common_user_ssh_public_keys` is `vm_ssh_public_keys`'; `vscode_server_enabled` is `vscode_remote`'s |
| `chosen` | whether a row holds one value | `tailscale_wanted`, whether `vpn` is `tailscale` |
| `machine` | the name a person chose for the VM | `common_hostname` |
| `option` | a role's option passed through, handed only where the settings hold it | where none is set, the role's own default applies where the role runs |

So a person sets one setting, and it reaches every role that reads it. `wiring.role_variables(settings, target,
parts)` makes the play's variables for one VM and the parts asked for, and `lib/claude_vm/guest/system.py`'s
`variables` writes them into the run's own directory as JSON, every string marked unsafe, so that Ansible never
renders a template from a setting. It writes no name the play does not take, since an extra variable outranks the
play's own check, a register and a role's internals for every task; the file is passed as `-e @<file>`, never as
`key=value`.

The inventory names its one host by the VM's identity, never by the name a person chose, which is the variable
`aw_name`; its variables are the address, the account, `/usr/bin/python3` and `/usr/bin/sudo` by their paths, and the
connection as the SSH runner makes it. The play's first task holds every variable of the connection to what the engine
wrote, so that a file beside the play or an extra variable that would loosen the host key's check fails by name before
anything connects.

Layer 2 has no variables file: each step reads the settings it needs by name from the run's values, with the vault's
secrets the run hands it and what the run sets for itself (below).

## 6.3 Values the engine works out

A row's default that is worked out from something else is one of `registry.py`'s named functions (`COMPUTED`), whose
keyword-only parameters name what it reads, each another row or something given: the VM's name, this computer's home,
the fleet's key file. `vm_ssh_public_keys` defaults to this computer's `~/.ssh/id_ed25519.pub`, `vm_memory_min_mb` to
`vm_memory_mb`'s value, `tailscale_hostname` to a label made from the VM's name, and `vault_key_file` to the key file
of the fleet's home. A default made from the VM's name is each VM's own.

A run sets some values for itself, which no file holds and no person types: the VM's name, the line that names its host,
whether its record says its Tailscale joined, its own list of repositories, and whether a sign-in follows in the same
run. And the engine hands the play one variable itself, never through its variables file: `common_user_password`, the
vault's `vm_password`, given beside `ansible_become_password` by the run's own lookup where the run holds one, so that
no secret is ever in a file of the run ([§16.10](engine/10-guest.md), "The one secret that can reach a play").

## Until 3.0.0: the 2.x engine's files

The inventory's variables and `roles/proxmox_vm` are still in the tree, reached by nothing but their own tests, until
the changes before 3.0.0 remove them. These sections describe them, and go with them.

### `inventory/group_vars/all/`: the layers

```
role defaults/main.yml                    lowest — every variable has one
  └─ inventory/group_vars/all/defaults.yml    committed, shared, safe
       └─ inventory/group_vars/all/local.yml  git-ignored, your environment
            └─ inventory/group_vars/all/vault.yml  git-ignored, ansible-vault
                 └─ host_vars / play vars
                      └─ role vars/main.yml     internals; deliberately un-overridable
                           └─ -e extra vars      highest
```

This is Ansible's own precedence with the project's files placed in it. The files a user edits, and
the alphabetical load of `group_vars/all/` that ranks `defaults.yml` < `local.yml` < `vault.yml`, are
on the user-facing [Settings](../reference/settings.md#variable-layering) page.

### `inventory/group_vars/all/defaults.yml`: the wiring file

Roles are self-contained and prefix their variables (`common_user`, `dev_tools_node_major`) —
ansible-lint's `var-naming[no-role-prefix]` enforces this. `inventory/group_vars/all/defaults.yml`
wires project-level names onto role-level ones so a user sets one variable and it flows everywhere:

```yaml
vm_user: dev
common_user:            "{{ vm_user }}"
dev_tools_user:         "{{ vm_user }}"
claude_code_user:       "{{ vm_user }}"
github_projects_user:   "{{ vm_user }}"
proxmox_vm_user:        "{{ vm_user }}"
```

`proxmox_api_host` itself defaults to the `ansible_host` of the first host in the `proxmox` group,
so the address is written once, in `inventory/hosts.yml`.

The same file holds the few values the playbooks share, so that each is written once rather than
per playbook:

| Var | Used by |
|---|---|
| `proxmox_api_module_defaults` | the `module_defaults: {group/community.proxmox.proxmox: "{{ proxmox_api_module_defaults }}"}` of every localhost play that calls `community.proxmox` modules — a templated group entry, which ansible-core 2.21 accepts |
| `proxmox_api_url` | the `/cluster/resources` request in `playbooks/tasks/cluster_vms.yml`; brackets a bare IPv6 host, as proxmoxer does |
| `proxmox_nic` | discovery and `just status` directly, and the role through `proxmox_vm_nic` |
| `claude_vm_requested` | `discover.yml`, `ssh_config.yml` and `code.yml`, for what the names given (`vm_name`) select |
| `claude_vm_api_timeout` | the seconds each read in `tasks/cluster_vms.yml` and `tasks/vm_addresses.yml` waits for Proxmox: 30, uri's own, where `just status` has `status_api_timeout`, 10, so a report that cannot reach the API says so soon |
| `status_api_timeout` | `just status`: how long each of its reads of the API waits |
| `status_ssh_args` | `just status`'s SSH options for each VM, first on ssh's command line: `ansible.cfg`'s `ssh_args` with `StrictHostKeyChecking=yes` and `UpdateHostKeys=no`, so status adds and changes no host key |
| `status_read_upgrades`, `status_system_root` | `just status`'s probe: whether apt's simulation is run, and where the VM's files are read from - `/`, but for the tests' fixture trees |
| `vm_projects_dir` | where the code lives on a VM, read by `github_projects` (`github_projects_dir`), `claude_code` (`claude_code_remote_control_dir`) and the alias play; empty means `~/projects` of `vm_user`, resolved on the VM |
| `claude_ssh_config`, `claude_ssh_config_file`, `claude_ssh_user_config`, `claude_ssh_config_include`, `claude_ssh_host_domain`, `claude_ssh_identity_file`, `claude_ssh_forward_agent`, `claude_ssh_options` | `tasks/ssh_config.yml`, from every caller ([§4.8](lifecycle.md#48-the-ssh-aliases-and-the-known-hosts-file)) |

The role keeps its own `module_defaults`, built from the `proxmox_vm_api_*` wiring, since a role
cannot depend on a project's group vars.

A role default is repeated here only where a playbook reads it outside the role, which sees none of the
role's defaults: `proxmox_template_vmid`, `proxmox_template_name` and `proxmox_template_rebuild` in
`deploy.yml`, `init_check.yml` and `just status`, for one. Group vars outrank role defaults, so
`tests/unit/test_docs.py` holds each repeated literal equal to the role's.

`vm_ssh_public_keys` reads `~/.ssh/id_ed25519.pub` with `errors='ignore'`, so someone whose key is
RSA or ECDSA gets the role's actionable "set vm_ssh_public_keys" message rather than a bare
"could not locate file" from the lookup, which Jinja evaluates first.

### `roles/proxmox_vm/vars/main.yml`: computed internals

`roles/proxmox_vm/vars/main.yml` holds the role's computed internals - the VM's config, MAC, node, address and
tags as the lookup found them, whether it needs configuring, the identity its host key is forgotten under - most of
them reading registers set by tasks. Its [reference page](../reference/roles/proxmox_vm.md#internal-values)
lists each, generated from the file with the comment that says what it is for. They are **vars, not facts**, and
that is load-bearing:

> **Do not convert these to `set_fact`.** The role can run more than once for the same host in one
> play — the role scenario's `side_effect.yml` includes it back to back — and a `set_fact` survives a
> run that skips it, so a fact would hand VM #1's MAC to VM #2. A skipped *register* is overwritten
> with a skip result; a skipped `set_fact` is not. Lazy vars re-evaluate against whatever the
> registers hold right now. (`destroy.yml` used to be the reason, looping the role on localhost; it
> now runs it once per host, like `provision.yml`.)

`claude_vm_tagged` and `claude_vm_requested` in `inventory/group_vars/all/defaults.yml` follow the
same pattern: they read the `claude_vm_all` register that `playbooks/tasks/cluster_vms.yml` sets, so
any play using them must include that first, and is meant to fail loudly if it has not. They are
defined once so `discover.yml`, `just status` and `destroy.yml` cannot drift on what "ours" means or on
what the names given select.

The four facts that *are* facts — `proxmox_vm_exists` and `proxmox_vm_resolved_id`, set in
`main.yml`, and `proxmox_vm_stopped` and `proxmox_vm_address`, set in `present.yml` — are each set
unconditionally on every run, so none can carry an earlier VM's answer the way a skipped `set_fact`
would (`present.yml` re-sets the ID after a clone, the one time it changes). They must be facts
because `provision.yml`'s third play reads `proxmox_vm_address`, `proxmox_vm_stopped` and
`proxmox_vm_resolved_id` through `hostvars`, and role vars are not visible outside the role.
