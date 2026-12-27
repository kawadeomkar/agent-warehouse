# aw init

The one first command: it makes the fleet's folder and its first host against a Proxmox host, checks what a first
deploy needs, and says each check as an `ok`, `!!` or `--` line. Against the fake it runs as
`tests/unit/fleet_fixture.py`'s `whole_fleet` runs it.

## Sub-features

- `aw init --no-prompt --host pve --token-secret-file <file> --certificate <fingerprint> --storage local-lvm --bridge
  vmbr0`: the fleet's folder (`fleet.json`, `fleet/hosts/pve/host.yml`, the vault, `vault.age`, sealed) and the host
  pinned by its certificate's fingerprint; exit 0, or 1 where a check said `!!`.
- The pool's mark: the fleet's ID kept in the engine pool's comment, the same ID in `fleet.json`.
- `aw init --check`: the checks alone, nothing written to the host.
- A second `aw init --no-prompt` on the same folder: the same fleet ID, nothing written to the host.

## How to get to it (user POV)

A person clones the repository and runs `./aw init --address <their host>`; it asks for the API token's secret, the
storage and the bridge, then checks what a first deploy needs. With `--no-prompt` every answer comes from its options
and the token's secret from a file, never the command line. Its page is [Commands](../../../docs/reference/commands.md)
(`aw init`) and the getting-started page, [README](../../../README.md).

## Driving it with drive.py

```
tools/env-run python -I tests/verify/drive.py journey init
```

The world is the fake Proxmox alone (`harness.fake_fleet(engine=True, enforce=True)`: VMs alpha, beta running, gamma
stopped, template 9000, the engine's pool `aw-fleet`, role, user and token), its agent answering at once. The steps,
each a folder of the evidence under `init/`:

1. `no-prompt`: `whole_fleet`'s `aw init --no-prompt ...` with a stand-in `ssh` that answers no machine first on
   `PATH`. Checks: the fleet's home is the world's, `fleet.json`'s fleet ID is the pool mark's, `host.yml` and
   `vault.age` are written (the list of the fleet's files is `init/fleet-files.txt`).
2. `check`: `aw init --check`. Checks: its check lines are said, and the step's slice of `calls.log` holds no request
   that changes anything.
3. `again`: `aw init --no-prompt ...` a second time. Checks: exit 0 or 1, the same fleet ID, nothing written.

At the end the fake's own checks run: no request outside the engine's table of privileges (the fake's `unmatched.log`,
under `enforce`) and no write of a VM's configuration without its digest.

## Gotchas

- Against the fake, `init` says `!!` lines a real host might not: no template is built yet and no SSH key of the
  person's is in the world's home. `whole_fleet` accepts exit 1 exactly when a `!!` line was said; so does the
  journey.
- `--address` is not driven: the fake answers on a port of loopback, which `whole_fleet` writes into `host.yml`
  (`api_port`) with `vm_ssh_route: direct`. The address question, the token offer (the script
  `lib/claude_vm/engine/access.py` renders) and the host's root SSH (the template's way to build) are a live run's.
- The token's secret comes from a file of the world's (`<world>/token-secret`), never a command line.
- Unproved here, for a live run: a real Proxmox's TLS (the fake's certificate is the tests' own PKI), its real
  privileges and ACLs beyond the fake's model, root SSH to the host, and the questions at a real terminal.
