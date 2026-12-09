---
paths:
  - "lib/claude_vm/pve/**"
  - "lib/claude_vm/engine/{access,create,configure,destroy,fleet,golden,init,record,release,template}.py"
  - "lib/claude_vm/cli/status*.py"
  - "lib/claude_vm/status/**"
  - "lib/claude_vm/guest/{export,image}.py"
  - "lib/claude_vm/proxmox.py"
  - "tests/molecule/fake_pve_*.py"
  - "tests/unit/test_aw_{pve,ownership,destroy,create,configure,engine_template,engine_golden,image,engine_init}*.py"
  - "tests/unit/test_aw_{status,fleet,record,release,export,person_key}*.py"
  - "tests/unit/test_status_vms.py"
  - "tests/unit/test_aw_{lock_sets,cli_imports}.py"
  - "tests/unit/test_filters.py"
---

The fleet on Proxmox: what is the fleet's, the templates, a VM's creation and its record, `aw destroy`, `aw status`
and the typed client. `CLAUDE.md`'s groups hold here too.

## Invariants — do not break these

- **A VM is the fleet's by its pool and a valid record, never by a tag.** Read
  [§16.5](../../docs/architecture/engine/5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges) first.
  `lib/claude_vm/pve/ownership.py`'s `owned` is the one gate every change passes, and its `refusal` the one rule both
  readers of the pool call (`engine/fleet.py`'s, `lib/claude_vm/cli/status_pool.py`): a member whose notes hold no
  record of this engine's is not ours, whatever tags it carries, but where destroy's `destroy_allow_unrecorded` lifts
  that one refusal and no other (`tests/unit/test_aw_destroy.py`); nor is a template, a copy's record, a record naming
  no stage, no UUID past a clone's first form, or two of one UUID. Only the pool's reader makes a `Member`, only `owned`
  an `Owned`; a new rule of what is the fleet's goes in `pve/`, once, for both (`tests/unit/test_aw_ownership.py`).
- **A golden template holds nothing of one VM's, and is never trusted.** Read
  [§16.4](../../docs/architecture/engine/4-engine.md#164-engine--the-workflows-one-module-a-verb) first. A VM cloned from one
  runs layer 1 whole. An image is the image entries of `common` and `dev_tools` and Claude Code's install, reading only
  their options and the OS facts (`tests/unit/test_aw_image.py`); it is this engine's by its own record alone, kind
  `golden` or `build` naming its UUID, else never selected, collected or deleted. The build VM carries `<label>-build`,
  never the label; its bake holds the machine's SMBIOS UUID to the build VM's first and rides that one connection, and
  what a clone would inherit (`ciuser`, `sshkeys`, `tags` and the rest) goes before it is made a template. A build ends
  a whole `aw deploy` and never fails it (`tests/unit/test_aw_engine_golden.py`, `test_aw_person_key.py`).
- **A template the project did not build is only read and cloned.** Read
  [Your own base image](../../docs/guides/base-image.md) and
  [§16.5](../../docs/architecture/engine/5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges) first.
  `proxmox_template_custom` names one: nothing changes, rebuilds or deletes it, it is never moved into the pool or given
  a record, the token holds `VM.Audit` and `VM.Clone` on its own path alone, and `custom_template_problems` holds it to
  what a clone needs. A template at `proxmox_template_vmid` with no record of this engine's build is refused, never
  rebuilt; a base outside the Debian family is refused by name (`tests/unit/test_aw_engine_template.py`).
- **`aw destroy` saves what of a VM's Claude Code sessions exists only there before releasing it.** Read
  [§4.5](../../docs/architecture/lifecycle.md#45-aw-destroy-confirm-save-release-delete) first. The save runs as the VM's
  account, never through `sudo`, with Remote Control paused, and `lib/claude_vm/guest/export.py` unpacks the VM's own
  `tar` straight into `destroy_sessions_dir` here: plain files and folders at the names asked for, never through a link
  or outside the folder, bounded before it is read (`tests/unit/test_aw_export.py`). A failed save keeps the VM, neither
  released nor deleted; a running VM goes unsaved only where this run tried its `sshd` and nothing answered, or its
  guest agent was silent (`tests/unit/test_aw_destroy_save.py`).
- **`aw init`'s offer is the one change the product makes on Proxmox outside its templates and VMs, and only on a
  `y`.** Read [§4.12](../../docs/architecture/lifecycle.md#412-aw-init-the-fleet-and-what-it-makes-on-the-host) and
  [Proxmox access](../../docs/getting-started/proxmox-access.md#letting-aw-init-set-it-up) first. What it makes, the pool, the
  roles, the user, one token and their grants, is one list (`lib/claude_vm/engine/access.py`) rendered each time as one
  script, run over root SSH from standard input on a `y` at a terminal (`_offer`) or printed by `--print-commands`, and
  with nobody there nothing is made. Its secret is sealed in the vault first; where it cannot be, `_rescue` deletes only
  the token the script said it made. `tests/unit/test_aw_engine_init.py`'s
  `test_proxmox_is_changed_only_by_the_script_after_a_y_and_by_deleting_the_token_the_run_made` holds it.
- **`aw status` is read-only information, and must never change anything.** Read
  [§4.6](../../docs/architecture/lifecycle.md#46-aw-status-read-only-drawn-live) first. It sends Proxmox GETs alone and writes
  nothing of the fleet's folder, and dials no VM whose key is not filed here (`tests/unit/test_aw_status_pool.py`); it is
  no run, so it takes no lock and makes no job (`tests/unit/test_aw_lock_sets.py`); it loads no workflow and no Ansible
  (`tests/unit/test_aw_cli_imports.py`). On a VM one probe, of a fixed `ALLOWED` list of programs, reads and changes
  nothing, runs no `claude` and never says a token (`tests/unit/test_status_vms.py`,
  `test_the_probe_runs_no_claude_and_never_says_a_token`). It keeps only apt's answers, in the state folder, and adds
  no host key and no alias.
- **One class sends the Proxmox token, on a connection whose certificate verified.** Read
  [§16.5](../../docs/architecture/engine/5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges) first.
    - `lib/claude_vm/pve/client.py`'s `Proxmox` alone writes the `PVEAPIToken` header, its secret a `Secret` revealed
      in the transport; no method returns it, and no error says it (Proxmox's words are `Secret.struck` first).
    - It goes only on `lib/claude_vm/pve/pin.py`'s connection: the host's anchor where it keeps one, else the
      computer's certificates; always checked, with no unchecked mode, and no context logs its keys (`SSLKEYLOGFILE`).
      A certificate that is not the host's is `Unverified`, nothing sent. `tests/unit/test_aw_pve_reads.py` holds it.
- **Every write of a VM's configuration sends `digest`; no write is sent twice.** Read
  [§16.5](../../docs/architecture/engine/5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges) first.
    - `write_config` is one synchronous `PUT` with the digest of the read its changes came from, and `_request` refuses
      a `PUT` or `POST` to a configuration's path without one before anything is sent. A write that left with no answer
      is `Unknown`, settled by reading the VM again; nothing is deleted at a VMID asked for, and a deletion never sends
      `purge` unasked. Every route the client sends has its rows in `privileges.CALLS`, which the fake enforces, and no
      route writes a pool. `tests/unit/test_aw_pve_writes.py` and `test_aw_pve_privileges.py` hold it, on the fake.

## Architecture, and why it looks like this

- **A VM is never named after a host.** Read
  [§4.3](../../docs/architecture/lifecycle.md#43-the-fleet-read-back-the-pool-and-the-records) first.
  `lib/claude_vm/engine/fleet.py`'s `requested` holds every name before Proxmox is asked anything: none is one of the
  fleet's hosts or `localhost`, since a VM's SSH alias would take this computer's connections to that host, and with
  the aliases on, none is a name `ssh` would take for another host. Fleet-wide, a member named after a host is left
  out and said (`tests/unit/test_aw_fleet.py`).
- **`aw destroy` deletes only what it read itself, and releases a VM without revoking anything.** Read
  [§4.5](../../docs/architecture/lifecycle.md#45-aw-destroy-confirm-save-release-delete) first. A name two members carry, or a
  member that could not be read, refuses the run. Whether a VM runs is read from its own endpoint, never the listing,
  which lags (below); a stopped VM started for its save is stopped again where it is kept. A save that fails keeps the
  VM; a release never stops the deletion. `gh` is signed out and no token revoked: revoking one ends every GitHub CLI
  sign-in of the account. A Tailscale device is deleted from this computer by the node's `Self.ID`, held whole to
  `NODE_ID`, and only under the VM's name or Tailscale's `-<n>` of it that no other VM joins as
  (`tests/unit/test_aw_destroy.py`, `test_aw_destroy_save.py`, `test_aw_release.py`).
- **A stopped VM is left stopped, and not waited on.** Read
  [Related switches](../../docs/architecture/convergence.md#related-switches) first. A provisioned VM that is stopped is
  said and left, its configure with it, unless `--start` (`proxmox_vm_start_existing`): its guest agent cannot answer,
  so a wait would run to its deadline. A VM the run created or repaired is always started
  (`tests/unit/test_aw_create.py`'s `test_a_stopped_vm_is_left_stopped_unless_start_is_given`,
  `tests/unit/test_aw_configure.py`'s `test_a_stopped_vm_is_left_stopped_and_never_reached`).
- **A VM's own list of repositories is kept in its record, never on the VM.** Read
  [§4.2](../../docs/architecture/lifecycle.md#42-a-vm-made-the-clone-its-record-its-start-and-its-host-key) first.
  `aw deploy app --repos my-app,my-lib` writes it into the VM's record before the start, and layer 2 clones it in
  place of `github_projects`. A VM with no list follows the setting and is refused `--repos`; another `--repos` adds
  to its list (`tests/unit/test_aw_create.py`).
- **A VM's size is the one it was created with, and every size a run sends is held to its node.** Read
  [Existence is not convergence](../../docs/architecture/convergence.md#existence-is-not-convergence) first. `--cores`,
  `--memory` and `--disk` size the VMs a run creates, and the record keeps that size; another size for a VM that
  exists is refused before anything about it changes, unless it still needs its settings, and a repair keeps the size
  and refuses a larger disk. The cores and memory a run sends are held to the node's, read once a run
  (`lib/claude_vm/engine/create.py`'s `too_large`); a node that cannot be read is said and holds nothing, and the disk
  is not compared (`tests/unit/test_aw_create.py`).
- **A clone's VMID is asked for under the host's `nextid` section, and asked for again where another took it.** Read
  [VMID allocation is racy](../../docs/architecture/failure-modes.md#vmid-allocation-is-racy) first. The VMID and its node
  go into the run's record before the clone is sent; nothing is deleted at a VMID asked for; the new member is owned
  only by its run's job and its own clone's task; and no write takes a VM by its VMID alone, but held to the SMBIOS UUID
  read just before it (`tests/unit/test_aw_create.py`'s
  `test_a_vmid_another_guest_took_is_asked_for_again_and_that_guest_left_as_it_was`).
- **Existence is not convergence: the record's stage says how far a VM got.** Read
  [Existence is not convergence](../../docs/architecture/convergence.md#existence-is-not-convergence) first.
  `lib/claude_vm/engine/create.py`'s `need_configuration` alone decides the settings call, the start and `provisioned`,
  from the record and the cloud-init user, never from a tag or from ownership; `provisioned` is written only once the
  VM has started and its address is read, and `finished` only by a configure that ran all six parts
  (`tests/unit/test_aw_create.py`, `tests/unit/test_aw_configure.py`'s
  `test_the_stage_is_finished_only_once_one_configure_ran_all_six_parts`).
- **A template is compared, not just found.** Read
  [§4.1](../../docs/architecture/lifecycle.md#41-the-base-template-built-and-rebuilt-when-it-differs) first.
  `lib/claude_vm/pve/template.py` judges the base template against what the settings would build, for `aw deploy`
  and `aw status` alike. Raise its `BUILD` whenever a change to the build steps changes what a template is, or the
  templates already built never get it; the fake's template is one this version builds
  (`tests/unit/test_aw_engine_template.py`).
- **The fleet is its pool's members, each read by its own configuration, and a refusal is told by its status alone.**
  Read [§16.5](../../docs/architecture/engine/5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges)
  first. A member whose configuration or record cannot be read, one the token may not read among them, is said and
  never changed. The client's `Denied` is a 401 or a 403 by the answer's status, never by Proxmox's words, which name
  a VM (`VM 4013 is not running`) and are a `Refused` whatever they hold (`tests/unit/test_aw_fleet.py`,
  `tests/unit/test_aw_pve_reads.py`).

## Things that have bitten this repo

- **Proxmox tags arrive in two spellings.** A VM's tags come `;`-joined on the wire, and some versions echo back the `,`
  a write sent: the engine reads them with `proxmox.proxmox_tags` (`lib/claude_vm/pve/answers.py`), each whole and
  trimmed, so `agent-warehouse` is never `agent-warehouse-staging`, and sends them comma-joined; no tag makes a VM the
  fleet's, and the label `vm_label` names is written beside a person's own tags
  ([Tags decide nothing](../../docs/architecture/failure-modes.md#tags-decide-nothing)). `test_filters.py`'s
  `TestProxmoxTags` and `test_aw_record.py`'s `test_the_label_written_is_the_setting_vm_label_s_value_beside_a_person_s_tags`.
- **`/cluster/resources` lags a start by up to ten seconds.** It lists the status the cluster last polled, so a VM a
  run has just started still reads "stopped" there, and so does the pool's listing. Never decide from a listing what
  the same run changed: whether a VM runs, and its address, are read from its own endpoint
  ([`/cluster/resources` lags](../../docs/architecture/failure-modes.md#clusterresources-lags)).
  `test_aw_fleet.py::test_the_listing_s_lag_is_never_read_for_what_a_run_just_changed` and `test_aw_destroy_save.py`
  run against the fake with its lag on (`PUT /api2/json/fake/listing-lag`).
