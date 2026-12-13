# 8. Convergence and idempotence

Every run is safe to run again: what it finds done it leaves, and what it finds missing or different it makes. Three
things say what is done, each read before anything changes. The record's **stage** says how far a VM got from its
clone to its first whole configure; the record's **converged digest** says what layer 1 last brought the VM to; and each
step of layer 2 reads the VM before it applies, so that a second run applies nothing. Layer 1's roles are held to that
by Molecule's idempotence stage, which converges again and fails on any task that reports `changed`, the system
scenario's run of the system play as the engine starts it among them; each step of layer 2 by a test of its own
whose second run applies nothing.

## A golden template is a head start

A VM cloned from a golden template ([§4.14](lifecycle.md#414-the-golden-template-new-vms-clone)) converges as any other:
its record has no converged digest yet, so its first configure runs layer 1 whole and every step of layer 2, nothing
skips on the image's say-so, and what the image already holds reports `ok`. A mistake in an image can leave a VM less
ready, never wrong.

## Existence is not convergence

A run that dies between the clone and its end leaves a VM that exists but may have no cloud-init user, no SSH keys, no
start or no host key filed. Keying the repair off the VM's existence would skip it forever. So the VM's record says
where it got to ([§3](README.md#3-the-identity-model)), written by `lib/claude_vm/engine/record.py` as each step ends,
and a run reads it before it does anything:

| The record | What it means | What the next `aw deploy` does |
|---|---|---|
| no record | a pool member the fleet did not make: every clone of the fleet's carries the record's first form | not the fleet's: refused, never changed or deleted ([below](#ownership-comes-before-repair)) |
| its first form (stage `cloning`) | the clone was sent, and its run did not write the record | takes it up where the run that cloned it was lost, from this computer; otherwise it is refused, with the line to delete that VMID in Proxmox |
| stage `unfinished`, not `provisioned` | the settings, the start or the address did not all happen | sends the settings again, starts the VM and waits for its address, whatever its status |
| `provisioned`, not `keyed` | started, its host key not yet filed | takes the host key at first use and files it under the VM's identity |
| `keyed`, stage `unfinished` | made, never configured whole | configures it; the stage becomes `finished` only after a configure of all six parts |
| stage `finished` | configured whole once | configures what differs (below), and leaves a stopped VM stopped |

`lib/claude_vm/engine/create.py`'s `need_configuration` is the one decision whether the settings call, the start and
the write of `provisioned` after it are made: a VM whose configuration has no cloud-init user (which only the settings
call writes), whose record is none or its first form, or which is not `provisioned`; or a repair,
`proxmox_vm_force_update`. Never the stage past the first form, and never a tag: `provisioned` is written only once the
VM has started and its address is read, so a run that failed at the start or the address (a host without the memory, a
Ctrl-C) leaves a VM whose next run starts it, where a cloud-init user alone would have looked finished. A VM that is
`provisioned` is otherwise left as it is, and a second run sends it no write.

The root disk is grown at the create alone, never on a repair: Proxmox cannot shrink a disk a person grew, and writes a
size back in other units. A VM's size is the one it was created with, kept in its record; another size for a VM that
exists is refused before anything about it changes, unless it still needs its settings.

## Ownership comes before repair

A pool member with no valid record is not ours. Only what `lib/claude_vm/pve/ownership.py`'s one rule owns is
repaired: a member of the fleet's pool whose notes carry a record of this engine's that names its own SMBIOS UUID
([§3](README.md#3-the-identity-model)). A member with no record, whatever tags or name it carries, a record that names
another VM's UUID (a clone sent without notes of its own carries its source's), and a VM's record with no stage are
refused, never stamped and taken over: a name that belongs to a VM the fleet did not make can never be provisioned over
or deleted by mistake. No member of the fleet's making is ever without a record: the clone carries the record's first
form as its description, which Proxmox writes into the new VM before it joins the pool, and that first form is owned
only by the run that cloned it, or, where that run was lost, by this computer's next deploy of its name. The record's
block is the engine's alone; every other line of the notes is a person's, kept byte for byte.

## What a configure leaves out

Layer 1 is the slow part of a configure, so it runs only where the VM is not what it last converged to
(`lib/claude_vm/guest/desired.py`). What a VM should be is one digest, a pure function of the play's variables made from
the settings, the VM's own choices and the product's version: every file of the play's roles, the play, the engine's
plugins, and ansible-core's version. A configure leaves layer 1 out where the record's converged digest is that digest
now and the helper's read of the VM finds every state layer 1 makes as the last converge left it, with nothing due:
apt's upgrades, its lists' age, a package, file or unit of the play's gone, cloud-init not done. A run with `--tags`, or
`--remove-key`, always runs it. Where it runs, the record's digests are cleared first, so that a run that fails leaves
none and the next one runs layer 1 again, and both are written after a whole configure whose Tailscale did not fail.
`aw status` says the VMs whose digest differs. Layer 2 runs at every configure: each step's read is its own probe.

`aw deploy --check` is a configure in which every change is a read: layer 1 in Ansible's check mode with its diff, and
each step of layer 2 its own difference, what it would change and from what.

## Related switches

| Setting | Default | Why |
|---|---|---|
| `proxmox_vm_force_update` | `false` | a repair, for one run alone, given with `--set` and kept in no file: each VM the run covers has its settings applied again, its size kept as it was created, and is started, whether or not it was shut down on purpose; where its cloud-init settings change, its next boot is a new cloud-init instance. Off, a run sends a provisioned VM no write |
| `--start` (`proxmox_vm_start_existing`) | off | a deploy must not boot a VM someone shut down deliberately |
| `github_projects_update_existing` | `false` | a run must not disturb local work in a checkout: a checkout there is pulled only by a fast-forward, and only where it is clean |

A VM this run created or repaired is always started. A provisioned VM that is stopped is said and left as it is, its
configure with it, unless `--start`, and is not waited on: its guest agent cannot answer, so a wait would run its whole
deadline and then blame the template, DHCP and the token.
