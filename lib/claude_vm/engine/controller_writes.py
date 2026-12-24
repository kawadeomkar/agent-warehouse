"""What the new engine writes on the person's computer outside the checkout: one row a place, in the form of 2.x's list,
which K26 deleted (card G8; docs/architecture/engine/4-engine.md §16.4).

Each row says where (`path`, as a person reads it, `~/...`, or by the function of fleet/paths.py that gives it:
`where`), what is there, who writes it, when, what takes it out, and its sources: the files of the new engine that make
the write. A row whose write no card has built yet names its card (`card`) and no source.
tests/unit/test_aw_controller_writes.py finds each row's write where the engine makes it, and fails on a file of the new
engine that writes and is the source of no row; a card that adds a write on the computer outside the checkout adds its
row here in the same commit. The security model's table and the session notes are written from this one.

Data alone: nothing is read or written here.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable

from ..fleet import paths


@dataclasses.dataclass(frozen=True)
class Row:
    """One place the engine writes on the computer: its id, where it is, what it holds, who writes it, when, what takes
    it out, the files of the new engine that write it (by their path in the checkout), the function of fleet/paths.py
    that gives the place where one does, the setting that moves or turns it off where one does, the editor family whose
    own row it is where it is one family's (aw code installs by the family: engine/code.py's SETTINGS_FAMILY), and the
    card that builds a write not built yet."""

    id: str
    path: str
    what: str
    writer: str
    when: str
    removed_by: str
    sources: tuple[str, ...] = ()
    where: Callable[..., object] | None = dataclasses.field(default=None, compare=False)
    setting: str = ""
    editor: str = ""
    card: str = ""


ENGINE = "lib/claude_vm/engine/"
CLI = "lib/claude_vm/cli/"
SSH = "lib/claude_vm/ssh/"
FLEET = "lib/claude_vm/fleet/"
RUNS = "lib/claude_vm/runs/"
GUEST = "lib/claude_vm/guest/"

ROWS: tuple[Row, ...] = (
    Row(
        id="known_hosts",
        path="`~/.ssh/known_hosts`",
        what="the Proxmox host's SSH host key - never a VM's",
        writer=(
            "your own ssh, on the first SSH to the host, which takes the key at first use (accept-new): root SSH to the"
            " host, or the hop's login through it to the VMs (`vm_ssh_route`)"
        ),
        when="init's checks, a template build, and every run whose route to the VMs is the Proxmox host",
        removed_by="nothing: it is yours",
        sources=(f"{SSH}runner.py",),
    ),
    Row(
        id="vm_known_hosts",
        path="`~/.ssh/agent-warehouse.known_hosts`",
        what=(
            "each VM's SSH host key, under the VM's identity (`agent-warehouse-<SMBIOS UUID>`), and each listed"
            " machine's, under `agent-warehouse-machine-<name>`, never an address"
        ),
        writer=(
            "the engine, once a machine's first connection took its key into a scratch file of the run's own (a listed"
            " machine's after your `y` to its fingerprint, at a terminal): one line appended under a short lock"
            " (ssh/hostkeys.py's `file`), or the key the fleet's vault holds for a machine another computer filed"
            " (engine/fleet_keys.py); a line is replaced only for a listed machine that answers with another key, on"
            " your `y` at a terminal to the question that shows both (ssh/hostkeys.py's `replace`). At a client of a"
            " controller, `aw code <name>` files the key the controller holds for that VM (control/client/jump.py)"
        ),
        when="every run that makes or first reaches a VM, and a deploy that first reaches a listed machine",
        removed_by=(
            "nothing: a deleted VM's key stays under its identity, which no VM made later has, so that any VM given it"
            " again is refused, never taken on first use, and a line taken out is filed again from the fleet's vault."
            " A listed machine installed again keeps its name: `aw deploy <name>` at a terminal shows its old key and"
            " its new, and your `y` puts the new one in place of the old here and in the fleet's vault. At a client, a"
            " line taken out is filed again by the next `aw code <name>`, from the controller's answer, never from a"
            " vault"
        ),
        sources=(f"{SSH}hostkeys.py", f"{ENGINE}aliases.py"),
    ),
    Row(
        id="ssh_config",
        path="`~/.ssh/agent-warehouse.conf`",
        what="one `Host` block per VM, so that `ssh <vm>` and the editor reach it, recording the host the VM is on",
        writer=(
            "`aw deploy --only ssh-config` (engine/aliases.py's refresh), and `aw destroy`, which removes one; at a"
            " client of a controller, `aw code <name>`, which writes the controller's jump's block and that machine's"
            " alias through it (control/client/code.py)"
        ),
        when="`claude_ssh_config` on (the default)",
        removed_by=(
            "`aw deploy --only ssh-config` prunes a VM that is gone from its host; `aw destroy` the VM's, unless its"
            " block records another host. At a client, `aw code` takes out its aliases through that controller's jump"
            " for a machine your editor device holds no longer; another controller's blocks, and those of a device"
            " that holds nothing, are left to the verb that leaves or retires that controller"
        ),
        sources=(f"{ENGINE}aliases.py",),
        setting="claude_ssh_config",
    ),
    Row(
        id="ssh_include",
        path="one `Include` line at the top of `~/.ssh/config`",
        what="makes ssh read the file above",
        writer="the same, once: the rest of the file as it was, its mode kept",
        when="`claude_ssh_config_include` on, while ssh does not reach the file yet",
        removed_by="nothing: it is yours to remove",
        sources=(f"{ENGINE}aliases.py",),
        setting="claude_ssh_config_include",
    ),
    Row(
        id="data",
        path="the checkout's own Python environment, in `~/.local/share/agent-warehouse/checkouts/<folder>-<checksum>`"
        " (under `$XDG_DATA_HOME` where it is set)",
        what="this checkout's Python environment, where you bring no virtualenv of your own",
        writer="the launcher, `aw install` (`aw`'s install_env, through uv)",
        when="the first run of a checkout with no environment, and `aw install`",
        removed_by="you: remove the folder",
        sources=("aw",),
    ),
    Row(
        id="vscode_extension",
        path="VS Code's Remote - SSH extension, in `~/.vscode/extensions/`",
        what="Microsoft's extension, from VS Code's marketplace",
        writer="VS Code's own command line, when `aw code` finds it missing",
        when="`editor: vscode`",
        removed_by="VS Code",
        sources=(f"{ENGINE}code.py",),
        editor="vscode",
    ),
    Row(
        id="editor_records",
        path="your editor's own records of the window",
        what="its recent windows and its remote connections' state, in its own data folder",
        writer="the editor itself, when `aw code` opens a window",
        when="every window",
        removed_by="the editor",
        sources=(f"{ENGINE}code.py",),
    ),
    Row(
        id="mcp",
        path="the `agent-warehouse` MCP server's entry in `~/.claude.json`",
        what="what lets Claude Code sessions run these commands",
        writer="Claude Code's own command line, when `aw mcp` runs it",
        when="only after `aw mcp`",
        removed_by="`aw mcp`'s removal, through the same command line",
        sources=(f"{ENGINE}mcp.py",),
    ),
    Row(
        id="sessions_dir",
        path="`destroy_sessions_dir`",
        what="the Claude Code sessions `aw destroy` saved from a VM",
        writer="`aw destroy`",
        when="only where you point it outside the checkout",
        removed_by="you",
        sources=(f"{GUEST}export.py", "lib/claude_vm/control/client/saves.py"),
        setting="destroy_sessions_dir",
    ),
    Row(
        id="fleet",
        path="the fleet's home (fleet/paths.py's `home`): its `client.yml`, this computer's own, and its fleet folder:"
        " each host's folder (its `host.yml` and the API's certificate anchor), `settings.yml`, `machines.yml`, the"
        " vault and the fleet's mark",
        what="the fleet as `init` makes it and the settings, hosts and vault commands change it",
        writer=(
            "`aw init`, `aw init --import` (fleet/importing.py, its fleet folder staged beside its place, then renamed"
            " in), `aw host`, `aw settings` and `aw vault`, and a provision, which keeps a VM's host key in the vault"
        ),
        when="each of those runs",
        removed_by="you: the folder is yours, and the fleet folder the one you copy to a second computer",
        sources=(f"{FLEET}files.py", f"{FLEET}hosts.py", f"{FLEET}importing.py", f"{FLEET}overrides.py"),
        where=paths.fleet_dir,
    ),
    Row(
        id="vault_key",
        path="the vault's key file (fleet/paths.py's `key_file`): at the top of the home, or the data folder's for the"
        " installed program; in neither the fleet folder nor the state folder",
        what="the key the fleet's vault is sealed to, made once and replaced only by `aw vault --rotate`",
        writer="`aw init`, the first time (fleet/vaultkey.py)",
        when="once",
        removed_by="nothing: without it the vault cannot be opened",
        sources=(f"{FLEET}vaultkey.py",),
        where=paths.key_file,
    ),
    Row(
        id="jobs",
        path="the state folder's job folders (fleet/paths.py's `jobs_dir`)",
        what="each run's record, its lock and its log, which `aw logs` and `aw status` read",
        writer="every run (runs/job.py)",
        when="every run",
        removed_by="a run refused at its locks drops its own; you may remove the folder of a run that ended",
        sources=(f"{RUNS}job.py",),
        where=paths.jobs_dir,
    ),
    Row(
        id="computer",
        path="the state folder's `computer` (fleet/paths.py's `computer_file`)",
        what="this computer's own ID, which each line a run leaves on a machine names",
        writer="the first run that changes a machine (runs/computer.py)",
        when="once",
        removed_by="nothing; a cleanup that removes the state folder, and the next run makes another",
        sources=(f"{RUNS}computer.py",),
        where=paths.computer_file,
    ),
    Row(
        id="logs",
        path=(
            "the state folder's `logs/` (fleet/paths.py's `logs_dir`) where LOG_DIR is not set and the fleet's home is"
            " not a checkout's own; LOG_DIR where it is set, the checkout's own `.logs/` otherwise"
        ),
        what="each run's plain-text log, one file a run, the lines a person reads",
        writer="every run (runs/textlog.py)",
        when="every run but one at a terminal with LOG_DIR empty",
        removed_by="the prune (runs/prune.py), past LOG_RETENTION_DAYS, 14 where it is not set",
        sources=(f"{RUNS}textlog.py",),
        where=paths.logs_dir,
    ),
    Row(
        id="locks",
        path="the state folder's lock files (fleet/paths.py's `locks_dir`)",
        what="one empty file a lock - the fleet's, each machine's, the short sections', each short write's - held by"
        " the kernel",
        writer="every run that takes a lock, and every short write of a file of the fleet's, a job's record, the SSH"
        " config or the known-hosts file, and a controller's client's open of its master (runs/locks.py)",
        when="every run but the ones that take none, and every short write",
        removed_by="nothing: empty, and released when the run ends",
        sources=(f"{RUNS}locks.py",),
        where=paths.locks_dir,
    ),
    Row(
        id="run_dir",
        path="a run's own short-lived directory, `aw-run-<job>-<random>`, in the per-user temporary directory",
        what=(
            "what one run hands its children: layer 1's configuration and variables, the helper the system play"
            " installs (card F9), a first connection's scratch"
            " known-hosts file, and the aliases' text while ssh validates it; and layer 1's password socket, in a"
            " folder of its own in /tmp, `aw-secrets-<job>-<random>`, where its path in the run's directory would be"
            " too long for a socket"
        ),
        writer="every run (runs/rundir.py), and those of its steps",
        when="every run",
        removed_by="the run, at its end",
        sources=(
            f"{RUNS}rundir.py",
            f"{GUEST}layer1.py",
            f"{GUEST}variables.py",
            f"{GUEST}system.py",
            f"{SSH}hostkeys.py",
            f"{ENGINE}aliases.py",
        ),
    ),
    Row(
        id="settings_edit",
        path=(
            "the document `aw settings edit` opens, `settings.yml` in a folder of its own, `aw-settings-<random>`, in"
            " the per-user temporary directory"
        ),
        what=(
            "every setting the writes take, each under its description, set or commented out with its value; never a"
            " setting that may hold a secret"
        ),
        writer="`aw settings edit` (fleet/settings_verb.py's `edit`), and the editor it opens on it",
        when="each `aw settings edit`, while the editor is open",
        removed_by="the edit, with its folder, when it returns; the settings it writes go to the fleet's files",
        sources=(f"{FLEET}settings_verb.py",),
    ),
    Row(
        id="vault_edit",
        path=(
            "the document `aw vault` opens with no name, `vault.yml` at 0600 in a folder of its own at 0700,"
            " `aw-vault-<pid>-<random>`, in the person's runtime folder (`XDG_RUNTIME_DIR`), else `/dev/shm`, else the"
            " per-user temporary directory"
        ),
        what=(
            "the vault's secrets in the clear, the fleet's or with `--host` that host's token, each under its"
            " description: the one file that ever holds them so, which in the temporary directory, on a disk that is"
            " not encrypted, can outlive its deletion"
        ),
        writer="`aw vault` (fleet/vault_verb.py's `_edited_once`), and the editor it opens on it",
        when="each `aw vault` with no name, while the editor is open",
        removed_by=(
            "the edit, with its folder, once the editor ends, however it ends; one an `aw` killed meanwhile left, its"
            " guard, once that `aw` is gone; one whose guard was killed too, the next `aw vault`, once that pid is no"
            " process, or the person's logout; the secrets go to the vault"
        ),
        sources=(f"{FLEET}vault_verb.py",),
    ),
    Row(
        id="control_dir",
        path="Ansible's own `~/.ansible/cp`",
        what=(
            "the SSH connection sockets a run shares, the one through the Proxmox host among them where the VMs are"
            " reached through it, and a controller's client's, `c-<hash>`: Ansible's own folder, which layer 1's runs"
            " write too"
        ),
        writer=(
            "every run that reaches a machine (ssh/connections.py), and every verb at a client of a controller, whose"
            " connection to it is shared there too (control/client/transport.py)"
        ),
        when="every run that reaches a machine, and every verb asked of a controller",
        removed_by="each socket goes with its connection",
        sources=(f"{SSH}connections.py", "lib/claude_vm/control/client/transport.py"),
        where=paths.control_dir,
    ),
    Row(
        id="releases",
        path="the installed program's releases, `~/.local/share/agent-warehouse/releases/<version>/` (under"
        " `$XDG_DATA_HOME` where it is set), and the link `current` beside them",
        what=(
            "each release's tree, a clone of its signed tag, with its `release.json` and its own Python environment"
            " (`.venv`), staged beside it as `.<version>.<pid>` until whole; `current` names the release the launcher"
            " starts; `releases/.lock` is the lock an install holds"
        ),
        writer="`aw install` of the installed program, and a first install's `aw install --from .` (git and uv)",
        when="each of those runs; the release before is kept, and a kept one is switched to without a fetch",
        removed_by="you: nothing removes a release's folder yet, and never the one `current` names should go",
        sources=(f"{CLI}install.py",),
    ),
    Row(
        id="launcher",
        path="`~/.local/bin/aw`",
        what="the installed program's launcher: `current` resolved once, then its release's interpreter on its program",
        writer="`aw install` of the installed program, where no file is there",
        when="the first install, and any after it that finds none",
        removed_by="you",
        sources=(f"{CLI}install.py",),
    ),
    Row(
        id="controller_bootstrap",
        path=(
            "the state folder's `controller/` (control/client/state.py's `folder`): `bootstrap.json`, `bootstrap_key`"
            " with its `.pub`, `known_hosts`, `controller.json`, `key` and `saves_key`"
        ),
        what=(
            "what `aw control` makes the control VM with: the VMID it took, with the plan it took it for (the host,"
            " node, name, address, gateway, name server and TPM), the mark its clone's notes carry, the place the"
            " fleet's export was written (card L19a), the fleet key's public line the store step answered, a"
            " public key alone, and the SMBIOS UUIDs of the VMs handed over (card L19); the key its bootstrap account"
            " takes,"
            " and the control VM's host key, pinned by its address and by the controller's ID; then this computer's"
            " client folder: the controller's ID, its tailnet name and this computer's device in `controller.json`,"
            " the device's own key, and its key to the controller's saves (age's identity file, card L18h); at 0600"
            " in a folder of the account's alone"
        ),
        writer=(
            "`aw control` at a computer whose fleet names no controller (control/bootstrap.py; `saves_key`,"
            " control/client/saves.py)"
        ),
        when=(
            "each `aw control` before its hand-over ends, each file where it is not there; `controller.json` again at"
            " each, with the tailnet's name"
        ),
        removed_by=(
            "`aw control` removes `bootstrap_key` and its `.pub` once the fleet's record names the controller (card"
            " L18j), or its next word at the client where a run was cut short between the two: the last step expires"
            " the bootstrap account and takes the key off the control VM, but a new cloud-init instance writes the"
            " VM's kept cloud-init SSH keys back into that account, so no copy is kept here; `aw control`"
            " gives `bootstrap.json` up itself where its VMID holds another's VM; you remove the client's files once"
            " the device is revoked"
        ),
        sources=("lib/claude_vm/control/bootstrap.py", "lib/claude_vm/control/client/saves.py"),
    ),
    Row(
        id="export",
        path=(
            "the file `aw init --export <file>` names, never in the fleet's folder, and the one each hand-over by `aw"
            " control` writes, where its `--export` names or in your home folder (`aw-fleet-<ID>-<time>.age`, card"
            " L19a)"
        ),
        what=(
            "the fleet's export: the fleet's files that travel and its vault, in one age file sealed with a passphrase"
            " or to `--recipient`'s key, at 0600; every secret of the fleet, which that passphrase or key opens"
        ),
        writer="`aw init --export` and `aw control` (fleet/export.py's `_written`), never over a file that is there",
        when=(
            "each `aw init --export`; each hand-over by `aw control`, before anything of the fleet or Proxmox changes"
        ),
        removed_by="you: the file is yours, a second computer's way in and the fleet's backup",
        sources=(f"{FLEET}export.py", "lib/claude_vm/control/bootstrap.py"),
    ),
    Row(
        id="controller_devices",
        path="a controller's client's state folder, `controller/` in the fleet's state folder: an agent device's own"
        " folder, `agents/<device>/`, the editor device's key, `editor_key`, and `.held`",
        what=(
            "a device the client enrolled at the controller by its single-use link: an agent's key, its"
            " `controller.json` and the controller's pinned host key, each 0600 in a folder 0700; or the editor"
            " device's key, 0600; and `.held`, the empty lock file `aw mcp` holds while it asks and enrols, one at a"
            " time (runs/locks.py's `folder_held`), 0600"
        ),
        writer=(
            "the control verb's `--add-device agent` or `--add-device editor` at a client (control/client/control.py),"
            " and `aw mcp` at a client (control/client/agents.py), which enrols an agent device by that road"
        ),
        when="each such enrolment; nothing is kept where the controller refuses it; `.held` at the first `aw mcp`",
        removed_by="you, once the device is revoked at the controller; `.held` never, as no lock file is",
        sources=("lib/claude_vm/control/client/control.py",),
    ),
    Row(
        id="controller_join",
        path=(
            "a controller's client's state folder, `controller/` in the fleet's state folder, on a new computer:"
            " `controller.json`, `key` and `known_hosts`"
        ),
        what=(
            "this computer's own client of the controller, joined by a computer's one-time link: the controller's ID,"
            " its address (the link's host) and this computer's device in `controller.json`, the device's private key,"
            " and the controller's host key pinned under its ID; each 0600 in a folder 0700"
        ),
        writer=(
            "the control verb's `--join` at a new computer whose fleet names a controller (control/client/control.py)"
        ),
        when="each `--join` the controller admits, where no such folder is there; nothing is kept where it refuses",
        removed_by="you, once the device is revoked at the controller",
        sources=("lib/claude_vm/control/client/control.py",),
    ),
    Row(
        id="controller_exports",
        path="`control_export_dir`",
        what="a control VM's scheduled export, one file a day, sealed to this computer's key to the saves and the"
        " recovery key",
        writer="`aw control sync`",
        when="only where you name the folder, outside the fleet's folder and any git work tree",
        removed_by="you",
        sources=("lib/claude_vm/control/client/saves.py",),
        setting="control_export_dir",
    ),
)

# What else the computer holds of a run's, which no row is: other programs' own folders.
ALSO = (
    "uv's cache, `~/.cache/uv`, and the Python it downloads for the checkout's own environment, in"
    " `~/.local/share/uv/python`.",
    "Not files: the sign-in pages opened in your browser, and GitHub's device code put on the clipboard.",
)
