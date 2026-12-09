---
paths:
  - "lib/claude_vm/guest/signin/**"
  - "lib/claude_vm/guest/layer2/{github,tailscale}.py"
  - "lib/claude_vm/engine/{login,signin_*}.py"
  - "lib/claude_vm/engine/code.py"
  - "lib/claude_vm/desktop.py"
  - "lib/claude_vm/vendors/tailscale.py"
  - "tests/unit/aw_signins.py"
  - "tests/unit/test_aw_{signin,tailscale,github_credential,login}*.py"
  - "lib/claude_vm/guest/states.py"
  - "lib/claude_vm/ssh/runner.py"
  - "lib/claude_vm/engine/{configure,record,release}.py"
  - "lib/claude_vm/pve/record.py"
---

The sign-ins of a machine to Claude, GitHub and Tailscale, from `aw deploy`, `aw login` and the editor's terminal.
`CLAUDE.md`'s groups hold here too.

## Invariants — do not break these

- **The GitHub sign-in converges both ways, the listing uses whatever token the machine holds, and an eleventh device
  flow is asked about.** Read
  [§16.10](../../docs/architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2) first.
  `lib/claude_vm/guest/layer2/github.py`'s `decide` goes by digests, never a token's prefix: a login made by hand stays,
  the token only listing there, and a cleared token signs out only the login `~/.config/agent-warehouse/gh-login` names;
  nothing is revoked, and no event carries it (`tests/unit/test_aw_github_credential.py`). Past GitHub's ten
  device-flow logins a flow starts only on a yes (`guest/signin/github.py`'s `count`; `test_aw_signin_github_count.py`),
  and the Claude terminal `aw code` opens is held to the same count (`engine/code.py`'s `github_decided`).
- **Claude's sign-in comes back over a forward, or takes a pasted code, and is an `ssh` child the run holds.** Read
  [§16.10](../../docs/architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2) first.
  `lib/claude_vm/guest/signin/claude.py` holds `claude auth login` under the sign-ins' `WRAPPER`, which ends claude's
  whole group however the channel ends; nothing is written on the machine for it, and no pid is kept (X26). The forward
  (`forward.hold`) is one `-L` per loopback family with `ExitOnForwardFailure`, made only under `login_desktop`, for a
  full page of Claude's (`PAGE_PATTERN`), with a browser here and the run not over SSH; else the paste. The code is a
  `Secret` on the run's redaction list, sent on the child's standard input alone and struck from all it says
  (`tests/unit/test_aw_signin_claude.py`, `test_aw_signin_forward.py`).
- **Tailscale's auth key joins a VM once, only the Tailscale the product installed is changed, and choosing no VPN
  never removes it.** Read
  [§16.10](../../docs/architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2) first.
  `lib/claude_vm/guest/layer2/tailscale.py`'s `decide` sends the key, on standard input alone, only from a settled
  `NeedsLogin` with no `HaveNodeKey`, on a VM whose record says it never had a login (its `joined`, never the VM's
  word), never to a node with a login (tailscale#19501), and never again in a run after an `up` that ended
  `Unreachable`. A Tailscale or a login its markers do not name is reported and left; `vpn` off logs nothing out and
  removes nothing (`tests/unit/test_aw_tailscale.py`, `test_aw_signin_tailscale.py`).
