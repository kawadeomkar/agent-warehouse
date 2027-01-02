# aw status

Read-only and live: every VM of the fleet, the host's storage and capacity, access, the sign-ins, the system and the
work, and what needs doing. Its exit says the report's verdict: 0 nothing wrong, 1 a problem, 2 something could not be
read, 3 the run failed (`lib/claude_vm/schema/words.py`'s `STATUS_EXITS`).

## Sub-features

- `aw status`: the report as text, its exit 0, 1 or 2.
- `aw status --json`: the same report as one JSON document on standard output, the same exit.
- `aw status --only vms` (and `storage`, `capacity`, `access`, `sign-ins`, `system`, `work`, comma-separated): only
  those parts; `vms` alone reads the host and connects to no VM.
- A VM whose guest cannot be reached: exit 2.

## How to get to it (user POV)

A person runs `aw status` whenever they want to know where things stand, before and after a deploy; an agent's
`status` tool runs the same command. Its pages are [Commands](../../../docs/reference/commands.md) (`aw status`) and
[VMs](../../../docs/guides/vms.md) (the exits).

## Driving it with drive.py

```
tools/env-run python -I tests/verify/drive.py journey status
```

The world is [aw deploy](deploy.md)'s, with delta provisioned on a stand-in machine (`status/02-world-provision`). The
steps, each a folder under `status/`:

1. `text`: `aw status`, the guest's `ssh` first. Checks: exit 0, 1 or 2; the report names delta.
2. `json`: `aw status --json`. Checks: standard output parses as JSON alone, names delta, the same exit as the text.
3. `only-vms`: `aw status --only vms`. Checks: a report's exit; the stand-in machine's own `calls.log` gained no `ssh`
   call.
4. `unread-no-guest`: `aw status`, the `ssh` stand-in answering no machine. Checks: exit 2.
5. `joined`: `aw status --json` once delta has joined a tailnet (`vpn` set to `tailscale`, tests/molecule's fake
   `tailscale`). Checks: a person reads the tailnet's account and the VM's tailnet name.
6. `agent-joined`: the agents' server (`tools/mcp`, over stdio as Claude Code starts it) asked its `status` tool of the
   same fleet; its answer is the step's `result.txt`. Checks: the VM's tailnet name is there, `<account>` stands in the
   account's place, and the account is nowhere.
7. `agents-stopped`: `aw status` with the fake's stopped gamma recorded as an agent's. Checks: the line that deletes it.

An entry of its own: `drive.py run --feature status --entry <name> --world vm -- 'status --only capacity'`.

## Gotchas

- Against the fake, the text report says problems a real fleet might not (no Tailscale, no sign-ins on the stand-in
  machine, the fake's storage figures), so `text` holds the exit to a report's (0, 1, 2), not to 0. Which lines it says
  is in the step's `stdout.txt`.
- The fake's alpha, beta and gamma carry this project's tag but no record of this engine's and are not members of its
  pool: a VM is the fleet's by its pool and a valid record, never a tag (`pve/ownership.py`), so the journey's own VMs
  are the fleet's VMs here.
- Status caches what it read in the state folder; each journey's world is new, so no cache of an earlier run is read.
- Unproved here, for a live run: a real guest's answers (disk, memory, the sign-ins' state on a configured VM), a real
  host's storage and capacity, Tailscale's API, and the live region at a real terminal.
