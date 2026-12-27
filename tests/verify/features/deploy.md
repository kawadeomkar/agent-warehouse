# aw deploy

Makes a VM and sets it up: the template if missing, provision (a clone of the template, its size, its record in its
notes, the pool, started, its host key filed under its identity), configure (layer 1's system play and the user's
steps over SSH), the three sign-ins and the editor. Each stage is idempotent; `--only` runs one.

## Sub-features

- `aw deploy <vm> --only provision`: the clone, its configuration, its record, the pool, the start, the first-use host
  key filed under `agent-warehouse-<uuid>` in `~/.ssh/agent-warehouse.known_hosts`.
- The same again: nothing but reads (a provision of a VM that is there changes nothing).
- `aw deploy <vm> --check`: the dry run, nothing written to the host.
- `aw deploy <vm>` whole, with no guest behind the VM: how far the chain gets.
- `aw deploy <vm> --only provision` with no guest: what is left behind when the host key never comes.
- `aw deploy <vm> --only provision --cores 2 --memory 4G --disk 40G`: a size of its own, kept in its record.
- Not yet in the journey: `--repos`, `--project`, `--tags`, `--only configure`, `--only ssh-config`, `--only template`
  (see Gotchas).

## How to get to it (user POV)

After `aw init`, a person runs `aw deploy` (the default VM) or `aw deploy alpha`, watches the live region, signs in to
Claude, GitHub and Tailscale where it asks, and the editor opens on the VM. Its pages are
[Commands](../../../docs/reference/commands.md) (`aw deploy`) and [What `aw deploy` shows](../../../docs/guides/runs.md).

## Driving it with drive.py

```
tools/env-run python -I tests/verify/drive.py journey deploy
```

The world is `tests/unit/test_aw_create.py`'s `_making`: the fake Proxmox (as for [aw init](init.md)), a fleet made by
`aw init --no-prompt` (its step is `deploy/01-world-init`), VM.Audit on `/vms`, the storage's, the bridge's and the
node's grants, template 9000 given this version's record and put in the pool, and an SSH key of the world's home. A
guest is `tests/unit/aw_machine.py`'s stand-in machine: the fake's next clone gets its UUID and its guest agent says its
loopback address, and its `ssh` stand-in goes first on `PATH`. The steps, each a folder under `deploy/`:

1. `provision`: `aw deploy delta --only provision` with a guest. Checks: exit 0; the fake's `state.json` has VM
   `<nextid>` named delta, in the pool, running, its notes holding the engine's record with the machine's UUID
   (`record.json`); a `POST .../qemu/9000/clone` among the step's writes (`writes.txt`, from its slice of `calls.log`);
   the host key filed under the identity, by no address.
2. `again`: the same. Checks: exit 0, nothing but GETs.
3. `check`: `aw deploy delta --check`, the `ssh` stand-in answering no machine. Checks: nothing but GETs. **Fails
   today** (Gotchas, the dry run's line).
4. `whole-no-guest`: `aw deploy delta`, no guest. Checks: exit 2 (failed), the VM still there, no page opened and no
   clipboard filled.
5. `provision-no-guest`: `aw deploy echo --only provision`, no guest. Checks: exit 2, the VM made all the same.
6. `sized`: `aw deploy foxtrot --only provision --cores 2 --memory 4G --disk 40G` with a guest. Checks: exit 0, 2
   cores and 4096 MiB in its configuration, the size in its record.

An entry of its own: `drive.py run --feature deploy --entry <name> --world fleet|vm -- 'deploy <vm> ...'`.

## Gotchas

- **Configure is not driven against a stand-in machine.** Layer 1 runs the environment's own `ansible-playbook`, found
  beside the Python (`lib/claude_vm/guest/layer1.py`), never on `PATH`, so the refusing stand-in does not stop it, and
  against a stand-in machine the real system play would run as the lane's own user, whose home is a VM user's path. The
  journey drives the whole chain only with no guest (`whole-no-guest`). Configure is proved by `just test system`
  (layer 1's play in Molecule's container) and `tests/unit/test_aw_configure.py`'s swapped play, never here.
- **How far a deploy gets with no guest** (seen on a lane, 2026-12-27): the stand-in `ssh` says `No route to host`
  for every address (`tests/unit/aw_machine.py`). A whole `aw deploy delta` of a provisioned VM fails at provision's
  `host key` step in a tenth of a second; configure, the sign-ins and the editor are not run. A new VM's
  `--only provision` waits for the host key up to `engine/create.py`'s `SSHD` (180 s) and fails, the VM made. The dry
  run's configure gets as far as its `reach` step, waits the same three minutes and fails it; the system layer and the
  rest are not run, and the run still exits 0, as `aw deploy --check` does with a report whatever it says. The helper
  gives each no-guest step 420 s.
- **The dry run's line** (a finding, 2026-12-27): `aw deploy delta --check` sent two `PUT`s of the VM's configuration,
  the first writing this run's line (`job: <id> from <host> ...`) into the VM's record, the second clearing it, though
  §16.4 says a check meets a claim "with no line written" and changes nothing. `dry_run.Checking` replaces
  configure's `_claim` but not `_claim_later`, which `Configuring.run` starts for every VM: `claimed` is never set,
  so after `claims.AGAIN` (10 s) `_claim_later` writes the line by `claims.take` and `_give_back` clears it at the end.
  Any `--check` longer than 10 s does it, a real VM's always; one stopped midway leaves the line in the record.
  `tests/unit/test_aw_dry_run.py` runs shorter than 10 s against the fake. The journey's check stays as it is.
- A run's line names this computer's host name. In the network namespace the helper runs under the host name
  `verify-lane`; with `--isolate none` on a VM lane the lane's own name is in `calls.log` and `state.json`, and
  `fetch` holds the evidence for it.
- The template stage is stood in for: `_making` records template 9000 as built by this version. Building one needs
  root SSH to the host and `virt-customize`, a live run's (`tests/unit/test_aw_engine_template.py` holds the build
  against the fakes).
- `--repos` needs `github_user` and a GitHub to clone from (the fake GitHub is Molecule's); the sign-ins and the editor
  need a guest that configure set up. None is in this journey.
- The fake's end checks run at the end of every journey: a request outside the engine's table of privileges or a
  configuration write without its digest fails the journey there, as a finding.
- Unproved here, for a live run: a real clone's time and storage, cloud-init and the QEMU guest agent of a real image,
  a real sshd's host key, configure, the sign-ins (Claude, GitHub's device code, Tailscale), the editor's window.
