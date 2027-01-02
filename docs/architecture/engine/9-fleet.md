# 16.9 `fleet/` — the fleet's files, the settings, the secrets and the fleet's mark

`lib/claude_vm/fleet/` is where a fleet's files and its state go. `paths.py`, below, says where they are; the hosts as
folders, the typed table of settings and its overrides, the one encrypted file of secrets, the fleet's ID and mark, and
a host opened from them go here beside it. It imports `schema/`, `pve/` for the client a host is opened with, and
nothing of `engine/`, `cli/` or `control/`, and no pydantic.

**Where a fleet is: `paths.py`.** `home(program_root, environ)` works out the fleet's home for the program at
`program_root`, and returns it with the state folder and the key file derived from it. It is standard library only,
reads at most two `client.yml` files, and creates, writes and removes nothing: the code that writes makes folders at
`DIR_MODE` (0700) and files at `FILE_MODE` (0600). The home is the first of these.

| Program | Home | State folder | Key file |
|---|---|---|---|
| `AGENT_WAREHOUSE_HOME` set | that folder | `<home>/state/` (the installed program's own home: as below) | `<home>/vault-key` (the same) |
| A checkout (a `justfile` and a `.git`, a folder or a worktree's file) | `.aw/` at its top | `.aw/state/` | `.aw/vault-key` |
| An installed release (`release.json`, told before its `.git`, since a release is a clone of its tag) | `${XDG_CONFIG_HOME:-~/.config}/agent-warehouse/` | `${XDG_STATE_HOME:-~/.local/state}/agent-warehouse/` | `${XDG_DATA_HOME:-~/.local/share}/agent-warehouse/vault-key` |

A program that is neither is refused, and told to set `AGENT_WAREHOUSE_HOME`: a copy with no `.git` never drives the
installed program's fleet by default. A checkout drives a fleet of its own, so a new worktree has none and changes
nothing until `init` runs in it, which is the isolation the checkout guard keeps
([§15.3](../decisions.md#153-the-command-line-is-just-not-make)).

Under the home, `client.yml` is the computer's own settings and never travels, and `fleet/` is what a person copies to
a second computer: `hosts/<name>/`, `settings.yml`, `machines.yml`, `vault.age` and `fleet.json`. `OWN` names the four
names at the top, `client.yml`, `fleet`, `state` and `vault-key`, and `BENEATH_STATE` the names beneath the state
folder that `jobs_dir`, `locks_dir`, `logs_dir`, `status_cache` and `computer_file` return: `jobs`, `locks`, `logs`,
`status` and `computer`, this computer's own ID (`runs/computer.py`, 16.4's `claims.py`).
`control_dir()` is the one shared control directory of every SSH connection, Ansible's `~/.ansible/cp`, which `route.py`'s
hop and `aw status` use, and the same for every fleet on the computer.

**One way from one home to the other.** A line `fleet_home: <path>` in the default home's `client.yml` points a
checkout at the installed program's home, or the reverse. It is followed once: a `client.yml` there that points again
is refused, one that names its own folder is none, and under `AGENT_WAREHOUSE_HOME` no pointer is read. The returned
home names the `client.yml` it followed, so a changing run, a write of `settings`, `vault` or `host`, and `cancel` can
say which fleet it drives (16.3's dispatch), as each does under `AGENT_WAREHOUSE_HOME` too, where the variable names
another folder than the program's own home (`own`). The value is one absolute
path, plain or quoted, or `~/`; anything else YAML would read as more than a string is refused, and so is a form YAML
would read as a pointer that the line does not say: the value on a line after the key, and a flow mapping that names
it. `pointer_in` reads that line from a file's text, for `overrides.py`'s reader of `client.yml`, which is held to it.

**No link is a way to another home.** A `fleet_home` line is the one way from a checkout to another fleet, a setting
the checkout's folder records. So a place of a checkout's `.aw` that is, or goes through, a link is refused (`_apart`)
where it reaches the installed program's home, state folder or data folder or lies within one, by `inside` (the file
system's identity, never a path's text), or where any hop of its links passes another checkout's `.aw`. The places are
the `.aw` itself, the four names `OWN` gives at its top, the fleet's `hosts/` and each host's folder, and the names of
`BENEATH_STATE`. Each link's text is read in its turn, from the real folder it is in, as the kernel reads it, and as
many links are followed as Linux follows, 40: a walk cut there is refused, never ended unsaid. A hop is a checkout's
`.aw` by its identity, or by its name where it is not there yet, its parent a checkout of agent-warehouse (one that
holds `lib/claude_vm/`, as every tree of the project does, 2.x's among them), so the `.aw` of another project is
none; a checkout that cannot be told, for an error of the look, is taken for one. A sparse checkout without `lib/` is
not told. Where `.aw` is no link, a place whose real path stays within it reaches no other home, though `.aw` itself
lies in an installed folder. The check comes before any `client.yml` is read, and so before any verb reads a fleet's
file or makes a job or a lock; on the variable's road too, where `AGENT_WAREHOUSE_HOME` names a checkout's `.aw`, as
`aw mcp` registers it for every run of the agents' server, and on the pointer's, where `fleet_home` names one. A `.aw`
linked to the installed home would otherwise read its fleet, open its vault with its key and put a run's job and lock
in its state folder, with no word. The one sentence names the link and what it reaches, and the way out: take it out,
and write `fleet_home` in the checkout's `.aw/client.yml`, naming that home where it is one, quoted where its path
would not be read back whole. A `.aw` that is a link to a folder of no home is that checkout's own, as a folder there
is; and a place that is no link and goes through none is never refused, so where the installed program's home is a
link to a checkout's real `.aw`, the two programs drive one fleet, its state folder and key the installed program's,
as below. Below the places, the readers follow no link: `fleet.json` is opened never through one (`record.read`), as
the settings, a host's `host.yml` and the key are, a job's folder that is a link is refused by `jobs.find` and passed
over by `jobs.listed`, and a `vault.age` linked from another fleet opens with no key but that fleet's.

**The state and the key go with the home.** Whichever way the installed program's home is reached, by the variable or
by a pointer, and however its path is spelled, its state folder and its key file are the installed program's own: a
home is told to be that one by the file system's identity of both, never by their text (`inside`: each made a real
path as the kernel reads it, every link read and a `..` after a link its target's parent, never `..` taken out as text
first, then the deepest part of the one that exists found among the other's parts by
`os.path.samefile`, and the names below it, not made yet, compared as text), so a `~/.config` that is a link into a
dotfiles folder changes nothing, and neither does a home spelled in another case on a disk that ignores case, as
macOS's does by default. Two programs that drive one fleet share its jobs and its locks and
open its vault with one key, and two fleets share neither. The key file is never in `fleet/`, which a person copies
and may publish, nor in the state folder, which can be made again and which a cleanup may remove. In a checkout it is
at the top of `.aw/`, and for the installed program in the data folder, never in the config folder that people keep
in a public repository. Any other home keeps its key at its top, `<home>/vault-key`: a person who names a home
chooses where its key lives. A home inside the installed program's state folder is refused, naming
`AGENT_WAREHOUSE_HOME` (or the `fleet_home` that named it), since a cleanup may remove it. `another_home(path, home)`
says which of the installed program's config, state or data folders a path lies in, by `inside`, where that folder is
not the home's own: the deepest of those and the home's root, state folder and key's folder that holds the path
decides, the home's own on a tie, so a home that holds the installed folders (`HOME` itself) keeps its own state
folder and not theirs. A run's `LOG_DIR` there is refused (16.8). `holds(home, path)` says whether a path is the
fleet's own by its place, in the home or its state folder or the key file itself, and `lies_in(home, folder)` whether
one of those three lies in a folder, each by `inside`: `aw code`'s repository sync carries no file the first says is
the fleet's, never told by a name (16.4). What a person backs up is `fleet/` and, apart from it, the key.

**No cleanup reaches the key.** Only `paths.py` and `vaultkey.py` name the key file, `vault-key` (an option such as
`--vault-key-file` is not its name). Outside `fleet/` no module names `paths.KEY` or `paths.OWN`, no removal
(`unlink`, `remove`, `rmtree`, `rmdir`) reaches `key_file`, `KEY` or `OWN`, and a module reads `key_file` only where
the literal list `READ_THE_KEY` in `tests/unit/test_aw_fleet_paths.py` names it with its reason. The rest is held where
it can be: each change that removes files keeps the key byte for byte in its own test.

**The folder the roles share.** On a machine the product configured, the roles keep a sign-in's files in
`~/.config/agent-warehouse/`, the installed program's home by the same name. Their names are reserved in
`RESERVED_ON_A_MACHINE` (`claude-login.*`, `gh-login*`, `gh-device-login`, and the new engine's
`gh-device-flow`, `aw login`'s mark of a flow under way), which share nothing with `OWN`, and
`paths.py` never reads, writes or names one as its own. The code that runs on a machine names that folder as
`paths.ON_A_MACHINE`, or its literal, in `guest/` alone and always joined to one reserved name; nowhere else names the
fleet's folders but `paths.py`.

**Tests never reach the developer's.** An autouse fixture in `tests/unit/conftest.py`, `aw_home`, sets
`AGENT_WAREHOUSE_HOME` to a folder in each test's own directory, a directory of the session's own stands in before it
for a module's run, and `harness.PASSED_ON` passes it to every run. It is never session-scoped: a session-scoped
autouse fixture would join every test into one xdist group. The session reads the names `paths` owns in the
developer's fleet folders before the first test and after the last, from their metadata alone, and fails if one was
made, changed or removed. Those folders (`developers_folders`) are the installed program's three, the checkout's own
`.aw/` and, where the suite runs from a worktree, the main worktree's (git's common directory), and the
`AGENT_WAREHOUSE_HOME` the developer exported, read before the session replaces it. In a checkout's `.aw/` only
`client.yml`, `fleet/` and the key are watched (`CHECKOUT`), never `state/`: the developer's own `aw` run from that checkout writes
its jobs there while a suite runs, and state can be made again. No file there is opened, so no `fleet_home` is
followed. `tests/unit/test_aw_fleet_paths.py` holds the homes, the pointer, the key's place, the names,
the scans for who names the folders and the key, and the guard, a child `pytest` among its tests.

**The settings table: `registry.py`.** One typed row for every setting a person may write, written by hand as literals,
standard library only: `ROWS`, the 94 settings 2.x's `local.yml.example` documented that the engine keeps as settings
(not its five older names - the four 1.0 names of the editor's settings, and `tailscale_enabled`, the old form of
`vpn` - nor the API's port, the token's user and its ID, which are fields of each host's `host.yml`, nor whether the
API's certificate is checked, which it always is, nor an OAuth client's ID, the sealed store's); `ADDED`, counted apart, the settings the engine adds: the vault's key
file and command, `tls_ca_file`, `network_proxy`, `run_lock`, `run_forks`, `run_detached_limit`, `machine_claims`,
`agents_vm_cap`, `proxmox_audit_scope`, `vm_label`, `vm_first_boot_upgrade`, `destroy_confirm`,
`destroy_allow_unrecorded`, the GitHub App's opt-in, `github_app`, and its `github_app_api_url` ([§16.11](11-control.md)), and two for one run
alone; and `CONNECTION`, counted apart, this
computer's own SSH that 2.x's guides documented outside the example (`ssh_identity_file`, `ssh_executable`,
`vm_ssh_options`). A `Row` is the setting's name; its type (`TYPES`: `bool`, `int`, `str`, `path`, `list[str]`, `dict`,
`size`, `text`; a `text`, no row's but a role's option of several lines alone (`passthrough.py`'s `TEXT`, below), a
string that may hold line breaks; a `size`, `vm_disk_size`'s alone, a whole number with G or T after it, in either case, as `deploy --disk` takes
one, and kept with its unit capital; a `path`, of which there are seven, is a path on this computer, and `overrides.py`
reads one, typed or in a file, with `~` at its start the user's home, refuses one still relative, `~user` among them, by
the setting's name, and keeps `""` as unset, never the working folder) and choices, the argument spec's of the role
variable it feeds, or for one that feeds none its literal default's type (`path` for the three whose literal
is `""`) and the choices 2.x's checks held it to; its default, a literal, or
one of the module's named functions (`COMPUTED`) where it is worked out from something else, whose keyword-only
parameters name what it reads, each a row or one of `GIVEN`, the machine's name, this computer's user home and the key
file `paths.py` names; its scope (`SCOPES`: `global`, `host`, `machine`); its home (`HOMES`: the fleet's `settings.yml`,
which holds a row of scope `machine` in its map `machines`, a host's, `client.yml`, which holds a row of scope `host` in
its map `hosts` and one of scope `machine` in its map `machines`, or `run`, no file, a value given with `--set` for one
run alone); its group, the role `aw settings` lists it with, `common` for a setting that reaches no role's
variable; its description, 2.x's comment above it for 2.x's settings and written here for the added ones, which
names a verb alone and says nothing of an older version; `secret`, whether its value may hold a secret
(`claude_code_settings`, whose role marks it `no_log`); `agent`, whether an agent may ask to change it, the 36 the
agents' server allows; `values`, a `ValueRule` for what an agent may give a setting whose type lets more through
(`claude_code_version`: a channel or a release, never another spec for npm); and, where its readers need more than its
type, `form`, a `ValueRule` every value of a string must match (`vm_label` one Proxmox tag, which a `,` or a `;` would
make two, held equal to `pve/client.py`'s `TAG`; `github_username` a GitHub account's name, as `init --github-user`
takes one; `proxmox_pool` a pool's name as Proxmox makes one, or none, by `POOL_NAME`, the one rule of a pool's name,
which `engine/access.py` reads), or `least`, the least an integer may be (`run_forks` 1). `run_lock`'s choices are
`runs/locks.py`'s `POLICIES`, and `network_proxy` is held by `vendors/proxy.py`'s one check of it ([§16.7](7-vendors.md#167-vendors--one-https-transport-tailscales-calls-verified-downloads)). A row that
names a secret and that an agent may change, that has a rule for an agent's values and that no agent may change, or that
has a form or a least value its type has not, raises as it is made. A setting each host sets for itself, or that
the shared files may never supply, is each host's own, and so is `vm_searchdomain`, one network's as the nameservers
are; of them `claude_ssh_host_domain` and `vm_ssh_route`, how this computer finds and reaches a host's VMs, are this
computer's, in `client.yml`'s map `hosts`, so that another computer that copies the fleet's folder reaches them its own
way. A setting whose default is made from the machine's name is each machine's own. A list's default is a tuple and a
mapping's read-only, so no reader changes the table: `plain(default)` is the copy a reader hands on or prints, and a row
is compared by identity alone, so that one whose default is a mapping can be hashed. A description names no Ansible,
playbook, `local.yml` or `hosts.yml`, nor a vault variable: a name with `vault_` before it is a row's. `rows()`,
`row(name)` and `group(name)` read it. Nothing generates
it, and nothing is generated from it into a tracked file. `tests/unit/test_aw_fleet_registry.py` holds the table, with
the place of each setting in two literal sets (this computer's, by scope, and each host's, by home), every
other one the fleet's.

**The overrides: `overrides.py`.** What a person sets is kept in plain files of literals, written by hand or by the
engine, never sealed, each a YAML mapping of setting names to values and nothing else: no expression, no anchor, alias,
merge or key given twice, no line break inside a value but a `text`'s. Each row is read from the file of its home
alone: the fleet's `fleet/settings.yml` (a row of scope `machine` in its map `machines`, by `<host>/<machine>`, never at
its top level, which would give every machine one value; and a role's option for one machine `machines.yml` lists, in
that map by `machines/<machine>` (`ADOPTED`), which a run against that machine, `resolve(home, ADOPTED,
machine=...)`, reads before the top level's, and `listed_own` names, so that its profile leaves it to the person: card
J3, 16.10), each host's `fleet/hosts/<name>/settings.yml`, which no other
host reads, and this computer's `client.yml` (a row of scope `host` in its map `hosts`, by the host's name, never at its
top level; `vm_ssh_options` at its top level for every VM and in its map `machines` for one, which outranks it; a
machine `machines.yml` lists takes its own entry, `machines/<machine>`, alone, never the top level's, so that a jump
onto the VMs' network never reaches it: review 326). A
setting in a file that is not its home is refused by name, with its line and where it belongs; a row of home `run` is in no file.
`client.yml` also keeps `fleet_home`, read by YAML and held equal to what `paths.pointer_in` reads, so the file and the
fleet's home never read it apart, and `current_host`, a host's name, which `set_current` alone writes; every other write
keeps both as they are. `read(home, host)`
returns the three files of a host's run (`Layers`, each a `File` with its digest); `resolve(home, host, run)` every
row's `Value` with the layer that set it (`LAYERS`: `default`, `fleet`, `host`, `client`, `run`): the value given for
the run, else its home's file's, else the table's default, a default worked out from another row, the machine's name
(none with no machine named), this computer's home or the home's key file worked out there. `typed(row, text)` holds
typed text to its row's type, choices, form and least value, a path by the path rule and `network_proxy` by
`vendors/proxy.py`'s one check, which refuses a user and a password, refusing an expression and a control character in
the text and again in the value YAML's escapes make of it; a value in a file is held the same way, so
`vm_disk_size: 128g` in a file, `--set vm_disk_size=128g` and `128G` typed are one value. A `text` is never typed:
`typed`, `--set` and a value given for one run refuse it, naming the fleet's `settings.yml`, where a person writes it as
YAML's block (`name: |`, then its lines indented) and where it holds line breaks, no other control character and no
expression. `run_values(texts, secrets=...)` types the words of `--set`: a name that is no row's is refused unsaid, a row that may
hold a secret is never given for one run, and a value that holds one of the vault's secrets (every caller names them,
each a `Secret`, struck and never revealed) or a whole age key (`secrets.typed_in`, whatever the vault) is refused in the
text and in the value; the result is what a run records as
its inputs and `resolve`'s top layer. `set` and `unset` write one value into the file of its home, under its short lock,
only while the file's digest is the one its caller read (`expect`), whole and in UTF-8 whatever the locale's
encoding, read back as meant before `store.replace` puts it in place, a new file at `paths.FILE_MODE` in folders made
through `files.py` at `paths.DIR_MODE`, a link where one goes refused. A write lays the whole file out anew, so it keeps
no comment a person wrote in it (the owner's answer of 2026-11-22). A scratch file a write killed part way left beside
the file, which would travel with `fleet/`, is taken out by the next write of that file, under its lock, before it
reads (`files.sweep`), by the name `mkstemp` gives a scratch alone, so that a person's own `.settings.yml.<x>.tmp`
stays; a scratch stays until that file's next write. A file is opened once, with no link followed and no wait on a pipe, and read only where it is a
regular file: a link or a FIFO there is refused by its path. A file's integer is YAML 1.2's, its digits in decimal, as typed text's
is (`WHOLE`): `0777` in a file is 777, as typed, where YAML 1.1 reads 511, and `0x10`, `1_000` or `1:30` is text,
refused for a row of type `int` by its line; `set_current` writes
`client.yml`'s `current_host` the same way. `literals(path)` is the one reader of a file of literals the fleet keeps, a
host's `host.yml` too. Every refusal is a `Refused`, whose sentence never says a value back. Nothing else in `fleet/`
writes a file but `files.py`, for `fleet.json` and `vault.age`, and `hosts.py`'s `write`, a host's `host.yml` and
anchor. A machine's recorded choices,
the design's third layer, are in its record, which is not read here. `tests/unit/test_aw_fleet_overrides.py` holds it:
each layer over the one before, each home's file and none other, the path rule for each path row, the proxy's user and
password refused at every way in by one check, each refusal with the file unchanged, the compare-and-swap, `--set`'s
refusals with no value said, a size read alike, the reader of `client.yml` against `paths.py`'s own cases of
`fleet_home`, and a scan that only `set`, `unset` and `set_current` write, and `files.py`'s `write` and `hosts.py`'s
`write`.

**The role options passed through: `passthrough.py`.** Every typed option of the roles that no row names - neither a
row's name nor reached by a row's setting through the play's wiring (`guest/wiring.py`: `vm_cores` reaches `proxmox_vm_cores`) -
may be set under the role's own name, as the settings verb lets a person set it, held to its role's own
`meta/argument_specs.yml` and handed to the role variable of the same name unchanged: no row is made for it and no fate
entered by hand, so the spec is the one source of its type, choices and description. `options()` lists each, with its
role, the entry point that first lists it (main first), the spec's type, choices, list elements, `no_log` and
description, and `refused`: none for one passed through, else why it is no setting, as 2.x's settings tool refused
it, in the words a refusal says after its name. The vault's is one the spec marks `no_log` or that a name the vault
holds reaches, so no secret is ever passed through; each machine's own is one made from the machine's name; a run's own
is one a run sets for itself (`BY_A_RUN`); and `LEFT_OUT` names twenty-four with their reasons, each held elsewhere: the
host's connection, a field of each host's `host.yml` or the anchor beside it, and the certificate's switch the client
has not (the four options 2.x's connection settings fed, the address and the anchor's path); the client's own bound
on a call; the ownership tags, since a VM is the fleet's by its pool and its record; the two the run sets from `vpn` and
the one that names it in the VPN's messages; the template a run chooses and the golden's build VM a role sets for
itself; a folder of this computer's; each machine's own repositories and whether its Tailscale had a login, which its
record keeps; the three lines that name a machine's host and the two routes to it, the run's; and one a row of another
name stands for (`destroy_allow_unrecorded`); and an OAuth client's ID, a secret of the sealed store though its
spec marks it none. `options()` lists too each option a row's setting reaches, refused as set
through that row alone, with the row's name (`through`), and the one whose spec takes any value, which has no type: so a
role's every option is there for the settings verb to list beside its rows. `refusal(name)` says the same why by name,
`default(option)` gives the role's own default, which applies where an option is set nowhere, and `described()` each
role's short description. Of 2.x's 203 options, 71 are passed through.
The two whose value is several lines by what it is (`TEXT`: `proxmox_template_image_key`, an armored key, and
`claude_code_global_instructions`, a whole `CLAUDE.md`) are each read by a row of type `text`.
`overrides.py` takes the name of one passed through where it takes a row's, at home `fleet` and scope `global`: at the
top of the fleet's `settings.yml`, and with `--set`, by `passthrough.row(name)`, its spec's type with no default; a path
there is one on the machine the role runs on, held as one line of text and kept as typed, never made this computer's.
`resolve` returns, after the rows, each such option the fleet's file or the run sets, and none set nowhere, since the
role's own default applies where it runs; any other option of the roles is refused by its name and why, in a file and
for one run, never saying the value. `typed(option, text)` holds typed text to the spec as `overrides.typed` holds text
to a row. A kind of option no row's type holds (a list of anything but strings, choices of anything but a string) is
refused as the table is made, before it could be passed through. `tests/unit/test_aw_fleet_passthrough.py` holds it:
every option a row's, passed through or refused, none left out; each passed through carrying its spec; no secret passed
through, nor an option that `defaults.yml`, a role or a play sets for itself, by each road a scan reads: of every folder
under `roles/`, with an `argument_specs.yml` or none, its task files and handlers, `.yaml` too, and every file of its
`vars/` folder, and of every play, its tasks and keywords, that reads a `set_fact` by any of its names, given its names
directly (a templated name as every name it can make), through `action:` or `local_action:` (text split at its first
whitespace of any kind, or a mapping's `module` split the same way, beside the rest of the mapping and its own `args:`),
`args:` or a `module_defaults` (on the play, a role entry, a block or a task), a `register`, a `vars:`, a play's
`vars_files` and `vars_prompt`, and a role entry's parameters; and that finds no road whose names it cannot read - an
`include_vars`, a template in their place, a free-form name of no variable's shape - no `include_tasks`, `import_tasks`,
`import_playbook`, `include_role` or `import_role` of a file or a role it does not read (outside a role's `tasks/`,
`handlers/` or `vars/` and the plays, a hidden file or one of another suffix, a role outside `roles/`), no role's
`dependencies`, and no `module_defaults` group that holds a `set_fact` (a loop's variable, which outranks an extra
variable, is not read);
each refusal's reason; a value held to its spec typed and in a file; each `text` read back whole from the fleet's file,
the vendored key among them, a control character but the line's end and an expression refused by its line, and neither
typed. The comparison with 2.x's settings tool, run as a child over the inventory's example files, went with them in
K27.

**The hosts: `hosts.py`.** Each host is a folder of the fleet's files, `fleet/hosts/<name>/`, the first included, named
as any host is (`hosts/model.py`'s `name_refusal`): `host.yml`, its own fields, which travel with the folder;
`settings.yml`, its overrides; and, where it keeps one, `proxmox-trust.pem`, the anchor its API's certificate is
verified against. `host.yml`'s fields are `FIELDS`, each held to what it takes: `address`, one word that starts with a
letter or a digit; `api_port` (8006); the token's `token_user`, `user@realm`, and `token_id`, the three it must give;
`ssh_user` (`root`) and `ssh_port` (22), which root SSH and the hop use, and `jump`, the account the hop logs in as
where it is another; `trust_kind`, `node` or `ca`, beside the anchor and only there, with the `fingerprint` recorded for
it; and `made`, what this fleet made on the host, each by what it is, its ID and who made it (`engine` or
`administrator`), which a cleanup removes and nothing else. No field is one computer's: a key's path is the row
`ssh_identity_file` in `client.yml`'s map `hosts`, and a setting given in `host.yml` is refused, saying where it is
kept. `Layout(home)` is the fleet's layout, with every method and attribute the core
uses of one (`hosts/choose.py`'s `Layout` protocol names them), so `hosts/choose.py` and `hosts/model.py` read it as
they stand: `hosts_rel` is `fleet/hosts`; a `Host`'s
`local` is its resolved settings of scope `host`, from its own `settings.yml` and `client.yml`'s map for it over the
table's defaults, which `defaults()` gives; its `first` marks the fleet's one host. The current host is `client.yml`'s
`current_host`, this computer's own; with one host and none current a run reaches it, and with several and none current
a run that names none is refused, since which one is this computer's to choose. A VM named is reached on the host its
alias records, `# origin:` in the managed SSH config under this computer's home, with `claude_ssh_config` off
recording none. `reach(layout, request)` decides a run's host by `choose.choose`'s rules, then keeps the
refusals that still have a meaning: a host whose files cannot be used, and one whose `settings.yml` does not set each of
`FLEET_KINDS`' `always` (`hosts/kinds.py`'s second table: the node, the storage and the bridge, which `init` writes;
the template's ID has the table's default, and a host may set its own), taken all the same by a lenient request
(`settings`, `vault`) that may put it right; a setting the fleet's file may not supply is refused by the overrides'
reader there. It returns the host, its fields and anchor, and with several hosts the others' names and
addresses a run keeps apart from its machines. What a host's files say is that host's problem, said in its place, and a
run against another goes on. `make_current` writes `current_host` through `overrides.set_current`, held to a host of the
fleet that can be used; `init` writes it there too, for the host it sets up where none is current. `write(layout, name, expect, change=..., anchor=...)` is `host.yml`'s one writer, and the
anchor's: a compare-and-swap on the digest of what `Layout.state` read (the host's `host.yml` and its anchor, read under
the lock a write takes), under `host.yml`'s short lock, every field held to what the reader takes before
anything is written, then read back through `fields` and `anchor`; never through a link, its folders made and held
through `files.py`, which refuses a link where the fleet's, its hosts' or the host's folder goes. `change` edits any
field but `trust_kind` and `fingerprint`, which go with the anchor alone: an anchor's file is PEM certificates and
nothing else, at mode 0644. Its steps are planned in `_commit` and each is on disk before the next, in an order a run
stopped after any step leaves readable: a first anchor is staged beside the host (`.proxmox-trust.pem.new`), then
`host.yml` written, then the anchor put in place, so that where `host.yml` gives a kind and no anchor is in its place,
the staged one is it, and where it gives none, the staged one is no anchor; one taken out goes the other way; and one
put in the place of another leaves the old beside the new kind or the new beside the old, the fingerprint the new one
records written first and the one it drops last, each holding the host to no more than one of the two. The next write
puts right what a stopped one left. A `host.yml` that gives a kind beside no anchor and none staged, whose anchor a hand
took out, every reader refuses, naming `init` as the way back; `Layout.state` gives it as a host that keeps none, so
that a write that keeps an anchor, or none, mends it, and a write that leaves the anchor as it is is refused.
`tests/unit/test_aw_fleet_host_writer.py` holds it, a run stopped after each step of each kind of change among its
cases. A `Host`'s `local_file`, `vault_file`, `hosts_file` and `sources` name 2.x's
inventory and are read by no module of the new engine. `tests/unit/test_aw_fleet_hosts.py` holds it: 2.x's cases of
the layout and the choice on the new folders, each field's rule with no value said, the anchor beside its kind, the one
writer of the current host, the literal list of `host.yml`'s fields, and the scan for 2.x's files.

**The machines the owner lists: `machines.py`.** A machine that is no Proxmox VM (3.1's) is listed by hand in
`fleet/machines.yml`, a mapping from each machine's name to its `address`, its `user`, and where wanted its `port`,
its `repos` and `automation`, true or false (`AUTOMATION`, the account of the product's it opts the machine in to,
card L20d, [§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)); the product reads it and
never writes it but as a controller's copy, which its import and a computer's `machines.listed` write
([§16.11](11-control.md)), and `init` prints `EXAMPLE`, the block to copy. `load(home,
vms=...)` reads it with the overrides' one reader of literals (`overrides.literals`: no expression, anchor, alias or key
given twice), so it is a plain mapping before any field is held, and returns the machines in the file's order, none
where the file is not there. A machine's name is its SSH alias, which every connection of this computer's meets first,
so it is held tighter than a VM's: one VM's name (`schema/patterns.py`'s `vm_name`, with no comma) of at most 63
characters, a DNS label's limit, since the pattern has none; no underscore, as a VM's name has none, since the command
line reads each `_` in a name as `-` (`cli/habits.py`), so that one could never be named there (card J3, review 328);
no dot, since the file is no run's own choice of names and
a name with one could be a real host's (`github.com`), whose host name belongs in `address`; never a spelling ssh reads
as an address (`checks.ADDRESS_LIKE_RE`, which `checks.ssh_alias_refusal` holds an alias to); never `localhost` or a
host's name or address, the one list the opener holds a VM's name to too (`hosts.Layout.named_hosts`), nor the name of a
VM the caller lists, nor another machine's address, nor a second machine's in other letters' case: each compared in
lower case, as a machine's identity takes its name and ssh files the identity's key. A name YAML reads as a number, a boolean or a null is refused by its own
line. An address is one IPv4 address or one host name (`schema/patterns.py`'s `machine_address`, which the runner holds
a listed machine's address to too), never a spelling ssh would read as an address
(`checks.ADDRESS_LIKE_RE`), nor an IPv4 address no machine is reached at (all zeros, multicast, or reserved, the
broadcast address among them; loopback is kept, for a tunnel); a user is an account alone (`hosts.ACCOUNT`); a port is 1
to 65535; `automation` a boolean and nothing YAML could read otherwise (a string `'true'` or a 1 is refused); each repository is held to `--repos`' pattern. A key file is one computer's and is refused here by name, for
`client.yml`; any other key is refused. Every refusal names the file and the line (where the fleet's hosts cannot be
read, the file, and the hosts' own sentence), and never says a field's value back. The file names addresses, so in a
checkout's `.aw/` it is refused by the tracked-file guard with the rest of the fleet's folder.
`tests/unit/test_aw_machines_file.py` holds it, and that no module but the reader names the file, by a path or by its
`FILE`, and that the reader imports and calls no writer.

**The fleet's folders: `files.py`.** Every folder of the fleet's and of its state is made by `folder(path)`: where it is
missing, it and each missing folder above it at 0700, from the top down, the mode set and never left to the umask;
where it is there, it must be a folder itself, never a link to one (`Unsafe`, said with what to do), its path read as
the kernel reads it (`L/../logs`, `L` a link, is the folder beside `L`'s target), made whole from the working folder
only where it is relative (so a run whose working folder was removed still makes a whole one), and it keeps its mode, since the data folder already holds `tools/env-run`'s `checkouts/` at the umask's mode. A folder above the one
asked for that is there is the person's and taken as it is, a link among them (a `~/.config` kept in a dotfiles folder,
macOS's `/var`). `write(path, text)` writes a file whole through `store.replace`, its folder made by `folder`, a new
file at 0600, one that is there keeping its mode, and through a link the file it names replaced: a file is one a person
may keep elsewhere on purpose, a folder everything beneath it. `sweep(path)` takes out the scratch files
`store.replace` left beside a file where a write was killed between its scratch file and its rename, its caller holding
the path's short lock (`runs/locks.py`'s `short`, 16.8). `fleet.json`, `vault.age` (`sealed.py`), the overrides'
folders (`overrides.py`), a host's folders (`hosts.py`'s `write`), the jobs folder (`runs/job.py`) and the locks
folder (`runs/locks.py`) are made through it, and nothing else of `fleet/` or `runs/` makes a folder but a job's own,
inside the jobs folder, and a run's short-lived directory (16.8).

**The fleet's ID and its record: `record.py`.** `fleet/fleet.json` is the computer's own record of a fleet:
`FleetRecord(format, fleet, stores)`, the format of the file itself, the fleet's ID and the format number of every
store (`STORES`: the vault, the settings, the hosts, and the jobs, whose `job.json` carries no number of its own).
`new_id()` makes a fleet's ID, a random UUID in its lowercase canonical form, held to `fleet_id` (16.2), the one
pattern the pool's mark and an adopted machine's marker share, and `first(fleet)` is the record a new fleet starts
with, at this program's formats (`KNOWN`). Below the add-on's format, `CONTROLLED` (2), the record names no
controller: the pool's mark says that, and only `mode.py`'s copy puts the mark into a record. From it, its `controller`
names the fleet's controller, `none` or an ID (card J6a), and `handing_over` a hand-over to a controller under way
(`HandingOver`, card J15): the controller's ID and the machines still to hand over, each once in any case, by a name
`machines.py`'s `name_refusal` takes. The record holds its shape: a record that names a controller keeps a hand-over
only to it and with a machine still to hand over, and below `CONTROLLED` none. Nothing of the base writes
`handing_over`: the add-on's hand-over (card L20b, [§16.11](11-control.md)) writes it from the yes, with every machine to
hand over, takes a machine off the list once its marker names the controller or its owner said no, and names the
controller in the record last, keeping the machines still to hand over, through `mode.py`'s copy of the pool's mark,
which keeps it, or drops a list left empty where nothing named the controller; so the field is absent on a computer
that is not handing over, and a hand-over is finished when the record names the controller with no list, never when a
loop ends (N-23 section 13, point 14).

Its `controllers` (`Controller`, card J13a) are each controller the record has named, once by its ID, with the public
key of the key line L20b's hand-over writes for it (its type and base64 alone) and its state, `active` or `retired`, kept after a
retire so that a later typed name or `release` still removes its lines; the add-on's `control` and `control --retire`
write it, never anything read from a machine; `release` takes their lines out (16.4), and status names no line of an
active one's (16.10). Each keeps its probe key's public key too where the hand-over knew it (`reader`, card L84: the
store step's answer, kept in the bootstrap's record as `probe_key`), written only where given, by which status passes
over the read job's line of the record's controller or an active one (16.10); a record written before keeps none, and
status names that line until a hand-over writes it.

Its `retiring` (`Retiring`, card J16) is a retire under way: the retired controller, which `controllers` keeps as
`retired` with its key line, so that the lines to take out are the record's own and nothing of a machine's is written
into it (N-23 section 13, condition 2), and the machines still to finish, each once in any case (and so compared), at
least one, held by `machines.finishing`: a listed machine's name, or in a fleet with a pool a VM's (any name of
`vm_name`'s pattern but a comma), whose keys the add-on's retire (card L25) has still to put back, so that a mixed fleet
has one list; the base decides only for a listed machine, which never carries a VM's name. The record holds its shape: a
retire names a controller the record keeps as retired, neither its own controller nor the one a hand-over goes to, no
key stands under a retired controller and an active one, and below `CONTROLLED` none. Nothing of the base writes it: the
add-on's `control --retire` (cards L25 and L26) will write it first, with the controller held and its secrets in hand,
before any machine (point 17), and take a machine off the list once its marker and its files read back without the
controller (`Retiring.finished`, the field gone with the last), so a retire is done when the list is empty, never
when a loop ends; a typed name that finishes a machine (16.4) takes the controller's lines out but writes no record,
since no code path from a marker's read reaches a write of `fleet.json` (J6's scan), and the retire run again reads it
back and takes it off.
An export carries the record whole with `fleet.json`. `raised` keeps every field; this program writes
`FORMAT` 2 (`CONTROLLED`, card L18j), so a record it reads at format 1 is raised once, and a release before it refuses
the record by name, as any newer one.
`read(where)` returns the record of the fleet at a home, or none before `init`;
anything there that is no record is `Unreadable`, said by its path and what is wrong, never by what it holds, and a
`fleet.json` in a format newer than this program reads is `Newer`, refused by name. `refuse_newer(record, known)` is
the sentence an older program says for each store a caller reads whose number is above what it reads, naming the
store; a store a later release adds is read and kept, and this program reads nothing of it. `write(where, record)`
reads what is there under `fleet.json`'s short lock first: it never writes over another fleet's record, since a fleet's ID
never changes, over one it cannot read or a newer one, or a record that would lower or drop a store's number, since no
program undoes the format a newer one wrote; so of two writers neither undoes the other.

**Who holds a fleet's record, and who raises it.** The dispatch does both, for every verb but `help`, which reads the
table alone, and `--version`, which `main` answers before any verb (16.3), once the home is worked out and before a
handler reads a fleet's file or makes a job or a lock. It reads `fleet.json` where there is one and refuses with
`refuse_newer(record, KNOWN)`'s one sentence where any store is above what this program reads, and with `read`'s where
the record cannot be read, a file this user may not read among them, which says the way back, the record restored from
the person's copy of the fleet's folder; so an older program, a kept older release run by its path among them, starts no
verb against a newer one's stores, the settings, the hosts, a run's job and the fleet's lock as much as the vault. Then,
where no store is above, it raises a lower record to this program's numbers, `raised(where)`: `KNOWN` written over every
lower store and `FORMAT` over the file's own, read again under `fleet.json`'s short lock, a store a later release adds
kept. So a newer program's first run against a fleet, a read among them, raises its record, and from then every older
form is refused for the whole fleet in one sentence: no store is ever raised by its writer alone, and a fleet an older
release made is held from the newer's first run. The raise converts nothing: the record's number is the most a store
may be in, and a newer program reads every older format, so a vault an older release wrote keeps its own number,
below the record's, and is read as it is until its next write puts it at the record's (the vault, below). A raise that cannot be written (a fleet's folder, or the state folder's
`locks/`, this user cannot write) refuses the verb, a read among them, in one sentence naming `fleet.json`, why, and the
folder that failed, or else the release that wrote the record; it never goes on without the raise, since what it wrote
would sit under the older numbers, which an older program reads as its own. A run already under way when a newer program
raises the record ends as it started, but for the settings and the hosts: each of their writers (`overrides.py`'s
`_write`, `hosts.py`'s `write`, the host's removal) reads the record again under its own short lock (`held`), and once
before it makes a folder, and refuses in the one sentence where the store it writes is above what it reads, so a file
the newer program wrote in its own format is never written whole by an older one, nor a host's folder made in it. The
raise takes `fleet.json`'s lock, not theirs: the look leaves the moment between itself and the write. A run's own job,
the jobs store, is written by that run alone, so it ends as it began. `install` alone neither checks nor raises: it is
the way to the newer program, and back from a bad upgrade, so `aw install --rollback` works as the first command after
one; going back (`--rollback`, `--version` to an older release) is refused only by `_Steps.formats` against the record
as it stands (16.3), never by a raise the going back itself made, and where the jobs store is in another format than it
writes, lower or higher, it holds the fleet's lock and writes no job of its own (16.3), so no job of one format is kept
under another's number. A run the dispatch refuses raises nothing, and a computer with no `fleet.json` gets none (`init`
writes the first, `first(fleet)`). The vault's own check (`sealed.py`'s `_number`) and the list of jobs'
(`runs/listing.py`) stay, for a caller outside the dispatch, and `vault --rotate` reads each other fleet's record before
that fleet's settings, refusing, naming that home, which of them is newer, its settings or `fleet.json` itself, and the
way out below (`vaultkey.py`'s `_theirs`). The refusal says the way out of the program that runs (`paths.kind`): in a
checkout, pull it (`git pull`) to the commit that wrote the store, or a later one; in the installed program, `aw
install` for the newest release, or `aw install --version <version>` for the one that wrote it; else the release that
wrote it. `tests/unit/test_aw_record_held.py` holds it.

**The pool's mark: `mark.py`.** The pool's comment carries one mark, `agent-warehouse fleet=<id> controller=none`: the
fleet's ID and whether the fleet has a control VM, `none` or its ID. It names the fleet and its mode, never a computer,
so a second computer that holds the fleet's folder is not refused; only an administrator of the host writes the comment,
and the caller reads it with one call of the Proxmox client. `parse(comment)` finds it wherever it stands, its three
words joined by one space with white space or the comment's ends around it, so a note of the person's own beside it,
on its line or another, changes nothing; a comment that begins a mark that does not read as one (an ID outside the
pattern, a field missing or out of place, a line broken inside it), or begins one twice, is `Unreadable`, never a pool
with no mark, and no sentence says a byte of the comment but an ID that matched its pattern. `render(mark, comment)`
puts the mark at the comment's end, after one space where it does not end in white space, since Proxmox's page edits
a pool's comment on one line, and keeps the rest byte for byte; it writes `controller=none` alone, and never over
another mark or one it cannot read. `named(mark, comment)` is the add-on's one other writer, `control`'s last step
([§16.11](11-control.md), card L18j): this fleet's mark of none, or of that control VM already, named the control VM in
place, the rest byte for byte, and refused over no mark, another fleet's, another control VM's or one it cannot read;
`unnamed(mark, comment)` its reverse, `control --retire`'s step 7 (card L25): the mark naming the retired control VM
rewritten to none in place, as it is where it says none, refused alike.
`may_change(mark, record)` is the rule a changing run reads before its first
change: nothing where the mark is the fleet's that `fleet.json` names, with no control VM; else one sentence, for a pool
with no mark, a mark of another fleet (naming both IDs), or a mark that names any control VM: "this fleet has a control
VM: change it there, or retire it", which the base never writes and always refuses; where the record hands the fleet
over to that control VM and names none yet (`FINISHING`, a hand-over stopped between the mark and the record), the
sentence says that `aw control` run again at this computer finishes it ([§16.11](11-control.md)); where the record's
retire retires that control VM, or it keeps it as retired, and the record names none (`retires`; `RETIRING`, a retire
stopped between the record and the mark), that `aw control --retire` run again does.
`tests/unit/test_aw_fleet_mark.py` holds the three modules, with a scan that nothing else of `fleet/` or `runs/` makes
a folder, and that each imports the standard library alone.

**The fleet's mode in the record: `mode.py`** (card J18, the add-on's base side). In a fleet with a Proxmox host and
adopted machines, a run on a machine makes no Proxmox call and goes by `fleet.json` alone, while a VM's run goes by the
pool's comment through `may_change`; so the record keeps a copy of the mark's controller, written by exactly the
commands that change the fleet's mode or bring a record in, and never by a read. `copy_mark(record, mark)` is the record
with the mark's controller: the record itself where it names it already, at `CONTROLLED` where the mark names a control
VM, its hand-over under way kept (card J15; none once the mark names that control VM with no machine left to hand over),
and refused, nothing written, where the mark is another fleet's (naming both IDs), where it names none over a record
that names a control VM (`NAMED`, review 605's H1), where it names another control VM than the hand-over's (naming
both), and where the copy's format is above `record.FORMAT`, the one this program writes
(none since card L18j raised it to `CONTROLLED`). Its callers hold the fleet's lock (or a staging folder of their own), read the mark and
write `fleet.json` through `record.write`, only where the copy changes
it (`engine/init.py`'s `mark_copied`). On base-next they are two: every init whose host step read the mark (with the
token given) or wrote or found it (the access script), a later run and a further host's included, the copy its write's
last step; and `init --import`, each host's mark, read and held to the export's fleet, copied into the staged
`fleet.json` before the folder is renamed into place, a refused copy leaving the home as it was. The add-on's commands
that change the mode call `mark_copied` too, each as its own card says. `behind(record, mark)` is the one line of a
fixed list (`BEHIND`) where the mark is this fleet's and names another controller than the record: both, with only IDs
their pattern held, and, in words and no command line, the add-on's ways to bring the record up: the adding or change
of the control VM made again where it stopped, or a current export brought in over the record by the add-on's import.
A mark of none over a record that names a control VM is no stop of this computer's: the hand-over names the mark
before the record, and a retire (card L25, its step 7) writes the record, `controller: none` with `retiring` and the
controller kept as `retired`, before the mark, so the mark's same words are told apart by that order, and the line
says the import alone, for a retire made at another computer. It names no `aw` command, since every one base-next has refuses that state: `init --import` refuses a home that
holds the fleet, and a fleet whose mark names a control VM into any home. `status` (`cli/status_pool.py`, beside the
mark's refusal, in one item, and nothing where this computer has no record) and `init --check`
(`engine/init_checks.py`'s pool check) read the comment, say that line, and write nothing. A record retiring a
control VM (card L25), or keeping the mark's as retired, takes no copy of a mark naming one (`RETIRING`, naming both and
the retire run again: review 537's M1), `behind` reads the retired one's mark as behind the record, and `left` is the
line `status` says of a retire with machines still to finish, naming each, or those of one host's pool. It is pure, the standard
library with `mark.py` and `record.py`, and not under `engine/`, so that status calls it inside G15's import boundary.
In the base no command writes a mark that names a control VM, so every copy there is equal and the line is said only of
a comment changed by hand; the add-on's `control` writes one at its last step. `tests/unit/test_aw_mixed_mark.py` holds it,
and that no read of the comment writes the record and each command that changes the mode calls `mark_copied`; ruff's
banned names (`pyproject.toml`) refuse `copy_mark` and `mark_copied` on any line but their owners' marked ones.

**The vault: `secrets.py` and `sealed.py`.** The fleet's secrets and its machines' SSH host keys are one file,
`fleet/vault.age`: one JSON document,
`{"format": 2, "secrets": {"<entry>": "<value>"}, "host_keys": {"<identity>": ["<type> <base64>"]}}`, encrypted whole
with age, armored, to the X25519 recipient of one
random key, through `pyrage`, which only the functions that need it import, by `sealed.age` (its compiled module
declares no types: `age` gives it as `Age`, what of it the vault calls). A read decrypts the whole file and returns
the map, each value a `Secret`, and a write encrypts the whole map again, so no value can be read or swapped inside the
file without the key, or its public half; what that gives up, reading one secret without opening the others, a run that
holds the key for its whole life never needs. The key is handed in, a `Secret` that holds an age identity: `sealed.py`
never looks for it. age seals to the key's public half and says nothing of who sealed, so one who held that half and
could write `fleet/` could seal a vault of their own that opens with the key - a Tailscale auth key of theirs, which
every new VM would join with. The vault is left so, since one who can write `fleet/` can already change the fleet's
settings and its host's address, and the public half is never kept: `_seal` alone makes it, to hand it to age in the
one call that seals, and no module writes or prints it.
The names are a closed list, `secrets.ROWS`, each a `Row(name, scope, kind, description)`: each host's `token`, the
secret of the engine's one token there; `vm_password`, the VMs' user's, the console's at a create and sudo's where it
asks; `anthropic_api_key`; and the optional `github_token`,
`tailscale_auth_key`, and the credential that deletes a VM's device at a destroy, `tailscale_api_token` or an OAuth
client's `tailscale_oauth_client_id` and `tailscale_oauth_client_secret`. No name is a setting's, and each is a secret
the program is built to read: a name comes into the list with what reads it. A secret of the fleet's is kept under its
name and a host's own as `<name>@<host>` (`entry` makes the key, `parsed`
reads one back); a name outside the list is refused, by its name only where it has a name's shape, and no refusal says
a value. Each value is held to its row's kind (`KINDS`): a token's secret a UUID as Proxmox prints one, a password one
line with no control character, a vendor's token one word, and Tailscale's auth key as `init` holds one, never
an API token. `fleet.json`'s number for the vault is the one
`record.refuse_newer` reads, before anything is decrypted, and the most the vault may be in: the vault's own `format`
at or below it is read, as after a newer program raised the record over a vault an older one wrote, and one above it
is refused by name (`Newer`), with the way out of the program that runs (`record.way_out`, above), so no program
reads or writes a vault above its record, as a copied or restored file can be. Format 2 added `host_keys`, each
machine's SSH
host keys under its identity (16.6), which are no secret: a vault in format 1 is read as holding none, `read` and the
caller's map of secrets never hold them, and every write of the secrets, a rotation's among them, carries them on.
Format 3 added a listed machine's, under `agent-warehouse-machine-<name>` (card J8): a vault below it holding one is no
vault, `keep_host_keys` refuses one into it, and a program that reads format 2 at most refuses a fleet whose record
numbers the vault 3 by name, never as a damaged vault. `keep_host_keys` adds a machine's where the vault holds none
under that identity; `replace_host_keys` puts a listed machine's new key in place of the one held, on a person's yes to
both (16.4), only where the vault holds the old key or none, and never a VM's; nothing removes one.
`create` writes an empty vault beside the fleet's record, once; `write` replaces the
map, only while the vault still holds `expect`, the map its caller read, compared under the lock, so a caller that read
before another's put is refused (`Changed`) and the put kept, as the overrides' writer is; `put` and `remove` change one
entry of the map they read under the lock. Each holds `fleet.json`'s short lock, the one its writer holds, across reading `fleet.json`, opening the vault with the key and replacing it through `files.write`, and
writes it at `fleet.json`'s number, so the two numbers are read and written under one lock and the first write after
a raise lifts the file to the record's number; a key that no longer opens
the vault reads nothing and writes nothing, two writers lose neither change, and a writer killed part way leaves the old
file, and its scratch file beside it, `.vault.age.<random>.tmp`, which the next write takes out under the lock
(`files.sweep`), since it is a whole vault sealed to the key of its day. `reseal(where, key, new_key, then=...)` opens
the vault with `key` under the lock, seals the whole map to `new_key` in its place through `_seal`, and calls `then`
under the same lock: a rotation's rename of its key (below). `held(where)` is the lock alone, for a reader that waits a
write out. The plaintext is never on disk, and `_plain` and `_identity` alone read a `Secret`'s value there (`REVEALS`).
`tests/unit/test_aw_fleet_sealed.py` holds it, with every file under a case's own directory read for every fake secret,
key and public half after the case, and a scan of every module of `lib/claude_vm/` and every program of `tools/` that
holds the public half to that one call.

**The vault's key: `vaultkey.py`.** The key is a random age key, one line in a file that holds it and nothing else, by
default `paths.key_file`: at the top of a checkout's `.aw/` or of a named home, or in the data folder for the installed
program. `make_key(path)` makes one with `pyrage` and writes it `O_EXCL`, never through a link, at 0600 whatever the
umask, its folder made at 0700 through `files.folder` where it is missing, and only where nothing is there: a key is
never written over, and only a rotation (`rotate`, and `open`'s finish of one cut short, below) replaces one. A run finds it in one order, from the values its
caller resolved (`vault_key_file` and `vault_key_command`, read out of the values by `overrides.vault_key` alone, which
refuses a value of another type than its row's: `tests/unit/test_aw_fleet_overrides.py` scans the new engine for any
other read), so the module reads no file of settings: first
`AGENT_WAREHOUSE_VAULT_KEY_FILE`, the one override, for a script and the agents' server, the path of a file read and
never run, even where its mode lets it run, and never waited on (a pipe or a folder there is no file); then
`vault_key_command`, a command of the person's whose output is the key (below); then the file `vault_key_file` names,
`""` the default. `ANSIBLE_VAULT_PASSWORD_FILE` is
never read and is no refusal. Whichever place it is, a key file whose mode gives the group or others any right to it,
to read, write or run (ssh's own 077), is refused before anything of it is read, as `ssh` refuses such a private key,
in one sentence that names its mode and says `chmod 600 <file>` (`Failed`): the key opens every secret of the fleet,
so it is taken only from a file this account alone can read, and one who could write it could put a key of theirs in
its place. `make_key` makes its file so; a key kept on a volume that shows every file as open to all cannot be used
from there. `source` returns the first place that exists; `open` returns the key once the fleet's
vault opens with it (with no vault yet, once the key file holds an age key: a new fleet's vault is sealed to its own key
file's key, so there the variable's file and a command are refused, nothing read or run, `NoVaultYet`), or one
sentence: nothing here opens the vault, with what would, by `vault_key_file` and never the variable - `init` where
there is no vault, the key copied from the computer that made the fleet, or its file named in `vault_key_file`, where
there is one (`NoKey`); the place failed, in the system's words made one line, or is a file open to others (`Failed`);
or the place answered with what does not open this vault: no age key, or another fleet's key or a vault changed since,
which age does not tell apart (`WrongKey`, from `sealed.py`'s `NotOpened`). A place that exists and fails is a
refusal, and nothing after it is tried. A key file named in the fleet's folder, the state folder or the installed
program's config folder is refused by name (`Misplaced`), by `paths.inside`, and a value that is no path is never
said, since a key pasted there would be on the screen. **A process that holds the key dumps no core**: before the key
is looked for (`open`'s first step, whatever the place, so a new fleet with no key file yet too) or a key made
(`make_key`), and at the start of `init`'s handler, before it takes the token's secret, `undumpable` sets the
process's core limit to none, soft and hard (`RLIMIT_CORE`), which its children inherit, the person's editor among them, and on Linux takes away its dumpable
flag (`PR_SET_DUMPABLE` through `ctypes`), since a `core_pattern` piped to a program (apport, systemd-coredump) is handed
the core whatever the limit; where either cannot be set, nothing is looked for, read or made (`Failed`), and `init`
is refused in that sentence. A process the flag is off
in keeps its `/proc/<pid>` entries to root: another process of the person's cannot read its `environ`, `fd`, `cwd` or
memory, nor trace it, while its `stat`, `status` and `cmdline` stay readable, so `ps` and the run's own reading of the
process table (`proc.end_under`, `desktop.py`'s start) are unchanged, and a child gets the flag back at its `exec`, so
a test's reading of a run's children is too; the flag stays off for the rest of the process. A test's own process
never runs it: the kit stands in for it there and records each call (`aw_kit`'s `engine_guard`), so that the limit a
core test's child starts with is the machine's, not one an earlier test left
([§11.1](../testing.md#111-unit--just-test-unit)).
Every refusal is a `sealed.Refused`, so a caller catches the
vault's and the key's as one, and exits 1, or 3 from `status`; only a command reads the terminal (below), so a run with
nobody there opens the vault from a file as one at a terminal does.

**The key from a command.** `vault_key_command` is a list of words, never a shell line, run as an argument list, so
that a keychain's reader (`security find-generic-password -w`, `secret-tool lookup`), a password manager's or one that
asks at each run is the person's to name; the program adds no keyring package and only reads what the command prints.
At the run's terminal (`runs/ask.py`'s `terminal`: standard input a terminal whose foreground this process is) it runs
with that terminal as its standard input and its standard error left to it, in a process group of its own made the
terminal's foreground while it runs (`tcsetpgrp`, `SIGTTOU` blocked in the calling thread meanwhile, which a run's
thread may be), so that its question is seen and a Ctrl-C there is its alone; the terminal's settings are read before
it starts, and they and the foreground are given back after, however it ended (`runs/attached.py`'s `lent`), what
was typed at its question and not read thrown away (`TCIFLUSH`), so that none of it reaches the shell's line or its
history, by the run's own end where a run ends before the opening thread gives them back (its settings then put back,
what is unread discarded, as a stopped run's are). In a run the live view steps aside for
its whole length, as for a question of `runs/ask.py`: the verb hands `fleet.open_for_run` its view's `aside`, and
`init` its own (`Live.of`), which `open` calls around the command at a terminal, so that no frame is drawn over its
question and the echo is the terminal's own; `init` hands the key it opened to its checks, so the command runs once a
run. `aw mcp`'s check of a run the agents' server starts opens the vault with no terminal (`open`'s `terminal`), as
the server's runs will, never at the terminal that registers it. A Ctrl-Z there stops it, so its exit is waited for with its stops (`WSTOPPED`): a stop ends it with
everything it started, gives the terminal back, and is said as a stop, never as nobody there. With none it runs in a
session of its own with standard input `/dev/null`, so that it has no terminal to open and asks nobody, and its
standard error is read. In it a Ctrl-C's, a hangup's, a stop's and the terminal's own signals are at their defaults,
`SIGTTOU` among them, and none is blocked. A SIGTERM, SIGHUP or SIGQUIT to this process while the command runs on the
main thread (`vault`, `status`, `settings`, `init`, the agents' server) is raised there as an exception (`_Outside`),
so that the same cleanup ends the command with everything it started and gives the terminal back, and the process then
dies of the signal at the handler it had; in a run, on the opening thread, the run's own end ends it
([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run), `proc.end_under`). A word with a
NUL byte is refused in one sentence before anything runs. Its standard output, one line end taken off (CRLF or LF, as
a key file's), is the key, held to be an age key and to open the vault (`WrongKey` otherwise, never saying what it
printed). Experiment 44 found a locked keyring's lookup waiting on a desktop prompt with no end, so the
command is given `KEY_COMMAND_LIMIT` seconds with no terminal (30) and `KEY_COMMAND_LIMIT_AT_A_TERMINAL` at one (120),
on the monotonic clock from its start: at the limit, or on any raise, it is ended with everything it started
(`claude_vm.proc`'s `end`, its group signalled while its exit is still unreaped, so that its pid names the group), its
output read no further even where a child it left holds that open, and the run refused in one sentence that says a
command that waits for a person has nobody to answer it here and names `vault_key_file`. Each other end is one
sentence (`Failed`): it cannot be run, in the system's words; it failed, with its exit or its signal and, with no
terminal, its standard error's last line, made plain and at most 200 characters, withheld where any line of what was
kept of it holds an age key, split over lines or by a control character or an escape as it may be, looked for with
its line breaks and control characters taken out: the key's start, `AGE-SECRET-KEY-1` in any case, or a run of 32 of
its bech32 alphabet, 160 bits of its data (a command traced with `sh -x` writes its key there); a keyring's own words,
an item named `age-key` or a 16-digit key ID among them, are said; it said nothing and exited non-zero,
said as a keyring's command does for an item it does not hold or a keyring locked with nobody to unlock it
(`secret-tool lookup`'s exit 1); it printed nothing, or more than a key is. Nothing after it is tried. The key, the
command's words and its output are in no sentence, argument or log. The sentence at the limit, the one for a command
that said nothing and the one for a command that failed at a terminal, anything it said above, carry one clause of
where its question may have gone (`WHERE_ASKED`, the same on every system and naming no vendor): a dialog on the
screen, which outlives the command, and, in a session with no screen of its own (over SSH), a keychain locked for that
session.

**A Mac's login keychain** (experiment X44a, on macOS 27). `security find-generic-password -w` reads an item with no
question only where the item's access list names `security`, which `security add-generic-password` gives the item it
makes: any process of the account that runs `security` can then read the key, the same as after "Always Allow"
(below), so such an item keeps the key from other accounts and out of files, never from this account's own programs.
Then a run with a terminal, with none, detached or the agents' server's, gets the key at once, the screen locked or
the Mac woken from sleep too. Otherwise, or with the keychain locked, the question is `SecurityAgent`'s dialog on the
screen, never at the terminal: the terminal shows nothing until the limit ends the command, and the dialog stays
there, behind a lock screen too, after the command and all it started are ended. A dialog still there after a run
ended at its limit is denied: "Always Allow" on it puts `security` on the item's list for good, for an item that was
made to ask. Over SSH the login keychain is locked for that session, whatever the screen's state: `security` exits 36
at once with nothing on standard error, so the sentence carries `exit 36` and the clause; there, `security
unlock-keychain` in that session first, or the key in `vault_key_file`. The guide that shows a keychain's command,
[the first deploy's](../../getting-started/first-deploy.md), says this too.

**`rotate`: the vault sealed to a new key.** `vault --rotate` calls it holding the fleet's lock exclusively
([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)'s `exclusive`), so that it is refused
while any run lives and no run starts while it rotates. `rotatable` refuses first, reading and running nothing, where
the key comes from the variable's file (a script's or the agents' server's copy) or from a command: that key is the
person's to change where it is read, and the sentence says how (the command's key put in the key file and the command
set aside, the rotation run, the new key put where the command reads it). A rotation never leaves another vault
without its key: it keeps the old key first, in `vault-key.old` beside the key file (`O_EXCL`, 0600), and `ROTATED`
says where it is and to delete it once no other vault opens with it; one already there refuses the rotation before the
lock, in one sentence that says to move it away. Where the sharing can be seen it refuses before the lock too: another
fleet's home that `paths.others` names (the installed program's, one at its data folder, whose key file is the
installed program's too, and the running checkout's own) whose vault opens with this key file, by its `vault_key_file` or a link there, by the real
path's one name (a hard link elsewhere is another name, which the rename leaves). Nothing is refused for a sharing that
cannot be seen: a `vault_key_file` of the fleet's own or a link there rotates, its old key kept, and `ROTATED` says
that anything else that read the old key from a file `vault_key_file` names finds the new one there now; a fleet that
shared it unseen is told, where its key file no longer opens its vault and `vault-key.old` beside it does, where its key
went (`_opens_not`). Otherwise `rotate` opens the vault with the key file's key (`open`, which finishes a rotation cut
short, below), keeps it in `vault-key.old` (`_kept`: a hard link of the key file's real path, else the bytes `_read`
gives written `O_EXCL` at 0600, so the key's value is never read there; what it wrote taken out on any raise of its
own, and a Ctrl-C held till it has kept it whole), makes a new key in `vault-key.new` beside the key
file (beside the file a link there names; `O_EXCL`, 0600; one found there refuses the rotation, in one sentence that says
to move it away and keep it, since it may be all that opens the vault of a fleet that shares the key file unseen), and `sealed.reseal`s the whole vault to it under the vault's short lock, which renames the vault's
new file over the old and then, under the same lock, `vault-key.new` over the key file. A raise before the vault is
replaced takes `vault-key.new` and the `vault-key.old` it made out (never one it found there, of either), the key file and the
vault as they were: a refusal of `reseal`'s among them, as where a newer program raised the record after `rotate` opened
the vault, which is said in the record's sentence with its way out, that nothing was sealed and the key file is as it was.
The vault was sealed to the new key where that key decrypts it (`sealed.opens`, whatever the record and the vault's
contents say by then) or was renamed over the key file. One after it (a
Ctrl-C between the renames, a rename that fails) keeps both and is `Resealed`, whose sentence says the vault is under
the new key and where it is, in `vault-key.new` for the next run to finish or in the key file, and where the old is,
and `vault --rotate` exits 130 for a Ctrl-C and 2 otherwise, never saying nothing was written; the look at which it is
holds a second Ctrl-C till it is made (`live_region.uninterrupted`), so that one then says the same. A rotation killed between the two renames
leaves a vault that opens with `vault-key.new` alone: `open`, finding that the key file's key does not open the vault,
takes the vault's short lock (so a rotation under way is waited out), reads the key file again, and else, where
`vault-key.new` is there under that lock, opens the vault with it and renames it over the key file. A `vault <name>` that read the
key before a rotation writes nothing, since a write opens the vault with its key under the lock. The new key, the old
and their files are in the key file's folder and nowhere else.
`tests/unit/test_aw_fleet_vaultkey.py` holds it, with a vault opened in a child with no terminal and standard input from
`/dev/null`, the command's stand-ins first on `PATH` (each way a command ends, its limit with no process of it left, its
question at a pseudo-terminal answered, with a live view up too, a Ctrl-C there its alone, a Ctrl-Z ending it, the
terminal's settings given back, and a SIGTERM, SIGHUP or SIGQUIT to the process ending it, with a terminal and without),
a run's end that gives the terminal back while the opening thread is held, `aw init`'s view stepping aside at a
pseudo-terminal, the server's check with no terminal, a rotation killed between its renames and finished, one a newer
program's raise of the record overtook before it sealed, one cut short
after the vault was resealed, a second Ctrl-C then, the old key kept by a link and by its bytes and a Ctrl-C while it
is kept, a key file another fleet is seen to share refused, a fleet that shared it unseen told where its key went,
what was typed at a question the limit ended thrown away, with a run and without, the scan that no test names `security` or `secret-tool` but as a refusing stand-in, every mode of a key file's group and others in turn, every public half a case makes looked for in its
files and its output, and the scan that only `vaultkey.py` names the variable and only `paths.py` and `vaultkey.py` the
key file.

**A host opened: `opened.py`.** `connect(home, reached)` opens the host a run is against, as `hosts.py`'s `reach`
chose it: `fleet.json`'s record, the vault opened with its key as `vaultkey.py` finds it, every host's token's secret
it holds, and one client (`pve/client.py`) pinned as the host keeps its anchor (`pve/pin.py`'s `kept`), through the
proxy `network_proxy` gives; it sends nothing, and its `Host`, a context manager, closes the client. Beside them a
`Host` keeps what the route to its machines is settled from (`engine/routes.py`, 16.4): the fleet's home, `host.yml`
as it was read (`fields`: its address, `ssh_user`, `ssh_port` and `jump`) and every setting's value for the run
(`values`, read-only). `client_for` makes a host's client the same way: `status`'s, and another host's for a run that
asks the fleet's other hosts. Where a host's files say no client that can be made - its address, its anchor or fingerprint, a file of
certificates `tls_ca_file` names that is not there, cannot be read or holds none (`vendors/trust.py`'s `Unusable`), its
proxy - it is `Refused`, one sentence, never a traceback, and asking another host says it and goes on. A `Host`'s repr
holds neither the environment its settings were read from nor the hosts' layout that keeps it, nor the run's values (a
path among them made from `HOME`), nor the secrets: a proxy that needs a password is given in `HTTPS_PROXY`. It is here
and not in `engine/` so that every workflow (`engine/fleet.py`, 16.4) and `status`, which may not import the engine,
open a host the one way; `tests/unit/test_aw_ownership.py` holds that it imports nothing of the engine, pydantic,
Ansible, Jinja2 or the MCP SDK, and `tests/unit/test_aw_fleet.py` the refusal on each road, the repr and what the route
is settled from.
`Host.own` is the fleet's `settings.yml`'s map `machines` as it was at the opening: the run's values are resolved for no
machine, so what reads one VM's settings at a computer or in a controller's job reads `engine/fleet.py`'s `own_values`,
that VM's rows in the place of the host's but for a `--set` of the run's (`tests/unit/test_control_reach.py`).
`machines_alone(home, values, environ=, vault=, vault_key=)` opens a fleet for a run whose every target is a listed
machine (card J14): `fleet.json`'s record, the settings resolved for `machines`, the vault's map and key as its caller
opened them, and no Proxmox host: its client `NoHost` sends nothing, every request the client's `ProxmoxError`, and its
`Host` says so (`proxmox` false).

**The settings verb: `settings_verb.py`.** `settings` is the verb's handler, here and not in `engine/` so that a read
imports no workflow: `--value` is `write`'s, `--reset` `reset`'s, the word `edit` `edit`'s, and anything else a read,
`show`'s. Alone it says how to use it and lists the groups (`registry.GROUPS` and each role, its spec's
short description beside it); a group lists its rows and, for a role, every option of its spec no row names
(`passthrough.options()`), passed through with its value or its role's own default (an expression of the role's shown
as text, `wiring` and `wiring_in`), or said why it is no setting, with the value of the row it is set through (`via`);
a name explains one row or option, its file, its default and the line that changes it; `--all` lists every row, each
option the fleet's file sets and each name of the vault's closed list, set or not set; `--changed` only what the files
change; `--host` names whose values. The host is the one `hosts.reach` gives a lenient request, or none where the fleet
has none yet; the values are `overrides.resolve`'s, each row naming its file and its home, the computer's own among
them (O16 item 17 waits on the owner). A secret is masked by its row's kind alone: a row that may hold one
(`claude_code_settings`), an option its role marks the vault's, and each of the vault's names are set or not set, never
a value; the check of every printed value against every decrypted secret that 2.x's settings tool made goes for the
reads. `--all` alone opens the vault, with the key `vaultkey.open` finds from `vault_key_file` and
`vault_key_command`, to read which names it holds, and says in one note where it cannot; no read writes, starts a child
or imports Ansible. `--json` prints 2.x's keys (`target`, `changed_only`, `settings`, `notes`; each row every key of
2.x's, `home` added, and each row of `--all` its `section`, its group). A read of one name adds `agent`, what the
agents' server asks before its dialog ([§16.3](3-cli.md#163-cli--the-aw-program)): `may`, `true` exactly where `settable`
takes the name and its row, or the row `passthrough.row` reads an option passed through by, is marked `agent`; where it
may, `file`, the file a write changes, and `values`, the row's rule as `pattern` and `said`; where it may not, `why`, the
sentence the agent is told: `settable`'s refusal as a write says it, or else `AGENT_REFUSED`, one sentence that names
the line that changes it at a terminal. Where a line changes a host's own setting or secret and the fleet has several
hosts, it names the host read (`_host_flag`), as the row's own `change` does. No list of names is kept beside the table's column.

The writes change one setting in the file that is its home, through `overrides.set` and `overrides.unset`,
compare-and-swap on the digest `overrides.read` gave at the start, under the file's short lock those take and no lock of
a run, as 2.x's settings recipe took none; `--host` names the host whose file a host's row is written in, and a
fleet's row says that it is the fleet's. What a name can be written as is one function, `settable`: a name the vault
holds (its closed list, or the `vault_` names: a `vault_` name is looked up in the table first, so the table's two
rows of the vault's key, `vault_key_file`, a path, and `vault_key_command`, a list of words, are this computer's
settings in `client.yml`, set and reset there under the rules below, while an agent is still refused them,
`AGENT_REFUSED`; every other `vault_` name is the vault's), the host's address and the other fields of its
`host.yml` (2.x's `ansible_host` and `vm_ssh_jump` among them), each role option `passthrough.refusal` refuses (a
secret, set through a row, made from each machine's name, set by a run), an internal value of the defaults, a row
that may hold a secret, one given for one run alone (`--set`) and one that is each machine's own are refused with
its sentence, which names `aw vault` for a secret, and says a name back only where it is one
the program knows. A value is typed by `overrides.typed`; before that and after it, a value that holds a secret the
vault holds is refused, said to
be one where it is one and to hold one otherwise, and with `--value`, which the shell's history keeps whatever is
refused, the sentence says so and names `aw vault <name>` as the way to put a secret; looked for
by `overrides.holds_a_secret` in the text and in every string `overrides.strings` finds in the value, the vault opened
with its key (a vault that cannot be opened refuses the write; no vault yet holds nothing), as 2.x's but for the
identifier and a secret of fewer than four characters, whose length `_hunted` alone reads (`REVEALS`). No row takes an
age key, which would put the fleet's own in a file in the clear: whatever the vault, a value that holds a key's start
with some of its data after it (`secrets.typed_in`, in any case, so that a file or a keychain item named like one is
taken), and wherever the vault is opened, one that holds the data of the key that opened it, with or without its start,
each looked for in the text and in what it parses to. The vault's key's own two rows (`KEY_ROWS`) are held against the
vault where its key comes from a file that opens it, or where `edit` has opened it for another line (their lines are
read last); where the key comes from a command, which is never run for them, or the vault does not open, that alone is
skipped, since a person sets the key's place exactly when it is wrong (`_Hunt`). `vault_key_file` takes no file in a
folder the key is never kept in (`vaultkey.place`), and `vm_ssh_options` no option a run refuses: the runner's own check
of them (`ssh/runner.py`'s `_given`, [§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)) holds the value, and its
sentence is the refusal, so that what is written and what a run takes never differ. `edit` opens the vault after the editor, once, at the first changed
line that needs it; a vault it cannot open refuses that line, and is tried again each time the document is offered. A
SIGTERM or SIGHUP meanwhile, at the key's command or at the question, ends the edit with its document deleted and
nothing written (`editor.held`), and a Ctrl-\ ends it as a Ctrl-C does, its document deleted too
(`editor.quit_as_ctrl_c`). No refusal says the value back. A file the overrides' reader
refuses (an inline `!vault` among what it refuses) is never written over; the file is written whole, which the
sentence after a write says, with what applies the value, by the roles of the variables it sets (`wiring`; the roles
configure runs are `CONFIGURED`; the keys of `KEYS_ROWS` say, once, that every configure puts them on the account,
the VMs' by the fleet's configure and an adopted machine's by its own, `deploy <machine> --only configure`, with
`--remove-key` taking one off, never that a VM keeps what it was made with), and `--json` 2.x's `wrote`/`reset`, `now` and
`notes`. `--reset` takes the setting out of its file, and that is all: a file of overrides keeps no example's line to
put back. `edit` refuses with no terminal; it writes every setting `settable` takes and one line holds, each under its
description, set or commented out with its value, to a file in a folder of its own, opens `VISUAL`, `EDITOR` or `vi` on
it through `editor.py` (below), and on return types each changed line as `--value` does and takes a line that is
gone as `--reset`: all of them once no line is refused, a line refused said by its number and the document offered
again. A host's row is refused by its line in a fleet with no host. Before writing it reads the files again, and where
another write changed one meanwhile it writes nothing and offers the document again, its changes still those made to
what was first read. Each file is then written once with all its changes (`overrides.set_many`); where a later file's
write is refused, the files written before it are named. An editor that fails, a document it took away, and a
`VISUAL` or `EDITOR` no shell would split each refuse with nothing written. A row that may hold a secret is never in
the document. `tests/unit/test_aw_settings_verb.py` holds it.

**The host verb: `host_verb.py`.** `host` is `host`'s handler. The list and its JSON are `hosts/choose.py`'s
`listing` and `where` over `hosts.py`'s layout, from the files alone, the JSON through `wire.to_wire` with 2.x's keys
but a row's `first`: no host of several is first, and a fleet of one is a list of one (the agents' server counts them);
`--for` and `--host` beside `--json` say which host that run would reach, and `hosts/choose.py`'s warning of a name
another host's alias records names the runs that would write it as the layout's `writing_runs`, in `aw`'s words. With a
name it is no run and makes no job: where `runs/lock_sets.py`'s `locks_for` says `fleet`, it holds the fleet's lock
through `runs/locks.py`'s `exclusive` for its one change, titled with the command as the printer writes it, so it is
refused naming the run while any run lives, and a run is refused while it holds it. `host <name>` writes
`client.yml`'s `current_host` through `hosts.make_current`. `host <name> --remove`, with no terminal refused before
anything is read, refuses the fleet's one host and the current host, asks for the name to be typed holding no lock, so
that no run is refused while the question waits (read by `tui/typed.py`'s `read`, as `settings edit`'s `[Y/n]` after
the editor is, so that a Ctrl-C as the read begins is taken within 0.05 s,
[§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)), then takes the fleet's lock,
makes the same checks again and deletes
the host's folder under the lock its `host.yml`'s writer takes; its VMs and their aliases stay, and so does its token in
the vault, which the line it prints names (`aw vault --host <name>`; O16 item 18 waits on the owner). The typed
confirmation is the verb's own, not `engine/confirm.py`'s. `tests/unit/test_aw_host_verb.py` holds it.

**The person's editor: `editor.py`.** `command()` is the editor's words, `VISUAL`'s, else `EDITOR`'s, split as a shell
splits them, else `vi`; `edited(path, words)` runs it on one file in the foreground at the person's terminal and reads
the file back once it ends with exit 0, as UTF-8 text. It is a child a verb that is no run starts (`settings edit`
and `vault`), as `aw mcp`'s and `aw install --newer`'s are, the one in the foreground at the person's terminal, started while no lock is held, every descriptor but its standard streams closed (`STARTERS` in
`tests/unit/test_aw_children.py`). While it runs, a Ctrl-C and a Ctrl-\ are the editor's alone (`vi` takes Ctrl-C as a
key), so the program ignores them from before it starts the editor until the editor has ended: ignored only once the
start had returned, a Ctrl-C in the editor's first instant would be the program's own. Since an ignored signal stays
ignored across an exec, the editor is started by `os.posix_spawnp` with both at their defaults (`setsigdef`, with
SIGPIPE and SIGXFSZ, which Python ignores and `subprocess` puts back), never with a `preexec_fn`, which is unsafe beside
threads, and every descriptor it would inherit but its standard streams closed (`_inherited`). A SIGTERM or a SIGHUP is
passed on to the editor and raised as `Stopped` once it has ended, so that its caller deletes what it wrote for it
before it ends. `held()` notes them for a caller's longer block, from before it writes the file to after it deletes it,
so that no stop ends the program between; it does not block them, since a child inherits a blocked signal and the
editor would never see one. An editor that cannot be run, ends with another status or by a signal, or leaves no UTF-8
text is a `Refused`, one sentence, with nothing written.
`private(words)` is the words for a document of secrets: where the program is vim or neovim, by the name given or by
the file it resolves to (`shutil.which`, then `os.path.realpath`: a `vi` or Debian's `editor` linked to a vim), each
name held by one pattern (`VIMS`: `vim`, `gvim`, `mvim`, `rvim`, `vimx`, `view`, `vim.<build>`, `nvim`, `nvim-qt` and
their kin), it is run with `-i NONE -n -c 'setlocal noundofile nobackup'` (gvim and mvim with `-f` too, nvim-qt with
`--nofork --` before them), so that it keeps no viminfo or
ShaDa file (whose registers and history would hold a line taken out or a value changed, in the clear, in the person's
home), no swap file, no undo file and no backup. Another editor's own history, backup or recovery files (emacs's
backups, VS Code's hot exit) are the person's to turn off; `settings edit`, whose document holds no secret, runs the
editor as given. A `vi` that resolves to no vim (nvi, busybox), which refuses `-i`, is run as given too.

**The vault verb: `vault_verb.py`.** `vault` is `vault`'s handler; it is no run, makes no job and takes no lock of a
run, as 2.x's vault recipe took none: each write is one write of the whole vault through `sealed.py`, under the short
lock that takes itself. It opens the vault with the key `vaultkey.open` finds from `vault_key_file` and
`vault_key_command`, and the host whose own secret `token` is, `--host`'s or the current one, reached as `settings`
reaches it; with no `vault.age` it says `vault.1`, the file missing and `aw init`, with `--host <name>` where
one was given. `--list` says each name of the closed list set or not set (a host's `token` for its host, a machine's for
the machines that have one), with `--host` that host's own alone, never a value. `vault <name>` checks the name before
anything is read, then puts one value, read from `--file` (one line's end taken off, at most 8 KiB, a file other
accounts can read said in a warning, the file never named back, since a secret pasted there would be on the screen) or
typed at the terminal with its echo off, through `tui/live_region.py`'s `change` and `put_back` as `runs/ask.py`'s
hidden answer is, since the verb is no run and `ask` needs one; with neither it is refused. `vault <name> --remove`
takes one out, and one not there is said.
`--rotate` seals the vault to a new key through `vaultkey.rotate`, holding the fleet's lock exclusively by
`locks.exclusive` exactly where `lock_sets.locks_for` says `fleet`, and says where the new key is and that the old one
opens the vault no more; with the key from a command or the variable's file it is refused before the lock is taken. The
rules between its options are `vault.2` to `vault.5` (a name for
`--file` and `--remove`, one of the two, `--list` alone, `--rotate` alone). With no name, and only at a terminal, refused before anything
is read otherwise, it writes one document, the fleet's secrets (with `--host`, that host's `token` alone), each under
its description, as `name: value`, a secret not set as `name:`, to `vault.yml` at 0600 in a folder of its own that
`tempfile.mkdtemp` makes in the first of `_places`: the person's runtime folder, `XDG_RUNTIME_DIR`, where it is an
absolute path to a folder at 0700 they own (logind's memory-backed `/run/user/<uid>`, removed at their last logout; a
link to one is followed, the folder it names being what is checked), else `/dev/shm` where they can write there, else
the per-user temporary directory (macOS's `TMPDIR`), so that on Linux, where logind's runtime folder or `/dev/shm` is
there, the document is in memory (a swap aside), never on a disk, where its deleted blocks outlive it. It runs the editor on it (vi and vim as
`private` gives them, above), and deletes the folder once the editor ends, however it ends, any file the editor kept
beside the document with it, a SIGTERM or SIGHUP held off meanwhile (`editor.held`). Before the document is written, a
guard is started on the folder (`_guard`, through `children.start_guard`, [§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)): a small program of the interpreter's
own (`GUARD`), in a session of its own, holding the read end of a pipe whose write end this process alone holds, which
deletes the folder at the pipe's end and at nothing else, and signals no process. The verb closes its end once it has
deleted the folder, and waits for the guard; an `aw` killed by SIGKILL, which no process can catch, has its end closed
by the kernel, so the guard deletes the folder at once, not at some later command, while the editor, orphaned, is the
person's to end, its file gone. A SIGKILL of the guard too leaves the folder, named `aw-vault-<pid>-<random>` for the
program's process, in the runtime folder until the person's logout or the next `aw vault`, which deletes each such
folder in each of `_places` that is the person's own, a folder and no link, whatever its mode, and whose pid is no
process now (`os.kill(pid, 0)`: a pid of another account's, or used again, keeps it, so a live run's is never deleted;
never by age), and says so. The name and the dead pid are what make it `aw`'s, not its mode: an orphaned editor that
makes a missing folder on save (vim's `:w ++p`, Emacs's offer to create the directory) writes the document, every
secret, back into a folder of that name at the person's umask (0775 in experiment 46), and the next `aw vault` deletes
that one too, and says so. The
document as left is held in memory meanwhile, where a Ctrl-\ at the verb's own questions (`[Y/n]` and the hidden read)
is a Ctrl-C (`editor.quit_as_ctrl_c`): nothing is written, exit 130, and no core, which `undumpable` holds besides. The
answer's read is `tui/typed.py`'s `line`
([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)), so a Ctrl-C or a Ctrl-\ that
comes as the read begins, whose handler Python would otherwise run only once the read returned, ends it within 0.05 s.
Each
line is a name, a colon and its value, the text after the colon without the spaces around it, as `settings edit` reads
its lines; an empty value or a line taken out takes that secret out. A line that is no `name: value`, a name the
document does not hold (said by its line alone, since the text before a colon may be part of a password pasted there), a
name given twice, and a value not of its kind (never said) are said by their numbers and the document offered again,
written to a new folder; once none is refused, its changes to what it showed are one `sealed.write` of the whole map,
compare-and-swap on the map last read. Where another command wrote the vault meanwhile (`sealed.Changed`), nothing is
written: the vault is read again, that is said, and the document is offered again as left, its changes still those made
to what it first showed, written over the vault as it is then, so the other command's write of another secret is kept;
`n` writes nothing. The document is the one file that ever holds the values in the clear: where it falls back to the
temporary directory, on a disk that is not encrypted, it can outlive its deletion. No tool of the agents' server runs `vault`. `tests/unit/test_aw_vault_verb.py`
holds it.

**An export: `export.py`** (the add-on's, on base-next). `aw init --export <file>` writes one age file that carries a
fleet: a second computer's way in and the fleet's backup, since a copy of `fleet/` alone does not hold the key. Its
plaintext is a ustar archive of `manifest.json` (the export's format, the fleet's ID, the mode, `standalone`, the
installed release's name or none for a checkout, and the time, never an address), `export.key`, a new age key made for
this export alone, `vault.age`, the vault's whole document as it lies sealed to that key in memory (`sealed.sealed_to`,
through `_seal`, which writes no vault; under the short lock it takes out a scratch file a killed write left, as every
write of the vault does), and the files of `fleet/` that travel, each as it lies: `fleet.json`, `settings.yml`,
`machines.yml` where there, and each host's `host.yml`, `settings.yml`, `proxmox-trust.pem` and a staged anchor where
there. `hop_keys` carries each host's hop's public SSH host keys, `<host> <type> <base64>` a line, as the person's own
known-hosts files hold them under the name ssh dials (`[address]:port` off port 22; `hop_keys`, review 646), never a key
an `@revoked` line there names. A host with none there is said by its name (`UNKEYED`) and carries none, since a
controller trusts no hop at first use; one that a `@cert-authority` line alone vouches for is said as such
(`AUTHORITY_ALONE`), since the export carries no authority (review 649's L1); of a host whose VMs this computer
reaches with `vm_ssh_route: direct` either is said with `DIRECT` after it, since `vm_ssh_route` is this computer's own
row, which the export never carries, and the control VM goes by its own: it matters only where that control VM reaches
the host's VMs through the hop (`export._direct`, card L67, review 684's D5). No import writes the member as it lies
(`importing.NOT_STAGED`). Nothing of one computer goes in: not `client.yml`, not the key file nor a rotation's `.old`
and `.new` beside it, nothing of the state folder, no scratch file; so this computer's own key opens nothing in the
file. The archive is sealed with a passphrase, asked twice, hidden, at a terminal (`vault_verb`'s hidden line), or to
the age public key `--recipient` names, the one way with no terminal, and written `O_EXCL`, never through a link, at
0600 whatever the umask, nothing left where a write fails; never past the bounds `read` takes back, and never in the
fleet's folder or in a git work tree (`git rev-parse --show-toplevel` from the target's folder), which a person copies
or a commit may publish: the refusal names a place outside. A fleet of machines alone, with no host's folder, is
exported as one with hosts, its `machines.yml` and its vault in it and no hop's key asked (card L71); the controller's
import reads it ([§16.11](11-control.md)), and `init --import` at a computer still refuses one (`importing.NO_HOST`),
whose hosts it reads first. The handler holds the fleet's lock exclusively, as `init` does in every
mode, opens the key as `vault` does, and checks the target and the fleet before it asks the passphrase. The dispatch
hands it `init --export` (16.3's `BY_OPTION`, whose option given at all, even empty, takes its handler, and given empty
is refused there in one sentence), so `engine/init.py` never sees it; `init.2` and `init.3` keep `--recipient` beside
`--export` and `--export` from init's other options and `--detach`. `read(source, keys, ask)` is its one reader, for the
import: the file's bytes in, the members by name out, nothing written; a file sealed with a passphrase is opened with
the one `ask` gives, any other with the first of `keys` that opens it. It reads the archive itself, block by block,
never with `tarfile`: an entry is a plain file at a name of the list (`TOP`, `HOST_MEMBER`), once, within `MOST_MEMBER`,
`MOST_ENTRIES` of them within `MOST_TOTAL`, its header's checksum right and its padding zero, then nothing but zero
blocks, two at least, and the four every export holds there, or the whole is refused in one sentence and nothing is
returned; a link, a folder, a pax or GNU header, a name outside the list, bytes past the archive's end and a manifest in
a newer format among them. A file sealed with a passphrase whose scrypt work factor is past what this computer opens
(age refuses it at once, as excessive, from a measure of this computer that load stretches) is tried again, `TRIES` in
all `PAUSE` apart (`sealed.py`'s `by_passphrase`, which the key holder's store shares, [§16.11](11-control.md)), and
refused, where every try was, in a sentence of its own (`NOT_OPENED_HERE`): the factor in the file's header, and that
the computer is busy, so run again, or slower, so a computer about as fast as the one that sealed it. A control VM's scheduled export
([§16.11](11-control.md)) is the same file with the mode `controller`, no fleet's ID, and `CONTROLLER_TOP`'s four
members alone (`manifest.json`, `service.sqlite.gz`, the store gzip packed, within `MOST_PACKED` and outside the total,
which `store_of` unpacks within `MOST_STORE`, `keys.json` and `audit.json`), and beside them `vm_host_keys` (card L62):
the public host key the key holder files under each VM's identity, one known-hosts line each, which `vm_host_keys` reads
back by identity and refuses whole where a line is no VM's host key or names one twice, an export written before it
reading as none; and the fleet's folder as the controller holds it (card L78, `folder`): the files a fleet's export
carries, under the same names, with its hops' keys (`hop_keys`) and the VMs it took (`taken`), never a vault or an
export's key, which a controller never holds; `folder_read` reads that folder alone back from its own archive. A member
of the other mode's list in either is refused by its name (`taken` in a fleet's, `export.key` or `vault.age` in a
control VM's), the manifest's format checked
before the store's packing, and the import refuses a controller's export by name (`importing.CONTROLLERS`): a control VM
made again reads it. The import reads a file of `MOST_IMPORTED` at most, twice `MOST_TOTAL`, a fleet's export's bound; a
larger one is refused by its size before a byte is read. `tests/unit/test_aw_fleet_export.py` holds it, with every file
of a fleet `aw init` made either carried or named there as one computer's.

**An import: `importing.py`** (the add-on's, on base-next, card D15). `aw init --import <file>` writes this computer's
folder of a fleet from an export. The file is opened with `export.read`, by this computer's own key where it has one
(`vaultkey.open`, as every run finds it: the one way with no terminal, an export sealed to `--recipient`), else by the
passphrase asked, hidden, at a terminal. A home whose fleet folder is there is refused first: another fleet's naming
both IDs, the same fleet's in a sentence of its own. The members are staged, each `O_EXCL` by its name, in a folder of
the home's root (`paths.staging`, prefix `STAGED_PREFIX`), with this computer's `client.yml` beside them, and read there
by the fleet's own readers: the staged `fleet.json` must name the manifest's fleet in a format this program reads, and
each host's address and each machine's address are shown, with, for a host whose export carries an anchor, the SHA-256
fingerprint of every certificate the TLS context made from it verifies against, read back from that context
(`pve/pin.py`'s `anchor_fingerprints`), and the one it must present where `host.yml` records one. A host whose export
carries no anchor is one whose certificate verifies against this computer's own authorities (E3): it is said so before
the yes, and read over them, certifi's list and `tls_ca_file`'s, its name checked, as every run reads it. Nothing is
sent before the yes: `y` at a terminal, or with none `--confirm <fleet ID>`, which `--list` prints with the hosts and
writes nothing. Then (`engine/init_import.py`, since `fleet/` imports nothing of the engine) each host is opened from
the staged files, over TLS pinned to the export's anchor where it carries one, and read: its version, a token refused
said as the host's administrator's to put right (the tokens were made again), then its pool's mark, held to the
manifest's fleet with `controller=none` (`mark.refusal`); every host is read before any is checked. Then, as `init`'s
run, each is checked as `init --check` checks it, writing nothing; the staged vault is sealed in place to this
computer's key, or to one `vaultkey.make_key` writes where it has none (taken out again where the write fails and no
fleet folder is there; its making and the rename each whole under the run's `HOLD`, so that an end at once lands after
either), and the fleet folder renamed into its place, under the fleet's lock, the home held once more to have none.
client.yml's current host is set where none is and the fleet has one host. It says whether this computer's public key is
in `vm_ssh_public_keys` and prints `deploy --only ssh-config`'s line. From the file's opening, one handler takes SIGINT,
SIGQUIT, SIGHUP and SIGTERM (`importing.INTERRUPTS`): the first as a Ctrl-C, those after it as none, and one ignored on
the way in stays ignored; while the staged folder is made, and again while it is removed, it only takes note, and raises
the first noted once that is done, so neither stops halfway (the removal's count goes up as its `finally`'s first
statement, no call before it where a pending signal would be run). In the run the ladder takes them, and the staged
folder is the run's own (`runs.Draft`'s `own_dir`), removed at its end, a signal's end included. The staged folder is
held by its import (a lock file in it, `runs/locks.py`'s `folder_held`), and it and each folder made above it go on
every way out. A signal once this import's own rename has returned (a mark set inside the `HOLD`, never a fleet folder
found there, which another run may have made) says the fleet is imported, never that nothing is, and that the lines
after the write were not all said only where they were not. A staged folder no live import holds, which only a kill no
handler sees leaves (SIGKILL, a crash of the interpreter), is swept at the next import, before a fleet folder there
refuses it. So a refusal leaves the home byte for byte as it was, but for a stale staging folder the sweep took out and
the home's fleet lock, `state/locks/fleet` and the folders that hold it, which a refusal at the write leaves: they are
the home's own, which another run may hold or wait on, never the import's to take out (the coordinator's ruling,
2026-12-06). `init.5` keeps `--confirm` and `--list` beside `--import`, and `init.6` keeps `--import` from init's other
options and `--detach`. `tests/unit/test_aw_fleet_import.py` holds it, against the fake Proxmox API serving the pool's
mark over TLS with a certificate of the test's own.
