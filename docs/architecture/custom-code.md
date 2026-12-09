# 7. Custom code

`aw` is one Python package, `claude_vm`, in `lib/`, which runs in each command's own process on the person's
computer: the launcher at the checkout's top, `aw`, runs `tools/aw` with the checkout's Python, and `tools/aw` runs
`lib/claude_vm/cli/main.py`, which reads the command line and hands the verb to its workflow
([§2](README.md#2-system-overview), [§4](lifecycle.md)). This page has a section for each subpackage of
`lib/claude_vm/`, and for the modules at its top that a workflow reuses, each with the tests that hold it; the
package's own rules are §7.10's. Ten of the subpackages, `schema/` to `control/`, were written for this engine, and
each has a page of its own, a numbered section of §16, which says how its parts work: their sections here, §7.19 to
§7.28, say what each holds and link that page, so that one page describes each part. Every comment in the engine's
code is a pointer to a section, a test or an upstream issue, or a tool's directive, and a docstring is the contract
([the comment rule](../development/comments.md)); what prose a file still holds is counted in
`tests/unit/comments.json`, and the count only goes down.

| § | Subpackage or module | How it works |
|---|---|---|
| [7.1](#71-libclaude_vmproxmoxpy-and-checkspy--what-proxmox-answers-and-what-a-vm-or-a-person-supplies) | `proxmox.py` and `checks.py`: what Proxmox answers, and what a VM or a person supplies | here |
| [7.3](#73-libclaude_vmeditors--the-editors-windows-as-plans-and-vs-codes-settings-reader) | `editors/`: the editors' windows as plans | here |
| [7.4](#74-libclaude_vmtextpy-and-desktoppy--what-a-machine-printed-made-plain-and-the-page-opener) | `text.py` and `desktop.py`: what a machine printed, made plain; the page opener | here |
| [7.6](#76-libclaude_vmsessionspy-and-claude_configpy-and-the-session-modules--the-session-handoff) | `sessions.py`, `claude_config.py` and the session modules: the session handoff | here |
| [7.7](#77-libclaude_vmstatus--aw-statuss-model-and-its-run) | `status/`: `aw status`'s model and its run | here |
| [7.8](#78-libclaude_vmtui--every-live-output) | `tui/`: every live output | here |
| [7.10](#710-libclaude_vm--the-package-its-rules-and-the-modules-at-its-top) | `lib/claude_vm/`: the package, its rules, and the modules at its top | [16.1](engine/1-the-two-engines.md) |
| [7.11](#711-the-choices-the-editor-and-the-vpn) | `catalogue.py` and `vpn/`: the choices | here |
| [7.12](#712-libclaude_vmmcp--the-agents-servers-parts) | `mcp/`: the agents' server's parts | here |
| [7.13](#713-libclaude_vmgoldenpy--what-a-golden-template-is-built-from) | `golden.py`: what a golden template is built from | here |
| [7.14](#714-libclaude_vmhosts--the-kinds-of-host-and-which-host-a-run-is-against) | `hosts/`: the kinds of host, and which host a run is against | here |
| [7.15](#715-libclaude_vmopenpgppy--a-vendors-signature-checked-here) | `openpgp.py`: a vendor's signature, checked here | here |
| [7.16](#716-libclaude_vmtrustpy--the-certificate-the-proxmox-api-is-checked-against) | `trust.py`: the certificate the Proxmox API is checked against | here |
| [7.17](#717-libclaude_vmroutepy--how-this-machine-reaches-a-hosts-vms) | `route.py`: how this machine reaches a host's VMs | here |
| [7.18](#718-libclaude_vmrepo_syncpy-and-git_sync_info--the-repository-sync) | `repo_sync.py`: the repository sync | here |
| [7.19](#719-libclaude_vmschema--the-command-line-as-data) | `schema/`: the command line as data | [16.2](engine/2-schema.md) |
| [7.20](#720-libclaude_vmcli--the-aw-program) | `cli/`: the `aw` program | [16.3](engine/3-cli.md) |
| [7.21](#721-libclaude_vmengine--the-workflows-one-module-a-verb) | `engine/`: the workflows, one module a verb | [16.4](engine/4-engine.md) |
| [7.22](#722-libclaude_vmpve--the-typed-proxmox-client-and-the-one-table-of-privileges) | `pve/`: the typed Proxmox client and the one table of privileges | [16.5](engine/5-pve.md) |
| [7.23](#723-libclaude_vmssh--the-runner-over-openssh) | `ssh/`: the runner over OpenSSH | [16.6](engine/6-ssh.md) |
| [7.24](#724-libclaude_vmvendors--one-https-transport-tailscales-calls-verified-downloads) | `vendors/`: one HTTPS transport, Tailscale's calls, verified downloads | [16.7](engine/7-vendors.md) |
| [7.25](#725-libclaude_vmruns--a-runs-record-and-text-log-the-locks-a-detached-run) | `runs/`: a run's record and text log, the locks, a detached run | [16.8](engine/8-runs.md) |
| [7.26](#726-libclaude_vmfleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark) | `fleet/`: the fleet's files, the settings, the secrets and the fleet's mark | [16.9](engine/9-fleet.md) |
| [7.27](#727-libclaude_vmguest--the-helper-the-system-layers-inputs-layer-2) | `guest/`: the helper, the system layer's inputs, layer 2 | [16.10](engine/10-guest.md) |
| [7.28](#728-libclaude_vmcontrol--what-exists-only-with-a-control-vm) | `control/`: what exists only with a control VM | [16.11](engine/11-control.md) |

The 2.x engine's files that are still in the tree - the filter adapters, the stdout callback, `tools/settings`,
`tools/status`, `tools/host`, and the modules only they reach - are described under
[Until 3.0.0](#until-300-the-2x-engines-files) at this page's end, each part going with the change that removes its
files.

## 7.1 `lib/claude_vm/proxmox.py` and `checks.py` — what Proxmox answers, and what a VM or a person supplies

The readings of what Proxmox answers - a listing, a VM's config, its agent's report, the managed SSH file - as plain
functions, `lib/claude_vm/proxmox.py`'s, and the checks of what a VM or a person supplies, `lib/claude_vm/checks.py`'s
(`guest_ipv4`, `ssh_alias_refusal`, `sshd_match_spec`), stdlib only and reading and writing nothing (§7.10); a refusal
is a `ValueError`. The engine calls them from `pve/`, `engine/` and `ssh/` (§7.22, §7.21, §7.23), and `aw status`'s
model from `status/` (§7.7). Until 3.0.0, `filter_plugins/proxmox.py` gives them to the 2.x playbooks as filters, and
seven of them have no other caller: `proxmox_access_denied`, `vms_not_named`, `duplicate_names`, `known_hosts_due`,
`known_hosts_keys`, `vm_ssh_unheld` and `ssh_args_split`.

**`net_mac(net_config, default=_RAISE)`** — extracts the MAC from `virtio=BC:24:11:0E:72:04,bridge=vmbr0`.
It **raises by default**, because a caller about to act on one specific VM wants to know its NIC is
unreadable. Passing a default turns that into a skip, which is what a caller sweeping the whole fleet
wants: one odd VM (NIC removed in the UI, `net1` but no `net0`) should not abort discovery for
everyone else. The sentinel object distinguishes "no default given" from "default is `''`".

**`guest_ipv4(interfaces, mac=None)`** — reads `network-get-interfaces` output. With a MAC, only the
matching interface is considered, which is what keeps bridges the guest grew later (`docker0`,
`podman`, `virbr0`) from being picked up on a re-run. Loopback and link-local are never returned,
nor an address no NIC answers at: `0.0.0.0`, which as a destination is the controller itself,
multicast, and the reserved `240.0.0.0/4` with the broadcast address in it.
Returns `None` when nothing is available yet, so a `until:` loop can poll on it. The agent runs in
the guest, so the VM chooses what it reports, and the result becomes `ansible_host` and an alias's
`HostName` on the controller: only a string that `ipaddress.IPv4Address` parses counts, and
anything else - a newline and a `ProxyCommand` after a valid address, a leading `-` - is no address.

**`tailnet_ipv4(addresses)`** — the first entry of `tailscale status --json`'s `Self.TailscaleIPs`
that parses as one IPv4 address inside `100.64.0.0/10`, else `""`: tailscaled on the VM reports it, so
it is held to the same rule as `guest_ipv4`.

**`guest_addresses(vms, configs, networks, nic="net0")`** — `net_mac` and `guest_ipv4`, composed the one
way every reader of the fleet's addresses needs (`aw status`'s engine, and until 3.0.0
`tasks/vm_addresses.yml`, which the 2.x playbooks import): the cluster listing's VMs, each with an `address`, the
IPv4 its agent reports on the interface whose MAC is its config's `nic`, from the `/config` and
`/agent/network-get-interfaces` replies a `uri` loop registered, one per VM in the same order. A VM whose
request failed or was skipped, that is stopped, whose agent has not answered, that has no such NIC or
whose reply has another shape gets `""` — never an error — so a caller sweeping the fleet skips that VM,
and no address is guessed without the MAC; only lists that cannot be paired raise. `vm_addresses.yml`
passes `proxmox_nic`: reading `net0` regardless ignored the NIC the role honours, and left a VM whose LAN
NIC is `net1` out of the fleet.

**`proxmox_access_denied(msg)`** — whether a community.proxmox error means the token was refused:
`40[13]` only in proxmoxer's status position (`"<status> <reason>: <detail>"`, after the module's own
`"...: "` prefix), or the words Proxmox uses for it. The unanchored `40[13]` it replaces also matched
a VMID in the detail — `500 Internal Server Error: VM 4013 is not running` — which failed
the fleet listing and a configure of the whole fleet over one stopped VM.

**`ssh_config_blocks(content)`** — the alias blocks in the managed file, as `{name, origin}`, in file order:
`origin` is the host the block records (`# origin: <host>`, from 2.5), `""` for none. **`ssh_config_elsewhere(blocks,
origin, others)`** — the blocks that record another host than the run's, `{name, origin}`; with `others`, only
those of the checkout's other hosts. **`ssh_config_prune(blocks, resources, tag_pattern, hosts, origin,
others)`** — the decision `aw deploy --only ssh-config` makes fleet-wide, as data: `prune` (no VM of that name
anywhere on this host), `untagged` (a VM of that name exists without the tag; left alone), `nameless` (tagged VMs
the listing shows without a name, a node that is down), which when non-empty empties `prune` into `held`,
`refused` (a name no alias may have, an address or one of `hosts`, as `ssh_alias_refusal` says, which an earlier
version wrote: removed whatever the listing shows or the block records), `elsewhere` (blocks recording a host the
checkout does not have, whose VM this listing lacks: left, and said; another of `others`' is left unsaid) and
`unknown` (blocks with no record while the checkout has other hosts: left, and said). Pure, so every rule is a
unit test rather than a fake-API fixture.

**`ssh_alias_refusal(name, hosts, chosen)`** — why a VM's name cannot be its alias, or `""`: a name ssh reads
as an address (`192.0.2.10`, `3232235777`, `0x7f000001`: one to four parts between dots, each decimal, octal or
hex, of any size - more than any platform's `inet_aton` takes, so the answer is the same on every machine), one
of `hosts` (`claude_vm_inventory_names`: the inventory's hosts, their `ansible_host` and the API's address), or
a dot (it could be a host's own name, `github.com`) in a name that is not one of `chosen`
(`claude_vm_names_chosen`, the names the person gave). The managed file is included ahead of the user's own
config, so such an alias would take this machine's own connections to that host
([§4.8](lifecycle.md#48-the-ssh-aliases-and-the-known-hosts-file)).
**`ssh_alias_refusals(vms, hosts, chosen)`** is the same over a list, each refused VM as `{name, why,
unnamed}`, `unnamed` where only the dot stops it: what a fleet-wide refresh leaves out and says.
**`ssh_hostname(vm, domain)`** — where a VM's alias points, its `HostName`: `<name>.<domain>` where the network
resolves VM names (`claude_ssh_host_domain`), else the address its guest agent reported. The alias's block, the
check that the user's ssh config reaches the managed file, and the 2.x `code.yml`'s own connection all read it, so the
editor and Ansible connect to the same place.
**`ssh_host_key_alias(config)`** — the name a VM's SSH host key is filed under, `agent-warehouse-<its SMBIOS
UUID>`, from its config (`smbios_uuid`, which a golden template's build VM is known by too), which Proxmox holds and makes anew for every VM and clone; `""` for a
config without one. `guest_addresses` adds it to each row as `key_alias`, provision's publish reads it from the
role's registers, and `aw status`'s model from each VM's config; and two VMs that report one address are each
given none there, with `shared_address`, since nothing can tell which is telling the truth. **`vm_ssh_args(alias,
known_hosts, forward_agent)`** — the ssh options of every connection to a VM, as `ansible_ssh_common_args` takes
them (ssh, sftp and scp alike): `UserKnownHostsFile` (the project's own, `claude_ssh_known_hosts_file`, in double
quotes, `vm_ssh_word`, so a space is no second file), `HostKeyAlias` (refused unless it is one `ssh_host_key_alias`
makes), `CheckHostIP=no`, `UpdateHostKeys=no` and `ForwardAgent=no` unless asked for, each shell-quoted. ansible.cfg's
`ssh_args` come before them on ssh's command line and stand, ssh keeping the first value of an option.
**`vm_control_name(alias, address)`** names a VM's shared-connection socket, before ssh's own `-%r-%p`, with a digest
of its identity and address: one named by the address alone let a VM that reported a sibling's address ride the
sibling's open connection, on which no key is checked again. It is short, since a socket's path is at most 103
characters on macOS, ssh adds 17 while it makes one, and the directory holds the account's name: a prefix before ssh's
40-character `%C` left an account name 12. **`vm_ssh_unheld(vms, hostvars, known_hosts)`** names the VMs whose
effective common args lost those options - a host var or `-e` outranks a publisher's. **`ssh_args_split(text)`**
splits `ansible_ssh_common_args` and `ansible_ssh_extra_args` as Ansible does, for the ssh Claude's sign-in forward
runs itself;
**`known_hosts_due(vms, lines, kept)`** says which VMs' keys are still to be carried over - an identity and an address,
no key under the identity, no mark - and **`known_hosts_keys(results, loop_var)`** takes the plain key lines
`ssh-keygen -F` found in a loop's results, `{name, key_alias, key}` with the host field left off, so
`tasks/host_keys.yml` can file a key kept by address before 2.6 under the VM's identity, once.
**`sshd_match_spec(ssh_connection, user)`** — what `sshd -T -C` evaluates its `Match` blocks for: the
user's sessions from where Ansible's own connection comes, read from its `SSH_CONNECTION` (client address
and port, local address and port), or the loopback address where there is none (a container, a local run).
`common` and `vscode_server` both ask sshd with it ([§5.7](roles.md#57-vscode_server--what-an-editors-remote-server-needs-on-the-host)).
**`vms_not_named(vms, names)`** — the listing without the VMs named one of `names`, in order, a VM
without a name kept: how discovery and the alias refresh leave out a VM named after a host of the
inventory, which `add_host` would merge into it ([§4.3](lifecycle.md#43-the-fleet-read-back-the-pool-and-the-records)).
**`built_template(vms, name)`** — the built template named `name` in a listing, or `{}`: the first qemu VM
of that name whose `template` is set, never a VM that merely shares the name, nor a container's template.
Which one `aw status` reads and reports; until 3.0.0, also how the 2.x deploy and init find
one. **`duplicate_names(vms)`** — the names more than one VM
of a listing carries, sorted as Jinja's `sort` sorts them, a VM without a name none of them: Proxmox lets
two VMs share a name, so discovery and the alias refresh refuse such a name among the tagged VMs, and
destroy one it was given ([§4.5](lifecycle.md#45-aw-destroy-confirm-save-release-delete)).
**`proxmox_tags(tags)`** — a VM's tags as a list of whole tags, each trimmed, an empty one left out, their
case as given: split on `;`, as Proxmox joins them on the wire, or `,`, as `proxmox_kvm` sends them and
some versions echo them back ([§3](README.md#3-the-identity-model)). The one parser of them:
`proxmox_vm`'s lookup, the VMs' marks (`tasks/vm_marks.yml`, Tailscale's record among them), which write them back as
Proxmox gave them, and `aw status`'s model; the whole-tag patterns in
`inventory/group_vars/all/defaults.yml` match the joined form.

**`proxmox_vm_drift(config, wanted)`** — what of a VM's settings differs from what `aw deploy` would
send, from its config as Proxmox reads it and the settings the role works out (`present.yml`):
`hardware`, each `{setting, wanted, has}` (cores, memory, the balloon minimum, start at boot, and the
disk only when smaller, compared in bytes, since Proxmox stores 1024G as 1T and cannot shrink a disk),
and `cloud_init`, the names of the cloud-init settings that differ (user, SSH keys, network, DNS). A
config not read has none. `aw status` says each as a thing to do, with the `proxmox_vm_force_update`
run that sends them and what else it does ([§4.6](lifecycle.md#46-aw-status-read-only-drawn-live)).

Covered by the unit tests in `tests/unit/test_filters.py`, and `proxmox_vm_drift` by
`tests/unit/test_status.py`.

## 7.3 `lib/claude_vm/editors/` — the editors' windows as plans, and VS Code's settings reader

A window of `aw code` is a plan, data: what it refuses, the directories and
files it writes in `aw code`'s directory on the VM (by names relative to it), the helpers it copies (by name), the
folder or file it opens, and what it says. Each editor family is a module of free functions with one,
`plan_open(editor, inputs)` (`vscode.py`, `zed.py`), the seam a `typing.Protocol` of that one member
(`family.py`), never `@runtime_checkable`. `model.py` holds the records: a row of `claude_editors`, what the
family's check found here (`Probe`), the inputs (`OpenInputs`, which grow by fields with defaults) and the plan.
Every plan passes `registry.py` on every call: a refusal leaves alone; every write lies strictly inside
`aw code`'s directory (`common.below`, `commonpath` on the normalised join), outside the folders YAML writes there
itself, the session copies' and the notes' (`common.KEPT`), and over no helper's file; every helper is one YAML
lists, with its directory; every NEXT STEPS record names the inputs' VM; and the launch is the registry's own, in
the family's fixed shape over the first command `which` printed with one of the row's names whose `--version` says
what the row asks, so never ZFS's `zed`. Anything else is a `ValueError`. The plan compares paths normalised,
every "inside" by `common.below`, and writes and launches them exactly as `code.yml` built them, and holds
`aw code`'s directory to its rules only where it writes there, as `code.yml` does; a family gives the Claude terminal
only where its row says the window has one (VS Code's, `started`; Zed's task file only at a helper path a task can
be handed as it is). A row's `server` (`ProcessMatch`) is how `aw status` knows one of the editor's windows on
the VM, a program named first, since a match on the arguments alone would count any of the user's programs.
Until 3.0.0, `filter_plugins/editors.py` gives the 2.x playbooks `editor_open_plan` and `editor_servers`, the rows' matches as
the probe's `editors` (§7.7).

**`vscode_setting(text, key, default="", unparsable="unparsable")`** — the value VS Code's
`settings.json` gives `key`, for VS Code's plan to say whether the Claude terminal will start on its
own. The file is JSONC: `//` and `/* */` comments and trailing commas are dropped in one pass that
copies strings whole, so a `//` in a URL is not a comment and a commented-out
`"task.allowAutomaticTasks": "off"` does not count. A key is read flat, as VS Code writes it, or
nested, and the later spelling wins, as VS Code's own reader has it: dotted keys expand into a tree in
file order, a nested object replaces what the flat keys built before it, and a key whose path runs
into a value that is not an object is dropped. Empty text gives `default`; text that does not parse,
or is not an object, gives `unparsable`, which is how the plan says a file did not parse rather than
take it for unset. Either way a run that only reports what the editor will do must not fail on the
user's own settings. Read-only by construction; nothing in the project writes that file.

It is part of VS Code's family (§7.10), and no filter: the plan alone calls it, on the text the family's check read
(`code_probe`). Covered by unit tests in `tests/unit/test_vscode_filters.py`.

## 7.4 `lib/claude_vm/text.py` and `desktop.py` — what a machine printed, made plain, and the page opener

**`page_opener(url, browser, found)`** — the argv that opens a sign-in page on this machine, shared by
both sign-ins so the two cannot drift: the first command `BROWSER` names (a `:`-separated list, each
split as a shell would, `%s` replaced by the URL or the URL appended), else `open`, else `xdg-open`,
from what `which` found; `[]` when nothing can, and the task is skipped. Only the first `BROWSER`
command is taken, since an argv holds one. A `BROWSER` command that runs a shell or a Windows command
interpreter (`sh -c`, `cmd.exe /c start`, `powershell.exe`) gives `[]` too - any word before the one that holds
`%s` naming one, so no launcher ahead of it (`env` and its options, `nohup`, `sudo -u`) hides it: it reads
the URL as a command line of its own, and a page's query string - in a page the VM chose - would be a
command run here. The page is then printed for the person to open. Covered by
`tests/unit/test_desktop_filter.py`.

**`controller_run(_)`, `controller_run_state(recorded)`** — the run a Claude sign-in waits for, which the
attempt records on the VM beside its pid, and whether that run is still under way
([§5.5](roles.md#the-browser-sign-in)): a run stopped while it waits (Ctrl-C) runs no `always`, so the next
sign-in of the VM tells a run still at its prompt from one that is gone by this record alone. `controller_run`
ignores its input and gives `{host, boot, pid, start}`: this machine's name; this start of it (Linux's
`/proc/sys/kernel/random/boot_id`, or the start of PID 1 elsewhere); the pid of the run's own
`ansible-playbook` - `multiprocessing.parent_process()` of the worker ansible-core forks for each task, this
process where there is none - and that process's start (ticks since boot from `/proc/<pid>/stat` on Linux,
which a clock set since leaves alone; elsewhere `ps -o lstart=` with `LC_ALL=C` and `TZ=UTC0`, since lstart is
local time in the locale's words, and runs under another zone would read one process's start as two).
`controller_run_state` reads the record back as JSON text the VM may have written anything into, and gives
`{state, host, pid}`: `running` - this machine's, and its process still the one of that start; `gone` - this
machine's, since it last started, and no process of that start at its pid, none or another; `elsewhere` -
another machine's name or another start of this one, which cannot be asked about; `unknown` - nothing
recorded, a record that does not parse or lacks a start, or a start that cannot be read now. Only `gone`
lets the sign-in end what that run left; `host` and `pid` are said only when they are a host name and a pid
(`''` and `0` otherwise). Covered by `tests/unit/test_desktop_filter.py`, and by `test_claude_login.py`,
which stops a waiting run and signs the VM in again.

**`plain_text(text)`** — what a VM printed, safe to quote in a message on this machine: every escape
sequence removed whole (OSC up to its terminator or the end of its line, DCS and the other string
sequences, CSI with its parameters, two-byte ESC sequences, the 8-bit forms), then every control
character but tab and newline. The VM's user controls what `claude`, `gh` and `ssh` print there, and
ansible-core 2.21 writes a failure's `[ERROR]` line to the terminal and the run log raw; removing only
the control characters left a clipboard write's base64 or a window title behind as text. Every message
that quotes the VM's text goes through it: the Claude sign-in's (`claude_code_login_said`), gh's
(`github_projects_login_text`, `_status_said`, `_token_said`) and `aw code`'s SSH failure. Covered by
`tests/unit/test_text_filter.py`, and by the sign-in tests, which feed both flows escape sequences.

**`plain_summary(summary)`, `plain_events(callback)`** — what a module returns as warnings or
deprecations, and a failed module's message, are its to choose, and a VM's root makes every module there
answer what it likes; ansible-core turns them into summaries that Display prints as `[WARNING]`,
`[DEPRECATION WARNING]` and `[ERROR]` lines, raw, on the screen - stderr, which the live region lets
through - and in the run log. `plain_summary` rebuilds such a summary (a frozen dataclass of events) with
every string through `visible_text`, so no bidi override reorders a `[WARNING]` line either; inside
`plain_events`, a stdout callback's `_handle_warnings` and `_handle_exception` read the current result's
summaries that way. Both stdout callbacks wrap the two methods in it, so every hook prints them plain;
`agent_warehouse` also passes a diff's text - a file as the VM holds it - through `plain_text`, which
keeps the file's own characters. Covered by `test_attention_callback.py`, which runs a stand-in module returning escape sequences through both
stdout callbacks, by `test_deploy_live.py`, which runs it in a live deploy, and by `test_status.py`'s
test of the status callback's hooks.

**`visible_text(text)`** — `plain_text`, then every Unicode format, line or paragraph separator (bidi
controls and zero-width characters among them) replaced by a space, its lines, tabs and indents kept: a
line that reads in the order it was written. What every live run keeps of a report's lines
(`lib/claude_vm/ansible/engine.py`, §7.5). Covered by `tests/unit/test_text_filter.py`.

**`one_line(text, limit=120)`** — `visible_text`, which removes every control character but tab and
newline (a carriage return is removed, not made a space), then each newline and tab replaced by a space,
runs of spaces collapsed, and the whole cut to `limit`, ending in "…", or never cut with `limit` none; what
a VM printed is passed to it as it is. What `aw status` keeps of every value a VM or Proxmox supplies, so
none starts a line of its own in the report or in `--json` (§7.7), and what every live run keeps of a
command's line or a test's name. Uncut, `one_line(none)`, it is how the playbooks and the roles quote what
a VM or a tool printed - a failed module's message, a logout's stderr - in a message of their own.
Covered by `tests/unit/test_status.py`, over a corpus of hostile values, and by `tests/unit/test_text_filter.py`.

**`full_stop(text)`, `retry_line(text, command)`, `and_list(items)`** — the words those messages are built
with, each written once. `full_stop` ends a quoted reason's sentence: as it is when it ends in `.`, `!` or
`?`, else with a `.`, since a module's message often has none of its own ("One or more items failed") and
one that has must not get a second. `retry_line` is that sentence, then `Retry it with: <command>`, the
command ending the line with nothing after it, which would be pasted along with it; a sign-in's failure that
already names its command is said as it is, which the sign-in playbooks decide before they call it.
`and_list` says a list as words do: `alpha`, `alpha and beta`, `Claude, GitHub and Tailscale`, `""` for
none, in `aw deploy`'s opening message, `aw init`'s report and `aw status`'s items. Covered by
`tests/unit/test_text_filter.py`, and the messages by the sign-in tests, which pin them.

**`banner(body, title, host='', topic='')`** — the `#` block that sets a moment the run waits for the
person apart from the task output around it: a rule 80 columns wide (the terminal's width when that is
narrower), a title line naming the VM and the sign-in, the rule again, then the body, never wrapped so a
URL or a command stays whole to copy, and a last newline, so that a prompt's last word (`Code`,
`Answer`) starts a line of its own: a `'\n'` written in the Jinja of a folded YAML scalar reaches the
screen as a backslash and an `n`. Every part goes through `plain_text`. The prompts call it as a filter,
the stdout callback (§7.5) by importing it. Covered by `tests/unit/test_text_filter.py`.

**`systemd_arg(value)`** — a value as one argument of a systemd unit's `ExecStart=`, for Remote Control's unit:
systemd reads a unit by rules of its own, not a shell's, and expands `%` specifiers and `$` variables inside
quotes too, so a shell's quoting (`quote`) is the wrong one. A plain word stays as it is, so every unit of
plain words renders as it always did; anything else is put in double quotes with `\` and `"` escaped and `%`
and `$` doubled. A control character is a `ValueError`: no quoting carries a newline into a unit. Covered by
`tests/unit/test_text_filter.py`.

These are `lib/claude_vm/text.py`'s (§7.10), stdlib only, which the engine, the agents' server and `aw status`'s
model import; `page_opener` and `controller_run` with its state are `lib/claude_vm/desktop.py`'s, and the sign-ins
open a page with `page_opener` (`guest/signin/`, §7.27). Until 3.0.0, `filter_plugins/text.py` and
`filter_plugins/desktop.py` give them to the 2.x playbooks as filters, and `controller_run`, `controller_run_state`,
`plain_summary` and `plain_events` serve only those playbooks and the 2.x callbacks.

## 7.6 `lib/claude_vm/sessions.py` and `claude_config.py`, and the session modules — the session handoff

What `aw code` carries of this machine's Claude Code sessions to a VM
([§4.9](lifecycle.md#49-aw-code-one-vms-window-with-the-sessions-and-the-repository)), and what `aw destroy` brings
back of a VM's own before deleting it ([§4.5](lifecycle.md#45-aw-destroy-confirm-save-release-delete)).
The decisions are `lib/claude_vm/sessions.py`'s (§7.10), and a refusal is a
`ValueError`; `engine/handoff.py`, `engine/destroy.py` and `guest/export.py` call them. The modules of
`playbooks/library/` read and write the files on the VM, carried there by the helper (§7.27); the functions here
decide from what they read, and touch no file. What the modules have in common is
`playbooks/module_utils/agent_warehouse.py`'s, sent with each (§7.10): a session's ID, matched whole;
the manifest's format and its reading, and a file's digest as the manifest records it; a transcript's line
as the object it holds; the folders directly in a folder, never through a link; a version's order; the
user's own processes, from `/proc`; and the one rule of what is a `claude`, which `claude_sessions_info`'s
open sessions, `git_checkouts_info`'s `busy` and the probe's count (§7.7) all ask: the program or its
first argument named `claude`, or either one Claude Code's npm package, so that npm's bin, run through its
`node` shebang, is one too.

**`claude_sessions_info`** — the transcripts under `<dir>/projects/<folder>/<id>.jsonl` of a Claude
Code configuration directory, written in the last `days`, named in `ids`, or with `all` every one: per
session its folder and time, its first `cwd`, the newest `version`, the last `gitBranch`, whether
it holds a user or assistant message, whether it has `tool-results/`, `subagents/` (and its bytes) or any
folder beside it, and the
pid of a live `claude` that `sessions/` says has it open - one whose command line, from `/proc` or `ps`,
is still claude's, never a pid another program took since its entry was left; and that registry
whole, whatever the transcripts (`registered`): the VM's, for which copies a `claude` there has open.
Every complete line is parsed and only those values kept, so nothing that was said comes back. Past 16
MiB of transcripts in all, they are read in 16 MiB parts, cut at line ends, by up to eight processes
forked from the module's own - forked, since Ansible runs a module from a zip a new interpreter could not
import it from - and each transcript's parts put together in order, to the same values; where the
processes cannot be had, the module reads every part itself and warns. With
`manifest`, `aw code`'s on that machine, whether it was copied there (by ID, in whatever folder it is
now) and whether it is still the copy as written (by digest); with `memory`, the folders whose auto
memory folder holds a file; with `repo_paths`, `githubRepoPaths` from Claude Code's `.claude.json`, and
nothing else of that file; with `claude`, the version of the first of those executables there is - only
those, never `PATH`; with `mirror`, the bytes the session copy's mirror there holds of each session (its
transcript's, with its tool results, and its subagents'), what the bound counts out, each file counting no more than
it holds on disk, so a sparse one made to look large counts for little. A manifest of another format than `claude_sessions_copy` writes reads as none. Run
here and on the VM.

**`git_checkouts_info`** — for each directory asked about, or else each checkout directly inside one,
the checkout's top level and `origin` URL as configured, never as a `url.<base>.insteadOf` rewrites it,
and without what precedes the host, which can be a token; each path and branch as written, never with
its `~` or `$VAR` expanded; with `status`, whether `git status --porcelain --untracked-files=normal
--ignore-submodules=none` prints nothing, whatever the checkout's config would hide, the branch and `HEAD`, and whether a
branch, remote-tracking branch or tag holds `HEAD`'s commit (`head_kept`); with `branch`, that branch's
commit and the remote, branch and commit it tracks, after `git check-ref-format --branch` and a refusal
of a leading `-`, since the name comes from a transcript; with `target`, a full commit ID, the paths git
does not track that a move of the tree to it would replace (`overwrites`: what it adds where something
is, or a file where it has a folder, unless `HEAD` tracks that and the move removes it); with `busy`,
the pids from `/proc` of this user's `claude` processes working inside; with `work`, for `aw status`, what
of the checkout's work is on no remote or not committed: its worktrees (`git worktree list --porcelain`,
wherever they are, the Claude worktrees under `.claude/worktrees/` among them), each dirty or not,
untracked files included, and the commits only a detached `HEAD` holds (`rev-list --count HEAD --not
--remotes --branches`); each local branch's commits on no remote (`rev-list --count <branch> --not
--remotes`), which covers a branch with no upstream; and its stashes. Nothing is fetched, so "no remote" is
as of the checkout's last fetch. Every command is `git --no-optional-locks`, which takes no index lock.

**`claude_sessions_copy`** — each session's copy on the VM, from the mirror rsync left: its complete
lines with the four edits and nothing else (the memory folder in `prompt_snapshot` attachments, the
session's `tool-results/` folder in user entries, a cleared `worktree-state` after a bound one, a
`relocated` entry last), 0600 in 0700 folders, with the mirror's time while that is within 14 days and
the time of writing otherwise, renewed at 14 days (Claude Code sweeps a transcript at 30), its
`tool-results/` after it, each file at the transcript's time - the sweep takes tool results by their own
age, and rsync brings the other machine's - and compared by size and digest, never by time; with
`subagents`, its `subagents/` too, each transcript there with the first two edits and neither appended
entry, each file written by the same rule as the copy under the manifest's `subagents` record and at the
copy's time; the manifest's `made_from` record (below) holds what each such file was made from, and while all of
it still is, the file is not read again. Claude Code's records of the requests it
sent stay as they are: a resume sends the recorded prompt, never them. A copy is written where there is
none, or where it is still what the manifest says the last run wrote; one that is already what would be
written is left, and any other is the VM's and left too, said as continued when nothing new came from
the other machine and as diverged otherwise - and so is one that is gone while its ID is in another
folder of the VM's, where `/cd` moved it (`held` names that folder), unless the copy there is the
module's own, still as written: the session moved on the other machine, and its copy moves with it.
The manifest is written after each copy. Beside each digest it records, under `made_from`, what the copy
was made from as it was when last written or found as it would be: the mirror's size and time, the copy's
size, time and inode, and a digest of the rest of what the edits take (the checkout, the memory folder,
the folders, and `EDITS`, the edits' version, which `test_session_handoff.py` holds to their source).
While all of it is still so, the copy is taken as unchanged without either file being read - the most of
a run with nothing new, against reading, editing and digesting every copy twice. A key of its own keeps
the manifest's format: an earlier version reads the digests as before, and one that writes the manifest
leaves `made_from` out, so each copy is read once more. The same record holds, by its own path, what each file of
a session's `tool-results/` and `subagents/` was made from, so one unchanged at both ends is neither read nor edited
again. Sessions in neither `sessions` nor `keep` leave the
mirror: `keep` names those left out for now - by a newer Claude Code, a claude there holding them, the bound - so
that the next copy sends only what they gained. Where the mirror is a link, or the manifest's folder anything but a
folder, nothing is read, written or pruned (`refused`), and a file or link of the VM's where a copy's folder goes
leaves that copy, or that part of it, as it is. Check mode writes nothing.

**`claude_config_info`** — what of a Claude Code configuration directory `aw code` carries beside the
sessions, by name, size and SHA-256, never what a file holds: with `memory`, each folder under `projects/` whose
`memory/` holds a file, to its files - plain files only, never through a link, no name with a dot first or a control
character, at most 4 folders deep, and a folder past 1000 files or 16 MB left whole and named in `memory_over`; with
`repo_paths`, `githubRepoPaths`, read by the one function `claude_sessions_info` reads it by; with `instructions`,
`CLAUDE.md` and the files of `rules/`, and the paths `CLAUDE.md` imports with `@`, by name; with `settings`, the
names at the top of `settings.json` and the values of the settings asked for alone, each part of a key read part by
part by its own name, and the parts not asked for by name; with `plugins`, the user-scope plugins enabled here and
each marketplace's GitHub repository, from Claude Code's files. Run here, under `no_log` - and on the VM with
`plugins_there`, where it asks the first of `claude`'s paths there is, `claude plugin list --json` and `claude plugin
marketplace list --json`, for the user-scope plugins and the marketplaces it has. With `history`, the lines of
`history.jsonl` of those sessions, at most 8 MB of them (`history_over`); with `extensions`, the files of the
user-level extensions but `skills/synced/`, none past 2000 files or 64 MB (`extensions_over`); `rules/` likewise
none past 1000 files or 16 MB (`rules_over`). A link where a file or folder would be carried, and a file or folder it
could not read, is named in `unread` by its path, never taken for gone; where the directory is not there at all,
`missing` says so and nothing is read.

**`claude_config_carry`** — the one writer of what is carried beside the sessions, on the VM: each file of `files`
from the mirror rsync left, and each of `generated`, at its path under `~/.claude`, which must be under one of the
run's `scopes`, each of a form the module knows (a project's `memory/` folder, `CLAUDE.md`, `rules/`, the
extensions' folders and `keybindings.json`, never `skills/synced/`), by the copy's
rule under a manifest of
its own (`claude-config/manifest.json`): written where there is none or where it is still what the last run wrote,
left where it differs, and once it is no longer asked for under a scope of this run, removed while it is still as
written - but at or below one of `held`, what this machine could not read. `appended` adds a line to a file as it is
written, once. No link is followed on the way to a file or in its place; files are 0600, or 0700 where the mirror's
can run (a skill's script), and folders made 0700, each file written through one beside it; the manifest is written
after each, an item recorded only once it is written; an item whose write or removal fails is named in `not_written`
and the rest go on, and the task never fails the run; a file planned that rsync did not bring is never removed; where
the mirror is a link, or the manifest's folder anything but a folder, nothing is read or written (`refused`). Check mode writes nothing, and nothing of a
file is returned. Sources that are no longer asked for leave the mirror. With `settings` (under `no_log`), each
settings item by the same rule in `settings.json`, its digest in the manifest's `settings` record: every other key
kept, the file replaced through one beside it as two-space JSON, 0600, and a file that is a link or no JSON object
left whole; an item recorded that is no longer one of `items` is removed while still as written, unless the role
writes its key now (`managed`), and nothing while this machine's file could not be read. With `history`, each line
`history.jsonl` lacks by its session and time, appended in whole lines after ending a last line left unfinished,
never through a link.

**`lib/claude_vm/claude_config.py`** — the decision for both, pure as `sessions.py` is.
**`claude_memory_plan(memory, here, there, here_dir, dest, note)`** pairs each repository the VM has a checkout of -
by its GitHub origin there, of two the one named after it - with the memory folder here of the checkout here whose
origin names it, Claude Code's folder for that checkout's top level, and of two such folders that hold notes neither
(`ambiguous`), nor a folder Claude Code names two checkouts here by (`shared`: `my.app` and `my-app`); it returns the
folders, the files with their paths in the mirror and under the VM's `~/.claude`, their scopes, what of them was not
read here (`held`), and the note **`memory_note`** writes, where the other machine's checkout and memory folder are on the VM,
with `NOTE_LINE` to append to `MEMORY.md`. The checkouts here are those **`claude_config_paths(repo_paths, there,
more)`** names: the paths `githubRepoPaths` lists for the VM's repositories, then the copied sessions' first
directories. **`claude_config_rsync(plan)`** is rsync's list. **`claude_settings_plan(found, managed, extra)`**
carries the settings of `SETTINGS`, the parts of `SETTINGS_PARTS` and `extra` (`claude_settings_sync_keys`), never one
the role manages (`managed`, handed to the writer, whose sweep removes an item an earlier run carried that is no
longer one) and never one of `SETTINGS_NEVER`, and no item at all where the file here could not be read; and names what stays and why (`role`,
`program`, `never`, `other`); **`claude_settings_asked`** is what the reader reads values of, and **`claude_settings_refused`**
the names of `extra` never carried, which the read task refuses first. **`claude_plugins_plan(here, there)`** is
which plugins to install on the VM and which marketplaces to add for them: one there already is left, one whose
marketplace is missing there and is no GitHub repository is left and named, an ID that could read as an option is
left, and nothing where the VM's Claude Code did not answer (`unread`). **`claude_history_plan(lines,
projects)`** is the history lines to append: those of the sessions copied, `project` the VM checkout, in time
order. **`claude_config_plan(here, here_checkouts,
there, here_dir, dest, options)`** is the one entry point: the parts its options turn on, as one plan for the
writer, with `held`, each path the reader could not read, and, where this machine's directory is not there at all, no
scope and no settings item, so that nothing on the VM reads as gone.

**`claude_sessions_fetch`** — run on the controller, for `aw destroy`'s save: `tar -cf - -T -` on the
VM over SSH (`ssh` given as user, host, port, key and Ansible's SSH arguments, with `BatchMode`; none
where the VM is this machine, as in the tests), the names on stdin each after `./`, so that none reads
as an option, and the stream unpacked by Python's `tarfile` into a folder it creates: plain files and
folders only, at the names asked for - `<folder>/<id>.jsonl`, `<folder>/<id>`, `<folder>/memory` -
or inside one of the folders, with no `..`, absolute path or empty component, no part that starts with a
dot or holds a control character, none over 255 bytes and none deeper than 16, never through a link
(`O_EXCL | O_NOFOLLOW`, in folders it made), 0600 and 0700, with the archive's times. A link, hard link,
device or pipe is left out and named in `left_out`, the first 50 of them. It fails on SSH or tar failing,
an archive cut short (a byte count that is no number of 512-byte blocks: `tarfile` reads one cut after its
first header as one that ended), a name asked for that did not arrive, or past a bound: `max_bytes` of
files written (`destroy_sessions_max_size`, made bytes by the `claude_sessions_cap` filter), twice that and
64 MiB of stream, 200 000 entries, a pax header or GNU long name over 1 MiB - `tarfile` reads one whole into
memory, so a `TarInfo` subclass refuses it in `_proc_member`, before it is read - and a sparse file, whose
map can be as long as the VM makes it. Its own error, `Stopped`, is no `tarfile` error, some of which
`TarFile.next()` takes for the archive's end. Nothing of the content is returned.

**`claude_sessions_plan(sessions, here, there, version, repo_paths, dest, wanted, project, vm, open_there, cap, subagents, mirrored)`** —
the decision as data: `sessions` to copy, each with the checkout it continues in and the memory folder
its prompt is pointed at; `files` for rsync; `newer`, `ambiguous`, `twice` (an ID in two folders here)
and `open` (one a `claude` on the VM has open, given as `open_there`), one of no repository the VM
has in none, and `newer_version`, the newest version those left as newer were written by; under `cap` bytes (`claude_sessions_sync_max_size`, 0 for none) `--session`'s own and then
the newest while they fit, each with its subagents' bytes while `subagents` (`claude_sessions_sync_subagents`)
sends them, each counted by what the VM's mirror (`mirrored`) lacks of it - a transcript shorter here than
there whole, and each part of what the mirror reports counting for no more than that part holds here, a value that is
no count for nothing - the rest in `over`, with `bytes` and `over_bytes` what is sent and what is left; `mirror`, each
session of a repository the VM has, sent this time or not, whose copy in the mirror stays; and with
`wanted` (`--session`), its entry and the `problem` that refuses it, or `""`. A session's repository is
its first directory's origin, else its gone worktree's checkout's, else `githubRepoPaths`; the VM's
checkout of it is the one whose GitHub origin names it, of two the one named after it. The plan reads
an origin through two functions of `sessions.py` that no template calls, so neither is a filter:
**`git_repository(url)`** is `owner/repo`, lowercased, of https, ssh and scp-like URLs and local paths
alike, the host not compared: this machine's side, where a clone may reach GitHub by an SSH alias.
**`github_repository(url)`** is the same of a GitHub origin only, and `""` of any other: the VM's side,
whose checkouts `aw deploy` cloned from GitHub, so that a local path or another host's repository there
claims nothing. **`projects_dir(given, home)`** is the projects directory on a VM - `vm_projects_dir`, else
`projects` in the VM user's home, without a trailing `/` - as configure's alias, `aw code`, `aw status`,
destroy's save and the roles that clone into it and start Remote Control there all name it.
**`just_code_dir(projects, given)`** is `aw code`'s own directory on a VM -
`editor_files_dir`, else `.agent-warehouse` in the projects directory - for code.yml and for
destroy's save, which reads the manifest there. **`claude_project_folder(path)`** is Claude Code's folder name for a path - every character
but an ASCII letter or digit as `-` - refusing one over 200 characters, which Claude Code shortens with
a hash of its own. **`claude_session_dirs(sessions)`** is the directories to ask git about for them:
each first directory, and the checkout of a Claude worktree's, which a gone worktree leaves behind.
**`claude_sessions_listed(rows)`** is `aw code`'s words for the sessions it left out, each
`[before, ids, after]` that has IDs, each ID by its first eight characters as `/resume` lists them.

**`claude_sessions_saved(sessions, memory, dest)`** — what of a VM's sessions `aw destroy` saves into
`dest`, from `claude_sessions_info`'s reading of the VM with its manifest: every session that holds a
message and is not a copy still as `aw code` wrote it, with the folder beside it, and every auto memory
folder. A folder not named as Claude Code names one or an ID that is not a session's - the VM's to make
up - is left out and counted in `refused`, never handed to tar. Returns `files` for
`claude_sessions_fetch`; `sessions` for `sessions.json`, each with its first directory, branch, last
write, the version that wrote it (its digits alone), whether it began on the VM, and the `claude --resume
<path>` that continues it, the path quoted; `newest`, the newest version, which resuming them needs at
least; `started` and `continued`; and the `memory` folders. **`claude_sessions_cap(size)`** is
`destroy_sessions_max_size` in bytes, a size as `vm_disk_size` is written (a number alone is gigabytes),
and 0 for a value that is none, which `destroy.yml` refuses before any VM starts.

Covered by `tests/unit/test_session_handoff.py`, with real git checkouts and canned transcripts, by
the window step's runs in `tests/unit/test_code_session.py`, and by destroy's release play, run in
`tests/unit/test_release.py`.

## 7.7 `lib/claude_vm/status/` — aw status's model and its run

`aw status` (`lib/claude_vm/cli/status.py`, §7.20) runs this subpackage's engine in its own process: with the settings
`cli/status_inputs.py` works out from the fleet's files, no Ansible asked and nothing kept, and with the fleet read
from the pool and each member's record by `cli/status_pool.py`
([§16.4](engine/4-engine.md#164-engine--the-workflows-one-module-a-verb)); with more than one host, and no host nor VM
named, a child of the program for each host, drawn as one report (`status/hosts.py`). Read-only, it changes nothing
([§4.6](lifecycle.md#46-aw-status-read-only-drawn-live)). Until 3.0.0, `tools/status` runs the same engine over the
2.x inventory, its settings asked of Ansible (`status/settings.py`).

**`status_fleet(listing, tagged, requested, ...)`** — the fleet the engine
found, as data: this project's VMs with what the listing, their config and their agent said, each marked
`read` or with why it is not (`node`, `nameless`, `duplicate`, `name`); the other VMs as totals only; the
storages with this project's share of each (`status_storages` picks them); the template; the aliases in
the managed SSH file (`status_aliases`); the names given that match no VM; and the settings the report
needs. A VM is dated by its disk's `ctime` in the storage's content: a clone's config carries the
template's meta `ctime`, as a live Proxmox VE 9.2 showed. The template is dated the same way, since one made from a
clone - a golden, or one of your own - carries its source's `ctime` too; its config's own is kept to know a VM that
carries it. **`status_vm_api(results, now, since)`** — one
VM's own GETs as the report keeps them: its state, a day of CPU in twelve buckets (Proxmox VE 9 keeps a
point a minute, 8 one every twenty) and the last hour's CPU pressure (9 only), each from `since`, when the
VM was made, on - Proxmox keeps a VMID's history, and an ID used again carries the deleted VM's - the root
filesystem from the agent, the OS, and the settings waiting for a restart. `status_report` takes memory in
use from the VM's own `/proc/meminfo` where it was read over SSH: Proxmox's figure counts the page cache as
used, twice the VM's own on a live VM.
**`status_system_read(result)`** — what the probe read of a VM's system, its fields alone, or none when it
was not read. **`status_work_read(result, directory)`** — what the probe read of a VM's
projects directory, per checkout: its worktrees, its commits and branches on no remote, the commits on a
detached `HEAD`, the worktrees with changes not committed and its stashes; WORK says them per checkout and
never "clean", since a checkout outside the directory, and not a worktree of one in it, is not seen. **`status_refusal(message)`** — which refusal ssh's message is, `changed` (a host key other
than the one held here), `unknown` (none held), `timeout`, `refused` or `denied`, read from the whole
message before it is cut: ssh's banner for a changed key runs past the 120 characters a value keeps.
**`status_clean(value)`** — every string in a value `one_line` (§7.4), the roles' lines and a node's
`grant` lines, which carry a command, to 400 characters and every other field to 120.

**`status_report(found, read_at, now, live=False)`** — the report's model from what every host found:
the VMs, the storages, the template, what each VM said over SSH, the attention items ranked "not read",
problem, to do, and the exit code, 2, 1 or 0, from the highest. A role's own line is an item of that
role's (`source`), drawn after its name as NEXT STEPS draws it. With `live` a value not read yet is pending, and nothing is ranked: the
model of a frame drawn while the run goes on. **`status_text(model, color, reading, glyph,
cols)`**, `tui/status.py`'s — the report
as text, every line within 100 columns, or within `cols` for a live frame, where
`glyph` marks each pending value. A VM's name longer than its column - 13 characters, 11 under ATTENTION - is
cut to end in "…" in every section, so a cut name is never read as another VM's whole one. The same functions
draw the frames and the finished report.

**`status/lines.py`** — what a VM's sign-ins leave to do: `github_login_report` and `tailscale_report`, each the
line and whether it leaves something to do, called by `aw status`, which works out the state its own way
(`status/found.py`), and, until 3.0.0, by the 2.x roles' own reports (`login_report.yml`, `report.yml`, through
`filter_plugins/status.py`), so NEXT STEPS and the report never say two things of one VM.

**`status/engine.py`** — the run: the screen (`Screen`, the outline, then each VM as what is read of it lands, in the
region every live output shares, §7.8, the lines its frame leaves out said to be "shown when the run ends"), the
Proxmox GETs (`Proxmox`, eight at a time, each result in the shape a `uri` task registers, so the model reads either),
and the order of it all - through the Proxmox host, the route settled before the probes, the hop's login by the first
VM that takes it, each VM's line asked of its ssh before its probe, and the hop's words after them for a VM that did
not answer (`settle_route`, `hop_login`, `through`, `held_to_route`, `recheck`;
[§4.6](lifecycle.md#46-aw-status-read-only-drawn-live)). The login's line, which a pool thread writes into the
settings, may land after the fleet first does: the fleet is landed again on the main thread once the probes are
joined. A VM's options that cannot be split into words are its own line, never the run's end, and a Ctrl-C ends every
probe (`reach.end_all`) and every ssh of the hop's (`route.end_all`) before the run ends at once. Nothing that starts
an ssh runs on the main thread, where Python raises a Ctrl-C's `KeyboardInterrupt` and could raise it between an ssh's
start and its record: the route's settling and `recheck`'s calls of the hop are asked of the pool, the main thread
waiting a tenth of a second at a time (`_off_main`), since where Python's locks are a mutex and a condition (macOS) a
signal wakes no wait without a limit.
`Display` is the three things the region asks of Ansible's: a lock, `display()`, and the
run's log in Ansible's own format; a warning Ansible gives while it reads the
settings goes through it too, or it would land inside the frame. When the run ends the region is erased and the
finished report printed once - in colour on the screen, plain in the log - or, under `--json`, the JSON alone on
standard output and the report to the log, without even `tools/run-logged`'s line naming the log (`STATUS_QUIET`),
since whatever reads the report reads standard error for what the run warned of.

**`status/settings.py`** — `tools/status`'s settings, asked of Ansible in this process (its `VariableManager` and templar, as
`tools/settings` asks them), or from the snapshot [§4.6](lifecycle.md#toolsstatus--read-only-drawn-live) describes: nothing of Ansible's precedence is written again.
`aw status`'s are `cli/status_inputs.py`'s, worked out from the fleet's files.
What is the same for every VM is rendered once for a placeholder host, whose name is replaced in what comes back; a
VM with a file in `inventory/host_vars/` is rendered as itself.

**`status/reach.py`** — one connection per VM: `ssh` with `status_ssh_args` first, then the inventory's own ssh
options, port and key, BatchMode, the same ControlPersist, or `docker exec` or the local interpreter for a host of the
inventory that says so. Once a run has ended (`end_all`), every connection still open is killed and none is made:
each is started and recorded in one step under the lock `end_all` takes, as `route.py`'s ssh is, so that one being
started as the run ends is waited for and killed with the rest. `end_all` takes that lock and kills with the
interrupts held off (`proc.py`'s hold, [§7.10](#710-libclaude_vm--the-package-its-rules-and-the-modules-at-its-top)), its loop a
function of its own. A mask is a thread's own, so every thread of the probes' pools holds them off from its start
(`engine.py`'s `_pool`, `proc.held`), and what such a thread starts, a connection or `route.py`'s `ssh`, takes them
unblocked (`proc.unheld`): a second Ctrl-C then waits for the hold's end and never lands between the lock's take and
the end's. `end_all` waits 2 s for the lock at most and ends a copy of the connections whether or not it took it, so
that a lock an earlier raise left held never hangs the end after it. `hosts.py` starts and stores each host's read,
and its reader, in one step inside that hold, the reader keeping its mask, and its reads of every host are a function
its `try` calls, so that its Ctrl-C handler ends the children whatever point the Ctrl-C comes at (CPython 3.14
leaves a loop's back edge out of the exception table:
[§16.8](engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run),
`tests/unit/test_aw_back_edges.py`). The script sent is
the probe and the two files of `playbooks/module_utils/` it imports, held in memory under their own names. Root
through `ansible_become_exe` by its path: `sudo -n`, and only where that is refused the VM user's password on stdin.
The first line of what is sent after a password is a mark the bootstrap looks for, so a `sudo` that asks for none,
leaving the password unread, never hands it to Python, whose syntax error would say the line.

**The probe** (`playbooks/module_utils/status_probe.py`), the one program of status's on a VM, started as root, a
child that has become the VM user making that user's reads: the OS and the running and newest kernels, the reboot flag
and the packages that set it, the load, memory and uptime, the upgrades apt's simulation (`apt-get -s`, which takes no
lock and refreshes nothing) would make and how many are security ones, the user's own claude processes (by the
session modules' rule, §7.6) and each editor's windows, a process of the user's counted once, under the first editor
whose `server` match in the editors list it meets: the probe cannot import the core, so the engine hands it the rows'
matches as its `editors` (`editor_servers`, §7.10). They are kept by the editors list's keys in `editor_windows_by` -
not among the keys `aw status --json` promises, which keep `vscode_windows` and `editor_windows`, every editor's
together - so the reboot item names each editor's windows as the editors list names it. Claude Code's state, gh's
login and each checkout's work (`module_utils/git_checkouts.py`, the reads `git_checkouts_info` makes too); Tailscale's
as root, the role's markers being root's. Every read runs in a thread of its own with its own time limit - one that
runs out is said by name and the rest still land. One JSON document a line on standard output: a first line that it
started, what it read but apt's upgrades the moment only that is left, and the whole.

Covered by `tests/unit/test_status.py` (the model, a hostile corpus, the 100-column limit, the screen driven in
process with a stand-in terminal, and the engine against the fake Proxmox) and `tests/unit/test_status_live.py` (the
real engine at a pseudo-terminal: a window it fits, a short one, a narrow one, a resize each way, Ctrl-C, a dumb
terminal, a pipe, and a warning of Ansible's above the frame), and `tests/unit/test_status_vms.py` (the probe on
fixture trees and held to its reads, the reads inside stand-in VMs and that they change nothing there, the engine
held to the roles' own tasks state by state, and the host key's options and refusals), and
`tests/unit/test_status_work.py` (the checkouts' `work` over real throwaway repositories, which it leaves as they
were), and `tests/unit/test_status_settings.py` (what is kept, what it may not hold, and when it is believed).

## 7.8 `lib/claude_vm/tui/` — every live output

`aw status`'s report (§7.7), every run of `aw` (`runs/view.py`, §7.25) and the repository's tasks drawn in parts
(below) are drawn the same way, with the same code, so each
new live output adds only what it shows. Two modules hold what they share, and `lib/claude_vm/text.py`'s
`plain_text` and `one_line` (§7.4) clean everything a VM said before any of it is kept.

**`live_region.py`** — `LiveRegion(display, frame, route, more)`, the region at the bottom of a terminal
that a stdout callback hands a frame function, `frame(cols, rows, glyph)`, returning its lines already cut to
the width. `can_draw()` says whether stdout can take one: a terminal, `TERM` not `dumb`, UTF-8 for the
glyphs. `start()` takes the terminal, from the main thread, which alone may set a signal handler; `redraw()`
draws; `spin()` redraws ten times a second for the spinner, under `Display`'s lock; `finish()` erases it for
good, and runs at exit, Ctrl-C included.

- **Drawing.** One write per redraw, inside synchronized-output marks (`CSI ?2026`), the cursor moved up
  exactly the lines drawn and nothing else, so no line may wrap: a frame taller than the screen keeps its
  top and its last line, with `more` saying how many it leaves out. A screen under 4 rows or 20 columns
  gets no region, since one as tall as the screen would scroll each redraw. The cursor is never hidden.
  Each write and its count of the lines it drew hold a Ctrl-C, a SIGTERM and a SIGHUP off between them
  (`uninterrupted`), by handlers of their own that take note of each and, once the count is right and the
  handlers in place before are back, raise each again in the order it came, so a default still ends the process
  there: a `KeyboardInterrupt` in that gap left the count stale, so the erase that followed missed the region,
  which stayed on the screen above the run's last words, and a program that raises from its own SIGTERM or SIGHUP
  handler (the engine's run, [§16.8](engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run))
  left a frame's remains there, or wiped lines said above it. A signal ignored, as `nohup` leaves SIGHUP, stays
  ignored. A signal mask would not do: it holds the signal in one thread, the kernel hands it to another, and
  Python raises it in the main thread all the same.
- **Everything else above it.** It wraps `Display.display`: each call erases the region, prints, and draws
  it again, under `Display`'s lock, so every write to the log takes the locks in one order. A route, given
  the call's keyword arguments, may send it to the log alone (`log_only`), which a live run does with the
  stream. A forked worker's display goes over the queue to the process that started the region, which alone
  draws.
- **Prompts.** `Display.prompt_until` (a `pause`) prints its prompt through `display` and only then takes
  `Display`'s lock to read the keys (ansible-core 2.22), and a `vars_prompt` reads with `input()`
  (`Display.do_var_prompt`). Both are wrapped: the region erases and pauses itself before the prompt and draws
  again once it returns and the run has worked half a second more (`SETTLE_SECONDS`), so questions one after
  another show no frame between them; the spinner draws nothing meanwhile. A program's own
  question steps it aside the same way, inside `aside()`, which the wrappers use too.
- **The terminal.** Its echo is off while the region is up, and on for a prompt and at the end: an Enter
  typed during a run would move the cursor under the region, and the next redraw would leave a copy of it
  behind. Meanwhile it keeps at a Ctrl-C what it has not read yet (`NOFLSH`), where it would throw away a line
  said above or part of a frame - macOS all it holds unread, Linux what it holds past its line discipline's
  buffer - and the keys typed unseen before it are thrown away all the same (`discard_typed`), as the terminal's
  own Ctrl-C threw them away: the hold of the terminal (`change`) takes the Ctrl-C from the Python handler in
  place, throws them away, and hands the signal on, or leaves a handler that throws them away itself (the new
  engine's ladder). For a prompt and at the end the settings are put back exactly as found - at the engine's
  run's end with `NOFLSH` kept on until its summary and NEXT STEPS are said (`finish(kept=True)`, then
  `release()`). Each change is made only while the process is the terminal's foreground, SIGTTOU held off, so
  that a run a shell put in the background leaves the shell's settings and is not stopped again by one (`_unstopped`
  holds it and puts it back by `_signal`'s own call, with no Python frame between where a handler could raise, so no
  raise leaves SIGTTOU blocked in the thread); and each
  change back (`put_back`) with a Ctrl-C, a SIGTERM, a SIGHUP, a Ctrl-Z and a `Ctrl-\` held off till it is made
  (`uninterrupted`). A Ctrl-Z while the region or a question holds the terminal, at its default, is the hold's too: the
  region erased, the settings put back as found and what was typed and not read thrown away with them (`TCSAFLUSH`),
  so that none of it reaches the shell's line or its history, then the stop; once the process goes on in the
  foreground (`fg`) its mode is made again, the region drawn below the shell's lines and a question's words written
  again; in a process forked from the hold's and not yet exec'd it does nothing, so such a child is never stopped by
  it. A `Ctrl-\` at its default the same before the quit; a handler of the program's own (the engine's ladder,
  which ends the run on it as on a SIGTERM) is left in place. A
  change of the terminal's settings that a signal interrupts is made again (`set_terminal`):
  `TCSADRAIN` waits for the output to drain, a signal whose handler raises nothing (a first Ctrl-C, a hold's note,
  a resize) ends the wait with `EINTR`, and `termios` does not try again itself; taken for no terminal, it dropped
  the settings to put back and left the echo off for the prompt. A resize (`SIGWINCH`) pushes the screen into the scrollback and draws afresh, since no count of
  what was drawn holds once a frame meant for the old size has wrapped. `title()` sets the tab's title (OSC
  0) when it changes, and `bell()` rings.

**`choose.py`** — a question with a few answers, asked as a menu picked with the arrow keys: `aw init`'s yes or no
and its choices of a storage or a bridge. A prompt drawn with `screen.py`'s lines, palette and cut, while the region
has stepped aside for it, so there is still one way of drawing: every line cut short of the width, one write per
redraw in synchronized output, the cursor never hidden, the menu erased once answered and the answer said on one
line (`collapsed`), to the screen and the log.

- **The answers ride along in built-in types.** `playbooks/action_plugins/ask.py` asks as `pause` does - the same
  text, the same `user_input`, Ctrl-C then C or A - and hands `prompt_until` a `complete_input` of Enter's two bytes
  and one entry more: `MARKER`, two NULs about a name, and the menu as JSON (`marked`). The prompt crosses from
  Ansible's worker to its main process by pickle, and a class of the project's would need the main process to
  import the project's code: where it cannot - a run without the live display, the unit harness's among them -
  Ansible's results thread, which catches only `OSError` and `EOFError` around its read, dies on the message, and
  the worker waits for its answer for good. Where nothing hooks the prompt, Ansible compares one key at a time with
  the list, which never equals the marked entry: the typed answer works as before. A hidden question carries no
  menu, whatever it is handed: a menu shows its answers.
- **The engine asks it** (`engine.choosing`, around `Display.prompt_until` under the region's own wrapper): a marked,
  shown prompt with no timeout, at a terminal of the run's foreground that can draw (`can_choose`), is asked as a
  menu under `Display`'s lock, as `prompt_until` reads under it; anything else - no menu, a hidden question, no
  terminal, `TERM=dumb`, a run with `-v`, which has no engine - goes to Ansible's own prompt. A Ctrl-C at the menu
  raises what `prompt_until` raises, so `pause`'s continue-or-abort follows.
- **The keys**, read from stdin, never `/dev/tty`, with the terminal's echo, line editing and signal keys off and
  set back however the menu ends (the loop that reads them a function of its own, which the `try` that sets them back
  calls, since CPython 3.14 can leave a loop's back edge out of the `try`'s exception table:
  [§16.8](engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)): up and down in both cursor modes, Home and End, a digit for the answer it numbers,
  an answer's first letter (`y` and `n` for a yes or no), Enter to choose, Esc to decide later. A long list scrolls
  in a window, the hint saying where the marked answer is; the terminal's size is read at each redraw, since
  `prompt_until` runs in Ansible's results thread, where no SIGWINCH handler can be set.
- **The same menu, for the engine** (`asked`): its keys read by a coroutine of the caller's, as a read on the
  run's event loop gives them, several at once or a sequence in parts, and cut as `ask` reads them one at a time
  (`split`); the drawing (`Shown`), the terminal's settings (`raw`) and the keys' meaning are `ask`'s own, and its
  changes of the settings are `live_region`'s `change` and `put_back`, each `TCSAFLUSH`'s, as `getpass` makes them,
  so that a key typed before the menu is never taken and one typed after its answer is never left for the shell;
  the question's words (`above`) are written once the terminal is raw, and the change back is made with the run's
  signals held off and only while the run is the terminal's foreground. The engine's
  questions ask it, reading on the loop, never in a thread
  ([§16.8](engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)); `ask` is unchanged for today's.

**`Output`**, beside it, is what every live output does around its region, whatever it draws: whether to draw
(`can_draw()`, unless the caller decided), whether to colour (the caller's `ANSIBLE_NOCOLOR`), the region, and the
output's own words printed coloured to the screen and plain to the log (`print`). With `to_log`, everything
`Display` prints goes to the log alone - the stream a drawn run replaces - but what is printed inside `say()` and
anything on stderr. The live run's engine and `aw status`'s screen both draw through one, so neither keeps a
copy of that logic.

**`screen.py`** — a line is a list of `(text, style)` segments, the style one of `PALETTE`'s: headings,
bold, dim, and the colours of done, to do, failed, running and waiting. `cut` (to a width, ending in a dim
"…"), `pad`, `right` (a tail aligned to the edge, dropped before it would crowd the line), `render` (in the
palette or plain, `PENDING` drawn as the spinner's glyph), `bar`, `spark`, `fill` (wrapped, never cut),
`duration` and `clock`, and `plural`; and what a run draws, today's (`tui/run.py`) and the engine's
(`runs/view.py`) alike: `MARKS`, a state's mark and style, `cut_head` and `flow`, a summary's head and its parts, and
`report_lines` and `failure_lines`, a report and a failure said whole above the region. A line is measured in characters, one each: a terminal set to draw
East Asian ambiguous-width characters double-wide (`█`, `●`, `·`) wraps a frame drawn with them.

**Runs in parts, and commands.** A recipe that is more than one process - checks one after another, two playbooks -
is drawn as one run, its parts in turn:

- **`tools/live`.** The justfile's `live` runs it with the environment's Python and the run's logging settings:
  `run <stage> [--step <label>] -- <command>` in front of each command of the recipe, `end "$?"` from the recipe's
  trap. It decides first, with the standard library alone, since a fresh virtualenv's first command must work before
  `just install` has put the engine's packages there: it passes the command through - `exec`'d unchanged, the switch
  and the state's path taken out of its environment and nothing else changed, Ctrl-C ignored where it was, and a
  command that cannot run exiting 127 or 126 as a shell's - when there is no terminal, no title, a `-v` in
  `ANSIBLE_ARGS`, no run log (`LOG_DIR=`), no state to carry the run between its parts (`LIVE_DIR=`), or no PyYAML
  and ansible-core. Otherwise it runs itself again
  through `tools/run-logged` under the title's recipe, so a command's run has a log under its rules, and hands the
  command to `lib/claude_vm/ansible/parts.py`, the driver of a run in parts, which `tools/live` imports and 3.0 keeps
  for the repository's own tasks.
- **A command, drawn.** Its child gets `/dev/null` for stdin, one pipe for stdout and stderr, a session of its own
  with no terminal - what would ask at `/dev/tty`, git or ssh as pre-commit fetches its hooks, fails at once and
  says so, where a process group of its own was stopped by the terminal and hung the run - and this environment
  without `AGENT_WAREHOUSE_LIVE`, the state's path or `ANSIBLE_LOG_PATH`, with `NO_COLOR`, `PYTHONUNBUFFERED` and
  `PRE_COMMIT_COLOR=never`. It is one task of its stage's step (`Run.command`), on this machine, named by its
  program past `env` and its settings - a shell running a script by its step; every line it prints goes to the run's
  log through Ansible's `Display`, in the log's format and order, and the last one is drawn dim after the task. A
  part that fails prints its last 40 lines above, whole; one that passes prints its lines that warn, which would
  otherwise be in the log alone. `tools/live` takes Ctrl-C from its first line - a handler, never `SIG_IGN`, which
  the child would inherit; blocked across the re-run through `tools/run-logged`, and taken the moment the handler is
  in again, so none is lost there (where `/bin/sh` is dash, which unblocks it at its first command, it ends the
  re-run instead, and the run's end says it stopped) - and the part reads it once its own handler is in, so a part
  interrupted before its command runs none and says it stopped. The part sends Ctrl-C to its child's group, reads
  the pipe to its end, so the child's last words reach the log, marks its task stopped (`■`) and exits 130; a second
  Ctrl-C ends everything the child started and reads no more of it: its group, and every process the part found
  under the child before the first Ctrl-C went out (`lib/claude_vm/proc.py`, which reads the table `ps`
  prints, each process with its start, so a pid another process has by then is left alone, and leaves out the `ps`
  itself, which has ended by then; a kill stops what it found first and reads the table again for what was forked
  meanwhile, until a read finds nothing new, so a worker forked between the read and the kill goes too; with the interrupts held off around one call by `_signal`'s own call, the block
  inside the `try` that puts the mask back, so that a handler raising in the hold leaves none blocked; the part's
  poller and the live region's spinner are started inside it and keep its mask, so that a second Ctrl-C reaches no
  thread but the part's own, as `proc.py` says of every process that takes the hold), since one in a
  session of its own - ansible-core's task worker, detached by `WorkerProcess._detach`; a nested run's part -
  outlives the group, and a child that ended at the first leaves them under PID 1 or a subreaper, where no walk
  from it finds them; `proc.end_under`, which ends what is under a process and never the process, is the engine's
  ([§16.8](engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)), and nothing of today's product
  calls it. SIGTERM or SIGHUP - a kill, a timeout, the tab closing - is sent on to the child's session,
  which no terminal signals, and to everything under it, since a playbook sends its task worker a SIGTERM on but
  not a SIGHUP, which would leave the worker behind; the region goes,
  the echo comes back, the state is saved said stopped, and the part dies of the same signal. A child a signal ended
  exits as the shell says it, 128 and the signal.
- **The state.** Each part takes over the run's model from the parts before it (`Run.dump` and `Run.adopt`: every
  task, step, report and NEXT STEPS record, each time from the run's start, so one clock runs through the parts),
  draws them done above its own, works and saves it again. It is a file in `LIVE_DIR` (`.cache/live/`: git-ignored,
  refused by `tests/check_no_local_files.sh`) named for the run's stamp and its top recipe, which the recipe exports
  as `AGENT_WAREHOUSE_LIVE_STATE`: made by the run's first part, written whole, 0600 in a 0700 directory, and
  taken over only when it is of this version and this run's title; one a run that never said its end left behind is
  removed a day later - a state by its name, the pytest reader's events beside it, or a temporary of one, and
  nothing else: `LIVE_DIR` is whatever the environment names. A playbook that is a part does the same in the engine:
  it draws the parts before it, and at its end saves its state, PLAY RECAP to the log, instead of saying the
  summary; its NEXT STEPS records join the earlier parts', the later winning for a VM and matter. One that Ctrl-C
  ends before its stats saves what it did, said stopped, at exit. No bar or percentage falls from one part to the
  next: the highest each has shown is kept.
- **The end.** `end` says the summary and NEXT STEPS from the state, whatever ended the run - a part that failed, a
  playbook that died before its callbacks ran, a line between parts, Ctrl-C (130, ansible-playbook's 99, or a part
  that saved itself stopped), after which the head says `stopped after … at` the last part - then removes the
  state. A run whose parts all passed through has none, and ends with
  nothing said, as it did.
- **`just lint`** is the first: one stage, `lint`, each check a step (`--plan` lists the ones the run will run, to
  come until each starts, each counted as one task till then so that no percentage reads whole too soon; a run
  that ends well with one never reached was stopped between its parts, and says so), its rows with no bar or
  count (`counts=False`), its summary `CHECKS` and the checks a failure left unrun; its totals count the checks,
  not the commands. Its state's name carries its shell's PID, so two runs started in one second keep two. The
  syntax check is one command over every playbook, each said as it starts.
- **`just test`** is lint, nested (`{{ self }} live_run=test lint`), then pytest and each Molecule scenario, each a
  command through `tools/live --log <name>`, which passes it through `tools/run-logged` as it was logged before. The
  recipe exports the stages it will run (`AGENT_WAREHOUSE_LIVE_STAGES`), so each is listed to come from the first
  part, lint's. Two readers make the parts' tasks: **pytest**, from the events `tests/unit/live_pytest.py` writes
  (`-p live_pytest`, which pytest finds on its `pythonpath`) to the file `AGENT_WAREHOUSE_LIVE_PYTEST` names,
  beside the run's state, 0600 in its 0700 directory and never the system's temporary one, which the end removes -
  the count once collected, from the first xdist worker's collection when there are workers, each test's start and
  end, several running at once under xdist, a test whose worker crashed ended as failed, each named by its file and
  the rest of its ID (a parameter's `/` is its own), and a failure's words above as it fails - the plugin writing
  nothing without that file, so a run piped, in CI or by hand is pytest's own; and **molecule**, from Molecule's own
  lines - its one `scenario test matrix: …` line the count, `[scenario > action] Executing` and `Executed: …` each
  action, the Ansible `TASK [...]` the running action's last line, and a failed action above as it fails, while
  Molecule goes on through its cleanup and destroy: the task that failed in its head and what Ansible said of it
  from its `fatal:` on, or the action's last lines where no task failed. Molecule says why a scenario failed - an
  idempotence test's changed tasks, a playbook's exit code - only after its cleanup and destroy, so the part's
  failure prints what it said after the action that failed. A warning is a line at Molecule's `WARNING` level or
  Ansible's `[WARNING]` or `[DEPRECATION WARNING]`, never a task that names one, said above once the scenario passed
  but for Molecule's routine - a requirements file or a playbook a scenario has no need of, the temporary directory
  a fresh container makes, a prompt that takes its default - which stays in the log. A reader that made no task for
  its part - a Molecule whose lines it no longer knows, a pytest that never loaded the plugin - makes one for the
  command, its outcome its exit code's, never a stage not run. The summary lists what failed by name
  (`failures=True`). The count is the tests' own: a test that runs for minutes counts as one. A stage the recipe
  lists is one task until a part reaches it, as a listed step is, and the tab shows where the run is with no
  percentage while one is still to come, since its size is unknown; a test or an action Ctrl-C ended is stopped, not
  failed; and the roles' parts, which run in their directories, find every tool by its absolute path, each saying
  which role it is as the first line of its own output, so that the log names it where the screen's row does.
  With `--jobs N` (more than one scenario, N above one) the scenarios are instead one part of a stage of their own,
  `molecule`, read plain: `tools/molecule-lanes`, which starts them N at a time through `xargs -P`, the longest first
  (the justfile's `molecule_order`), each one's output into a log of its own, and says a line as each ends, its
  log's path and its output's last lines where it failed; the part's one task shows the last of those lines. Every
  scenario runs, failed or not, and they share the part's process group, so Ctrl-C reaches each as it would one.
- **NEXT STEPS** prints each record's lines as they are, as the stream does: a record of several lines - a
  check's problems, each under the line that counts them - keeps each line with its indent, and each paragraph is one
  line, which the terminal wraps, never the run.
- **Nested recipes.** A recipe in parts that runs another runs it as `{{ self }} live_run=<its name> <recipe>`: that
  one exports no title or state of its own, sets no trap and takes the parent's, so its parts are a stage of the
  parent's run. `live_run` is a justfile setting, which `self` passes on, never the environment, so a variable left
  exported joins no run.

Covered by `tests/unit/test_live_region.py` (the region against a stand-in `Display`, whose `display`,
`prompt_until`, `do_var_prompt` and lock it holds to ansible-core's), `tests/unit/test_screen.py`,
`tests/unit/test_vt.py` (the small terminal, a stream cut anywhere), the 2.x `test_live_commands.py` until K14
removed it (a stand-in recipe in parts at a pseudo-terminal: passed through piped, without a title, with a `-v` and
without the engine's packages; drawn as one run, its failed part's end whole, its log every line, its state the run's
alone, Ctrl-C, a playbook as a part, and an end with no state), and each output's own live tests.

## 7.10 `lib/claude_vm/` — the package, its rules, and the modules at its top

The Python that runs on this machine is one package, `claude_vm`, in `lib/`, under one import name, so a module is one
module object however it is reached. `tools/aw` puts its checkout's `lib/` first on `sys.path` and checks that the
`claude_vm` imported is that checkout's; pytest finds it through `pythonpath` in `pyproject.toml`; ruff checks `lib/`
against Python 3.13, the floor. What runs on a machine stays out of it: the helper the engine sends
(`lib/claude_vm/guest/helper/`, §7.27) carries the modules of `playbooks/library/` it needs, each with what it imports
from `playbooks/module_utils/`, so they never import `lib/` and get what they need as arguments. What those modules
have in common is in `playbooks/module_utils/agent_warehouse.py`, standard library only and no `AnsibleModule`,
imported as `ansible.module_utils.agent_warehouse`. A helper in `playbooks/files/` runs as plain `python3 -I`, not as
a module, so `claude-start.sh` keeps a copy of the shared test of a running `claude`, held equal to it by
`tests/unit/test_code_session.py`. The rule between the engine's subpackages (§7.19 to §7.28) and the modules here is
[§16.1](engine/1-the-two-engines.md#161-the-rule-between-the-two-engines)'s: the engine imports only the modules
`tests/unit/test_aw_layout.py`'s `REUSED` names, each with why.

- **Nothing outside `claude_vm/guest/ansible/` and `claude_vm/ansible/` imports `ansible`**: the engine runs Ansible
  only as a child, whose plugins are the first. No module imports `yaml`, `subprocess` or `asyncio` when it is
  imported, only inside the function that needs one - but `proc.py`, the process table, whose every user runs
  programs anyway. The package's `__init__.py`, and no subpackage's but `runs/`'s, the run's one
  entry, imports nothing.
- **`proc.py`** - the processes under one, and their end: what a kill must reach beyond the process group it was sent
  to, read from the process table (`snapshot`, `end`, `end_under`, `end_left`), with the interrupts held off around a
  start and its record (`held`, `unheld`).
- **`secret.py`** - a secret the engine holds, which is never said: wrapped in a `Secret` as soon as it is read, it is
  a mark wherever it is shown, and it refuses to be pickled.
- **`wiring.py`** - the settings' wiring, read from the checkout's own files: each role's `argument_specs`, and which
  role variable each setting reaches. `tools/docs.py` renders the wiki's reference pages from it, and the system
  layer's variables are made by the same table (§7.27).
- **`plugin.py`** - what a filter adapter shares: filters that import their core module only when one is called, and
  the check that the `claude_vm` imported is the adapter's own checkout's, by `os.path.samefile` (`own`), which
  `tools/aw`, `tools/mcp` and `tools/docs.py` make of their package too. The system layer's
  filter plugin (`guest/ansible/filter_plugins/aw_filters.py`) is one.
- **`records.py`** holds `plain`, which copies a value out of Ansible's lazy containers and tagged strings, and
  `Checked`, the base of every record: a frozen slots dataclass whose fields are held to their annotations whenever
  one is built (an exact `str`, `int` or `bool`, a `Literal` by membership, a tuple item by item), then by the
  record's own `validate`. **`wire.py`**'s `to_wire` is the one way a record leaves: `format_version` and `kind`
  first, then its fields and the values its properties derive, through JSON, so a tuple arrives as a list.
- **`store.py`** - `replace` swaps a file for new text atomically, keeping its mode (through a symlink, the file it names), and
  `locked`, around a read and a replace, holds an exclusive `flock` on the file's folder, so two writers never
  lose one's change.
- **`refs.py`** names a VM and a command, the records the editors', the VPN's and status's models are made of: `VmRef`
  (a name, and a VM ID in Proxmox's range), `Action` (a command and its words, `line` its one display form) and
  `NextStep`.

Covered by `tests/unit/test_claude_vm.py`: `lib/` holds the one package, every core module imports in a fresh
`python -I` without `ansible`, `yaml` or `asyncio`, each record refuses what its fields cannot hold, and an adapter's
filter imports its module only when called and refuses another checkout's `claude_vm`; `tests/unit/test_aw_layout.py`
holds the engine to `REUSED`.

## 7.11 The choices: the editor and the VPN

A fleet makes a few choices once, each a setting naming one row of a list: `editor`, the editor `aw code` opens, and
`vpn`, `tailscale` or `none` (the settings table, [§16.9](engine/9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)).
`lib/claude_vm/catalogue.py` holds what they share and nothing more: `CHOICES`, each setting with its list and the
values it takes that are no row (`vpn: none`); `rows_from`, the one way a list's rows are parsed into their records; and
`pick`, the one refusal of a value that is none of them, naming them. `tests/unit/test_choices.py` holds it.

- **A choice splits in two, each half with its pattern.** What is decided on this machine is data: a family module
  turns a row and the run's inputs into a plan, and a registry holds every plan to the choice's rules - the editors'
  windows (§7.3) and the VPN's members, below. What converges on a machine stays a role of the system layer, whose
  part a choice names ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)).
- **No choice imports another's code.** What one gives another travels as data.
- **The VPN's members** (`vpn/`). Who is on a VPN's network is a plan, data: the marks to keep on each VM, and what
  is said. Each VPN family is a module of free functions with one, `plan_members(vpn, inputs)`
  (`tailscale.py`), the seam a one-member `typing.Protocol` (`family.py`). `model.py` holds the records: a row of the
  VPNs' list, each VM a run plans (`Member`), the inputs (`MemberInputs`, which grow by fields with defaults) and the
  plan (`MemberPlan`). Every plan passes `registry.py` on every call: a refusal holds nothing else; marks only for the
  VMs it was given, only of the family's own (`common.marks_of`); NEXT STEPS only under the family's own matters, for
  the VMs it was given. A VM's name made the one DNS label Tailscale is asked for is `fleet/registry.py`'s
  `tailnet_label`, which the join (`guest/layer2/tailscale.py`), `aw status`'s inputs and destroy all call;
  `tailscale.py`'s `tailscale_sibling_labels`, release's comparison of the labels a VM's siblings may hold, rests on
  this module's own `tailscale_label`, which the 2.x filter and `status/settings.py` call too.
  `tests/unit/test_aw_fleet_registry_today.py`'s `test_the_tailnet_name_is_made_as_today_s_role_makes_it` holds the
  two equal: they are two functions, not one.

Until 3.0.0 the 2.x playbooks read the same lists from the inventory's defaults (below).

## 7.12 `lib/claude_vm/mcp/` — the agents' server's parts

`tools/mcp` starts the agents' server, `lib/claude_vm/cli/mcp_serve.py`'s, over the program `aw`, its one backend: each
tool is a verb of the table of verbs and options (§7.19), and every run is `aw` as a child, so every rule and refusal
stays the verb's own ([§16.3](engine/3-cli.md#163-cli--the-aw-program)). `aw mcp` registers it with `claude mcp add`,
recording the program, the fleet's folder and the state folder
([§4.20](lifecycle.md#420-aw-mcp-the-agents-server)). A registration that lacks them is refused per call, naming
`aw mcp`, and never by an exit at the start: Claude Code pins a stdio server that dies within 3 s of its start to the
older protocol revision for 7 days. Why agents run the verbs through MCP:
[§15.6](decisions.md#156-agents-run-the-recipes-through-mcp).

What the server takes from this subpackage, module by module:

- **`config.py`**: the configuration is the registered command's arguments alone, so nothing is read from the
  environment a project's `.claude/settings.json` reaches.
- **`environment.py`**: a run's environment is built, never inherited - the few variables a login needs, the `PATH`,
  `HOME`, `XDG_DATA_HOME` and `CLAUDE_CONFIG_DIR` the registration recorded, `TERM=dumb` and `NO_COLOR=1` - and
  `SHELL` is the account's own, never the session's, since ssh starts a `ProxyCommand` with it.
- **`checkout.py`**: every result names the checkout's branch and commit; a run that changes something runs only on
  `main` with no tracked change, unless `--any-branch`; and once what the server runs changes - `tools/mcp` or
  `lib/claude_vm/` - every tool but `jobs`, `job` and `cancel` answers "restart this server with /mcp".
- **`results.py`**: what the model reads, through `visible_text` (§7.4), every result under 40 000 characters, a
  report cut to the keys that say the most, its warnings kept.
- **`runs.py`**, **`jobs.py`** and **`cancels.py`**: a call follows its job, its lines sent as progress, and returns
  at the run's end, after `wait_seconds`, or at the first page that waits in the person's browser; a person's stop
  stops the run, any other cancellation leaves it to `job`.
- **`confirm.py`**: `destroy` and `settings_set` ask in a dialog that shows what is at stake and wants a code with the
  names, an HMAC under a key of the server's; `install`, `init`, `destroy` and `settings_set` carry
  `anthropic/requiresUserInteraction`, and run only for Claude Code.
- **`server.py`**: the tools' shared parts, which `cli/mcp_serve.py` builds its tools with.

Covered by `tests/unit/test_aw_mcp_server.py`, `test_aw_mcp_jobs.py`, `test_aw_mcp_confirm.py`,
`test_aw_mcp_register.py` and `test_aw_mcp_tools.py`, which drive the server over stdio with the SDK's own client.

## 7.13 `lib/claude_vm/golden.py` — what a golden template is built from

A golden template is a VM template with the toolchain already installed, cloned in place of the base template so that
configure finds most of its work done. Configure still runs on such a VM: the image is a head start, never trusted, so
a mistake in it can leave a VM less ready, never wrong.

- **What 3.0's image carries** (`lib/claude_vm/guest/image.py`,
  [§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)): the system play under the tag
  `image` over `common`'s and `dev_tools`' image entry points (`PARTS`), then layer 2's Claude Code install, then
  `playbooks/generalize.yml`; its key is a digest of its options, the files its plays run and its layer-2 steps' own
  sources. This module gives it the walk of the files an entry point reaches (`reached`), the scrub's files and
  `BAKED`.
- **What the 2.x image carries**, until 3.0.0. The `image` entry point of `common`, `dev_tools` and `claude_code` (`BAKED`), each doing less
  than its role's `main`, never more: `common`'s apt, packages, timezone, user, sshd hardening, PATH, tmux and
  services, without the hostname, the keys, sudo, the PATH drop-in for ssh commands or the masked units, which baked
  in failed every clone's first-boot upgrade; all of `dev_tools`, under its switches; `claude_code`'s binary and an
  empty `~/.claude`, without settings, Remote Control or a sign-in. The VPN's and the editors' roles have no `image`
  entry point: a golden never carries them, so they stay independent of it.
- **The toolchain digest** (`toolchain_digest`) hashes every file the three entry points reach - the task files they
  include by literal name, the templates and files those name, each role's defaults and internals, a module of its
  library - with the scrub the build runs, and the options each role's `image_options` entry point resolves, its
  defaults included. `reached` is that walk: a pull that changes only a role's sign-in makes no new golden. An option
  that holds a vault value of 4 characters or more (`secret_options`) means no golden is built or used, said by the
  option's name and never its value.
- **The key** (`golden_key`) is the build number, the base's identity and the digest, hashed. The base's identity is
  the provider's to give, so the digest knows no hypervisor.
- **The static guard** (`tests/unit/test_golden.py`) holds every expression in the files an `image` entry point
  reaches to that entry point's options, the role's internals that read only those, values the entry point makes
  itself (registers, facts it sets, loop variables), and the OS facts. It fails on `inventory_hostname`, `hostvars`,
  `groups`, a vault name, a `no_log` option, and any lookup but a literal `ansible.builtin.file` of the role's own
  `files/`, which the digest hashes. No `image` option is `no_log`, and each role's `image_options` records exactly its
  `image` entry point's options, but those that read the VM's facts.

## 7.14 `lib/claude_vm/hosts/` — the kinds of host, and which host a run is against

A fleet can drive more than one Proxmox host. Each host is a folder of the fleet's files, the first included
(`lib/claude_vm/fleet/hosts.py`,
[§16.9](engine/9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)); `aw host` lists
them, switches the current one and removes one
([§4.18](lifecycle.md#418-aw-host-the-fleets-hosts)), and a run reaches one host. What `lib/claude_vm/hosts/` keeps for
that, read by `fleet/hosts.py`, `aw host` and the workflows as it stands:

- **`kinds.py`** - the kinds of host as literal data: `FLEET_KINDS`, each kind with the settings that are a host's own.
  A second kind is a row here, never a setting named in code.
- **`model.py`** - the records, frozen and checked (§7.10), and `name_refusal`, the one rule of a host's name.
- **`choose.py`** - which host a run is against, from `--host`, the VMs named and the current host, in that order,
  reading no vault, no environment and no password script, and writing nothing.

Until 3.0.0, `layout.py`, `resolve.py` and `setup.py`, `kinds.py`'s `KINDS` and `tools/host` serve the 2.x
inventory's hosts (below).

## 7.15 `lib/claude_vm/openpgp.py` — a vendor's signature, checked here

What a machine is given that its vendor signs is verified on this machine before a digest from it is used: Claude
Code's release manifest, signed by Anthropic, before layer 2 installs the binary held to the digest it gives
(`guest/layer2/claude_install.py`), and Ubuntu's `SHA256SUMS`, signed by Ubuntu's cloud image key, before the base
template's image is fetched held to its digest (`engine/template.py`): both through `vendors/downloads.py` (§7.24),
which calls `openpgp.verify` with the vendored key and reads the document only once it returns. Until 3.0.0, the 2.x
roles do the same through the `openpgp_verified` filter (`filter_plugins/openpgp.py`): `roles/claude_code/tasks/install_native.yml`
and `roles/proxmox_template/tasks/image_signature.yml`.

It is the standard library alone, and only as much of OpenPGP (RFC 4880, the version 4 parts of RFC 9580) as those two
files need; anything else is refused by name rather than half understood: one ASCII-armored signature, its checksum
held to its body and nothing but whitespace around it; a version 4 signature of a binary document (type `0x00`) by an
RSA key over SHA-256 or SHA-512, with a creation time no later than a day ahead of this machine's clock, and an
issuer - a whole fingerprint, or a whole key ID, hashed or not - that is the key given; never an expired signature,
and no critical subpacket it does not know. The key is found in the vendored file by its version 4 fingerprint,
computed from its own packet, never by the key ID a signature names, and must be RSA of 2048 bits or more, neither
revoked nor expired by a signature of its own over it (a certification by another key says nothing of its life). The
RSA step builds the PKCS #1 v1.5 block the digest must give and compares it whole, in constant time, with what the
signature raises to the key's exponent - building and comparing, never parsing what came out, which is the way past
Bleichenbacher's forgery against a parser that stops after the digest. The keys are each role's own `files/` (the
golden rules allow a lookup of those alone), found by a fingerprint - in `claude_code`'s `vars/main.yml`, and in
`proxmox_template`'s `defaults/main.yml`, beside the key, since a custom image may name another - and
`tests/unit/test_pins.py` holds both to the vendors' published fingerprints.

`gpgv` or `sqv` on the target would have done the cryptography with no code of the project's, but Proxmox VE 8 has
`gpgv`, 9 has `sqv`, which refuses the older copy of Ubuntu's key, and a VM's base has neither: one verifier here is
one behaviour everywhere, tested offline against the real signatures. Covered by `tests/unit/test_openpgp.py`, against
the vendors' files (`tests/unit/openpgp/`) and signatures a key made for the test (`tests/unit/signing.py`) gets wrong
one way at a time, and `tests/unit/test_signed_downloads.py`, which runs both task files against stand-in hosts and a
stand-in for the download server (`tests/molecule/fake_downloads.py`).

The engine calls `verify` directly, where the 2.x roles call the filter: `lib/claude_vm/vendors/downloads.py` fetches
the same two documents and their signatures on this machine, with the same caps and checks in the same order, verifies
them with the same keys, which `lib/claude_vm/vendors/keys.py` reads from the roles' own `files/`, and returns only the
version and the digests of a document that verified
([§16.7](engine/7-vendors.md#167-vendors--one-https-transport-tailscales-calls-verified-downloads)). `test_pins.py` holds that
table of keys to the same fingerprints, and `tests/unit/test_aw_downloads.py` covers the rest, against the same
stand-in for the download server over TLS.

## 7.16 `lib/claude_vm/trust.py` — the certificate the Proxmox API is checked against

`aw init` keeps the certificate that makes the API's verify, before the token is sent anywhere
(`playbooks/init_check.yml`, [§4.13](lifecycle.md#413-aw-init---check-and-the-apis-certificate)), and every request reads it after
(`proxmox_api_validate` and `proxmox_api_ca_path` in the inventory defaults). Which certificate that is depends on
the host, so it is tried, never assumed: every Python the project runs on (3.13 or later) verifies with
`VERIFY_X509_STRICT`, which refuses a CA without `keyUsage` - every Proxmox VE 8 host's, and every 9 host's made before
pve-cluster 9.1.2 and not issued again by 9.1.8 - and with `VERIFY_X509_PARTIAL_CHAIN`, which takes the node's own
certificate as an anchor. No probe here sends the token: each that asks whether a certificate verifies is a `HEAD
/version`, which Proxmox answers 501 at once, and any HTTP answer means the certificate verified.
Never a `GET`: Proxmox holds the 401 of one with no token back three seconds, which made the certificate's step of
`aw init` take nine.

- **`proxmox_trust_holds(pem, url)`** asks whether what checking uses now verifies: the trust file's text, or the
  trust store for none.
- **`proxmox_trust_pick(candidates, url)`** tries each candidate as Ansible's `uri` and urllib3 (requests, every
  `community.proxmox` module) do, through `ssl.create_default_context` with the candidate as its only CA data - this
  machine's trust store first, as both clients have it (the standard library's store and certifi's, or the bundle
  `REQUESTS_CA_BUNDLE` names, which both are handed), then the host's CA, then the node's own certificate without its
  chain (`pem_first`) - and hands back the first that verifies, with its SHA-256 fingerprint as `openssl x509
  -fingerprint -sha256` prints it, and why each before it did not, which `proxmox_trust_said` makes one line of plain
  text.
- **`proxmox_trust_presented(candidates, url)`** reads what the address presents with a context that checks nothing,
  and says whether it is the host's: the node's certificate itself, or one that chains to the host's CA or node
  certificate whatever name it holds. The store proves no host, since any public CA signs anyone's. The step tells a
  name to fix from something else answering at the address by it. The certificate alone decides, read with nothing
  sent after the handshake: what answers sees which request carries no token, and could say nothing to this one. So
  where root SSH read the host's certificates and none verified, `aw init` holds the token unless what is presented
  is the host's, a certificate read or not.
- **`proxmox_trust_shown(url)`** reads what the address presents the same way and gives it whole, as PEM with its
  fingerprint: for the engine's `init` (`lib/claude_vm/engine/certificate.py`,
  [§16.4](engine/4-engine.md#164-engine--the-workflows-one-module-a-verb)), which keeps it as the host's anchor only where a
  person vouched for it by its fingerprint, or root SSH showed it to be the host's own. Nothing of today's product
  calls it.
- **`anchored_context(pem)`** is the one public way to a context of the module's, for the engine's Proxmox client
  (`lib/claude_vm/pve/pin.py`, [§16.5](engine/5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges)),
  so that there stays one way to make a context from a certificate the host gave: a client context over the
  certificates of `pem` alone, a certificate required and the name checked, with the two flags the standard library's
  ready-made context has set by hand, and a `ValueError` where `pem` holds none. It is made by hand, not by
  `_context`: the standard library's ready-made context, which `_context` makes, opens the file `SSLKEYLOGFILE` names
  as it is made, unless Python ignores the environment, and the client that carries the token logs no session's keys.
  Nothing of today's product calls it.

Only `-----BEGIN CERTIFICATE-----` blocks of what was read from the host are ever kept or tried (`pem_certificates`),
and a file larger than a certificate file is none. A trust file there turns checking on, whatever
`proxmox_validate_certs` says - another host's `local.yml` holds the value its first run wrote - and `aw init` writes
`proxmox_validate_certs: true` beside a file it keeps where `local.yml` sets none, so that a copy of the checkout
without the file refuses rather than sends the token unchecked. A certificate that changed is said where the API's
failures are put into words (`proxmox_untrusted_hint` in `lib/claude_vm/proxmox.py`: `tasks/cluster_vms.yml`,
`init_check.yml` and `aw status`), never retried without checking. Covered by `tests/unit/test_proxmox_trust.py`,
against a local TLS server serving a node's certificate under a CA made as Proxmox makes one (`tests/unit/pki.py`),
and `tests/unit/test_init_check.py`, which runs the step against the fake Proxmox serving the same.

## 7.17 `lib/claude_vm/route.py` — how this machine reaches a host's VMs

Where this machine reaches the Proxmox host but not the network its VMs are on - the host on a tailnet, no subnet
router - every SSH connection to a VM can be carried through the host's own sshd, as a forward. The module holds what
that takes, and runs nothing of Ansible's.

- **The rule.** `route_rule(setting, addresses)`: `direct` or `host` as named, and under `auto`, `host` where every
  address ssh dials for the Proxmox host is a tailnet one (`100.64.0.0/10`, `fd7a:115c:a1e0::/48`) and there is at
  least one, `direct` otherwise - never a fallback either way. `route_settle` works out those addresses: the host as
  `ssh -G` shows it, so a `HostName` of the user's counts, else as written; then its addresses here, now, a lookup
  that gets no answer within 5 s being a name that does not resolve.
- **The hop.** `hop_settings` holds each of its settings - the ssh program, user, host, port, key file, the control
  directory - to one fixed set of characters, never quoted, and refuses any other by name, with the variable to change
  on the host's entry: ssh runs a `ProxyCommand` through the shell after its own `%` expansion, and a path may not
  start with `-` (an option) or `=` (which zsh expands). Its shared connection's socket is named by a digest of the hop, held
  to 86 bytes, macOS's 103 less the 17 ssh adds while it binds one. `hop_argv` is its command, to one IPv4 address and
  nothing else, the one value a VM supplies: `-W <address>:%p`, never `%h`, which the far end would resolve.
  `ControlPath` and `ControlPersist` are both in it, so that Ansible, which scans a VM's words for the second, still
  adds the VM's own `ControlPath`. `LogLevel=INFO` is pinned, since what ssh says is read: under a user's `LogLevel
  ERROR` a refused forward and a closed port both read "stdio forwarding failed". The forward check alone runs at
  `VERBOSE`, never a VM's `ProxyCommand`, whose words are in every VM's failure. The host key policy is the caller's.
- **What a VM is given.** `ssh_proxies` finds every proxy option among ssh arguments, split as Ansible splits them,
  in ssh's spellings: `-o Name=value`, `-oName=value`, `-o 'Name value'`, a keyword in quotes or after a `=`, and `-J`
  among flags run together. `vm_hop(route, address, given, extra)` is a VM's hop: the words its common args gain, its
  socket's part of the name, and `-J user@host` for a person's own ssh - none where the route is direct, the VM has no
  address, or it brings a jump of its own (`ssh_jump`: a proxy of `none`, in any case, is no jump). The filters of
  `filter_plugins/route.py`. The finder decides which VM brings a jump and the words a run says; it need not be
  complete, since what ssh will take is asked of ssh itself.
- **What ssh itself shows.** `ssh_shown(ssh, words, destination)` asks ssh (`-G`, 5 s) which proxy a connection with
  a VM's whole line would take, with `-F /dev/null` first, so the line decides and nothing of the user's config is
  read or run. `vm_route_refusal` holds it to the route: a VM that takes the hop shows the hop's command to its
  address, word for word, and nothing else; one given a jump shows some proxy on its whole line and on its common and
  extra args alone; anything else, a line ssh refuses, or an ssh that cannot be asked, is a refusal in words - the
  hop's own command to another address than the VM's as its `ansible_host` not being the address it was published
  with.
- **The hop's own ssh, under a hard limit.** `hop_check` (`-O check`, 5 s), `hop_held` (making sure of the shared
  connection: `-O check` first, then, where the check found a socket file nothing listens at, that file removed -
  never where the check was ended at its limit - then the open, `hop_open_argv`: `ControlMaster=yes`, its master or
  nothing, since a client with `-N` asks the host for a session, a shell on a full account; the keepalives that end it
  60 s after its far side goes quiet - a keepalive after 15 s of silence, the fourth unanswered one ends it;
  `ClearAllForwardings`; ended at 20 s or as soon as it says another's socket exists, which it never returns from; then
  `-O check` again, and where the open ended by itself and no connection answers, all of it once more, since another
  caller's unlink took its path; a failure always in words), `hop_stop` (`-O stop`, never `-O exit`, which cuts the
  forwards another run has on it) and `hop_forward` (one forward on a connection of its own, 15 s, at `LogLevel=VERBOSE`,
  where ssh says `Authenticated to` once its login is done). Each reads ssh's exit status and standard error, and of
  the forward's standard output only whether its first bytes are an SSH banner, read as it comes and dropped, kept as a
  yes or no: what a forward carries is the far end's to write. A caller ended meanwhile ends that ssh and waits for it,
  and `end_all` ends every one still running - among them the `ssh -G` of `route_settle`, which reads the person's
  configuration and runs its `Match exec`, and of `ssh_shown`, which reads none - one being started too, and starts none
  after, for a caller about to end at once (`aw status`'s Ctrl-C), so that no `ssh -G` is left to run a person's
  `Match exec`: each is checked against the door, started and recorded in one step under the lock `end_all` takes, which
  shuts the door under it. Each of those ends, and the kill at a limit, ends today's callers' ssh by its pid alone,
  since it shares their own process group, and one the engine starts in a process group of its own
  (`process_group=0`, and `preexec_fn` to put its signals at their defaults, as it starts each child of its own, so
  that an `ssh` asking at the terminal is stopped by SIGTTIN or SIGTTOU even where the engine was started with them
  ignored) with that group, the program a `Match exec` started with it - one it put in the background too,
  which outlives an `ssh -G` that has exited, since a leader not yet reaped is still ended with its group (`_kill`
  decides by `returncode`, never by `poll()`, which would reap it) (`leading` lists those, which the engine's run
  watches for a stop at the terminal, [§16.8](engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)).
  An `ssh -G`'s standard error is read from a file, as the hop's own ssh's is, so that a program a `Match exec` left
  holding it never holds the answer back to the limit; a failure to make the control directory is said, never raised.
  `forward_verdict` says the hop unusable only for `administratively prohibited` or ssh's own failure; a far end that
  refused or said nothing once the login was done is the far end's
  doing, and a forward ended before it, `stalled`, the login's: a second login that waits (a key touched once) beside a
  shared connection that works stops no run, and is never read as the VM's silence. What `VERBOSE` adds is taken out
  of the words (`VERBOSE_ONLY`), so they read as at `INFO`. `hop_unanswered` reads ssh's words for a VM reached
  through the hop - the connection ended before the VM's sshd spoke - for `aw status` and `aw destroy` alike.
- **What playbooks reach.** The action `vm_route` (`playbooks/action_plugins/vm_route.py`) settles the route - the
  hop's settings the Proxmox host's own, resolved by Ansible's ssh connection plugin's options, so a host var, then
  `ansible.cfg`, then the environment - and runs the login, the forward (at the VM's port, as its connection resolves
  it), the making sure, the stop that makes the connection again, and the check of each VM published, by what its own
  ssh shows of its whole line (`ssh_shown`, `vm_route_refusal`) - and, for a VM given a jump outside its common args,
  of the lines sftp and scp are given, which Ansible ends with extra args of their own; an ssh that cannot be asked
  with `-G` at all is named as the program, never met with advice about a jump; a failure of any is the result's, in
  words, never an exception. `tasks/vm_route.yml` and `tasks/vm_route_held.yml` are where the runs reach it
  ([§4.15](lifecycle.md#415-through-the-proxmox-host-the-route)). `vm_route_vms` says which VMs about
  to be published go through the hop and which bring a jump, and `route_said`, `login_said`, `forward_said`,
  `unheld_said`, `vm_unanswered`, `vm_kept_said` and `vm_gone_said` put each into words, what ssh said through
  `one_line`, its last lines and never a banner. `vm_kept_said` is `aw destroy`'s rule too: a VM unreachable through
  the hop is kept only where the road is still what fails - the forward `prohibited`, `failed` or `stalled`, or
  `answered` and then the connection not made again, or the reach after it ended before the VM's sshd spoke.

Covered by `tests/unit/test_route.py`, against stand-ins that play OpenSSH's control commands and forwards, one run
of the real ssh, given no config, whose `ProxyCommand` reaches a recorder, and each forward's verdict from the real ssh
against a throwaway sshd of the test's own on the loopback, its words at `VERBOSE` held to those at `INFO`; the task
files and the publishers by `tests/unit/test_vm_route.py`.

## 7.18 `lib/claude_vm/repo_sync.py` and `git_sync_info` — the repository sync

`aw deploy` and `aw code`, given `--project` and started from a checkout of the same repository, carry it to the
VM's checkout of it ([§4.9](lifecycle.md#49-aw-code-one-vms-window-with-the-sessions-and-the-repository)). Who decides what:

| Decided | By | Why there |
|---|---|---|
| Whether to sync at all, and the one line when not | `repo_sync_match`, here | both origins are plain values |
| Which files git does not track may go | `git_sync_info`, here (`playbooks/module_utils/git_sync.py`'s `select`) | it needs git's matcher over the files |
| The refs to send, both bounds, what is left here | `repo_sync_refs` and `repo_sync_plan`, here | this machine's refs and sizes alone |
| A branch's row, the tree's verdict | `git_sync_apply`, on the VM (`git_sync.py`'s `branch_row`) | they compare commits only the VM is sure to have, after the send |
| The report's words | `repo_sync_said` and `repo_sync_next`, here | one place for every line |

Which files git does not track may go, in order:

1. **Never** (tier 0, `NEVER`): this project's own secrets and this machine's records - the patterns of
   `tests/check_no_local_files.sh` less five (`docs/`, which is what a sync is for; `.env` and `*.log`, which are
   tier 1; Claude Code's `.claude/settings.local.json`, which a sync carries, and `.claude/worktrees/`, which it leaves
   as repositories) and with the whole of `.cache/`, the engine's key (`vault-key`) and age files (`*.age`) among
   them - and any file that starts as an Ansible vault, a private key or an age file does, or holds a line of an age
   identity (`AGE-SECRET-KEY-`, in any case, also after an indent, a byte-order mark or `NAME=`) in its first 4 KiB,
   past age-keygen's comment lines.
   Applied to every repository: a fork or a copy of this project is covered without being recognised. A wholly
   ignored, or wholly new, folder that holds one anywhere inside is left whole. `tests/unit/test_repo_sync.py`
   holds the list to the guard over the same names, and counts the guard's patterns.
2. **Structure**: a repository inside the repository (git lists it as one name and never looks inside), an
   ignored link, and a name with a control character or that is not UTF-8, since macOS's rsync has no `--from0`.
   A new link among the changes travels as its target's text.
3. **Tier 1, unless named**: credentials by their names (`.env*`, `*.pem`, `id_*`, `credentials*` ...) and derived
   trees (`node_modules/`, `.venv/`, `__pycache__/`, `target/` ...), left file by file unless the repository's
   `.worktreeinclude` names the file - the file Claude Code reads to decide which ignored files a new worktree
   gets. It can never name tier 0, and each credential it lets through is named in the report every run.
4. **`repo_sync_exclude`**, the person's own patterns.

The parts, one by one:

- **One repository, by origin.** `repo_sync_match` takes `git_sync_info`'s read of the checkout `aw` was started in
  and of the project's folder on the VM: here any origin names a repository (`git_repository`), since a clone here may
  reach GitHub through an SSH alias of the user's own; on the VM only a GitHub one (`github_repository`), as
  `aw deploy` clones it, and only where the folder is its checkout's top level (`at_top`). Where they differ, it says so
  only for a run started in another repository (`vm_repo_elsewhere`).
- **Which files.** The unit is the file, at any depth: git lists a wholly ignored folder as one entry, and a rule that
  read only that entry's name would carry a `backup/` with a vault's password in it. So the candidates are listed file
  by file (`git ls-files --others`, the ignored ones with `repo_sync_ignored`), and each list above is asked of git's
  own matcher over the same files (`git ls-files --others --ignored -x <pattern>`, with `core.ignoreCase`), never of a
  matcher written for this. By the four rules above, in order. Every such file is under an entry git lists for it
  (`--directory`), the outermost one its unit (`entry_index`), and each listing is asked only under those entries,
  as written (`--literal-pathspecs`): a folder git lists as one entry whose every file is derived - a `node_modules/`
  of 200,000 files - is left as one name, never listed file by file, unless every file of it is of tier 0 too (said
  as never carried) or a `.worktreeinclude` could name one inside. What is left is said a folder at a time only where
  every file of it is left for one reason and none of its files goes, else by the folders git lists inside it, then
  file by file; a repository inside is one name, counted as a repository.
- **Changes not committed** are read against HEAD (`git diff --name-status HEAD` and the untracked files), so a file
  staged and never committed is a new file, its name asked of the index (`git ls-files --cached --ignored -x`), and
  one taken out of the index and kept (`git rm --cached`) is no deletion, but a file git does not track, judged as
  one. A new file the rules leave stays here, said, and the rest of the changes go. So do three kinds of tracked
  change: a path `repo_sync_exclude` names (asked of the index, `git ls-files --cached --ignored -x`), its deletion
  too, since the person's own patterns hold for every repository; a tracked file committed as an Ansible vault and
  decrypted here (`committed_vaults`, by the committed blob's first bytes), whose change would carry the vault's
  secrets in plain text; and a tracked path that is a folder here, a submodule moved or a file made a folder, which
  files cannot bring the VM to. The built-in names hold only for files git does not track: a tracked `.env.example`
  or `local.yml.example` changed here goes.
- **The bound.** `repo_sync_max_size` holds the git objects (`git rev-list --objects --disk-usage` of the refs beyond
  the commits the VM has: the VM's commits, each held to a full ID and looked up here, are only left out of the count,
  each as a `^<id>` line, since git before 2.42 refuses `--not` in `--stdin` mode)
  and, again, the files: the changes first, all or none, then the ignored files by the entry git lists each under -
  single files first, in path order, then folders by their total size, smallest first. An entry that does not fit is
  left whole, and named with its size.
- **What is sent** is this machine's refs alone, each named in full into the VM checkout's
  `refs/agent-warehouse/sent/`: a name that could be read as anything else - a line of its own, an option - is left
  out. Nothing the VM reports becomes an argument here.
- **The send.** `git send-pack --force --stdin` (`playbooks/tasks/repo_write.yml`), never `git push`: it runs no
  `pre-push` hook, obeys no `url.<base>.pushInsteadOf`, and writes nothing here. Its lines are this machine's refs,
  each into `refs/agent-warehouse/sent/` in the VM's checkout - git refuses a push to a checked-out branch - over the
  alias to a path held to `/[A-Za-z0-9._/-]+` with no `..`, never an `ssh://` URL, in which git decodes `%`. A branch a
  shallow clone there refuses (one that forks behind its shallow point) is that branch alone: the exit code - 1 from git
  2.56, 255 from 2.43, whose send-pack then fails its own walk too - never fails the task, and the apply says it did
  not arrive, with `git fetch --unshallow` there as the way to have it. What changed is read from the ref lines it
  prints, never from its exit code.
- **The apply** (`playbooks/library/git_sync_apply.py`), the one writer in the checkout. Two sets of refs of its own,
  kept apart: what a send delivered (`sent/`, every send overwrites it) and where the apply last left, or found, each
  branch (`refs/agent-warehouse/sync/heads/`, the record, written by the apply alone), so that a run that sent and
  died before its apply never makes the record run ahead of the branch. Every name it is handed is held to git's own
  rules for a ref's name (`ref_name`, `check-ref-format`'s, in its own process: one `git` per branch and tag took
  seconds where a repository has thousands of tags). In order: the branches the VM lacks, created (`git branch`, which
  fails where one exists), each tracking the branch of origin it tracks here (`upstreams`) where the checkout has a
  remote origin, set in its configuration, which needs no fetch of the branch first; the checkout - only with no claude working in it, nothing in its
  `git status` but what the last sync wrote and still holds those bytes (staged there is the VM's own), a HEAD a ref
  holds, nothing under way and nothing git does not track in the way (`overwrites`) - the last sync's changes taken back
  out (`git restore --source=HEAD --staged --worktree`, its new files removed), moved on its branch (`merge --ff-only`, or
  `reset --keep` where the row moves it aside or back) or switched to the branch here (`git switch`), and this
  machine's changes not committed written over it from the mirror, unstaged, all or none - but a new file whose copy
  did not arrive as sent, one written all the time here, which is left out and said (`late`) while the rest goes - a
  link by its target's text, the manifest's `tree` written before any of them and after - never over a file the VM's git ignores there,
  which `git status` cannot show, but one the sync wrote. A copy the sync carried as an ignored file, which the commit
  now tracks, is the sync's: it gives way, and the move brings the file. A detached `HEAD` the apply brought the
  checkout to is held by `refs/agent-warehouse/sync/detached`, which also tells the next run it is the sync's to move.
  Each reason the checkout stays has a word beside its words (`reason`; `own` for changes of its own), which NEXT
  STEPS decides by: a branch whose commits not here are every one of them on its upstream there is `upstream`, said
  as commits this machine has not fetched, with a pull here as the way on;
  then every other branch by `git branch --force`, which refuses one checked out, being rebased or being bisected in
  any worktree, where `update-ref` would move it under them; then the tags the VM lacks. It deletes only what a send
  delivered that is gone here, under `sent/`; a record, a branch or a tag never. Its git verbs are a fixed list
  (`WRITES`), `update-ref` only under `refs/agent-warehouse/`, `config` only a new branch's upstream.
- **The ignored files** go by rsync, with the changes' files (`--files-from=-`, a list of plain files the reader
  looked at, each line `./<path>`, since rsync takes a line that starts with `#` or `;` for a comment), into a mirror
  in `aw code`'s own directory on the VM, `repo-sync/<project>/tree/`, never into the checkout. macOS's rsync sends
  nothing at all of a list with one name gone since, and a connection can drop, so a failure is said with rsync's last
  words, and the apply takes a copy only as the plain file of the size and modification time the reader saw
  (`stamps`; `-a` keeps the time): a copy an earlier run left is never this run's, and a file that did not arrive is
  said. The apply then puts each
  in place by `file_verdict`: written where the checkout has no file at the path, or one still holding what the last
  sync wrote (the manifest's digest); never at a path git tracks there, in HEAD or the index; never through a link, in
  the mirror or on the way into the checkout; a file the VM changed or made is left, and counted. The manifest
  (`repo-sync/<project>/manifest.json`, 0600) is written before any file, with what each path held and is about to
  hold, and again after, so that after a run that stopped part way a file matching either is still the sync's. Each
  entry records the folder here it came from: a copy is removed only when that folder says the file is gone - the
  reader is handed the paths the VM's manifest names and answers only for plain ones, nothing reached through a link -
  and the copy is still the sync's, so a sync from a worktree, which has none of the main folder's ignored files,
  removes nothing, and a file only left out of a run (`repo_sync_ignored` off, past the bound, excluded) stays, the
  sync's still; one at a path git tracks there now is git's, and so is one the folder it came from has and no longer
  ignores (`unignored`, told from the reader's own listing of the ignored files, never by a command given the VM's
  names): the file stays, and its line leaves the block. A write or a removal the VM refuses is said, file by
  file, and what stops a part is the run's one `error`, never a traceback. Then a block of the checkout's
  `.git/info/exclude`, between two lines of its own, names each such
  file the VM's git would not ignore without it - `git check-ignore -v` names where a match comes from - so that
  `git status` there says what it says here; everything outside the block is the VM's, and where git cannot say, the
  file is left as it is. What the mirror holds that was
  not sent this run is removed from it; what was, a file the VM changed among it, stays, so rsync sends it again only
  once it changes here.

Each branch's row on the VM, the first that fits (`branch_row`):

| The VM's branch | Then |
|---|---|
| does not exist | created at the commit sent |
| is at it | nothing |
| is exactly where the last sync left it | moved to it, forward, aside or back: amended, rebased or reset here |
| is an ancestor of it | moved forward |
| has it as an ancestor | left, and counted: the VM is ahead |
| anything else | left, and said: it has commits of its own, or of its upstream's there, which this machine has not fetched |

`git_sync_info` runs every git command as `git --no-optional-locks`, takes its path as written, and changes nothing.
Covered by `tests/unit/test_repo_sync.py` (the core on made-up inputs, the module against scratch repositories with
git's config of the developer's off) and `tests/unit/test_code_session.py` (the window step's reads, which write
nothing on the VM).

## 7.19 `lib/claude_vm/schema/` — the command line as data

The patterns a typed value is held to (`patterns.py`), the one table of verbs and options (`words.py`), which the
parser, help, the reference page, the printer of a command and the agents' schemas all read, the rules between
options, the one check every entry runs, and the printer of a command, the one way a line a person types is written.
Literals and plain functions written by hand: no code is generated from them into another file. How it works:
[§16.2](engine/2-schema.md#162-schema--the-command-lines-patterns-and-its-table-of-verbs-and-options).

## 7.20 `lib/claude_vm/cli/` — the `aw` program

`aw` itself: the command line read against `schema/`'s table, help, the dispatch of a verb to its workflow, `aw status`
over `status/` (§7.7), `aw install` and a release's signed tag, and the agents' server that `tools/mcp` starts
(§7.12). `main.py` is the entry `tools/aw` runs. How it works:
[§16.3](engine/3-cli.md#163-cli--the-aw-program).

## 7.21 `lib/claude_vm/engine/` — the workflows, one module a verb

What a run of `deploy`, `destroy`, `login`, `code`, `init` and `mcp` does, in the command's own process: the template,
a VM made and configured, the aliases, the sign-ins, the window, the deletion. Imported by `cli/` only when a verb that
changes something is dispatched. How it works:
[§16.4](engine/4-engine.md#164-engine--the-workflows-one-module-a-verb); each verb's steps:
[§4](lifecycle.md).

## 7.22 `lib/claude_vm/pve/` — the typed Proxmox client and the one table of privileges

The typed client of the Proxmox VE API; the one table that names each call's privilege, which `aw init` grants from
and the permission check reads; a VM's record as the text of its notes; the one rule of what is the fleet's
(`ownership.py`); and the access script's fixed text. How it works:
[§16.5](engine/5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges).

## 7.23 `lib/claude_vm/ssh/` — the runner over OpenSSH

`ssh` as a child under hard limits, a machine's host key taken at first use and filed under its identity, one shared
control directory, and the ssh children a run holds. How it works:
[§16.6](engine/6-ssh.md#166-ssh--the-runner-over-openssh).

## 7.24 `lib/claude_vm/vendors/` — one HTTPS transport, Tailscale's calls, verified downloads

One HTTPS transport, which the Proxmox client uses too; the vendors' one certificate file; Tailscale's calls; and
downloads held to their vendor's signature (§7.15) or digest. How it works:
[§16.7](engine/7-vendors.md#167-vendors--one-https-transport-tailscales-calls-verified-downloads).

## 7.25 `lib/claude_vm/runs/` — a run's record and text log, the locks, a detached run

A run's one record and its text log, the children it starts, the kernel's file locks it holds, its end on a signal, a
run detached as the same program in a session of its own, and the run as a person reads it, drawn with `tui/` (§7.8).
`aw logs` and `aw cancel` are its. How it works:
[§16.8](engine/8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run); a run's steps:
[§4.16](lifecycle.md#416-a-run-one-process-its-job-its-locks-and-its-end). NEXT STEPS, the records a run's reports
leave by VM and matter and the lines they are said in, are `lib/claude_vm/run/next_steps.py`'s, which `runs/model.py`
and `engine/report.py` import.

## 7.26 `lib/claude_vm/fleet/` — the fleet's files, the settings, the secrets and the fleet's mark

Where a fleet's files are, the hosts as folders (§7.14), the typed table of settings and its overrides, the one
encrypted file of secrets and its key, the fleet's ID and its mark, and a host opened from them. `aw vault`,
`aw settings` and `aw host` are its. How it works:
[§16.9](engine/9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark).

## 7.27 `lib/claude_vm/guest/` — the helper, the system layer's inputs, layer 2

What the engine does inside a machine: the helper sent to it and never installed there, which carries the session
modules (§7.6); the inputs of the system layer, which Ansible converges as a child with built-in modules only, its one
play `playbooks/system.yml`; and layer 2, the rest, in plain code. The one code of the engine that imports `ansible`
is the plugins of that child, under `guest/ansible/`. How it works:
[§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2).

## 7.28 `lib/claude_vm/control/` — what exists only with a control VM

The add-on's place: its services and its page. The command line alone writes nothing here. How it will work:
[§16.11](engine/11-control.md#1611-control--what-exists-only-with-a-control-vm).

## Until 3.0.0: the 2.x engine's files

The files below are still in the tree, reached by nothing but their own tests, until the changes before 3.0.0 remove
them; each part here goes with the change that removes its files. Sections 7.2, 7.5 and 7.9 keep their numbers, which
those files' own comments cite. The subject each served, where 3.0 has one, is the numbered section above.

| The 2.x files | Its subject |
|---|---|
| [`filter_plugins/`](#filter_plugins--the-adapters) | §7.1, §7.4, §7.6, §7.7, §7.11 |
| [`lib/claude_vm/vault.py`](#libclaude_vmvaultpy) | the vault, `aw vault`, §7.26 |
| [`roles/github_projects/library/github_repos.py`](#72-rolesgithub_projectslibrarygithub_repospy) | none: a VM's repositories are layer 2's ([§16.10](engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)) |
| [`callback_plugins/agent_warehouse.py`, `lib/claude_vm/ansible/engine.py`, `lib/claude_vm/run/model.py`, `run/recipes.py`](#75-callback_pluginsagent_warehousepy--the-waits-and-next-steps) | a run drawn live, §7.8 and §7.25 |
| [`tools/settings`](#79-toolssettings--just-settings) | `aw settings`, §7.26 |
| [The inventory's choices](#the-2x-side-of-711-the-choices-in-the-inventory) | §7.11 |
| [The server over the recipes](#the-2x-side-of-712-the-server-over-the-recipes) | §7.12 |
| [`tools/host` and the inventory's hosts](#the-2x-side-of-714-toolshost-and-the-inventorys-hosts) | §7.14 |

### `filter_plugins/` — the adapters

**The adapters.** Each file in `filter_plugins/` is an adapter: it puts its checkout's `lib/` first on `sys.path`,
relative to its own file (never `PYTHONPATH`, a `.pth` file or an editable install, which would point every
checkout sharing a virtualenv at one checkout's code), and its `FilterModule` returns `plugin.filters`, functions
that import their core module only when one is called: every worker executes every file in `filter_plugins/` at
its first lookup of any filter. `plugin.own` checks, once per process, that the `claude_vm` imported is the
adapter's own checkout's, by `os.path.samefile`, since APFS ignores case and a resolved path keeps the case it was
given. pytest finds the package through `pythonpath` in `pyproject.toml`; ruff checks `lib/` against Python 3.13.

**One filter lookup in the controller.** Both stdout callbacks look a filter up (`bool`) when the playbook
starts, before the first worker is forked: the loader keeps the non-collection filters it found, and each worker
inherits them rather than executing every file in `filter_plugins/` again at its first lookup, a few milliseconds
a task. It rests on ansible-core forking its workers (not `forkserver`) and on the loader's cache; the adapters stay
thin all the same, for the runs no callback of the project's warms (the unit harness, Molecule).

### `lib/claude_vm/vault.py`

**`vault.py`** reads the vault without Ansible, and imports none of it anywhere, which would cost 159 ms on a
homelab runner: the password files in Ansible's order (the recipe's, then `ANSIBLE_VAULT_PASSWORD_FILE`'s), a
script among them run once a process, its standard input and error left to it so that it can ask, a client
script left to Ansible; an AES256 file opened with `cryptography`, format 1.1 or 1.2. `names` gives the names a
vault sets, never its values, a tag such as an inline `!vault` read as `None`, for the hosts' check (§7.14);
`values` what the vaults hold, read strictly, for `tools/status`'s snapshot (§7.7), which asks Ansible for what it
cannot open. A vault ID's password opens nothing here.

### 7.2 `roles/github_projects/library/github_repos.py`

An Ansible module listing a GitHub account's repositories, following `Link`-header pagination - only to
the API's own scheme and host, since the token goes with every request: a next page anywhere else fails the
listing rather than carry it there. With a
token belonging to the queried user it uses the authenticated endpoint and includes private repos;
otherwise it falls back to the public listing, which GitHub documents as public repositories only.
Returns a compact, sorted list carrying `name`, `full_name`, `clone_url`, `ssh_url`,
`default_branch`, `fork`, `archived`, `private` and `empty` (no branch, so nothing to clone: never pushed to, or
created and given no commit yet, which GitHub lists with its creation's push time and a size of 0 - so a repository
GitHub sizes at 0 costs one more request, for its branches, and one with content none; an answer that is not a
list of branches leaves it to clone, as before),
and the account as `user` (`login`, `name`, `id`), from `/user` when the token is the user's own and
`/users/<login>` otherwise, for the git identity the role derives.

Written against the managed VM's Python — `ruff` targets `py310`, not the controller's 3.13+.
Covered by 32 unit tests in `tests/unit/test_github_repos.py`.

### 7.5 `callback_plugins/agent_warehouse.py` — the waits, and NEXT STEPS

The stdout callback `ansible.cfg` names (`stdout_callback`, `callback_plugins`), and nothing else does: the
unit harness runs the JSON callback with an `ansible.cfg` that holds only `inject_facts_as_vars = false`
(`harness.ANSIBLE_CFG`) and Molecule sets an `ANSIBLE_CONFIG` of its own, so no output a test pins goes
through it. `just status` runs no playbook (§7.7). It subclasses the default callback and carries the
default's `DOCUMENTATION` fragments (`default_callback`, `result_format_callback`). Without them the
subclass has no options: every hook fails on its first `get_option`, Ansible only warns, and every task's
result disappears from the screen and the log in a run that still exits 0. `--syntax-check` loads no
callback, so `just lint syntax` would not notice; `tests/unit/test_attention_callback.py` runs real playbooks
through it and compares its untagged output with the default's, byte for byte. It also draws `just deploy`
live (below).

A run waits for the person in three ways, and each is set apart:

- **A prompt** - every `pause`, and destroy's `vars_prompt` - passes its own text through `banner`, titled
  `USER INPUT REQUIRED` or `CONFIRM DELETION`: Ansible prints a prompt as written, before any callback
  sees it. A `vars_prompt` is templated before any host is in scope, with the play's vars and the extra
  vars only, even when `-e` answers it, so destroy's names its VMs from `vm_name` through a play var
  (`claude_vm_confirm_names`); one naming `claude_vm_names` failed every run before it asked.
- **A page to approve**: a debug result tagged `attention_browser` is drawn as a block titled `ACTION
  REQUIRED IN YOUR BROWSER`, with the VM and the sign-in (from the task's role), instead of `ok: [host]
  =>` and a YAML dump. A retried task with the tag - Claude's and Tailscale's browser waits - says once
  per VM that it is waiting, with the time left - every check still to come and the delay before each, one
  more than Ansible's own `retries left` counts, as the live run counts it too - instead of a
  `FAILED - RETRYING` line every few seconds that pushed the page off the screen. Six tasks carry the tag, none looped; the device flow's
  `wait_for` has no retries to fold, and carries it for `just deploy`'s live output (below), which tells a
  wait that never retries by how long it runs.
- **What is left after the run**: NEXT STEPS, after PLAY RECAP, from what the report tasks recorded.
  Each of the 26 reports that can say what to do later registers its message and records it straight
  after with `ansible.builtin.set_stats` under its owner's stat - `claude_code_next`,
  `github_projects_next`, `tailscale_next`, `vpn_next` (a VPN's marks, `tasks/vm_marks.yml`), `claude_vm_next`
  (provision, destroy and `just init`) and `code_next` - as `{vm: {matter: line}}`: the message itself while something is left, `''` once nothing is.
  A record about no VM is keyed by words no VM is named, a VM's name being one plain word: destroy's `kept
  SSH aliases`, and `just init`. Its two playbooks each record under a matter of their own: `init_settings`,
  the values still to set or a vault that cannot be opened, and nothing once every value is set, the checks
  deciding what comes next; and `init_check`, each problem with its fix, what could not be checked when
  nothing is wrong, or else `just deploy alpha` - nothing while the GitHub username, which the first names, is
  still the example's - and nothing at all when it ends before checking, a value still the example's.
  The callback keeps them from those tasks' own results, merged as Ansible merges custom stats, never from
  the run's custom stats themselves: ansible-core adds any module result's `ansible_stats` to those, so a
  module on a VM could write another VM's line, or blank one. So no record runs under `no_log`, its own or
  one from above it: `no_log` censors the result the record is read from, and its line would go unsaid.
  `aggregate` merges the records, so the last one of a VM and matter wins across plays: configure's "not
  signed in" is cleared by the sign-in's own report later in the same `just deploy`. The sign-in playbooks
  record what their own plays say, under the role's stat and the sign-in's matter: a VM that could not be
  reached and a sign-in that failed, each with the `just login <vm> --only claude`, `github` or `tailscale`
  that retries it, and the work after a sign-in failing (`remote_control`, or `github` for the
  repositories), with its `just deploy <vm> --tags ...` - so a failure recorded after the role's own report
  replaces that report's line. The first two are one report the three share,
  `playbooks/tasks/sign_in_failed.yml`, and the one below another, `playbooks/tasks/sign_in_held.yml`: the
  only records whose stat is a template - the sign-in's, chosen from a map written out on the record, each
  of whose stats `test_attention_callback.py` holds to the five as it holds a written-out one.
  `github_login.yml` and `tailscale_login.yml` also say, for a VM whose Claude
  sign-in nobody answered, that theirs was not started and what starts it, only where the role would have
  started it (`github_projects_login_due`, `tailscale_login_due`, facts the role's question and sign-in go on
  too): that line takes the place of the role's report of the same sign-out, the one before it - for Tailscale
  only where the VM is merely signed out (`tailscale_login_signed_out`): a page still waiting, an expired login
  or a refused key keeps the role's own line, which says what to do about it. The decision is made in Jinja
  beside the message, from the same facts, because the text cannot carry it: a stopped Tailscale or a missing
  workflow scope names no `just` command, and "just deploy signs it in next" names one with nothing to do. A
  looped report records each VM in a looped `set_stats` keyed by the loop var, so the callback reads no task
  result for this at all. Printed by VM name, the matters in a fixed order (`init_settings`, `init_check`,
  `vm`, `claude`, `remote_control`, `github`, `github_identity`, `tailscale`, `tailscale_record`, `editor`,
  `destroy`), each line once, nothing when nothing is left, and nothing after Ctrl-C, which has no stats event. `profile_tasks`'
  TASKS RECAP follows it: Ansible calls collection callbacks after the stdout one.

The blocks are bright yellow through `Display`, plain under `ANSIBLE_NOCOLOR` or with no terminal; the run
log gets them plain, but never destroy's question, which `vars_prompt` reads with `input()`. The harness
shows custom stats (`ANSIBLE_SHOW_CUSTOM_STATS=1`), so each role's own tests read what it recorded from the
JSON report (`_left_to_do`), in every state they already run.

#### `just deploy`, drawn live

`AGENT_WAREHOUSE_LIVE`, which the justfile's recipes drawn live export - `deploy`, `login`, `destroy`, `code` -
set to what was run (`deploy --check alpha`, `login alpha beta`, the run's title), hands every event of the run
to an engine, `lib/claude_vm/ansible/engine.py`, at
verbosity 0 and with a run log to send the stream to; any `-v`, or no log (`LOG_DIR=`), leaves it the stream above.
The callback then keeps only its classic output, which the engine prints through it too. With more than one host the
recipe exports `AGENT_WAREHOUSE_LIVE_HOST` beside it, the run's host, which the header and the summary say after the
title (`deploy alpha · nuc · started 10:02`) and never inside it, whose first word names the declaration. The engine
takes both variables out of the environment when the playbook starts, so nothing the run starts - the editor whose
terminals a later `just destroy` may run in - inherits them. It is `live` when stdout can take the region every live output
shares (§7.8, `can_draw`), and `lines` otherwise. The model is `lib/claude_vm/run/model.py`, which `tui/run.py`
draws and any playbook run can be drawn with, and what a run is made of is its recipe's declaration in
`lib/claude_vm/run/recipes.py`, named
by the title's first word: `just deploy` is the first, and §7.8 says how another recipe joins it.

What the run says above the region is the model's too, as data, in the order said: each report (its VM, its lines
and their marks), each failure (the step, the VM, the task, how long, how, what it said and its failed loop items;
or the causes a raise repeats), what each rescue took, the diffs of a dry run and the warnings and deprecations
modules returned, as the callback prints them, with the log's path. The engine records each and prints what
`tui/run.py` draws from the record, so another renderer of the model reads the same.

- **Stages and steps.** A play's stage is the first of the declaration's stages that names it: by its file and
  play name (`deploy.yml:Fail each VM whose work after a sign-in failed`, deploy's `finish`), else by its file
  (`play.get_path()`): template, provision, configure, `SSH aliases`, the three sign-in playbooks as one stage
  `sign in`, `editor`. A play the declaration does not name - `discover.yml`, which configure and each sign-in
  import, and `deploy.yml`'s first - takes the stage of the play after it, else of the one before, and a test
  holds the declaration to `deploy.yml`'s imports and `--only`'s playbooks. A task's step is the declared step
  whose `blocks` name a block around it, at any depth and whatever role or file it comes from (destroy's release
  of each service, where `claude_code`'s entry points fall in two blocks, the save's and the sign-out's); else the
  declared step whose `files` its task file ends with (`tasks/session_read.yml`: the file the import or include
  nearest the play names, so a file another includes stays its includer's); else, in the sign-in stage, the
  sign-in, for every play of its file; else the step the last task a declared step `starts` at began, in this play
  (`code.yml`'s phases, runs of its own tasks between its imports, a rescue running in the step that failed); else
  its role. An include's tasks are counted in the step they will run in, by the same rule, when the playbook
  starts and when it announces them. `editor`, `just code`'s one stage and deploy's, is declared so: find the VM,
  reach it, read the sessions, the folder (here and then on the VM), alias, the editor here, the directory
  (just code's own on the VM), copy the sessions, the notes, window - the editor's two task files each a step
  from its first task, named as drawn, without its file's prefix. A stage's row may say the VMs a fact of the run names (`Info`: destroy's check, `started
  beta`, from `claude_vm_release_started`). A quiet stage - `finish`, the deploy play that only
  raises again what failed after the sign-ins - is counted but never drawn, unless one of its tasks fails; a step
  whose every task was skipped reads `–`, never `✓`. A run of one stage (`--only configure`) is drawn as that
  stage's steps, with no row of its own: the footer says `step 2 of 6`, the summary's table is `STEPS`.
- **How far a step is.** When the playbook starts, `play.compile()` of each play gives its static tasks with
  the very `_uuid`s they start with, blocks' rescues and always included, and only those `--tags` and
  `--skip-tags` leave (`evaluate_tags`, as the play's iterator filters them). An include whose file is literal -
  `include_tasks` of a named file, `include_role` of a named role - is counted then too, from its file
  (`count_tasks`: a block's children, a static import's file, an include as one), and that count is kept against
  the include's ID: when the include announces itself (`v2_playbook_on_include`) it uses that count up rather than
  adding to it. Any other include adds its file's count then. A serial play - the sign-ins, one VM at a time - runs
  every task again for each batch, under the same IDs: once it starts, its counts are multiplied by its batches,
  cut as Ansible cuts them (`model.batches`). A task beyond them counts as reached. A step that has ended is
  whole, in its row and in its stage's: a rescue that never ran was never left to do. No bar and no percentage in
  the title ever falls: each is held at the highest it has shown. A step's time is its own tasks' time added up,
  never its first task to its last: a role's handler runs at the end of the play, after every other role.
- **Where output goes.** The region wraps `Display.display`: each call erases the region, prints, and draws
  it again, every call under `Display`'s lock, so every write to the log takes the locks in one order. A
  route keeps the run's own words and anything on stderr - warnings, deprecations, errors - on the screen and
  sends the rest, every line the default callback and `profile_tasks` print, to the log alone (`log_only`).
  The run's own words print in colour to the screen and plain to the log, so the log is every line the stream
  would have logged, in order, with those added (`test_deploy_live.py` runs a stand-in deploy both ways and
  compares). They are the plan - the first play's report - and every report after it, whole: each of its lines
  kept as a line, with its indent, wrapped to the width under that indent and never cut, its VM first unless a
  play on this machine names it; the browser blocks and `--check`'s diffs; and each failure, headed by its step
  (or its stage) and its VM - `✗ common · alpha: Install baseline packages` - with its message, the last 20 lines
  of its output - a crashed module's own - and for a loop, what each item that failed said. A task's name is
  drawn without its role's prefix, which its step says, and without its file's, such as `session_read |`. A failure
  among a block's own tasks, where the block has a `rescue`, is the block's to handle: dim in the window, nothing
  printed. That holds at any depth and through any import or include: a static import puts its file's block
  under a `TaskInclude` that no block lists, so every link between the task and the block is looked at, not only
  the one under it. One in a `rescue` or an `always` is the run's, unless a block further out has it among its
  own, and a rescue the play's `--tags` leave no task of takes nothing, as Ansible then fails the host.
- **A failure raised again.** A task the declaration names under `raises` - deploy's and configure's last plays'
  `fail` of `claude_vm_configure_failures`, destroy's `Fail for each VM that was not deleted` - repeats failures
  rescues took earlier, which the engine keeps per host with the names of the blocks around them: on its own host,
  or with `hosts="any"` on every host, as destroy's last play, on this machine, raises what failed on each VM; the
  VMs it repeats a failure of are then the ones the summary's head names. It is drawn under each cause the declaration's blocks name, by
  the cause's step - `✗ tailscale · alpha: Join the tailnet` and what it said - followed by the raise's own words
  but those that only repeat a cause's; the cause's step counts the failure, and the raise is `↑` in the window.
  A failing task the declaration does not name is an ordinary failure, unless it is one the declaration names
  under `declines` - destroy's `Abort unless confirmed` - which is the person's answer, not a failure: its line
  is said once (`Nothing was deleted: the deletion was not confirmed.`), the summary is its head alone,
  `declined`, and so is the title.
- **What a VM may set.** Only `proxmox_vm`'s tasks give the summary a VM's ID and address: a task on the VM
  could set any fact. A declaration may also name the playbooks and task files whose `add_host` does
  (`addresses_from`: discovery, for `just login`), and then only the host's `ansible_host`, kept when it parses as
  an IPv4 address, and `proxmox_vm_id`; or whose `claude_vm_addressed` does (`vm_addresses.yml`, for `just
  code`), and then only each entry's `name`, `address` and `vmid`, held to the same rules. The ID is a number or nothing, and the address goes through `plain_text`, as everything
  else a VM said does. The VMs the run was given come from its `vm_name` extra var, each held to a VM name's
  pattern. Each VM's outcome in a declared step comes from the facts its declaration names (`outcomes`:
  `claude_code_login_done`, `claude_code_login_skipped`, `claude_vm_claude_login_failure` and the like), of
  which the engine keeps only whether each holds, never its text; a fact that says a VM failed fails the step of
  the task that set it, as the failure its rescue took, and a stage may declare them for its steps
  (destroy's `delete`: `claude_vm_delete_error`, `claude_vm_save_error`, `claude_vm_deleted`). A VM a task could
  not reach though it ignored that (a sign-in's ping) is marked unreachable, and a failure raised again marks its
  VM in its cause's step, once however often it is raised.
- **The screen.** The region (§7.8) draws the frame, which `tui/run.py` folds to the height before the region
  cuts it, and steps aside for every prompt. The running step's last five tasks show (the declaration's
  `window`), never the check of an included role's arguments, and a `meta` task, which Ansible starts once for
  each host, each just before that host's result, once: a host an `end_host` ends sends none, and is `–`, left as
  it is. A run of two or more VMs says each VM's state on each step's row - `alpha ✓ · beta ⠴` - and the VM on
  each task line: while a step of a play that is not serial runs, every VM still in the play is at it, and one
  the play left or failed is so; in a serial play, whose turn it is (`alpha ⠴ (1 of 3)`, counted in the order the
  play reaches the VMs - the cluster listing's, not the order they were named in), the VMs whose turn has not come
  `○`. The tab's title says where the run is, and the bell rings once per wait and at the end. A wait is a task
  tagged `attention_browser` that is not a block's `debug`: from its first retry, or once it has run two seconds
  (`WAIT_AFTER`) - a wait that never retries, GitHub's device flow, is known by that, and a skipped one is over
  first. Its time is counted as yours, and so is a prompt's: the region tells the engine when a prompt takes the
  screen and when it is answered (`on_prompt`), the title says `waiting for you`, and the bell rings for a
  prompt only when nothing has asked for the person for ten seconds. A retried task that waits for a machine -
  the guest agent's address - says its try and its limit on its line (`try 3 of 37 · up to 2:55`).
- **The end.** At the stats event the region is erased for good, PLAY RECAP goes to the log, and the summary
  (`Run.summary`) and NEXT STEPS print, the title `done`, or `failed` when a VM failed. The summary's head is,
  but for an answer that declined the run, one of three: `done in 6 min 12 s`; `done in 6 min 12 s · 1 VM failed: beta`, when the run started its last
  play and only some of its two or more VMs failed; or `failed after 2 min 4 s at common`, naming where the first
  failure was drawn. The summary gives each VM a line per report, cut to the width, the report being whole above:
  one of several lines, or longer than a line, by its first sentence; a report run again in a later play - the
  repositories, configure's and then the sign-in's - by its last run; none on a matter a later report recorded
  again (each report's NEXT STEPS record, the `set_stats` task straight after it, names its matters:
  configure's "not signed in", which records nothing left under `just deploy` since the sign-in follows, goes
  once the sign-in's report on that matter comes), nor one whose line a later record replaced, nor one NEXT
  STEPS says whole; and a play on this machine's under the one VM it names. A run of one stage, whose table is
  its steps, names each whole up to 18 characters, says its VM at the header's right when its stage says the VM
  (`info="vm"`, `just code`'s), and has a row for its stage's own tasks only when they did more than skip.
  SLOWEST lists only tasks of a second or more, never a person's time. NEXT STEPS prints each line whole, as the
  stream does: a command or a URL is copied from one line, and the terminal wraps it, never the run. Ctrl-C has
  no stats event: the region's `atexit` erases it and the title says `stopped`. Without a terminal there is no
  region: a line as each step ends (`Run.ended_lines`), the reports, and the summary.

No test or scenario sets the variable - the harness passes on only `PASSED_ON`, and `test_deploy_live.py`
fails if a tracked file other than the callback, the engines (a playbook's, a command's, and `tools/live`), the
declarations, the justfile's recipes drawn live, the live tests' kit, the live tests that draw a playbook through
the engine or a command through `tools/live` - each by name - and `test_justfile.py`, whose `ansible-playbook`
only records, names it - so nothing a test pins is drawn.

**Loading.** A filter plugin is no module another can import, and a callback cannot ask for one by name, so
what the callbacks, the engines, `tools/` and the filters share is `lib/claude_vm/` (§7.10): each imports it with
its checkout's `lib/` first on `sys.path`, one module object however it is reached.

**Another recipe, drawn live.** A recipe whose playbook is a run joins `just deploy` without code of its own, as
`just login`, `just destroy` and `just code` have: its recipe exports `AGENT_WAREHOUSE_LIVE` with its title, as `deploy`'s
does, and its declaration in `lib/claude_vm/run/recipes.py`, named by the title's first word, says what its run is
made of - its stages, by playbook or by play, a quiet one counted but never drawn (discovery, a last play that only
raises), one whose hosts are not VMs (`vms=False`: the template's, on the Proxmox host), and the VMs a fact names on a
stage's row (`info`); each stage's steps, by playbook, by the blocks around
their tasks, by task file (`files`) or by the task each begins at (`starts`); each step's `outcomes`, or its stage's, the facts that mark each VM; the tasks that raise again what
rescues took (`raises`, with their causes' blocks, their hosts, and the unreachable VMs a ping ignored); the tasks
whose failure is a person's answer (`declines`, with the line said instead); how many tasks a window shows; the word for a step of a run of one stage (`noun`: `sign-in 2 of 3`) and the summary's columns;
the playbooks whose `add_host` gives a VM's address and ID; and the playbook whose first play reports what the run
will do. Its reports, waits and NEXT STEPS records follow §7.5's conventions, which the engine already reads.
Anything a declaration cannot say becomes a new field and new code in the engine, never code of one command's
own. A command that is a report rather than a run, as `just status` is, keeps a model and a frame function of
its own and hands the frame to an `Output`, drawing its lines with `screen.py`. Either way its test runs it through
`tests/unit/live_kit.py`: at a pseudo-terminal of its own (`harness._at_a_pseudo_terminal`) with a `HOME` of its
own, read back through `vt.py`, or piped, with the checks every drawn run must pass (`Ran`); and
`test_deploy_live.py`'s guard names each tracked file that may name the variable.

**`just init`** is two playbooks in turn, after `just install`, which is never drawn - it would install the
engine's own packages from under it - and only with a state to carry the run between them: under `LIVE_DIR=` each
prints as it did. The settings stage's steps are its questions, each `starts` at the include that asks it; the
checks stage has a `checklist`, `init_results`, which the engine takes in each time
`init_check.yml` records a check - whether it passed, and its text as plain text - and draws under the running
stage, a `✗` for each problem, and says whole in the summary. The last task, "Fail when a check found a
problem", is a raise whose causes are the checklist's failed checks (`Causes(checklist=True)`); a report line
that starts with one of the declaration's `marks` (`ok`, `!!`, `--`, `NOTICE`) takes its style, and the checks'
report leaves no line in the summary, whose checklist says it. A part of a run in parts whose declaration has
several stages is never drawn as one stage's steps: the next part would draw them otherwise.

### 7.9 `tools/settings` — just settings

`just settings` says what each setting is and where it was set, for one role (`just settings tailscale`), one
variable or setting (`just settings tailscale_ssh`), or all of them (`--all`), and changes nothing but the one
setting `--value` writes into `local.yml` and `--reset` takes out (below). Without a word
it shows how to use it: the roles, read from their `argument_specs`, and the options; that needs no vault, so the
recipe runs it before the vault's check.

**The values are Ansible's.** Nothing of Ansible's precedence is written again: the tool loads the inventory, adds a
host to the group the role's playbook runs it on - read from the playbooks, the play that runs the role's `main` and
passes it nothing: `claude_vms` for the roles `configure.yml` runs, `claude_vm_pending` for `proxmox_vm` (from
`provision.yml`, not `destroy.yml`, which passes `proxmox_vm_state`), the first `proxmox` host for
`proxmox_template` - and asks `VariableManager` for a play naming the role, so its defaults sit at the bottom, then
the templar for each value. `--all` adds a default that lives only in a role's `default()` (`vm_cores`), marked
trusted as a template. What a setting is - each role's `argument_specs`, main's first, the wiring, the sections of
`local.yml.example` - comes from `lib/claude_vm/wiring.py`, the reference pages' own model.

**Where a value was set** is the highest layer that holds the name - `hosts.yml`, `vault.yml`, `local.yml`, or a
default; for a host in `hosts/` (`--host-folder`, from the recipe's resolver), its own `vault.yml` and `local.yml`
above the shared ones, the inventory its sources over the shared `controller.yml` as a run against it reads them, and
`--value` and `--reset` writing its `local.yml` only with `--write-host`, when `--host` named it - and, for a default that is an expression, the names it reads, followed through the wiring (Jinja's own
parse) to the file a person edits: `claude_code_login_desktop` is false because of `login_desktop` in
`local.yml`. What a run sets above the inventory is read from the playbooks: a playbook no other imports is the run
of the recipe of the same name, and the `vars:` it passes - on an import, a play, a role, an `add_host` - through
every import; the justfile's `-e` objects too. The row keeps the value a run that sets nothing uses (`just deploy
--only configure` runs `configure.yml` without `deploy.yml`'s vars) and adds "just deploy sets it from
deploy_sign_in". A value made from the VM's name says so; one made from its facts is "worked out on the VM".

**Reading changes nothing.** Every lookup goes through `lookup_loader.get`, which the tool wraps to load only `env`,
`file`, `config`, `vars`, `first_found` and `fileglob`: `pipe` runs a command and `password` writes a file, and a
scan of expressions misses one reached through a variable it does not read (a `hosts.yml` group var). The
inventory is read by the `yaml` plugin alone (`ANSIBLE_INVENTORY_ENABLED`, set before Ansible reads its config):
the default list has `script`, which runs an executable it finds. The tool's own reads of the files, to say which
set what, use `cache="none"`: the loader caches a file without its trust as a template, and the inventory, reading
the same file after, would template none of its values.

**No secret is printed.** A value is masked when `vault.yml` holds it; when Ansible marks it as decrypted from a
vault (`VaultHelper.get_ciphertext`), an inline `!vault` anywhere included - values of the whole-file vault carry no
mark, hence the first rule; when its role marks the variable `no_log`; or when its expression reads a name the
vault holds, whatever its name, or a `no_log` variable. A masked row says set, not set, or the
example's placeholder - compared with `vault.yml.example`, as `just init` decides it - and that it changes with
`just vault`. Last, every value about to be printed, in the text or the JSON, is checked against every secret
Ansible decrypted; a match prints nothing and exits 1. The GitHub username and an OAuth client's ID are masked in
their own rows but not looked for elsewhere, so a username that is a common word never refuses a report. The
vault's password file is the one the recipe passes (`.vault_pass`, where there is one), else what
`ansible-playbook` would take; the tool never looks for one, and a vault it cannot open is refused before anything
is printed.

**`--value` writes one setting into `local.yml`, and nothing else.** One function, `settable`, decides what a name
can be set as, or why not, and the read view's `change` comes from it, so the report never names a command the
writer refuses. A role variable a setting of the examples feeds is written as that setting
(`claude_code_login_desktop` as `login_desktop`). Refused, with nothing written: anything `vault.yml`
holds, feeds or a role marks `no_log` - for `just vault`, the value given never said back, though the shell's
history keeps it - a value vaulted inline in `local.yml`, a name made from each VM's own (one setting would give
every VM the same), what a run sets for itself and no example names, the Proxmox host's address (`hosts.yml`),
anything internal to the project, and a value equal to a secret the vault holds. The value is free text on the
`just` line but for a control character, so just never says it back; the tool refuses an expression (`{{ }}`,
`{% %}`, `{# #}`, which Ansible would template and a lookup run) - in the text given, and in the value it parses
to, since YAML decodes escapes and `["\x7b{ ... }}"]` is a list holding `{{ ... }}`; a vault secret is looked for
in both the same way - and holds the rest to the type the role's
`argument_specs` give, through Ansible's own `ArgumentSpecValidator`, as the role checks its arguments - a list as
`a,b` or YAML, a path kept as typed, `~` and all. It is written as `just init` writes: JSON on one line, in place of
the line that set it (with its value's further lines), else of its example's commented line, else at the end. The
result is read back with every tag kept as text before it replaces the file - every other key as it was, an inline
`!vault` included, or nothing is written (an alias whose anchor the edit removes, two lines of one name) - and it
replaces it atomically, with its mode (`lib/claude_vm/store.py`): the read and the replace hold one lock, on the
file's folder rather than a lock file beside it, so of two writes at once neither is lost. Then the files are
read again: what outranks `local.yml` (a `hosts.yml`
variable, a run) is said, with what applies the change - `just deploy --only configure --tags <role>`, or a VM's
creation for `proxmox_vm`.

**`--reset` takes one setting out of `local.yml`.** Its line goes, with its value's further lines - a role
variable's own too, where one is set by hand beside the setting that feeds it - and the example's commented line
comes back in its place, as `just init` found it, unless the file still has one: a value set and then reset
leaves a `local.yml` that has its example's line, as `just init` makes it, byte for byte as it was. Taking a line out can make no value wrong, so `settable` refuses it
only what is secret (for `just vault`, or an inline `!vault`) and the host's address; a name made from each VM's
own, set by hand, may go; a role variable still set by hand beside the setting is said to outrank it. A
role variable set by hand is what `--value` writes too, in place of its line, since the setting would change
nothing under it, and a key not on a line of its own (a quoted key) is refused rather than set twice. An empty
`--value` is no value: just cannot tell it from none given, so `--reset` is the way back to a default. The
same read back holds it, and the same second look says the value the setting has
now and what applies it.

**The report** is a line per variable under its role or section, every line within 100 columns, a value cut with
"…" in the table and shown whole in the one-variable view, colour only at a terminal (`screen.py`'s palette and
cut, §7.8), and each value one line of plain text (`one_line`, §7.4). `--json` gives the same rows, with `kind`
(`value`, `secret`, `per_vm`, `on_the_vm`, `at_run_start`, `placeholder`), `set_in`, `via`, `set_by_run`,
`evaluated_as` and `change`. A file in `inventory/host_vars/` is noted, since Ansible applies it to the VM of its
name although no setting is per VM.

Covered by `tests/unit/test_settings.py`, against inventories made from the example files with fake values, and the
recipe by `tests/unit/test_justfile.py` against a stand-in `python`.

### The 2.x side of §7.11: the choices in the inventory

A checkout makes a few choices once, each a setting naming one row of a list in the inventory defaults: `editor`
(`claude_editors`), `vpn` (`claude_vpns`), and, with Unraid, the host's OS. Each is read by every playbook through
one internal key (`claude_editor_key`, `claude_vpn_key`), never the setting itself, so an empty value is the
default's. `lib/claude_vm/catalogue.py` holds what they share and nothing more: `CHOICES`, each setting with its list
and the values it takes that are no row (`vpn: none`); `rows_from`, the one way a list's rows are parsed into their
records; and `pick`, the one refusal of a value that is none of them, naming them. `tools/settings` (`CHOICES_FROM`,
`CHOICES_ALSO`) and `tools/check settings` (`CHOICES`), which cannot import the package before a run, say the same,
and `tests/unit/test_choices.py` holds the three equal.

- **A choice splits in two, each half with its pattern.** What is decided on this machine is data: a family module
  turns a row and the run's inputs into a plan, a registry holds every plan to the choice's rules, and YAML applies
  it - the editors' windows ([§7.10](#710-libclaude_vm--the-package-its-rules-and-the-modules-at-its-top)). What converges on a
  host stays a role with named entry points, imported statically with a literal name and a `when`, so a role's tag
  reaches every task of it. The editor uses the first half; the VPN uses the second, its role per member, and gains
  the first as its members' plan.
- **No choice imports another's code.** What one gives another travels through the playbook as data.
- **The rows are literal data**, read as they are by `tools/settings` and the tests: a row names its role, its
  family and whether it has a sign-in, and no behaviour is decided from such a field alone.
- **The VPN.** `vpn: tailscale | none`. Unset, it follows `tailscale_enabled`, the setting it replaces, still read:
  `tailscale` while that is true. The Tailscale role reads `tailscale_wanted`, which the inventory sets from the key
  (`claude_vpn_key == 'tailscale'`): the role cannot be handed `tailscale_enabled` from the key, since the key's
  default reads it, and alone it follows `tailscale_enabled`, as do the playbooks run without the inventory's
  defaults. `tailscale_off_setting` names, in its messages, the setting that turned Tailscale off. Each member's role
  runs where it is chosen, or where its installed marker says it put something there - then only to say it is left
  as it is, since choosing a VPN never removes one; its release runs at `just destroy` whatever is chosen.
- **The VPN's members** (`vpn/`). Who is on a VPN's network is a plan, data: the marks to keep on each VM in
  Proxmox, and what is said. Each VPN family is a module of free functions with one, `plan_members(vpn, inputs)`
  (`tailscale.py`), the seam a one-member `typing.Protocol` (`family.py`). `model.py` holds the records: a row of
  `claude_vpns`, each VM a run plans (`Member`: its name and VM ID from Proxmox, its marks, what its roles saw), the
  inputs (`MemberInputs`, which grow by fields with defaults) and the plan (`MemberPlan`). Every plan passes
  `registry.py` on every call: a refusal holds nothing else; marks only for the VMs it was given, only of the
  family's own (`common.marks_of`), never Tailscale's record taken off; NEXT STEPS only under the family's own
  matters, for the VMs it was given. Tailscale's record plays run in a block whose rescue says a failure and goes on,
  as `tasks/vm_marks.yml` never failed a run. `tasks/vpn_members.yml` builds the inputs from what Proxmox and the
  roles left and refuses what the plan refuses; `tasks/vpn_apply.yml` applies it: each VM's marks through
  `tasks/vm_marks.yml`, what it says, and its NEXT STEPS records (`vpn_next`), a step outside the project said as it
  is (`NextStep.text`). `tailscale.py` also holds `tailscale_label(name)`, a VM's name made the one DNS label the
  `tailscale` role asks Tailscale for: the role's `tailscale_hostname` default, `just status`'s engine and destroy's
  release, which compares a device's name with the fleet's other VMs' (`tailscale_sibling_labels`, each made as
  this VM's `tailscale_hostname` is made from its name), all call it, so the three cannot drift
  (`filter_plugins/vpn.py` gives Ansible the filters).
- **Marks** are what a VM must not be able to change about itself, kept by the host's OS: on Proxmox, a tag beside
  the ownership tag, `<ownership tag>-<mark>` - `tailscale` once a VM's Tailscale has held a login; any other tag
  under it, such as the WireGuard address 2.0 kept (`wg-<address>`), is no mark and is read as none. Discovery,
  provisioning's publish and destroy read them from the listing (`proxmox_marks`) as `claude_vm_marks`, under every
  owned tag (`claude_vm_tags_owned`: the tag, and its 1.x name while it is the default), and `proxmox_vm` keeps them
  whenever it replaces a VM's tags (`proxmox_vm_kept_tags`: a repair, `proxmox_vm_force_update`), a 1.x VM's under
  the new tag (`proxmox_tags_moved`). `tasks/vm_marks.yml` is the one writer of a mark: VM by VM, its tags read and
  written back as read with the marks added under the tag or taken off under either, only on the VM of that name and
  VM ID that carries an owned tag, never in check mode, a
  VM Proxmox could not answer for said and kept for NEXT STEPS under its change's matter (`vpn_next`).

### The 2.x side of §7.12: the server over the recipes

`tools/mcp` is a stdio MCP server, built on the Model Context Protocol's Python SDK (the `mcp` group in
`pyproject.toml`), through which a Claude Code session in any project runs this checkout's recipes. `just mcp`
registers it with `claude mcp add`, one server per session, which Claude Code starts in the project's folder and the
server leaves for the checkout at once ([Agents in other projects](../guides/agents.md)). It is a thin adapter over the
justfile, not a second implementation: every rule and refusal stays the recipe's own, and the server adds only the few
of its own its modules name. Why: [§15.6](decisions.md#156-agents-run-the-recipes-through-mcp).

- **`config.py`: the configuration is the registered command's arguments.** The checkout, the Python `tools/env-run`
  found there, the absolute `just` and `uv`, and the `PATH` of the shell `just mcp` ran in, with `--attended`,
  `--any-branch`, `--vault-password-file` and `--browser`. A project's `.claude/settings.json` `env` reaches every
  server Claude Code starts there, so nothing is read from the environment; a command line `just mcp` never writes
  is kept as the refusal every tool answers with.
- **`recipes.py`: the tools are the recipes.** Each tool's input schema is made from its recipe's parameters in `just
  --dump --dump-format json`, the source `docs/reference/commands.md` is generated from too: a recipe's words are a
  list where their name is plural, one word where it is singular; a flag is a boolean; any other option a string,
  each with the `[arg]` help as its description (`HELP`'s words instead for `deploy`'s and `destroy`'s `names`, whose
  help offers the default VM the server refuses) and its pattern anchored as `just` matches it, whole. `TOOLS`,
  `NO_TOOL` and `LEFT_OUT` say which recipe and option is a tool's, and why the rest are not: `vault` has no tool, so
  no secret passes through the model. The argv is `just --justfile <checkout>/justfile`, every setting the justfile
  reads with `env()` at the server's value (`SETTINGS`, `ANSIBLE_ARGS` empty), the recipe, its options in their
  `--long=value` form, then its words, each one argv word. `just` holds each value to its pattern before the script's
  first line; a word that starts with `-`, which it would read as an option, is refused first.
- **`environment.py`: a run's environment is built, never inherited.** The few variables a login needs (`USER`,
  `SSH_AUTH_SOCK`, the locale, what `xdg-open` needs on Linux), the `PATH`, `HOME`, `XDG_DATA_HOME` and
  `CLAUDE_CONFIG_DIR` `just mcp` recorded - `HOME` and `XDG_DATA_HOME` decide where `tools/env-run` finds the
  checkout's folder, and the collections Ansible loads from it; `CLAUDE_CONFIG_DIR`, where the Claude Code the server
  is registered in keeps its sessions, which `code`'s session is looked for among and `just code` copies - `TERM=dumb` and `NO_COLOR=1`, and the vault password file and browser the arguments name:
  nothing of Ansible's, Python's, `just`'s or Claude Code's - its messaging token among them, which an editor's
  terminals would inherit. `SHELL` is the account's own, read from the account database (`login_shell`), or `/bin/sh`
  where that names none that can be run, and never the session's: ssh starts a `ProxyCommand`, a `ProxyJump` and a
  `Match exec` with `$SHELL`, so a jump host in the inventory or in the user's ssh config would run a program the
  calling project named. `test_mcp_jobs.py` holds it, with the real `ssh` and a proxy command that connects nowhere.
- **`checkout.py`: the head, the branch guard, the change notice, the vault.** Every result names the checkout's
  branch and commit. `run_refusal` is the guard a run that changes something checks: `main` with no tracked change,
  unless `--any-branch`. A digest of what the server runs, from its start: the justfile its tools are made from,
  `tools/mcp`, which every job's supervisor runs anew, and `lib/claude_vm/`, which the server imported at its start and
  each supervisor imports anew, read from the files, Python's caches and dot-names (`.DS_Store`, an editor's swap file)
  aside. Once one changes - a pull, a branch, an edit - every tool answers "restart this server with /mcp" rather than
  run a schema that no longer matches, or older code beside newer: every tool but `jobs`, `job` and `cancel`, which
  follow and stop a job the server started by the code that started it, so an agent can always stop a run. The
  environment is not compared: after an install that moves a package the server runs on, the SDK above all, it is
  restarted by hand. A recipe that reads the vault is refused, before anything runs, when the vault is encrypted and
  there is no `.vault_pass` or recorded file, since a run has no terminal to ask the password at.
- **`results.py`: what the model reads.** Claude Code gives the model only a result's structured part when it has one
  (verified on 2.1.309), so a JSON tool (`status`, `settings`) returns its report as structured content with the head
  and the note that what the VMs said is data inside it, and a text tool (`logs`, `log`) text alone, registered with
  `structured_output=False` since the SDK would wrap a `str` as `{"result": ...}`. Text goes through `visible_text`.
  What a recipe prints on standard error beside a report it still made - `tools/check settings`' warnings, Ansible's -
  goes into the JSON as `warnings`, plain and at most 4 000 characters, and stays when the report is cut: the model
  reads nothing else of the run. Every result stays under 40 000 characters, a text cut from the middle and a report
  cut to the keys that say the most and how to read the rest: over about 50 000, Claude Code saves a result to a file
  in the session's folder, which `just code` copies to the VMs. So that a cut leaves nothing out of reach, `log` takes
  the line to `start` from, and says which lines of how many it returned.
- **`jobs.py`: a run that changes something is a job.** A deploy takes minutes, its sign-ins wait in the person's
  browser, Claude Code moves a call into the background after two minutes and ends its server with the session. So
  `deploy`, `login`, `code` and `install` start a supervisor - `tools/mcp --supervise=<folder>`, in a session of its
  own with the signals at their defaults - which runs the recipe in a process group of its own and writes
  `.cache/mcp/jobs/<id>/` (0700, the ID random hex): `job.json`, what ran and how it ended, and `output.txt`, what it
  printed through `visible_text`. Any server, this session's or a later one's, follows a job there. A job is running
  while its supervisor's pid runs the process of the start it recorded, never by pid alone - a start read as
  `tools/check lock` reads one, in C and UTC with its spaces collapsed - and jobs are pruned after
  `LOG_RETENTION_DAYS`, as the logs are. The server and the supervisor both write `job.json`, so each write is made
  under a lock (`job.lock`). A stop is SIGINT to the run's group, as a terminal's Ctrl-C, and the whole tree ended
  through `proc.py` 30 s later if it is still there: ansible-core's task workers leave the group. The tree is read
  before the SIGINT, since a run that ends at it leaves a worker under PID 1, where nothing leads to it; once the run
  has gone, what it left is ended by each process's start, never by the run's pid, which another may have by then
  (`proc.end_left`). A stop that comes
  before the run has a pid is recorded, and the supervisor sends it once the run has one: both write under the lock,
  so exactly one of them finds the stop and the pid. `cancel` follows the job from where its output ends, so a
  browser block an earlier call returned is not taken for the run waiting again.
- **`runs.py`: the call follows its job.** Each line the run prints goes as `notifications/progress`, which Claude
  Code shows the person under the running call (never the model), with a line a minute while the run is silent, which
  also keeps Claude Code's idle limit from ending the call. The call returns at the run's end, after `wait_seconds`,
  or the first time the run prints a browser block (`ACTION REQUIRED IN YOUR BROWSER`): by then the call is in the
  background, where nothing the person sees says a page waits, and only the agent can tell them. It returns the
  block, the job's ID and where the block ended; `job(id, since)` goes on from there, so no block is returned twice,
  and a call's result holds only what the run printed since it began following.
- **`cancels.py`: why a call was cancelled.** The SDK cancels a tool's task without the reason Claude Code gives, so
  the server reads its stdin through a pipe a thread feeds, noting each `notifications/cancelled` before passing the
  line on. A person's stop - Esc, `AbortError: user-cancel`; `x` in `/tasks`, `AbortError: The operation was
  aborted.` (verified on 2.1.309 to 2.1.319) - stops the run; anything else - the wall clock's `SdkError: Request
  timed out`, a reason not on the list, the session closing - leaves it to `job`, recorded. A later Claude Code that
  words a stop otherwise errs on the safe side: `cancel` still stops it.
- **A deploy that creates names its VMs.** One of the server's own refusals (`deploy_refusal`): `deploy` with no names,
  or `only="provision"` with none, would make the default VM, a convenience of the terminal's that an agent's forgotten
  argument must not reach. It is no `required` in the schema, since the stages that reach every VM, or none, take no
  names. With more than one host it wants `host` too, for a deploy that may create a VM - a name no alias places on a
  host: the current host is the terminal's, as the default VM is. A named VM that exists is found where it is.
- **The hosts** ([§7.14](#714-libclaude_vmhosts--the-kinds-of-host-and-which-host-a-run-is-against)). The `hosts` tool lists them
  (`just host --json`); none switches or removes one. Every run tool takes `host`. `destroy`'s dialog names the host it
  deletes from, and its code holds the host, so an answer for one host's `alpha` is none for another's; the run is
  then given that host, whatever is current by the time it starts (`run_host`: the host given, else where the VMs'
  aliases place them - each name hyphenated, as the justfile takes it - else the current one). The server learns it
  as a UI would, from the command line: `just host --json --for <names> --host <name>`'s `where`, through the same
  recipe its `hosts` tool runs, and imports nothing of the hosts, whose code a pull may change under a long-lived
  process (`hosts_read`; unread, it is a word left out of a title or a dialog, and a deploy that may create a VM is
  refused, since the current host is never implied here). Every run tool's job
  title names its host the same way (`titled_host`), and the title alone: the run is given no `--host` it was not, so
  it resolves its host as at a terminal, and `init`, whose `--host` is the host it sets up, is given none. With more
  than one host, `settings_set`'s dialog names the file it writes - a host's own `local.yml` where one is named, else
  the shared one, every host's - and shows the value there.
- **`ATTENDED`.** A run tool passes `ATTENDED=1` - the pages open and the sign-ins run, and nothing asks - exactly when
  the session is an interactive one on this machine: Claude Code gives its servers `CLAUDE_CODE_ENTRYPOINT=cli` then,
  `sdk-cli` for `claude -p`, and the server reads `SSH_CONNECTION` from its own environment. `just mcp --attended`
  overrides it. A Remote Control session gives its server the same environment as a plain one, so the early return,
  not the attended decision, is what keeps a person from missing a page.
- **The gated tools.** `destroy`, `settings_set`, `init` and `install` carry `anthropic/requiresUserInteraction`,
  which makes Claude Code ask before every call whatever the permission rules say (no hook of the calling project's
  answers it; `-p` and `dontAsk` deny the tool), and run only for Claude Code 2.1.309 or later, the one client whose
  prompt was seen - Claude Desktop most likely runs such a tool unasked.
- **`confirm.py`: the dialog.** `destroy` and `settings_set` also ask in a form elicitation, which shows what is at
  stake - each VM's ID, node, state and size and its work on no remote, from `just status --only=vms,work`; the
  setting's value now and the new one, from `just settings` - and wants a code with the names. The question is the
  tool's first answer, an SDK `Resolve` whose resolver returns `Elicit`: on the 2026-07-28 revision a request sent
  mid-call fails, so the SDK answers the call with an input request, Claude Code shows the dialog and calls again with
  the answer, and only then does the body run - the one place that starts `just destroy --confirm=<names>` or `just
  settings --value`. A project's own `Elicitation` hook can answer a dialog (verified), so the prompt is the human
  gate; the code, an HMAC of the question under a key of the server's, the same each time the SDK asks it again,
  makes a generic accept-every-dialog hook fail. A decline, a cancel - every dialog in `claude -p` - or other words
  run nothing, and the result is the command to run at a terminal. `destroy` takes its names as required, and says a
  held run lock before it asks anything. `settings_set` changes only the settings on `ALLOWED`; `REFUSED` names every
  other setting of `local.yml.example`, so a new one is a decision, and a role variable in no example is refused
  too - an agent steered by what it read must not move `github_projects_api_url`, which the vault's token is sent
  to, or `claude_code_download_url`, which every VM
  downloads Claude Code from. Where a setting's type lets more through, `VALUES`
  holds its value: `claude_code_version` is `stable`, `latest` or a version, since with npm as the install method it
  is the version npm installs, and npm takes any spec there - another package, a repository - as root on every VM.
  What `tools/settings` refuses still applies under it. `init` takes no `--token-secret-file`: the file's contents would go into the vault and to the Proxmox host as
  the token, any file this user can read among them.
- **`server.py`: it always starts.** Claude Code pins a stdio server that dies within 3 s of its start to the older
  protocol revision for 7 days (2.1.318's changelog), which would outlast the fix, so a bad command line, a checkout
  without a justfile or a `just` that cannot read it is each tool's refusal, never an exit. A recipe runs with stdin
  `/dev/null`, in a session of its own (`start_new_session`) with SIGINT, SIGTERM, SIGHUP and SIGQUIT at their
  defaults, cwd the checkout; a call cancelled ends it and everything it started. The tools are async, so a call that
  waits on a run never holds up another. Its instructions, which every session on the machine carries, stay a few
  lines; what a tool needs is in its description, which tool search loads only when the agent picks the tool.

The 2.x `test_mcp_tools.py`, which K14 removed with the recipes, held every recipe and option to a tool or a reason, each schema to JSON Schema
2020-12 and to `just`'s patterns, every `env()` setting to the server's command line at the justfile's default, and
each tool's function to its schema's properties. `test_mcp_server.py` drives the server over stdio with the SDK's own
client, against a copy of the checkout and stand-in Ansible tools; `test_mcp_jobs.py` the same for the runs - a job's
argv and `ATTENDED`, the early return and `job`, a job outliving its server, `cancel`, the branch and the lock refused,
`install` for no other client - and the cancellation reasons; `test_mcp_confirm.py` the confirmations - the prompt on
every gated tool, the dialog's lines, `destroy --confirm` only for the code and the names, nothing for a decline, a
cancel, a generic hook's answer or another client, the allow list; `test_mcp_register.py` runs `just mcp` with a
stand-in `claude`.

### The 2.x side of §7.14: `tools/host` and the inventory's hosts

A checkout can drive more than one Proxmox host. A host is an inventory source laid over the shared one, never a
variable: the first host stays in `inventory/` (`inventory/hosts.yml` and the shared `group_vars/all/`), and each
other is a folder of its own, `hosts/<name>/` - its `hosts.yml`, the one host of the `proxmox` group named as the
folder, and its `group_vars/all/local.yml` and `vault.yml`. A run against it is given
`-i inventory/controller.yml -i hosts/<name>`: `inventory/controller.yml` as a file source loads the shared
`group_vars/all/` beside it but not `inventory/hosts.yml`, so `groups['proxmox']` holds that host alone, and the
host's `group_vars/all/` come second, so they outrank the shared ones. Every playbook and role then works as written:
`proxmox_api_host`, `hosts: proxmox`, the template's build, init's checks and the name refusals all read the run's one
host. `hosts/current` names the current host; `hosts/` is git-ignored and refused by `tests/check_no_local_files.sh`.

- **One core, one adapter.** The rules are a core in `lib/claude_vm/hosts/` that reads and decides and never
  writes: `layout.py` reads the files into `Host` records; `choose.py` answers which host a run is against, over any
  layout that has what its `Layout` protocol names, reading no vault, no environment and no password script, and lists
  the hosts as `just host` shows them; `resolve.py` runs every check a run's host must pass, in their order, the vault
  check among them (`vault_check`, a decision and the key a check that passed is kept under), and `every`, each
  host as `just status` reads it; `setup.py` plans `just init --host`, the switch and the removal; `model.py` holds the
  records, frozen and checked (§7.10). `tools/host` is its one adapter: it reads the arguments into a `Request`,
  prints what the core decided - shell for a recipe to
  `eval`, JSON, a table - and performs every write, `hosts/current` and `hosts/.checked.json` through `store.py` and
  a host's files `O_EXCL`. It says each note on standard error at one of three moments: a `--host` beside another
  host's VM as soon as the host is chosen, a vault nothing here opens when the check runs, the routing note last, once
  every check passed; a refusal carries the notes said before it. `Host` and `Choice` stay the core's, since a
  `Host` holds a whole `local.yml`: `just host --json` is `HostList`, through `wire.to_wire`, and `every`'s JSON a
  private pipe to `just status`'s parent, bare. No front end imports the core: the MCP server asks
  `just host --json` (§7.12), as a UI would.
- **One resolver** (`tools/check host`, which runs `tools/host`) is the one place that
  knows a path. Each VM recipe asks it, in the line `{{ host_env }}`, after its own rules and before its lock: the
  host of the run - `--host`, else a nested recipe's `nested_host=`, else the host the VMs named are on, as their
  aliases record (`# origin`; names on two hosts are refused, one host per run, and beside `--host` a name another
  host's alias records is warned of and reached on the host given), else `hosts/current`'s, else the first - and, for the
  lines after it, `$settings_files` and `$vault_files` (the shared ones first) for the checks, `$host_sources`, each a
  `-i` of the run's (`vm_args`, `tools/status`), `$host_extra`, the other hosts' names and addresses, which `vm_args`
  passes as `claude_hosts_other`, and `$host_unplaced`, the names no alias places on a host, which a deploy that may
  create them asks the other hosts about. A host's sources are never exported as `ANSIBLE_INVENTORY`: the editor and
  every other program a run starts would inherit them, and carry them into a later run, titled for another host. A
  run the aliases send to another host than the current one says so. With one host, and none asked for, it reads
  nothing and a run is as it always was. `VAULT_FILE`, `SETTINGS_FILES` and `INIT_FILES` stay the first host's, and
  given beside another host are refused; an `ANSIBLE_INVENTORY` you exported is left alone with one host, and
  beside more refused for every run, the first host's - given no `-i`, which would read it - among them.
- **What the files say is never a traceback.** A file that is not YAML, a stray inventory file in a host's folder -
  any `.yml`, `.yaml` or `.json` beside its `hosts.yml`, or a folder but `group_vars` and `host_vars`, all of which
  Ansible reads, so a Proxmox host there would be sent this host's secret - is that host's problem, said where the
  host is: a run against another goes on, and `just status` shows it in the host's block. A host's name is held to
  the rule wherever it comes from: the first host's, from `inventory/hosts.yml`, once there is another, since every
  line of theirs says it as `--host <name>`.
- **The kinds table** (`kinds.py`): for each kind of host, as literal data, its inventory group, the settings each
  host of that kind always sets for itself, those of one network that are never inherited, its secret's two vault
  names and what `just host` shows. The resolver, `just host` and `just status` read it and name no Proxmox setting.
  Beside it, `FLEET_KINDS` is the same kinds for the engine's fleet of host folders
  ([§16.9](engine/9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)), which today's product
  never reads: each host still sets its node, storage and bridge for itself, and may set its template's ID, which has
  the table's default; the API's user, token ID, port and certificate checking are no settings there.
- **What never falls through.** The first host's own settings live in the shared files, so a host in `hosts/` would
  inherit whatever it leaves unset. Its token's secret: `proxmox_api_token_secret` in the inventory defaults reads the
  shared `vault_proxmox_api_token_secret` only while the run's Proxmox host was defined in the shared inventory's own
  folder (its `inventory_dir` is localhost's), and `vault_host_proxmox_api_token_secret` otherwise - one expression,
  keyed on where Ansible recorded the host, with no variable a git-ignored file could set to switch it off. A host
  whose vault lacks it is an undefined variable before any request. The resolver refuses either name in the other's
  vault, reading the vaults' names in memory with the recipe's password file (`vault.py`, §7.10) - a password script
  run as Ansible runs it; a vault no password here opens, a vault ID's or a client script's, is said and left to
  Ansible - and keeping a check that passed in `hosts/.checked.json`, by the files' sizes and times, but for `just
  status`'s (`--read-only`),
  which writes only into `.cache/status/`. Nor may a settings file or a vault set what the inventory defaults make
  from the run's host (the kind's `from_host`: `proxmox_api_host`, `proxmox_api_token_secret`, `proxmox_api_url`,
  `proxmox_api_headers`, `proxmox_api_module_defaults`, and the certificate's `proxmox_trust_file`,
  `proxmox_trust_kept`, `proxmox_api_validate` and `proxmox_api_ca_path`), which would outrank the rule for every host: beside another
  host, each is refused in every file a run reads. The kind's always-written settings (for Proxmox, the node,
  storage, bridge, API user, token ID, port, certificate checking and template VMID) are refused missing from the
  host's `local.yml`, naming `just init --host`; and a setting of one network (`vm_ipconfig`, `vm_nameservers`,
  `proxmox_template_custom`, `claude_ssh_host_domain`, `vm_ssh_route`) the shared `local.yml` sets and the host's
  does not is refused, naming the line to add.
- **The other hosts stay protected.** With one host in each run's inventory, two guards would lose sight of the
  others: `claude_vm_inventory_hosts` and `claude_vm_inventory_addresses` add `claude_hosts_other`, so no VM is named
  after another host and no alias takes its address. Destroy forgets no VM's key, and never one by an address.
- **`just host`** lists the hosts from their files alone, replaces `hosts/current` whole (`store.replace`) under the
  run lock, so a run under way ends on the host it started on. With `--json`, `--for` and `--host` ask which host a
  run given those names and that `--host` would reach (`where`, `choose.where`): `choose` made public, no vault opened,
  a refusal said as data. It is a preview, not a reservation: a front end that shows a host for a person to confirm
  passes it to the run as `--host`. `--remove` deletes a host's folder after
  its name is typed at a terminal - never the current host's or the first's, and never its VMs.
- **`just init --host <name>`** sets one up (`tools/check host init`, [§4.12](lifecycle.md#412-aw-init-the-fleet-and-what-it-makes-on-the-host)),
  and `just init` alone works on the current host, as every command does. For a host in `hosts/`, a value for the
  shared files (`--github-user`, `--tailscale`) is refused, and so is an exported token secret, which the first
  deploy's guide exports for the first host: `--token-secret-file` gives a host's own. Nor is one set up while the
  shared vault is encrypted and no password file opens it, since init would make `.vault_pass` anew. **`just vault
  --host`** and **`just settings`** reach a host leniently (`--lenient`): one that lacks a setting it sets for itself,
  since they are how that is put right.
- **`just status`** reads every host at once, a child process each, drawn as one report
  ([§4.6](lifecycle.md#46-aw-status-read-only-drawn-live)); with `--host`, one host. It reads a host in `hosts/`
  through its sources as `-i`, so that its files key the settings kept, every vault loaded (`--vault-file` each), and
  the other hosts handed to it as to every run (`--host-extra`, kept with the settings, unlike `-e`), and keeps each
  host's settings in a folder of its own, `.cache/status/<host>/`; the token's vault name is kept with the snapshot.
  An alias from before 2.5, which records no host, whose VM no host lists is said on the current host's report: no
  prune removes it.
- **A line that says what to run names the host.** With more than one host, `claude_host_flag` (`" --host <name>"`,
  empty with one) ends every `just ... <vm>` line a run prints or writes onto a VM: the retries (`retry_line`,
  `sign_in_failed.yml`); the roles' commands, which NEXT STEPS and their messages say, through `claude_code_host_flag`,
  `github_projects_host_flag` and `tailscale_host_flag`, wired from it; `code.yml`'s `code_editor_flag`, after any
  `--editor`, and the editor's plan, which takes the two apart (`editor_flag`, `host_flag`, each held to its form) for
  its report and the Claude terminal's lines; and the session notes, whose header names the host and which carry it
  in a marker (`<!-- agent-warehouse:on --host <name> -->`) that `session_notes.py`, the window's notes task, reads
  for the rows it writes - a host's name only, so no helper's arguments changed. A VM named is found by its alias
  anyway; the flag reaches it where no alias records it. `just status`'s lines take it from its settings
  (`host_flag`), where each command ends and before what it then says, and destroy's question and `sessions.json`
  name the host. `tests/unit/test_hosts.py` reads every playbook, role and template for a `just` line naming a VM, or a
  host's fleet or template, without it.
