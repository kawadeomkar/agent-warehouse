"""Configuring a machine, `deploy --only configure` (cards G4 and G9; §16.4): each VM is
reached, its system layer brought to its settings by layer 1's child (guest/layer1.py) running the system play
(guest/system.py), layer 2's steps run on it in their order (guest/layer2/), Tailscale last, its user's real home
read, its record written once every part asked for has run, and its SSH alias written (engine/aliases.py's one). The
sign-ins are the chain's, after it (deploy.py): where they follow (`Plan.follows`), layer 2 says none of their lines.

**The parts.** A configure asks for parts: the six (schema/rules.py's `CONFIGURE_ROLES`), every one where `--tags`
names none, or those it names. The system play runs the three of layer 1 (`SYSTEM_PARTS`); then layer 2's steps of
`claude_code` and of `github_projects` (`layer_2`), each a failure of the VM's as a task of layer 1's is; then
`tailscale`, last: the system play's part `tailscale` where `vpn` is tailscale, which installs the package, and the step
`vpn-join`. Tailscale's failure is never the VM's undoing: it is said once the home, the record and the alias have
run, well or not, and the run ends failed (`Configured.late`). The record's stage becomes `finished` only where one
configure ran all six (`stage_after`), with keyed (the VM was reached over a key filed) and joined (Tailscale's plan of
members, lib/claude_vm/vpn/, made from what `vpn-join` saw), in one write; there too, after such a configure whose
Tailscale did not fail, the digest the VM converged to and what the helper's present read after its last layer-1
child (guest/desired.py; step 5); where layer 1 was left out, that read cleared if the VM reads otherwise at the end.

**The steps of one VM**, each an event of the run (those its options rule out undeclared, `declared`, and a declared
one it passes over by what the run reads ended skipped before it is reached, `Configuring._passed`):

1. Read by a changing read (fleet.requested): a VM the fleet may not change refuses the run where it is named, and is
   left out and said where none is; each target carries its Owned. A VM whose record is not provisioned fails, naming
   the provision line that finishes it.
2. A stopped VM is said and left as it is, never waited on, unless the plan starts it (`start`, which only the whole
   chain, G10, gives): then it is started through its Owned, its task followed, and its address waited for from its
   guest agent.
3. Before anything connects to it: its identity's host key filed in the product's known-hosts file
   (layer1.key_filed, which for a keyed VM says how to file one knowingly), else the VM fails with the line that files
   it. Its Target is the route's (Route.targets, one VM a call, so that one refused fails that VM alone), its master
   made sure of (Route.ensure) and `true` run through the runner until it answers, for SSHD seconds at most; an sshd
   that answered and let no login in fails the VM at once (runner.ended_at_once), saying what to do.
4. Where `--remove-key` names a key (`Plan.remove_key`), the lines that hold it read first in every file sshd reads
   for each of the VM's accounts (guest/keylines.py's `holding`), the person's first where layer 1 logs in as the
   automation account (card F23): a key `vm_ssh_public_keys` lists or one this computer's ssh offers fails the VM with
   why, nothing changed. Then, after layer 1's decision, they are taken out of each file that holds one
   (keylines.remove) before anything else runs; said, with the lines taken out of each file, or that no line held it,
   the VM going on; a file whose lines stay fails it, said.
5. Layer 1, left out where `desired.decide` finds nothing for it to do: no --tags, no line holding a --remove-key's key
   (a VM that never held it is configured as without the flag), the record's digest the settings' and code's now, and
   every state the helper's present reads as the last converge left it, with nothing due (apt's upgrades, its lists'
   age); else the record's digests cleared first, and then: the play's
   variables made from the settings for the parts run (wiring.role_variables, the same parts as
   the child's `--tags`) and written in the run's directory through `system.variables`, held to every secret the run
   holds; then the child, every one of those secrets struck from what it says, handed the vault's vm_password to
   become root with only once the VM's own remote.Password has not been refused in the run, proved first by sudo
   (remote.run_as_root of `true`) where nothing of the run has yet, so that a wrong one costs one failure where PAM
   counts them and layer 1 is not started. A failed task fails the VM, said in
   this engine's words with the task named (cloud-init's own failure with this engine's lines), a VM layer 1 could not
   reach fails saying so, a child that ended otherwise fails with its last words (a play that did not load among
   them), and a run that ended well with no recap heard from the product's callback fails too: a callback of the same
   name beside the play or in a role was loaded in its place (F5).
6. Layer 2: each part's steps run by step.run_steps on a Context of the VM's own (`settings`: the run's values, a
   default made from the machine's name worked out for it, the vault's secrets for the fleet, and what the run sets:
   the VM's name, the host's flag, whether its record says it joined Tailscale, its own list of repositories), and
   the VM's own remote.Password, the vault's vm_password, for a root step where its sudo asks one.
7. The VM user's real home read from the password database through the runner (`getent passwd`), and the workspace
   made from it as every other reader makes it (sessions.projects_dir): the outcome G8's alias is written from, given
   only for a VM that succeeded. At a controller, the read job's account aw-reader then made whole on the VM for them
   (card L93, §16.10).
8. The record written where it changes (record_joined's record.write, under its Owned; Tailscale's join written by it
   as the step ended), else nothing is sent; then
   the alias, where claude_ssh_config is on.

A step that fails fails its VM alone, and the others go on, a route that cannot be used (routes.Unusable) among them:
the others fail with it where the route kept a forward's or the hop login's stop (Route.stopped), which every later
targets raises again.
Before the machines are reached side by side, the hop's shared connection is made sure of again (Route.ready). The
interpreter and sudo are named by their paths in what layer 1 generates and in what layer 2 runs (`SUDO`); nothing here
passes an option that could change them, nor a test's connection.

Standard library, guest/'s modules and the engine's at import; asyncio inside the coroutines, and layer 2's modules and
the VPNs' where they are used.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import TYPE_CHECKING

from .. import sessions
from ..fleet import overrides, registry
from ..guest import account as automated
from ..guest import keylines, keys, layer1, marker, reader, remote, system, wiring
from ..guest.layer2 import tailscale as vpn_join
from ..pve.client import DigestMismatch, ProxmoxError
from ..runs.stages import Declared, Stage, Step
from ..schema import printer, switches
from ..schema.printer import said
from ..schema.rules import CONFIGURE_ROLES
from ..schema.words import Line
from ..secret import Secret
from ..ssh import runner
from ..status.lines import github_app_on
from ..text import one_line
from ..vendors.transport import TransportError
from . import adoption, aliases, claims, fleet, record, report, routes, runlocks

if TYPE_CHECKING:
    import asyncio

    from ..guest import desired
    from ..guest.layer2 import step as steps
    from ..pve.client import Proxmox
    from ..pve.ownership import Owned
    from ..runs import fleet_run
    from ..runs import job as jobs
    from ..runs.attached import Context

# The run's one stage and its steps, as the live view draws them: a run declares only what it runs. Layer 1's own
# events are lines of a machine's work, which name no stage.
STAGE = "configure"
STEPS = (
    Step("start", "start"),
    Step("reach", "reach"),
    Step("key", "key taken off"),
    Step("system", "system layer"),
    Step("claude-install", "Claude Code"),
    Step("claude-settings", "Claude Code's settings"),
    Step("remote-control", "Remote Control"),
    Step("github-auth", "GitHub's sign-in"),
    Step("clones", "checkouts"),
    Step("tailscale", "Tailscale's package"),
    Step("vpn-join", "Tailscale"),
    Step("home", "home"),
    Step("alias", "SSH alias"),
)
DECLARED = Declared("deploy", (Stage(STAGE, "configure", steps=STEPS),))
TAILSCALE = "tailscale"
LAYER_2 = ("claude_code", "github_projects", TAILSCALE)
PART_STEPS = {
    "claude_code": ("claude-install", "claude-settings", "remote-control"),
    "github_projects": ("github-auth", "clones"),
    TAILSCALE: ("vpn-join",),
}
FOLLOWS = ("claude_code_sign_in_follows", "github_projects_sign_in_follows", "tailscale_sign_in_follows")
SYSTEM_PARTS = tuple(part for part in system.PARTS if part not in LAYER_2)
SUDO = remote.SUDO
TAG = "agent-warehouse"
# The stage a VM's record names once one configure ran every part.
FINISHED = "finished"
# How long a machine's sshd is waited for, and the pause between tries.
SSHD = 180.0
PAUSE = 2.0
# One connection that runs `true`, or reads the password database: a few seconds' work.
QUICK = runner.Limits(seconds=30.0, silent=None)
# The task of the system play that fails with what cloud-init reported, said in this engine's words.
CLOUD_INIT_TASK = "Fail with what cloud-init reported"
# The play's own variable that turns the wait for cloud-init off, which a repaired VM's configure is given.
CLOUD_INIT_WAIT = "configure_wait_for_cloud_init"
IDLE_SHUTDOWN = "common_idle_shutdown_minutes"
PACKAGE_STEP = "package_update_upgrade_install"
_FAILED_MODULE = re.compile(r"\('([A-Za-z0-9_]+)',.*\Z", re.S)

NOT_PROVISIONED = "{name} is not provisioned yet, so nothing configures it: {provision} finishes it, then run {line}."
STOPPED_AS_IT_IS = 'VM "{name}" (VMID {vmid}) is stopped, so it was left as it is'
LEFT_STOPPED = (
    STOPPED_AS_IT_IS + " and not configured. Start it in Proxmox and run {line} again, or run {start}, which starts it"
    " and finishes its deploy."
)
LEFT_STOPPED_KEY = (
    STOPPED_AS_IT_IS + ": not configured, and its key not taken off. Start it in Proxmox and run {line} again."
)
RUNS_UNREAD = "{name} was not configured: {why}; {line} tries it again."
TAILSCALE_FAILED = '{name}: Tailscale failed at "{step}": {why}'
NO_ALIAS = "{name}: no SSH alias was written for it, so nothing on this computer reaches it by its name"
CLOUD_INIT_FAILED = (
    "{name}: cloud-init's first boot ended in an error, so the VM may be half set up; /var/log/cloud-init-output.log on"
    " it says why. Building it again is the sure way past a failure that will not repeat (a mirror, a corrupted"
    " download): {destroy}, then "
)
CLOUD_INIT_REPAIR = (
    ". Or repair it by hand, then run {line}. Give that run --set {wait}=false, which leaves out the wait for"
    " cloud-init."
)
CLOUD_INIT = CLOUD_INIT_FAILED + "{provision} and {line}" + CLOUD_INIT_REPAIR
CLOUD_INIT_AGAIN = CLOUD_INIT_FAILED + "{line}" + CLOUD_INIT_REPAIR
CLOUD_INIT_LATER = (
    "{name}: cloud-init ended in an error at the VM's last start{where}, a new cloud-init instance on a VM configured"
    " before, so what it ran then may be half done; /var/log/cloud-init-output.log on it says why. Repair it by hand,"
    " then run {line}. Give that run --set {wait}=false, which leaves out the wait for cloud-init."
)
PACKAGES_PASSED = (
    "{name}: cloud-init's package step failed at the VM's last start, a new cloud-init instance on a VM configured"
    " before, so the configure goes on past it"
)
PACKAGES_WOULD_PASS = (
    "{name}: cloud-init's package step failed at the VM's last start, a new cloud-init instance on a VM configured"
    " before, so a configure would go on past it"
)
PACKAGES_UPGRADED = ", and layer 1's common part upgrades the packages"
LEFT = "left stopped"
TASK_FAILED = '{name}: the task "{task}" failed: {message}'
UNREACHABLE = "{name} could not be reached by layer 1: {message}"
ENDED = "{name}: layer 1 ended with exit status {status} before any task failed: {said}"
BECOME_REFUSED = (
    "{name}: sudo on it did not take {account}'s password, the vault's vm_password, in this run, so layer 1 was not"
    " started"
)
LISTED_SUDO_OFF = (
    "{name}: common_user_passwordless_sudo is false, so its sudo would ask {account} the fleet's VM password and"
    " layer 1 would set it there, and a control VM sends that password to no machine machines.yml lists, so layer 1"
    " was not started: set common_user_passwordless_sudo true, or keep it in a fleet with no control VM"
)
TRUE = ("true",)
NO_RECAP = (
    "{name}: layer 1 ended well but no event of the product's own callback was heard, so what it did is not known: a"
    " callback plugin named aw_events beside the play or in a role was loaded in its place. Remove it, then run {line}"
    " again."
)
NO_HOME = "{name}: the home of its user {user} could not be read: {why}"
UNMARKED = (
    "{name}: its configure ran whole, but its marker could not be written to say so, so --tags is refused on it until"
    " {line} runs whole again: {why}"
)
UNREAD = (
    "{name}: its configure ran whole, but its marker could not be read again to say so, so --tags is refused on it"
    " until {line} runs whole again: {why}"
)
KEY_TAKEN_OFF = "{name}: the key {fingerprint} was taken off its account{s} ({taken})."
UNREAD_LINE = "{name}: the controller's read job's line was not put on {person}, so its status is not read: {why}"
IN_VAIN = "{name}: {words} has no effect on it, since no agent made it: this run leaves its Remote Control as it is."
READ_UNTAKEN = "{name}: the controller's status does not read {person}, so no read job's line is put on: {why}."
READ_NARROWED = (
    "{name}: {count} other line(s) of the controller's read job's key in {file} of {person}, not as it writes them (an"
    " owner's change), were taken out."
)
READ_DECLINED = (
    "{name}: {file} of {person} holds a copy of the controller's read job's line commented out, which is taken as the"
    " owner's no, so its status is not read."
)
REKEY_AT_CONTROLLER = (
    "run {release} at a computer of the fleet, which gives the machine up and the key this control VM files with it,"
    " then {deploy} there, which adopts it again and hands it over"
)
KEY_NOT_HELD = "{name}: no line of {files} holds the key {fingerprint}: there was nothing to take off."
KEY_STAYED = "{name}: the key {fingerprint} was not taken out of every file sshd reads: {left}; {line} tries it again."
KEY_UNREAD = "{name}: {why}; {line} tries it again."
LEFT_AS_IT_IS = (
    "{name}: layer 1 did not run: its settings and code are those it last converged to, and every state it keeps reads"
    " as that converge left it; {again} runs it"
)
RUNS_BECAUSE = "{name}: layer 1 runs: {why}"
CHANGES = (
    "the packages the roles install, and apt's sources for them",
    "two sshd drop-ins that are not hardening: 15- the PATH of SSH sessions, 20- forwarding and keepalives",
    "one sysctl, files in /etc/profile.d and a block in /etc/tmux.conf",
    "Claude's sign-in page writer, a script in /usr/local/bin",
    "Claude Code and its settings in {user}'s home",
    "{user}'s global git identity, where it is unset",
    "the keys vm_ssh_public_keys lists, added to {user}'s ~/.ssh/authorized_keys",
    "the projects folder in {user}'s home",
)
CHANGES_IF = {
    "dev_tools_install_docker": "Docker's apt repository, and Docker where none is installed: its daemon running,"
    " with its bridge, docker0, and its firewall rules",
    "dev_tools_install_node": "NodeSource's apt repository, and Node.js where none is installed",
    "dev_tools_install_gh": "GitHub CLI's apt repository and gh",
    "dev_tools_install_uv": "uv and uvx in /usr/local/bin",
    "claude_code_remote_control": "Remote Control's two system units for {user}, in /etc/systemd/system, its path unit"
    " enabled and running",
    "github_auth": "gh's login as {user}",
}
SWITCHED = {
    "configure_wait_for_cloud_init": "a wait for cloud-init to finish before the play (configure_wait_for_cloud_init)",
    "system_cloud_init_drop_in": "the product's drop-in in cloud-init's configuration (system_cloud_init_drop_in)",
    "system_install_helper": "this release's helper, put on it (system_install_helper)",
    "common_manage_hostname": "its hostname, set to {name} (common_manage_hostname)",
    "common_manage_user": "{user}'s account, its shell and groups as the settings give them (common_manage_user)",
    "common_manage_sudo": "passwordless sudo for {user}, granted or taken away (common_manage_sudo)",
    "common_manage_timezone": "its timezone (common_manage_timezone)",
    "common_guest_agent": "the QEMU guest agent (common_guest_agent)",
    "common_harden_ssh": "sshd's hardening drop-in (common_harden_ssh)",
    "common_apt_upgrade": "every installed package upgraded (common_apt_upgrade)",
    "common_apt_keep_downloads": "each package apt downloads deleted once it is installed (common_apt_keep_downloads"
    " off)",
    "common_masked_units": "these units stopped and masked: {value} (common_masked_units)",
    "dev_tools_keep_existing": "Docker and Node.js already there replaced by the role's own (dev_tools_keep_existing"
    " off)",
    "dev_tools_docker_group": "{user} added to the docker group (dev_tools_docker_group)",
}
SWITCHED_ANY = "{setting} set to {value}, where its profile gives {default}"


class Failed(Exception):
    """One VM's step failed: the sentence that says why. The VM is left as the step found it, for the next run. own: a
    failure of the VM's own (a layer-1 task that failed, or could not reach it), which stays the VM's failure though the
    run is stopping; any other ends the VM stopped once the run is."""

    def __init__(self, sentence: str, *, own: bool = False) -> None:
        super().__init__(sentence)
        self.sentence = sentence
        self.own = own


def _keys_file(word: str, account: str, many: bool) -> str:
    """A file sshd reads keys from, by its word of AuthorizedKeysFile, as a sentence names it: from the account's home
    where it is relative, ~/ before it, or ~<account>/ where many accounts are named."""
    if word.startswith("/") or "%" in word:
        return word
    return f"~{account}/{word}" if many else f"~/{word}"


# ---------------------------------------------------------------- what a run asks ----


@dataclasses.dataclass(frozen=True)
class Plan:
    """What a configure asks: its parts, in CONFIGURE_ROLES' order (every one where --tags named none), whether a
    stopped VM is started first (the chain's --start), the fingerprint --remove-key takes off, "" for none, --take-over
    (claims.take), the run's options as asked (claims.again); follows, the chain's sign-ins come next; named, --tags
    named the parts, which runs layer 1 whatever its digest (§16.4); agent, the agents' server started the run, whose
    switches only a VM an agent made keeps (Configuring._keeping)."""

    parts: tuple[str, ...] = CONFIGURE_ROLES
    start: bool = False
    follows: bool = False
    remove_key: str = ""
    take_over: bool = False
    asked: Mapping[str, object] = dataclasses.field(default_factory=dict, compare=False)
    named: bool = False
    decided: adoption.Decided | None = dataclasses.field(default=None, compare=False)
    agent: bool = False

    @classmethod
    def read(
        cls, tags: object = None, start: object = False, remove_key: object = None, take_over: object = False
    ) -> Plan:
        """The plan of --tags' value as the one check holds it (roles separated by single commas, each one of
        CONFIGURE_ROLES): every part where it names none; and --remove-key's fingerprint, held (guest/keys.py)."""
        named = [part for part in str(tags or "").split(",") if part]
        unknown = [part for part in named if part not in CONFIGURE_ROLES]
        if unknown:
            raise ValueError(f"--tags may name only {', '.join(CONFIGURE_ROLES)}")
        parts = tuple(part for part in CONFIGURE_ROLES if part in named) if named else CONFIGURE_ROLES
        removing = keys.held(remove_key) if remove_key not in (None, "") else ""
        return cls(
            parts=parts, start=start is True, remove_key=removing, take_over=take_over is True, named=bool(named)
        )

    @property
    def system_parts(self) -> tuple[str, ...]:
        """The parts asked that the system play runs, in its order."""
        return tuple(part for part in SYSTEM_PARTS if part in self.parts)


def declared(plan: Plan, *, check: bool = False) -> Declared:
    """What a configure of plan declares, as the live view draws it: the steps it may run (card C60). Its options rule
    a step out: start without --start, the key without --remove-key, a part --tags leaves out (the system layer where
    it leaves out all three of layer 1's); a dry run (check, dry_run.Checking) reads the VM over reach, the system
    layer (Tailscale's package among it) and layer 2's steps alone. A step the run passes over by what it reads of a
    VM or its host ends skipped there instead (Configuring._passed)."""
    parts = plan.parts
    if check:
        kept = {"reach", *(("system",) if plan.system_parts or TAILSCALE in parts else ())}
    else:
        kept = {"reach", "home", "alias", *(("system",) if plan.system_parts else ())}
        kept |= {"start"} if plan.start else set()
        kept |= {"key"} if plan.remove_key else set()
        kept |= {TAILSCALE} if TAILSCALE in parts else set()
    kept.update(key for part in LAYER_2 if part in parts for key in PART_STEPS[part])
    return Declared(
        DECLARED.title, (Stage(STAGE, "configure", steps=tuple(each for each in STEPS if each.key in kept)),)
    )


def layer_2(part: str) -> tuple[steps.AnyStep, ...]:
    """The steps of a part of layer 2, in the order they run: Claude Code's install, its settings and Remote Control;
    gh's sign-in and the clones; Tailscale's join."""
    from ..guest.layer2 import claude_install, claude_settings, clones, github, remote_control, tailscale
    from ..guest.layer2.step import held

    if part == "claude_code":
        return (
            held(claude_install.ClaudeInstall()),
            held(claude_settings.ClaudeSettings()),
            held(remote_control.RemoteControl()),
        )
    if part == "github_projects":
        return (held(github.GitHubAuth()), held(clones.Clones()))
    if part == TAILSCALE:
        return (held(tailscale.VpnJoin()),)
    raise ValueError(f"{part} is no part of layer 2's: one of {', '.join(LAYER_2)}")


def joined(target: fleet.Target, seen: bool) -> tuple[str, ...]:
    """The VPNs target's record names once Tailscale's plan of members (lib/claude_vm/vpn/) took what its step saw: a
    login or a sign-in under way seen, the record's own list kept, never read from the machine."""
    from ..vpn import registry as vpns
    from ..vpn import tailscale as family
    from ..vpn.model import Member, MemberInputs, VmRef, Vpn

    vpn = Vpn(key=TAILSCALE, name="Tailscale", family=TAILSCALE, role=TAILSCALE, sign_in=True)
    marks = tuple(target.record.joined) if target.record is not None else ()
    member = Member(vm=VmRef(name=target.name, vmid=target.vmid), marks=marks, login_seen=seen)
    inputs = MemberInputs(phase="configure", tag=TAG, members=(member,))
    plan = vpns.checked(vpn, inputs, family.plan_members(vpn, inputs))
    return tuple(dict.fromkeys((*marks, *(mark for change in plan.marks for mark in change.add))))


def kept_joined(now: record.Record, vpns: Sequence[str]) -> tuple[str, ...]:
    """The VPNs now's record names with vpns, joined's, added after its own: the record's join field."""
    return tuple(dict.fromkeys((*now.joined, *vpns)))


def record_joined(
    client: Proxmox,
    owned: Owned,
    vpns: Sequence[str],
    *,
    stage: str | None = None,
    keyed: bool = False,
    converged: tuple[str, str] | None = None,
    values: Mapping[str, overrides.Value] | None = None,
) -> None:
    """owned's record with vpns, joined's, added to its join field (kept_joined), and stage, keyed and converged (its
    digest and what was read of it) where given (configure's), and what values, the run's settings, switch off or back
    on (switched_off) where given, in one record.write, nothing sent where it already says so: the one writer of the
    join field, which configure and Tailscale's sign-in call. record.write's errors raised."""

    def change(now: record.Record | None) -> record.Record | None:
        if now is None:
            return None
        digest, present = (now.converged, now.present) if converged is None else converged
        new = dataclasses.replace(
            now,
            joined=kept_joined(now, vpns),
            stage=now.stage if stage is None else stage,
            keyed=now.keyed or keyed,
            converged=digest,
            present=present,
            switched_off=now.switched_off if values is None else switched_off(values, now.switched_off),
        )
        return None if new == now else new

    record.write(client, owned, change)


def stage_after(ran: Sequence[str]) -> str | None:
    """The stage a VM's record takes once a configure ran the parts ran: finished where it ran every one of the six
    parts in that one configure, else None, the stage left as it is."""
    return FINISHED if set(CONFIGURE_ROLES) <= set(ran) else None


def cloud_init_failed(found: Mapping[str, object]) -> tuple[str, ...]:
    """The modules cloud-init's status, the probe's document's user read cloud_init, names in its errors, each once and
    in its order; () where it names none, cannot be read, or names an error of no module."""
    user = found.get("user")
    said = user.get("cloud_init") if isinstance(user, dict) else None
    try:
        status = json.loads(str(said.get("stdout") or "")) if isinstance(said, dict) else None
    except (ValueError, RecursionError):
        return ()
    errors = status.get("errors") if isinstance(status, dict) else None
    if not isinstance(errors, list):
        return ()
    named = [_FAILED_MODULE.match(error) if isinstance(error, str) else None for error in errors]
    if None in named:
        return ()
    return tuple(dict.fromkeys(match[1] for match in named if match is not None))


def home_of(lines: Sequence[str], user: str) -> str:
    """The home directory of user, read from getent passwd's line for it: the sixth field, an absolute path."""
    for line in lines:
        fields = line.split(":")
        if len(fields) >= 7 and fields[0] == user and fields[5].startswith("/"):
            return fields[5]
    raise ValueError("getent gave no line for it with an absolute home")


def unsent(host: fleet.Host, target: fleet.Target) -> bool:
    """Whether target's sudo is sent no password in host's run (runlocks.unsent, review 703's M2)."""
    return runlocks.unsent(host, target.identity)


def sudo_password(host: fleet.Host, target: fleet.Target) -> remote.Password:
    """target's remote.Password for one run: the vault's vm_password, none where unsent."""
    return remote.Password((lambda: None) if unsent(host, target) else (lambda: host.password))


@dataclasses.dataclass(frozen=True)
class Configured:
    """One VM's configure as it ended: its name and identity, its outcome (succeeded, failed or left stopped), the
    stage its record names, and, only where it succeeded, its user's real home and its workspace, which G8's alias is
    written from; late, why Tailscale, its last part, failed, kept whatever came after ("" for none)."""

    name: str
    identity: str
    outcome: str
    stage: str = ""
    home: str = ""
    workspace: str = ""
    late: str = ""

    @property
    def ok(self) -> bool:
        return self.outcome in ("succeeded", LEFT)


class Failures:
    """Layer 1's failed tasks, by machine, as the run's events carry them: the last failed task's name and message of
    each machine's, heard as they come. One listener a run; it never raises."""

    def __init__(self) -> None:
        self.found: dict[str, tuple[str, str]] = {}

    def __call__(self, event: jobs.Event) -> None:
        data = event.data
        if event.kind != "step" or data.get("stage") is not None or event.machine is None:
            return
        if data.get("status") in ("failed", "unreachable") and not data.get("ignored") and "item" not in data:
            self.found[event.machine] = (str(data.get("task") or ""), str(data.get("message") or ""))


# ---------------------------------------------------------------- one VM ----


def rekey_way(name: str, controller: bool = False) -> str:
    """status/lines.py's REKEY_WAY for the listed machine name: the one road by which its changed host key is put in
    place of the old, here and in the fleet's vault (deploy.py's _rekeyed; §16.4); at a controller, which replaces no
    machine's key, REKEY_AT_CONTROLLER (card L46s)."""
    from ..status import lines

    deploy = Line("deploy", {"names": [name]}, host_flag="")
    if controller:
        return said(REKEY_AT_CONTROLLER, {"release": Line("release", {"name": name}, host_flag=""), "deploy": deploy})
    return said(lines.REKEY_WAY, {"deploy": deploy})


def listed_settings(host: fleet.Host, target: fleet.Target) -> Mapping[str, overrides.Value]:
    """A listed machine's settings, resolved for it: the run's values and its own under machines/<its name> among
    them (§16.10)."""
    given = {name: value.value for name, value in host.values.items() if value.layer == overrides.RUN}
    return overrides.resolve(host.home, overrides.ADOPTED, given, machine=target.name, environ=host.environ)


def _switched(name: str) -> object:
    """The value that switches name, a setting of the switch-off list, off, typed as the setting's row types it."""
    return overrides.typed(registry.row(name), switches.OFF[name])


def switched_off(
    values: Mapping[str, overrides.Value], held: Sequence[str] = (), creates: bool = False
) -> tuple[str, ...]:
    """What a VM's record keeps switched off once a run of values, the host's settings with its --set, writes it: held,
    the record's, less each setting the run gave (--set) another value, with each it gave the list's value, in the
    list's order; one only a VM the run creates takes (switches.CREATES) is added at its create alone (creates). A
    person's --set name=true turns one back on, and the record keeps the newest."""
    given = {name: values[name].value == _switched(name) for name in switches.OFF if name in values}
    given = {name: off for name, off in given.items() if values[name].layer == overrides.RUN}
    may = {*switches.OFF} if creates else {*switches.NAMES, *held}
    return tuple(name for name in switches.OFF if name in may and given.get(name, name in held))


def kept_off(held: record.Record | None) -> tuple[str, ...]:
    """What a VM's record (held) keeps switched off: none where it has no record."""
    return () if held is None else held.switched_off


def vm_settings(values: Mapping[str, overrides.Value], names: Sequence[str]) -> Mapping[str, overrides.Value]:
    """A VM's settings for a run: values, the host's, with each setting its record keeps switched off (names) at the
    list's value, but one the run gave itself (--set), which outranks it as a run's value does every file's."""
    changed = {
        name: overrides.Value(name, _switched(name), overrides.RUN)
        for name in names
        if name in switches.OFF and name in values and values[name].layer != overrides.RUN
    }
    return {**values, **changed} if changed else values


def in_vain(host: fleet.Host, target: fleet.Target, agent: bool) -> tuple[str, ...]:
    """The switches an agent's run (agent) gives in vain on target, a machine no agent made: those that take something
    off it past the run (switches.REMOVES), so that no agent's call ends what a person uses."""
    if not agent or (target.record is not None and target.record.made_by_agent):
        return ()
    return tuple(name for name in switches.REMOVES if name in host.values and host.values[name].layer == overrides.RUN)


def beneath(host: fleet.Host, names: Sequence[str]) -> fleet.Host:
    """host with each setting of names, the run's own, as it is where the run gives none; host itself for no names."""
    if not names:
        return host
    given = {name: value.value for name, value in host.values.items() if value.layer == overrides.RUN}
    left = {name: value for name, value in given.items() if name not in names}
    values = overrides.resolve(host.home, host.name, left, environ=host.environ)
    return dataclasses.replace(host, values={**host.values, **{name: values[name] for name in names}})


def own_settings(host: fleet.Host, target: fleet.Target) -> Mapping[str, overrides.Value]:
    """A machine's settings for a run: a listed machine's (listed_settings); a VM's, the host's with what its record
    keeps switched off (vm_settings)."""
    if target.kind == fleet.MACHINE:
        return listed_settings(host, target)
    return vm_settings(host.values, kept_off(target.record))


def listed_profile(host: fleet.Host, target: fleet.Target) -> dict[str, object]:
    """What a listed machine's profile lays over its settings (wiring.profile): its account its own, and the options
    set for it alone left to the person (§16.10)."""
    own = overrides.listed_own(host.home, target.name, environ=host.environ)
    return wiring.profile(wiring.KIND_MACHINE, target.user, own)


def _plain(value: object) -> object:
    return list(value) if isinstance(value, (list, tuple)) else value


def changes(host: fleet.Host, target: fleet.Target, parts: Sequence[str]) -> tuple[str, ...]:
    """What a configure of parts changes on target, a listed machine, by the variables its play is made from (its
    settings under its profile): CHANGES, CHANGES_IF's whose setting is on, and each of the profile's switches that
    the settings kept for it, or the run's, turn another way (SWITCHED). Refused as wiring.role_variables."""
    values = listed_settings(host, target)
    made = wiring.role_variables(values, target.name, parts, listed_profile(host, target))
    some = [text for name, text in CHANGES_IF.items() if name in values and values[name].value is True]
    turned = []
    for name, default in wiring.PROFILES[wiring.KIND_MACHINE].items():
        found = made.get(name)
        if name in made and name not in wiring.FIXED and _plain(found) != _plain(default):
            value = ", ".join(map(str, found)) if isinstance(found, (list, tuple)) else found
            text = SWITCHED.get(name, SWITCHED_ANY)
            turned.append(text.format(setting=name, value=value, default=default, user=target.user, name=target.name))
    opted = (automated.PLAN.format(user=target.user), automated.TAKE_OVER.format(name=target.name, user=target.user))
    opted = opted if target.automation else ()
    return (*(text.format(user=target.user) for text in (*CHANGES, *some)), *turned, *opted)


def flag_of(host: fleet.Host, target: fleet.Target) -> str:
    """The host's flag a line names target with: none for a listed machine, which no host reaches and whose lines
    listed_refusal refuses with --host."""
    return "" if target.kind == fleet.MACHINE else host.host_flag


def withheld(host: fleet.Host, target: fleet.Target, agent: bool) -> bool:
    """Whether a run, an agent's (agent), leaves the store's GitHub token from target, a VM an agent made: the owner's
    GitHub access reaches one by a person's act alone."""
    return agent and target.record is not None and target.record.made_by_agent and GITHUB_TOKEN in host.secrets


def own_secrets(host: fleet.Host, target: fleet.Target, agent: bool = False) -> Mapping[str, Secret]:
    """The vault's secrets target is handed: the host's, less the store's Tailscale key for a listed machine, which no
    road reads for one (§16.10), and less GitHub's token where an agent's run (agent) leaves it out (withheld)."""
    if withheld(host, target, agent):
        return {name: value for name, value in host.secrets.items() if name != GITHUB_TOKEN}
    if target.kind != fleet.MACHINE:
        return host.secrets
    return {name: value for name, value in host.secrets.items() if name != vpn_join.SECRET}


def tailscale_of(target: fleet.Target) -> dict[str, object]:
    """What Tailscale's join reads of target beside its host's settings (guest/layer2/tailscale.py's wanted), here and
    at a controller's Tailscale jobs alike: its name, whether its record names Tailscale, and whether the store's key
    may reach it, a VM's record keeping whether it joined."""
    held = target.record
    return {
        "vm_name": target.name,
        "tailscale_joined_before": held is not None and TAILSCALE in held.joined,
        "tailscale_key_allowed": target.kind != fleet.MACHINE,
    }


GITHUB_APP = "github_app"
GITHUB_TOKEN = "github_token"


def settings_of(
    host: fleet.Host,
    target: fleet.Target,
    values: Mapping[str, overrides.Value] | None = None,
    agent: bool = False,
) -> dict[str, object]:
    """What layer 2's steps and the sign-ins read of target, a VM of host: the host's settings (values, a listed
    machine's own, where given), a row's default made for the machine, the vault's secrets (own_secrets, agent an
    agent's run), and the VM's name, host flag and record's fields (the module's step 6); the store's Tailscale key
    only for a VM, whose record keeps whether it joined, an API key removed on a listed machine only where this
    product's marker records it, and the GitHub App's opt-in only where the record names a controller (§16.10)."""
    import inspect

    values = vm_settings(host.values, kept_off(target.record)) if values is None else values
    found = {name: value.value for name, value in values.items()}
    for row in registry.rows():
        value = values.get(row.name)
        default = row.default
        if not callable(default) or list(inspect.signature(default).parameters) != ["machine"]:
            continue
        if value is not None and value.layer == overrides.DEFAULT and value.value is None:
            found[row.name] = default(machine=target.name)
    found.update(own_secrets(host, target, agent))
    if found.get(GITHUB_APP) is True:
        found[GITHUB_APP] = github_app_on(True, host.fleet.controller)
    held = target.record
    found.update(
        tailscale_of(target),
        host_flag=flag_of(host, target),
        claude_code_key_marked=target.kind == fleet.MACHINE,
        github_token_withheld=withheld(host, target, agent),
        vm_repos=None if held is None else held.repositories,
        vm_push=held is not None and held.push,
    )
    return found


@dataclasses.dataclass(eq=False)
class Configuring:
    """One VM's configure in one run: the run's context, the host, the route, what the run asks, the target as the
    run's read found it, the failures heard, the rules its alias is written by (None: none is), and the run's line on
    it (claims.this); as_root, what layer 2's acts as root go through where not the account's own (card L20d); person,
    the account its other acts run as through as_root's sudo where none other is reached (a controller's, card L46s)."""

    ctx: Context
    host: fleet.Host
    route: routes.Route
    plan: Plan
    target: fleet.Target
    failures: Failures
    rules: aliases.Rules | None = None
    mine: claims.Claim | None = None
    claimed: bool = False
    ended_as: str = "configured"
    stage: str = ""
    home: str = ""
    workspace: str = ""
    late: str = ""
    key_removed: bool = False
    sudo_password: remote.Password | None = None
    become_proved: bool = False
    kept: tuple[str, str] = ("", "")
    after: tuple[str, str] | None = None
    cloud_init_failed: tuple[str, ...] = ()
    as_root: runner.Target | None = None
    person: str = ""
    vain: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        self.vain = in_vain(self.host, self.target, self.plan.agent)
        self.host = beneath(self.host, self.vain)

    @property
    def name(self) -> str:
        return self.target.name

    @property
    def host_flag(self) -> str:
        """The host's flag this machine's lines name: none for a listed machine (flag_of)."""
        return flag_of(self.host, self.target)

    @property
    def key(self) -> str:
        return self.target.identity

    def emit(self, kind: str, text: str, **data: object) -> None:
        self.ctx.emit(kind, self.key, text, **data)

    def step(self, key: str, outcome: str | None = None, why: str = "") -> None:
        extra: dict[str, object] = {"stage": STAGE}
        if outcome is not None:
            extra["outcome"] = outcome
        if why:
            extra["why"] = why
        self.emit("step", key, **extra)

    @property
    def values(self) -> Mapping[str, object]:
        return {name: value.value for name, value in self._settings().items()}

    @property
    def secrets(self) -> tuple[Secret, ...]:
        """Every secret of the vault's the run opened: each host's token's, the VMs' console password and each secret
        the vault holds for the whole fleet."""
        held = (*self.host.tokens.values(), *self.host.secrets.values())
        return tuple(dict.fromkeys((*held, *((self.host.password,) if self.host.password is not None else ()))))

    @property
    def settings(self) -> dict[str, object]:
        """What layer 2's steps read of this VM: see the module's docstring, step 6; the chain's sign-ins follow but
        where the VM keeps deploy_sign_in switched off."""
        own = self._settings()
        kept = own.get("deploy_sign_in")
        follows = self.plan.follows and (kept is None or kept.value is not False)
        return {**settings_of(self.host, self.target, own, self.plan.agent), **dict.fromkeys(FOLLOWS, follows)}

    def line(self) -> Line:
        """The run's own line on this VM (claims.rerun), --only configure's where the run's options are not known, and
        with no --remove-key once that key is off its account (key_removed): there is nothing left to take off."""
        asked = {**(self.plan.asked or {"only": STAGE})}
        if self.key_removed:
            asked.pop("remove_key", None)
        return claims.rerun("deploy", asked, self.host_flag, names=[self.name])

    def again(self, sentence: str, fields: Mapping[str, object]) -> str:
        """sentence filled, which names line(), with the --set values that line leaves out (claims.given_again)."""
        return claims.given_again(said(sentence, fields), self.plan.asked or {})

    @property
    def converged(self) -> bool:
        """Whether the VM's record shows a configure that converged it: its stage finished, or a converged digest."""
        held = self.target.record
        return held is not None and (held.stage == FINISHED or bool(held.converged))

    @property
    def provisions(self) -> bool:
        """Whether the run's own line provisions the VM too: a bare deploy's, the chain's."""
        asked = self.plan.asked
        return bool(asked) and not asked.get("only") and not asked.get("tags")

    def takes_over(self) -> Line:
        return claims.again("deploy", self.plan.asked, self.host_flag, names=[self.name])

    def provision_line(self, **more: object) -> Line:
        return Line("deploy", {"names": [self.name], "only": "provision", **more}, host_flag=self.host_flag)

    async def call[**P, T](self, function: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
        import asyncio

        return await asyncio.to_thread(function, *args, **kwargs)

    def outcome(self, outcome: str) -> Configured:
        kept = outcome == "succeeded"
        home, workspace = (self.home, self.workspace) if kept else ("", "")
        return Configured(self.name, self.key, outcome, self.stage, home, workspace, self.late)

    # ------------------------------------------------------------ the whole ----

    async def run(self) -> str:
        """The VM configured, and said, as runs/fleet_run.py's body: what its end says where it went well (configured,
        or left stopped); Failed where a step failed, said. A stop that ends a wait of the run's own (the guest
        agent's) or a step but one of the VM's own raises asyncio.CancelledError: the VM ended stopped, its stage
        kept."""
        import asyncio

        from ..runs import fleet_run

        self.emit("stage", STAGE, name=self.name)
        try:
            await self._run()
        except asyncio.CancelledError:
            task = asyncio.current_task()
            if not self.ctx.cancelled.is_set() or (task is not None and task.cancelling()):
                raise
            raise asyncio.CancelledError(fleet_run.STOPPED) from None
        except Failed as failed:
            if self.ctx.cancelled.is_set() and not failed.own:
                raise asyncio.CancelledError(fleet_run.STOPPED) from None
            self.emit("stage", STAGE, outcome="failed", why=one_line(failed.sentence, None))
            raise
        self.emit("stage", STAGE, outcome="skipped" if self.ended_as == LEFT else "done")
        return self.ended_as

    async def _run(self) -> None:
        try:
            await self._configure()
        except routes.Refused as refused:
            raise Failed(f"{self.name}: {refused.sentence}") from None
        except (layer1.Refused, keys.Refused, keylines.Refused) as refused:
            raise Failed(f"{self.name}: {one_line(str(refused), None)}") from None
        except keylines.Failed as failed:
            filled = {"name": self.name, "why": one_line(str(failed), None), "line": self.line()}
            raise Failed(self.again(KEY_UNREAD, filled), own=True) from None
        except DigestMismatch as error:
            filled = {"name": self.name, "why": fleet.sentence(error), "line": self.line()}
            raise Failed(self.again(claims.CONTESTED, filled)) from None
        except (ProxmoxError, TransportError, fleet.Refused, record.Unreadable, record.TooLong) as error:
            raise Failed(f"{self.name}: {fleet.sentence(error)}") from None
        except (wiring.Refused, ValueError) as error:
            raise Failed(f"{self.name}: {one_line(str(error), None)}") from None

    async def _configure(self) -> None:
        import asyncio

        self.ctx.job.redact(*self.secrets)
        target = self.target
        if self.vain:
            words = ", ".join(f"{name}={switches.OFF[name]}" for name in self.vain)
            report.say(self.ctx, self.key, "configure", IN_VAIN.format(name=self.name, words=words), "")
        if target.kind == fleet.MACHINE:
            await self._machine()
            return
        found = target.record
        self.stage = found.stage if found is not None else ""
        if found is None or not found.provisioned or found.stage == "cloning":
            filled = {"name": self.name, "provision": self.provision_line(), "line": self.line()}
            raise Failed(self.again(NOT_PROVISIONED, filled))
        if target.runs_unread:
            raise Failed(self.again(RUNS_UNREAD, {"name": self.name, "why": target.runs_unread, "line": self.line()}))
        if not target.running and not self.plan.start:
            start = Line("deploy", {"names": [self.name], "start": True}, host_flag=self.host_flag)
            filled = {"name": self.name, "vmid": target.vmid, "start": start, "line": self.line()}
            then = self.line() if self.plan.remove_key else start
            left = printer.line(then.verb, then.values, refused=False, host_flag=then.host_flag)
            sentence = LEFT_STOPPED_KEY if self.plan.remove_key else LEFT_STOPPED
            report.say(self.ctx, self.key, "vm", self.again(sentence, filled), left)
            self.ended_as = LEFT
            return
        # Before anything connects to it: its key filed under its identity, which the route's Target is checked
        # against (runner.KNOWN_HOSTS), or the line that files it.
        layer1.key_filed(runner.KNOWN_HOSTS, target.identity, self.name, self.host_flag, keyed=found.keyed)
        await self._claim()
        ended, cut = asyncio.Event(), False
        later = asyncio.create_task(self._claim_later(ended))
        try:
            await self._change(found)
        except asyncio.CancelledError:
            cut = True
            later.cancel()
            raise
        finally:
            ended.set()
            if not cut:
                await later
                await self._give_back()

    def _passed(self) -> None:
        """The declared steps this VM passes over by what the run read of it and its host, ended skipped before anything
        runs, so that none is drawn to come (declared): the chain's start where the VM runs, Tailscale's package where
        vpn is not tailscale, the alias where the run writes none."""
        passed = (
            ("start", self.plan.start and self.target.running),
            (TAILSCALE, TAILSCALE in self.plan.parts and self.values.get("vpn") != TAILSCALE),
            ("alias", self.rules is None),
        )
        for key, passes in passed:
            if passes:
                self.step(key, "skipped")

    async def _change(self, found: record.Record) -> None:
        self._passed()
        target = self.target
        automation = self._automation(found)
        if not target.running:
            self.target = await self._start()
        keyed = found.keyed
        reached = await self._reach(automation)
        through = bool(automation) and self.host.home.handed is not None
        self.person = target.user if through else ""
        person = reached if not automation or through else None
        if self.plan.remove_key and person is None:
            person = await self._reach()
        holds = await self._holding(reached, person)
        left = await self._left(reached, found, any(held.lines for held in holds))
        await self._remove_key(reached, *holds, person=person)
        ran = [*await self._system(reached, self.plan.system_parts, left=left)]
        whole = not left and stage_after(self.plan.parts) == FINISHED
        if whole and not (TAILSCALE in self.plan.parts and self.values.get("vpn") == TAILSCALE):
            self.after = await self._converged(reached)
        person = person or await self._reach()
        self.as_root = reached if through else None
        for part in LAYER_2[:-1]:
            if part in self.plan.parts:
                await self._layer_2(person, part)
                ran.append(part)
        vpns = found.joined
        if TAILSCALE in self.plan.parts:
            vpns = await self._tailscale(reached, left, read=whole, person=person)
            ran.append(TAILSCALE)
        try:
            await self._home(person)
            await self._vm_reader(reached)
            stage = stage_after(ran)
            converged = None
            if stage == FINISHED and not self.late:
                converged = await self._still(reached) if left else self.after
            changed = converged is not None and converged != self.kept
            keeping = self._keeping(found)
            switching = keeping is not None and switched_off(keeping, found.switched_off) != found.switched_off
            if (stage is not None and stage != self.stage) or not keyed or vpns != found.joined or changed or switching:
                await self._record(stage or self.stage, vpns, converged, keeping)
            await self._alias(person)
        finally:
            self._say_late()
        self.ended_as = f"configured, {self.stage}" if self.stage else "configured"

    async def _machine(self) -> None:
        """A listed machine's configure, its marker this fleet's or written by the run's start (deploy.py), over the key
        that start read the marker by: reached as its own account, its system layer under its profile, layer 2's parts
        Tailscale last, never sent the store's key, its home, its marker's configured line (_finished), and its alias
        (card J12); one that opts in to aw-auto (card L20d) reached as it for the system layer, the keys, the marker and
        layer 2's acts as root, the rest as its own (by sudo at a controller, L46s). No record, no Proxmox (§16.4)."""
        if self.rules is None:
            self.step("alias", "skipped")
        automation = self.target.automation
        reached = await self._reach(automation)
        through = bool(automation) and self.host.home.handed is not None
        person = await self._reach() if automation and not through else reached
        self.person = self.target.user if through else ""
        holds = await self._holding(reached, person)
        await self._remove_key(reached, *holds, person=person)
        await self._system(reached, self.plan.system_parts)
        self.as_root = reached if automation else None
        for part in LAYER_2[:-1]:
            if part in self.plan.parts:
                await self._layer_2(person, part)
        if TAILSCALE in self.plan.parts:
            await self._tailscale(reached, person=person)
        try:
            await self._home(person)
            await self._reader(reached if through else person)
            await self._finished(reached)
            await self._alias(person)
        finally:
            self._say_late()
        self.ended_as = "configured"

    async def _finished(self, reached: runner.Target) -> None:
        """The marker's configured line written once a configure ran every part, unless the run's start read this
        fleet's finished marker, where the marker read again is this fleet's and unfinished (marker.unfinished) and
        decide still changes it; Failed, the machine's own, where that read (UNREAD) or the write (UNMARKED) failed
        (§16.4)."""
        import datetime

        decided, name = self.plan.decided, self.target.name
        if decided is None or stage_after(self.plan.parts) != FINISHED:
            return
        start = decided.reads.get(name)
        if isinstance(start, marker.Fields) and start.fleet == decided.fleet and start.configured is not None:
            return
        env, again = dict(self.host.environ), Line("deploy", {"names": [name]}, host_flag="")
        now = await marker.read(self.ctx.job, reached, env=env)
        if isinstance(now, marker.NotReached):
            raise Failed(self.again(UNREAD, {"name": name, "line": again, "why": now.why}), own=True)
        decision = adoption.decide(decided.fleet, now, adoption.Asked.PLAIN, machine=name)
        if decision.outcome is not adoption.Outcome.CHANGE or not isinstance(now, marker.Fields):
            return
        if not marker.unfinished(decided.fleet, now):
            return
        day = datetime.datetime.now().date()
        data = marker.render(name, now.adopted or day, decided.fleet, configured=day)
        written = await marker.write(self.ctx.job, reached, data, env=env, password=self.password())
        if not isinstance(written, marker.Done):
            why = getattr(written, "reason", "") or getattr(written, "said", "") or getattr(written, "why", "")
            raise Failed(self.again(UNMARKED, {"name": name, "line": again, "why": why}), own=True)

    async def _claim(self) -> None:
        """The run's line written on the VM by machine_claims' rule (claims.take), and another computer's line met said;
        Failed, the VM's, where the rule stands this run back."""
        owned, mine = self.target.owned, self.mine
        assert owned is not None and mine is not None
        rule, over = str(self.values["machine_claims"]), self.plan.take_over
        try:
            met = await self.call(claims.take, self.host.client, owned, mine, rule, over)
        except claims.Claimed as claimed:
            settings = claims.given(self.plan.asked)
            sentence = claims.said(self.name, claimed.met, rule, over, self.takes_over(), settings=settings)
            raise Failed(sentence) from None
        self.claimed = met is None or over
        if met is not None:
            report.say(self.ctx, self.key, "vm", claims.said(self.name, met, rule, over, self.takes_over()), "")

    async def _claim_later(self, ended: asyncio.Event) -> None:
        """Where another computer's line was left in place (inform), this run's written once that one is gone, looked
        for every claims.AGAIN seconds until ended; a look that fails is left to the next."""
        import asyncio

        owned, mine = self.target.owned, self.mine
        while not self.claimed and owned is not None and mine is not None:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(ended.wait(), claims.AGAIN)
            if ended.is_set() or self.ctx.cancelled.is_set():
                return
            with contextlib.suppress(ProxmoxError, TransportError, record.Unreadable, record.TooLong, ValueError):
                met = await self.call(
                    claims.take, self.host.client, owned, mine, claims.INFORM, False, self.ctx.stopping
                )
                self.claimed = met is None

    async def _give_back(self) -> None:
        """The run's line cleared from the VM (claims.give_back), but after a stop, which sends nothing more."""
        owned, mine = self.target.owned, self.mine
        if not self.claimed or self.ctx.cancelled.is_set() or owned is None or mine is None:
            return
        try:
            await self.call(claims.give_back, self.host.client, owned, mine)
        except (ProxmoxError, TransportError, record.Unreadable, record.TooLong, ValueError) as error:
            text = f"{self.name}: this run's line was left in its record: {fleet.sentence(error)}"
            report.say(self.ctx, self.key, "vm", text, "")

    def _say_late(self) -> None:
        """Tailscale's failure said, with the line that retries it, once the steps after it ended, well or not: on a
        listed machine, which no key joins, the web login's."""
        if self.late:
            again = Line("deploy", {"names": [self.name], "tags": TAILSCALE}, host_flag=self.host_flag)
            if self.target.kind == fleet.MACHINE:
                again = Line("login", {"names": [self.name], "only": TAILSCALE}, host_flag="")
            left = printer.line(again.verb, again.values, refused=False, host_flag=again.host_flag)
            report.say(self.ctx, self.key, TAILSCALE, self.late, left)

    # ------------------------------------------------------------ step 2: a stopped VM started ----

    async def _start(self) -> fleet.Target:
        """The stopped VM started and its agent waited for: the VM read again, with its address."""
        from ..pve import agent

        target = self.target
        owned = target.owned
        assert owned is not None
        client = self.host.client
        self.step("start")
        task = await self.call(client.start, owned, self.ctx.stopping)
        await self.call(client.follow, task, None, self.ctx.stopping)
        if target.mac:
            cancelled = self.ctx.cancelled
            await agent.wait_for_address(client, target.node, target.vmid, target.mac, agent.DEADLINE, cancelled)
        requested = await self.call(fleet.requested, self.host, (self.name,), change=True)
        [read] = adoption.kept(self.plan.decided, requested.targets)
        if not read.address:
            raise Failed(" ".join(requested.said) or f"{self.name} reported no address")
        self.step("start", "done")
        return read

    # ------------------------------------------------------------ step 3: reached ----

    def _automation(self, found: record.Record) -> str:
        """The account layer 1 logs in as where it is not the machine's own: the one the VM's record says it was made
        with, "" for none; wiring.Refused where the play's variables (vm_automation_user, which a machine's profile
        lays empty) name another."""
        named = str(self._variables(("common",))["common_automation_user"])
        moved = wiring.moved(self.name, found.automation, named)
        if moved:
            raise wiring.Refused(moved)
        return found.automation

    async def _reach(self, account: str = "") -> runner.Target:
        """The VM's Target as account (the machine's own where ""), from the route, the hop's master and its own made
        sure of and `true` answered over it."""
        import asyncio
        import time

        self.step("reach")
        logs_in = dataclasses.replace(self.target, user=account) if account else self.target
        [reached] = await self.route.targets([logs_in])
        if reached.hop is not None:
            await self.route.ready()
        end = time.monotonic() + SSHD
        while True:
            master = await self.route.ensure(reached)
            if master is None:
                master = await self.route.take(reached)
                if master.ok:
                    break
            why = "" if master.ok else master.said
            if not why:
                result = await runner.run(self.ctx.job, reached, ["true"], None, QUICK, dict(self.host.environ))
                if isinstance(result, runner.Done) and result.status == 0:
                    break
                why = getattr(result, "said", "") or "it did not answer"
            held = (reached.known_hosts or runner.KNOWN_HOSTS, self.key)
            listed = runner.LISTED_IDENTITY.fullmatch(str(self.key))
            way = rekey_way(self.name, self.host.home.handed is not None) if listed else ""
            if told := runner.ended_at_once(self.name, self.target.address, why, held, way):
                raise Failed(told + ".")
            if time.monotonic() > end:
                raise Failed(f"{self.name} at {self.target.address} could not be reached: {one_line(why, 300)}")
            await asyncio.sleep(PAUSE)
        self.step("reach", "done")
        return reached

    async def _left(self, reached: runner.Target, found: record.Record, taking: bool) -> bool:
        """Whether layer 1's child is left out (guest/desired.py's decide), said either way where the record holds a
        digest; taking, a key's lines are to be taken off, runs it. Where it runs and a layer-1 child or a key's removal
        comes, the record's digests are cleared first."""
        from ..guest import desired

        self.kept = (found.converged, found.present)
        why = desired.NO_DIGEST
        if found.converged and not self.plan.named and not taking:
            wanted = await self.call(self._wanted)
            ask = await self.call(self._ask) if found.converged == wanted else desired.Ask()
            read = None
            if found.converged == wanted and found.present and not ask.child:
                read = await self._read(reached, ask, due=True)
            why = desired.decide(found.converged, found.present, wanted, ask, read)
            self.emit("step", RUNS_BECAUSE.format(name=self.name, why=why) if why else self._left_said())
        if not why:
            return True
        vpn = TAILSCALE in self.plan.parts and self.values.get("vpn") == TAILSCALE
        if any(self.kept) and (self.plan.system_parts or taking or vpn):
            owned = self.target.owned
            assert owned is not None
            await self.call(record_joined, self.host.client, owned, (), converged=("", ""))
            self.kept = ("", "")
        return False

    def _left_said(self) -> str:
        again = Line("deploy", {"names": [self.name], "tags": ",".join(CONFIGURE_ROLES)}, host_flag=self.host_flag)
        return said(LEFT_AS_IT_IS, {"name": self.name, "again": again})

    def _profile(self) -> dict[str, object]:
        """What the machine's kind lays over the settings (wiring.profile): nothing for a VM; a listed machine's, its
        account its own and the options set for it alone left to the person (§16.10)."""
        if self.target.kind != fleet.MACHINE:
            return wiring.profile(wiring.KIND_VM)
        return listed_profile(self.host, self.target)

    def _settings(self) -> Mapping[str, overrides.Value]:
        """The settings the machine's variables are made from, its profile laid over them: the host's for a VM, with
        what its record keeps switched off; a listed machine's resolved for it, the run's values and its own
        under machines/<its name> among them (§16.10)."""
        return own_settings(self.host, self.target)

    def _variables(self, parts: Sequence[str], *, wait: bool = True) -> dict[str, object]:
        """The play's variables for parts on the machine (wiring.role_variables of _settings under _profile, taken where
        a controller's take job left it with the fleet key alone, Host.taken); with wait false, the play's wait for
        cloud-init left out. The idle shutdown is off on every machine but a VM an agent's run made."""
        values = self._settings()
        if not wait:
            values = {**values, CLOUD_INIT_WAIT: overrides.Value(CLOUD_INIT_WAIT, False, overrides.RUN)}
        made = wiring.role_variables(values, self.name, parts, self._profile(), self._taken())
        if IDLE_SHUTDOWN in made and not (self.target.record and self.target.record.made_by_agent):
            made[IDLE_SHUTDOWN] = 0
        return made

    def _taken(self) -> bool:
        """Whether a controller's take job left the machine with the fleet key alone (Host.taken)."""
        return bool(self.target.identity) and self.target.identity in self.host.taken

    def _wanted(self) -> str:
        from ..guest import desired

        key = self.host.tokens.get(self.host.name)
        values = self._settings()
        password = None if unsent(self.host, self.target) else self.host.password
        chosen = desired.choices(self.name, values, password=password, key=key)
        return desired.digest(values, chosen, desired.version(), self._profile(), self._taken())

    def _ask(self) -> desired.Ask:
        from ..guest import desired

        document = self._variables(system.PARTS)
        return desired.ask(document, wait=document.get(CLOUD_INIT_WAIT) is not False)

    async def _read(self, reached: runner.Target, ask: desired.Ask, *, due: bool) -> desired.Found | None:
        from ..guest import desired

        if reached.hop is not None:
            await self.route.ready()
        env, password = dict(self.host.environ), self.password()
        return await desired.read(
            self.ctx.job, reached, self.target.user, ask, due=due, env=env, password=password, become_exe=SUDO
        )

    async def _still(self, reached: runner.Target) -> tuple[str, str]:
        """A run that left layer 1 out: the record's pair, its read cleared where what is read now differs."""
        from ..guest import desired

        converged, present = self.kept
        ask = await self.call(self._ask)
        read = None if ask.child else await self._read(reached, ask, due=False)
        return converged, present if read is not None and desired.seen(read.found) == present else ""

    async def _converged(self, reached: runner.Target) -> tuple[str, str]:
        """What a whole converge records: its digest, and that of what is read of the VM now ("" where unread)."""
        from ..guest import desired

        wanted = await self.call(self._wanted)
        ask = await self.call(self._ask)
        read = None if ask.child else await self._read(reached, ask, due=False)
        return wanted, "" if read is None else desired.seen(read.found)

    # ------------------------------------------------------------ step 4: a key taken off ----

    def _accounts(self, reached: runner.Target, person: runner.Target | None) -> list[tuple[runner.Target, str]]:
        """--remove-key's accounts, each the Target reached and the account acted as through its sudo ("" its own): the
        person's first where layer 1's account, reached, is another (card F23); at a controller, the person's through
        reached's sudo (Configuring.person, card L46s)."""
        if self.person:
            return [(reached, self.person), (reached, "")]
        return [(reached, "")] if person is None or person is reached else [(person, ""), (reached, "")]

    async def _holding(self, reached: runner.Target, person: runner.Target | None = None) -> list[keylines.Holding]:
        """--remove-key's key's lines on each of the VM's accounts (_accounts), read before layer 1 is decided on
        (keylines.holding); none without the flag."""
        if not self.plan.remove_key:
            return []
        self.step("key")
        listed = self.values.get("vm_ssh_public_keys") or ()
        assert isinstance(listed, (list, tuple))
        env = dict(self.host.environ)
        return [
            await keylines.holding(
                self.ctx.job,
                account,
                self.plan.remove_key,
                name=self.name,
                env=env,
                listed=listed,
                password=self.password(),
                become_exe=SUDO,
                person=acting,
            )
            for account, acting in self._accounts(reached, person)
        ]

    async def _remove_key(
        self, reached: runner.Target, *holds: keylines.Holding, person: runner.Target | None = None
    ) -> None:
        """--remove-key's key taken out of the files _holding read for each of the VM's accounts (keylines.remove with
        that listing, never a second sshd -T), before its system layer: holds are each account's lines, the person's
        first where person is another account than reached (card F23). An account none of whose files holds the key is
        passed over, and a VM none of whose accounts holds it goes on, said (K14c); Failed (KEY_STAYED) where a file's
        lines stay or an account's removal was refused."""
        if not holds:
            return
        accounts = self._accounts(reached, person)
        fingerprint, many = holds[0].fingerprint, len(accounts) > 1
        taken: list[str] = []
        said: list[str] = []
        left: list[str] = []
        for (account, acting), held in zip(accounts, holds, strict=True):
            named = acting or account.account
            said += held.listed.said(self.name)
            if not held.lines:
                continue
            try:
                removed = await keylines.remove(
                    self.ctx.job,
                    account,
                    given=keylines.Given((self.plan.remove_key,)),
                    listed=held.listed,
                    name=self.name,
                    env=dict(self.host.environ),
                    password=self.password(),
                    become_exe=SUDO,
                    person=acting,
                )
            except keylines.Refused as refused:
                left.append(f"the key lines of {named} were not changed ({one_line(str(refused), None)})")
                continue
            if isinstance(removed, keylines.NotReached):
                left.append(f"the key lines of {named} were not changed as asked ({removed.why})")
                continue
            stayed: list[str] = []
            for each in removed.files:
                if each.state == "removed":
                    where = _keys_file(each.file, named, many)
                    taken.append(f"{each.count} {'line' if each.count == 1 else 'lines'} of {where}")
                elif each.state in ("refused", "failed"):
                    stayed.append(each.said(self.name))
            left += stayed
            said += [line for line in removed.said(self.name) if line not in stayed]
        filled = {"name": self.name, "fingerprint": fingerprint}
        if taken:
            text = KEY_TAKEN_OFF.format(**filled, s="s" if many else "", taken=", ".join(taken))
            report.say(self.ctx, self.key, "configure", text, "")
        elif not any(held.lines for held in holds):
            places = [
                _keys_file(each.file, acting or account.account, many)
                for (account, acting), held in zip(accounts, holds, strict=True)
                for each in held.listed.files
            ]
            text = KEY_NOT_HELD.format(**filled, files=" or ".join(dict.fromkeys(places)))
            report.say(self.ctx, self.key, "configure", text, "")
        for line in dict.fromkeys(said):
            report.say(self.ctx, self.key, "configure", f"{self.name}: {line}.", "")
        if left:
            raise Failed(self.again(KEY_STAYED, {**filled, "left": "; ".join(left), "line": self.line()}), own=True)
        self.key_removed = True
        self.step("key", "done")

    # ------------------------------------------------------------ step 5: layer 1 ----

    async def _play[T](
        self,
        child: Callable[..., Awaitable[T]],
        reached: runner.Target,
        parts: tuple[str, ...],
        key: str,
        wait: bool = True,
    ) -> T:
        """What child, layer 1's run or its check, returns of the system play for parts on the VM, the hop's master made
        sure of first; with wait false, the play's wait for cloud-init left out."""
        from ..runs import rundir

        document = self._variables(parts, wait=wait)
        path = rundir.path_for(self.ctx.job, f"variables-{self.key}-{key}.json")
        listed = unsent(self.host, self.target)
        if listed and document.get(system.PASSWORDLESS) is False:
            sentence = said(LISTED_SUDO_OFF, {"name": self.name, "account": reached.account})
            self.step(key.removesuffix("-again"), "failed", sentence)
            raise Failed(sentence, own=True)
        become = None if listed else self.host.password
        written = system.variables(path, document, secrets=self.secrets, become=become is not None)
        if reached.hop is not None:
            await self.route.ready()
        if become is not None:
            await self._proved(reached, key)
        return await child(
            self.ctx.job,
            reached,
            system.PLAY,
            written,
            name=self.name,
            host_flag=self.host_flag,
            env=dict(self.host.environ),
            tags=parts,
            become=become,
        )

    async def _system(
        self, reached: runner.Target, parts: tuple[str, ...], key: str = "system", *, left: bool = False
    ) -> tuple[str, ...]:
        """The system play run for parts, its step key, or its step skipped where layer 1 is left: those parts."""
        if not parts:
            return ()
        self.step(key)
        if left:
            self.step(key, "skipped")
            return parts
        ended = await self._play(layer1.run, reached, parts, key)
        if await self._past_the_package_step(reached, parts, PACKAGES_PASSED):
            ended = await self._play(layer1.run, reached, parts, f"{key}-again", wait=False)
        sentence = self._failed(ended)
        if sentence and self.ctx.cancelled.is_set() and not self._task_failed(ended):
            # The run's own Ctrl-C ended the child (ansible-core's "User interrupted execution", exit 99) or the grace's
            # end killed it: its exit status alone fails nothing. The step is left to the VM's cancelled end, which the
            # model draws stopped.
            raise Failed(sentence)
        if sentence:
            self.step(key, "failed", sentence)
            # A task that failed is the VM's failure, the run stopping or not.
            raise Failed(sentence, own=True)
        self.step(key, "done")
        return parts

    async def _past_the_package_step(self, reached: runner.Target, parts: Sequence[str], sentence: str) -> bool:
        """Whether the play ended at cloud-init's failure on a converged VM whose cloud-init names its package step
        alone (sentence said, the upgrade named where common is among parts, and the failure forgotten, so the play
        runs again without the wait); the modules kept."""
        from ..guest import states

        task, _ = self.failures.found.get(self.key, ("", ""))
        if task != CLOUD_INIT_TASK or not self.converged or self.ctx.cancelled.is_set():
            return False
        ask: dict[str, object] = {"user": reached.account, "cloud_init": {}}
        found = await states.document(self.ctx.job, reached, ask, env=dict(self.host.environ), limits=QUICK)
        self.cloud_init_failed = cloud_init_failed(found)
        if self.cloud_init_failed != (PACKAGE_STEP,):
            return False
        del self.failures.found[self.key]
        upgraded = PACKAGES_UPGRADED if "common" in parts else ""
        report.say(self.ctx, self.key, "configure", sentence.format(name=self.name) + upgraded, "")
        return True

    async def _proved(self, reached: runner.Target, key: str) -> None:
        """The VM's own remote.Password proved by sudo (remote.run_as_root of TRUE) once in the run, where nothing of
        the run has seen it taken or refused; Failed, the VM's own, the step of key failed, where it was refused."""
        password = self.password()
        if not (password.taken or password.refused or self.become_proved):
            env = dict(self.host.environ)
            job = self.ctx.job
            await remote.run_as_root(job, reached, TRUE, None, QUICK, env, password=password, become_exe=SUDO)
            self.become_proved = True
        if password.refused:
            sentence = BECOME_REFUSED.format(name=self.name, account=reached.account)
            self.step(key.removesuffix("-again"), "failed", sentence)
            raise Failed(sentence, own=True)

    def _task_failed(self, ended: layer1.Ended) -> bool:
        """Whether layer 1 said a task of this VM failed or could not reach it: a failure of its own, never its exit
        status alone."""
        counts = ended.counts
        return bool(counts.unreachable or counts.failed or self.key in self.failures.found)

    def _failed(self, ended: layer1.Ended) -> str:
        """Why layer 1's run failed the VM, in this engine's words, or "" where it went well."""
        counts = ended.counts
        task, message = self.failures.found.get(self.key, ("", ""))
        message = one_line(message.replace(self.key, self.name), 600) if message else ""
        if ended.quiet:
            return _last(ended.said)
        if counts.unreachable:
            return UNREACHABLE.format(name=self.name, message=message or _last(ended.said))
        if task == CLOUD_INIT_TASK and self.converged:
            where = f" (in {', '.join(self.cloud_init_failed)})" if self.cloud_init_failed else ""
            fields = {"name": self.name, "where": where, "line": self.line(), "wait": CLOUD_INIT_WAIT}
            return self.again(CLOUD_INIT_LATER, fields)
        if task == CLOUD_INIT_TASK:
            return self.again(
                CLOUD_INIT_AGAIN if self.provisions else CLOUD_INIT,
                {
                    "name": self.name,
                    "destroy": Line("destroy", {"names": [self.name]}, host_flag=self.host_flag),
                    "provision": self.provision_line(),
                    "line": self.line(),
                    "wait": CLOUD_INIT_WAIT,
                },
            )
        if task or counts.failed:
            return TASK_FAILED.format(name=self.name, task=task or "of layer 1", message=message or _last(ended.said))
        if ended.status != 0:
            return ENDED.format(name=self.name, status=ended.status, said=_last(ended.said))
        if not counts.recap:
            return self.again(NO_RECAP, {"name": self.name, "line": self.line()})
        return ""

    # ------------------------------------------------------------ step 6: layer 2 ----

    def password(self) -> remote.Password:
        """The VM's own remote.Password, the vault's vm_password, made once for the run."""
        if self.sudo_password is None:
            self.sudo_password = sudo_password(self.host, self.target)
        return self.sudo_password

    def context(self, reached: runner.Target) -> steps.Context:
        from ..guest.layer2 import step as layer

        cancelled, env, root = self.ctx.cancelled, dict(self.host.environ), self.as_root
        password = self.password()
        made = layer.Context(self.ctx.job, reached, self.key, self.settings, env, cancelled, STAGE, SUDO, password)
        made = dataclasses.replace(made, person=self.person) if self.person else made
        return dataclasses.replace(made, root=root) if root is not None else made

    async def _steps(self, reached: runner.Target, ran: Sequence[steps.AnyStep]) -> None:
        """ran run on the VM in their order: Failed, the VM's own, where one failed."""
        from ..guest.layer2 import step as layer

        try:
            done = await layer.run_steps(self.context(reached), ran)
        except (layer.Failed, runner.Refused) as refused:
            raise Failed(f"{self.name}: {one_line(str(refused), None)}", own=True) from None
        if done.outcome == "cancelled":
            raise Failed(f"{self.name}: stopped")
        if done.outcome == "failed":
            raise Failed(f"{self.name}: {one_line(done.why, None)}", own=True)

    async def _layer_2(self, reached: runner.Target, part: str) -> None:
        await self._steps(reached, layer_2(part))

    async def _tailscale(
        self, reached: runner.Target, left: bool = False, *, read: bool = False, person: runner.Target | None = None
    ) -> tuple[str, ...]:
        """Tailscale, last: the system play's part where vpn is tailscale, the VM read after it where read, then its
        join, as the person (reached where None). Its failure is the run's to raise at its end (late), never the VM's;
        a stop is the VM's. The VPNs its record names after (joined), a VM's written into it at once where they
        changed, before the stop goes on or a later step can fail."""
        import asyncio

        join = layer_2(TAILSCALE)
        where = "its package"
        try:
            if self.values.get("vpn") == TAILSCALE:
                await self._system(reached, (TAILSCALE,), TAILSCALE, left=left)
                if read:
                    self.after = await self._converged(reached)
            where = ", ".join(each.name for each in join)
            await self._steps(person or reached, join)
        except asyncio.CancelledError:
            await self._joined(join)
            raise
        except Failed as failed:
            if self.ctx.cancelled.is_set() and not failed.own:
                raise
            why = one_line(failed.sentence.removeprefix(f"{self.name}: "), None)
            self.late = TAILSCALE_FAILED.format(name=self.name, step=where, why=why)
        return await self._joined(join)

    async def _joined(self, join: Sequence[object]) -> tuple[str, ...]:
        # test: tests/unit/test_aw_configure_parts.py::test_a_used_key_s_join_is_recorded_before_a_later_step_fails
        seen = any(getattr(each, "seen", {}).get(self.key) for each in join)
        target = self.target
        if target.kind == fleet.MACHINE:
            return ()
        vpns = joined(target, seen)
        if target.owned is not None and vpns != (tuple(target.record.joined) if target.record is not None else ()):
            await self.call(record_joined, self.host.client, target.owned, vpns)
        return vpns

    # ------------------------------------------------------------ step 7: the home ----

    async def _home(self, reached: runner.Target) -> None:
        """The VM user's real home, read from the password database, and the workspace made from it."""
        user = self.target.user
        self.step("home")
        asked = ["getent", "passwd", user]
        result = await runner.run(self.ctx.job, reached, asked, None, QUICK, dict(self.host.environ))
        if not isinstance(result, runner.Done) or result.status != 0:
            why = one_line(getattr(result, "said", "") or "getent did not answer", 300)
            raise Failed(NO_HOME.format(name=self.name, user=user, why=why))
        try:
            self.home = home_of(result.lines, user)
        except ValueError as error:
            raise Failed(NO_HOME.format(name=self.name, user=user, why=error)) from None
        self.workspace = sessions.projects_dir(self.values.get("vm_projects_dir"), self.home)
        self.step("home", "done")

    async def _reader(self, reached: runner.Target) -> None:
        """At a controller, the read job's line put on the person's account (keylines.add_reader, card L84), through
        reached's sudo where it logs in as another, its folder the workspace: said where a copy commented out stands
        (the owner's no), where the gate cannot take the person or folder as its words, and where an owner's change of
        it was taken out; Failed, the machine's own, where it was not put on. Nothing at a computer."""
        handed, person = self.host.home.handed, self.target.user
        key = keys.parsed(self.host.reader)
        if handed is None or key is None:
            return
        why = reader.unreadable(person, self.workspace)
        if why:
            report.say(self.ctx, self.key, "configure", READ_UNTAKEN.format(name=self.name, person=person, why=why), "")
            return
        on = {"env": dict(self.host.environ), "password": self.password(), "become_exe": SUDO}
        other = "" if reached.account == person else person
        try:
            added = await keylines.add_reader(
                self.ctx.job, reached, key, fleet=self.host.fleet.fleet, controller=handed.controller,
                folder=self.workspace, person=other, **on,
            )  # fmt: skip
        except keylines.Refused as refused:
            raise Failed(UNREAD_LINE.format(name=self.name, person=person, why=refused), own=True) from None
        if isinstance(added, keylines.Added) and added.narrowed:
            narrowed = READ_NARROWED.format(name=self.name, count=added.narrowed, file=added.file, person=person)
            report.say(self.ctx, self.key, "configure", narrowed, "")
        if isinstance(added, keylines.File) and added.state == "declined":
            declined = READ_DECLINED.format(name=self.name, file=added.file, person=person)
            report.say(self.ctx, self.key, "configure", declined, "")
        elif not isinstance(added, keylines.Added):
            why = added.why if isinstance(added, keylines.NotReached) else keylines.unadded(added)
            raise Failed(UNREAD_LINE.format(name=self.name, person=person, why=one_line(why, 300)), own=True)

    async def _vm_reader(self, reached: runner.Target) -> None:
        """At a controller, the VM's read job's account aw-reader made whole (account.reader, card L93) through
        reached's sudo: its rule the held probe's of the VM user and the workspace, its one key line the probe key's
        the host carries; said where the gate cannot take the user or folder as its words; Failed, the VM's own, where
        it was not made. Nothing at a computer."""
        handed, person = self.host.home.handed, self.target.user
        key = keys.parsed(self.host.reader)
        if handed is None or key is None:
            return
        why = reader.unreadable(person, self.workspace)
        if why:
            report.say(self.ctx, self.key, "configure", READ_UNTAKEN.format(name=self.name, person=person, why=why), "")
            return
        on = {"env": dict(self.host.environ), "password": self.password(), "become_exe": SUDO}
        made = await automated.reader(self.ctx.job, reached, key, person, self.workspace, **on)
        if not isinstance(made, automated.Made):
            assert isinstance(made, (automated.Refused, automated.SudoRefused, automated.NotReached))
            why = one_line(automated.sentence(made, reader.ACCOUNT), 300)
            raise Failed(UNREAD_LINE.format(name=self.name, person=reader.ACCOUNT, why=why), own=True)

    # ------------------------------------------------------------ step 8: the record and the alias ----

    def _keeping(self, found: record.Record) -> Mapping[str, overrides.Value] | None:
        """The run's settings whose switches the VM's record keeps: a person's run's; an agent's (plan.agent) only on
        a VM an agent made (made_by_agent), its set on any other holding for that run alone; None for none."""
        return None if self.plan.agent and not found.made_by_agent else self.host.values

    async def _record(
        self,
        stage: str,
        vpns: tuple[str, ...],
        converged: tuple[str, str] | None = None,
        keeping: Mapping[str, overrides.Value] | None = None,
    ) -> None:
        owned = self.target.owned
        assert owned is not None
        await self.call(
            record_joined,
            self.host.client,
            owned,
            vpns,
            stage=stage,
            keyed=True,
            converged=converged,
            values=keeping,
        )
        self.stage = stage

    async def _alias(self, reached: runner.Target) -> None:
        """The VM's SSH alias written (aliases.one), where the run writes aliases: Failed, the VM's own, where it was
        not."""
        if self.rules is None:
            return
        self.step("alias")
        try:
            await aliases.one(self.ctx, self.host, self.route, self.target, reached, self.rules, self.workspace)
        except aliases.Refused:
            sentence = NO_ALIAS.format(name=self.name)
            self.step("alias", "failed", sentence)
            raise Failed(sentence, own=True) from None
        self.step("alias", "done")


def _last(text: str) -> str:
    """The last line of what layer 1's child printed that says something, as one line."""
    lines = [line for line in str(text or "").splitlines() if line.strip()]
    return one_line(lines[-1], 600) if lines else "it said nothing"


# ---------------------------------------------------------------- the run ----


async def configure(
    ctx: Context, host: fleet.Host, names: Sequence[str], plan: Plan, *, route: routes.Route | None = None
) -> tuple[Configured, ...]:
    """`deploy --only configure` on host: each VM of names, or every VM of the pool this fleet may change where none is
    named, configured side by side on runs/fleet_run.py's runner at most run_forks at once, over route (settled here
    where None), every one said: each one's outcome. Refused (the route's, the fleet's) for the whole run before
    anything reaches a VM."""
    import asyncio

    from ..runs import fleet_run

    requested = await asyncio.to_thread(fleet.requested, host, tuple(names), change=True)
    targets = adoption.kept(plan.decided, requested.targets)
    for line in requested.said:
        report.say(ctx, None, "fleet", line, "")
    vms = not targets or any(target.kind != fleet.MACHINE for target in targets)
    route = route if route is not None else await routes.settle(ctx, host, vms=vms)
    failures = Failures()
    ctx.job.listen(failures)
    rules = aliases.Rules.of(host, names, through=route.through) if host.aliases else None
    if not targets:
        return ()
    mine = await asyncio.to_thread(claims.this, ctx.job)
    configurings = [Configuring(ctx, host, route, plan, target, failures, rules, mine) for target in targets]
    await route.ready()
    keyed = {each.key: each for each in configurings}
    ended = await fleet_run.each(ctx, list(keyed), lambda key: keyed[key].run(), fleet.forks(host))
    return tuple(each.outcome(_outcome(each, ended.get(each.key))) for each in configurings)


def _outcome(configuring: Configuring, ended: fleet_run.Ended | None) -> str:
    """configuring's outcome by the runner's end of it: succeeded, left stopped, failed or cancelled."""
    found = ended.outcome if ended is not None else "failed"
    if found == "succeeded":
        return LEFT if configuring.ended_as == LEFT else found
    return found if found == "cancelled" else "failed"
