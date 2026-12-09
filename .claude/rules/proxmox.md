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
  - "lib/claude_vm/engine/{deploy,dry_run,init_checks}.py"
  - "lib/claude_vm/trust.py"
  - "lib/claude_vm/vendors/tailscale.py"
  - "lib/claude_vm/runs/lock_sets.py"
---

The fleet on Proxmox: the templates, a VM's creation, its name, size and record, and the typed client's reads.
`CLAUDE.md`'s groups hold here too.

## Invariants — do not break these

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
