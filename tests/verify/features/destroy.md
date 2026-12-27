# aw destroy

Deletes a VM of the fleet: it confirms the names, saves the VM's own Claude sessions to this computer, releases the VM
from Claude, GitHub and Tailscale, then deletes it with its disks. It deletes only what it read itself, by the VM's
record in the pool, never by a tag.

## Sub-features

- `aw destroy <vm> --confirm=<vm>`: the save, the release, then `DELETE /nodes/<node>/qemu/<vmid>` with
  `destroy-unreferenced-disks=1`; the VM gone from the host.
- A name two members of the pool carry: refused, exit 1, naming both VMIDs, nothing written.
- No terminal and no `--confirm`: nothing deleted.
- `--set destroy_save_sessions=false --set destroy_release=false`: the deletion alone.
- Not yet in the journey: a stopped VM started for its save and stopped again where it is kept, a save that fails
  keeping the VM, a member that could not be read, `destroy_allow_unrecorded`.

## How to get to it (user POV)

A person runs `aw destroy alpha`, types the name at the question, and sees the save, the release and the deletion said
in turn; an agent's `destroy` tool asks the person in a dialog first. Its pages are
[Commands](../../../docs/reference/commands.md) (`aw destroy`) and
[§4.5](../../../docs/architecture/lifecycle.md#45-aw-destroy-confirm-save-release-delete).

## Driving it with drive.py

```
tools/env-run python -I tests/verify/drive.py journey destroy
```

The world is [aw deploy](deploy.md)'s, with delta and echo provisioned on stand-in machines. The steps, each a folder
under `destroy/`:

1. `twins`: a second VM named delta (VMID 9020) recorded and put in the pool by the fake's admin routes, then
   `aw destroy delta --confirm=delta`. Checks: exit 1, both VMIDs said, nothing written. The twin is then deleted by
   the fake's admin route, a check of its own.
2. `unconfirmed`: `aw destroy echo`, no terminal, no `--confirm`. Checks: echo still there, nothing written.
3. `confirmed`: `aw destroy delta --confirm=delta`, the save and release by default. Checks: exit 0, delta gone from
   the fake's `state.json`, one `DELETE` of that VM among the step's writes.
4. `no-save`: `aw destroy echo --confirm=echo --set destroy_save_sessions=false --set destroy_release=false`. Checks:
   exit 0, echo gone, alpha, beta and gamma still there.

An entry of its own: `drive.py run --feature destroy --entry <name> --world vm -- 'destroy delta --confirm=delta'`.

## Gotchas

- The release against a stand-in machine signs out a stand-in `gh` and `claude`, if the machine has them, and no
  Tailscale device is deleted (no Tailscale is set). Revoking a GitHub token is never done, by design; deleting a
  Tailscale device from this computer is a live run's.
- The save copies the stand-in machine's sessions into the world's `destroy_sessions_dir`: an empty save is a pass.
- Whether a VM runs is read from its own endpoint, never the listing; the fake answers both alike, so the lag that rule
  guards against is not shown here.
- Unproved here, for a live run: a real VM's stop and deletion with its disks on real storage, a real save of Claude's
  sessions, the release from GitHub and Tailscale, and the question at a real terminal.
