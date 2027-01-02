"""Approvals: a listed request makes an approval, its ID, the operation's digest, a nonce and an expiry, whose challenge
is SHA-256(nonce || digest); the service verifies a passkey's assertion over it with fido2 against the passkeys of its
own store, at one exact origin and with user verification required, compares the signature counter itself, and
consumes the approval, writes its audit row and admits the job in one transaction
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import dataclasses
import enum
import functools
import hashlib
import json
import re
import secrets
import sqlite3
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control import names
from claude_vm.control.names import Role
from claude_vm.control.service import api, jobs
from claude_vm.runs import job as runs
from claude_vm.schema import patterns, rules
from claude_vm.schema.words import LISTED_DESTROY, NOT_YET_READ, VERBS

if TYPE_CHECKING:
    from fido2.server import Fido2Server
    from fido2.webauthn import AttestedCredentialData

    from claude_vm.control.service.store import Store

GET: Final = "approval.get"
APPROVE: Final = "approval.approve"
READ: Final = "approval.read"
WAITING: Final = "approval.list"
REFUSE: Final = "approval.refuse"
JOB: Final = "job_id"
PAGE: Final = "/approvals/"
APPROVAL: Final = "approval"
RESPONSE: Final = "response"
CONFIRM: Final = "confirm"
REQUIRED: Final = "approval.required"
UNATTENDED: Final = "approval.unattended"
UNNAMED: Final = "approval.unnamed"
UNNAMED_LIST: Final = "approval.unnamed_list"
THEN_DIFFERS: Final = "approval.then_differs"
SPENT: Final = "approval.spent"
REFUSED: Final = "approval.refused"
REFUSED_STATE: Final = "refused"
LISTED_MOST: Final = 50
NOT_READ: Final = "confirm.unread"
ELSEWHERE: Final = "confirm.elsewhere"
LISTED_NAMED: Final = "confirm.listed"
APPROVED: Final = "approved"
COUNTER: Final = "counter.not_rising"
PENDING: Final = "pending"
CONSUMED: Final = "consumed"
APPROVER: Final = "computer"
AGENT: Final = "agent"
PASSKEY: Final = "passkey:"
RP_NAME: Final = "agent-warehouse"
TTL: Final = 300
NONCE: Final = 32
USER_ID: Final = 16
TYPED: Final = frozenset({"destroy"})
EVERY: Final = "every_change"
DESTRUCTIVE: Final = "destructive_only"
APPROVES: Final = (DESTRUCTIVE, EVERY)
REFUSALS: Final = MappingProxyType(
    {
        "approval.unknown": api.Error(
            api.LIVE,
            "no pending approval of that ID: never made, expired, refused, or asked or approved by a device or passkey"
            " since revoked or removed",
        ),
        "approval.used": api.Error(api.LIVE, "an approval given already"),
        "approval.digest": api.Error(api.LIVE, "the approval's stored operation does not give its digest"),
        "assertion.invalid": api.Error(api.LIVE, "the passkey's assertion was not verified"),
        COUNTER: api.Error(
            api.LIVE,
            "the passkey's signature counter did not rise: two approvals sent out of order or a restored key do"
            " that, and so does a copy: where neither of the first is so, revoke it and enrol a new one",
        ),
        "confirm.agent": api.Error(api.LIVE, "an agent's request carries no typed names: a person types them"),
        "confirm.needed": api.Error(
            api.LIVE,
            "the machines' names, as a person typed them, are needed: run the destroy at a terminal, which asks them,"
            " or add --confirm=<names>",
        ),
        "confirm.differs": api.Error(api.LIVE, "the names typed are not the machines the operation reaches"),
        "confirm.unasked": api.Error(api.LIVE, "the approval takes no typed names"),
        NOT_READ: api.Error(
            api.LIVE,
            "a name given is no VM the controller's newest status read of the host the request runs against found (the"
            f" refusal's data names them and the host): {NOT_YET_READ}",
            ("host", "names"),
        ),
        ELSEWHERE: api.Error(
            api.LIVE,
            "a name given is a VM the controller's newest status reads found on another host than the one the request"
            " runs against (the refusal's data names them and that host): name the VM's own host",
            ("host", "names"),
        ),
        LISTED_NAMED: api.Error(
            api.LIVE,
            LISTED_DESTROY.format(them="a name given is a machine machines.yml lists (the refusal's data names them)"),
            ("names",),
        ),
        UNATTENDED: api.Error(api.LIVE, "a request no person's device made waits for no approval: it is not run"),
        UNNAMED: api.Error(api.LIVE, "a destroy names the machines it deletes: none is approved that names none"),
        UNNAMED_LIST: api.Error(
            api.LIVE,
            "under the GitHub App opt-in a repository list or push names the machine it changes: name the VM (deploy"
            " NAME --repos or --push on), the default one included, since none is approved that names none",
        ),
        THEN_DIFFERS: api.Error(
            api.LIVE,
            "the request waits for its approval, asked with another then: a sign-in follows its job only as that"
            f" approval names it; to sign its machines in after, {names.START_SIGNIN} each once the job has succeeded",
            (APPROVAL,),
        ),
        SPENT: api.Error(
            api.LIVE,
            "the controller began switching to another release as the approved job started: nothing was started, and"
            " the approval, bound to the release it left, is spent with it: ask for the request again",
        ),
    }
)
_ID: Final = re.compile(r"[0-9a-f]{32}")
_SIGNED: Final = (
    f"(approvals.state != '{APPROVED}' OR approvals.passkey IS NULL OR approvals.passkey IN (SELECT passkeys.id "
    "FROM passkeys JOIN devices AS signers ON signers.id = passkeys.device WHERE passkeys.revoked_at IS NULL "
    "AND signers.revoked_at IS NULL))"
)
_ASKED: Final = f"approvals JOIN devices ON devices.id = approvals.device AND devices.revoked_at IS NULL AND {_SIGNED}"


class Reason(enum.StrEnum):
    """Why a request is on the list: a VM destroyed, a change to the whole fleet with no names, a stopped VM started,
    under the GitHub App opt-in a change to the repositories a machine's token reaches, or a push given it; any change
    an agent's device at every_change asks; an act of the service's own (Approvals.act): a device revoked or changed,
    the controller's update or reboot, a device added, a setting of LISTED changed, or a fleet secret replaced; and the
    GitHub App replaced (APP), a computer's job under OWN's verb."""

    DESTROY = "destroy"
    FLEET = "fleet"
    START = "start"
    REPOSITORIES = "repositories"
    PUSH = "push"
    DEVICE = "device"
    CONTROLLER = "controller"
    ENROL = "enrol"
    SETTING = "setting"
    SECRET = "secret"
    CHANGE = "change"


class Runs(enum.StrEnum):
    """When an act on the list runs: at its approval, approval.approve running it and answering the approver; or at
    its asker's repeat of the request_id, the approval marking it approved and that repeat running it once."""

    APPROVAL = "approval"
    ASKER = "asker"


RUNS: Final = MappingProxyType(
    {
        Reason.DEVICE: Runs.APPROVAL,
        Reason.CONTROLLER: Runs.ASKER,
        Reason.ENROL: Runs.ASKER,
        Reason.SETTING: Runs.ASKER,
        Reason.SECRET: Runs.ASKER,
        Reason.CHANGE: Runs.ASKER,
    }
)
CLI: Final = "approvals_cli"
TYPED_AT: Final = "typed:"
BY_TYPED: Final = f"{CLI}:typed"
ALWAYS: Final = frozenset({Reason.DEVICE, Reason.ENROL})


def typed_device(value: object) -> str | None:
    """The one device approvals_cli's value names under typed (typed:<device>); None under page."""
    if isinstance(value, str) and value.startswith(TYPED_AT):
        return value[len(TYPED_AT) :] or None
    return None


def admits_typed(
    named: str | None,
    reason: Reason,
    given: Mapping[str, object],
    device: str | None,
    kind: str,
    agent: bool,
    role: Role | None,
) -> bool:
    """Whether a listed request is admitted with no passkey under approvals_cli typed: asked through the bridge (never
    the page) by the one device it names, a computer's, for no agent, and never a device added or revoked or a change
    to approvals_cli itself."""
    if role is not Role.BRIDGE or named is None or device != named or kind != APPROVER or agent or reason in ALWAYS:
        return False
    return not (reason is Reason.SETTING and given.get(SETTING) == CLI)


@dataclass(frozen=True)
class Fleet:
    """What the list reads of the fleet at the ask: whether the GitHub App opt-in, github_app, is on; the names of
    every VM its pools hold then, a half-made one included, never a document read earlier (§16.11), None where they
    are not read, every name then taken as one it holds; and each machine's state by its name, as the newest read that
    landed its host found it, None where unread, every start then taken as a stopped machine's."""

    app: bool
    machines: frozenset[str] | None
    states: Mapping[str, str] | None = None

    def holds(self, name: object) -> bool:
        """Whether the fleet holds a machine of that name, - and _ and case alike (patterns.named_vm, the one fold
        of every comparison of VMs' names, the agents' cap's too: finding 17)."""
        if self.machines is None:
            return True
        return patterns.named_vm(str(name)) in {patterns.named_vm(each) for each in self.machines}

    def stopped(self, names: Sequence[object]) -> bool:
        """Whether a start of names starts a machine not running: one named whose state is another or unread, a name
        read as the VM it names (patterns.named_vm, finding 17), so where two VMs' names are one VM's, either one not
        running; or none named (the default VM, which the list does not resolve)."""
        if self.states is None or not names:
            return True
        states: dict[str, list[str]] = {}
        for each, state in self.states.items():
            states.setdefault(patterns.named_vm(each), []).append(state)
        return any(state != RUNNING for name in names for state in states.get(patterns.named_vm(str(name)), [""]))


RUNNING: Final = "running"
OFF: Final = Fleet(False, frozenset())
UNREAD: Final = Fleet(True, None)
WIDENS: Final = frozenset(
    {
        "github_app",
        "github_app_api_url",
        "github_projects",
        "github_projects_exclude",
        "github_username",
        "tls_ca_file",
    }
)
LISTED: Final = frozenset(
    {
        "agents_vm_cap",
        "agents_vm_idle_shutdown_minutes",
        "approvals_cli",
        "claude_code_global_instructions",
        "claude_code_login_args",
        "claude_code_remote_control_dir",
        "claude_code_remote_control_name",
        "claude_code_remote_control_permission_mode",
        "claude_code_remote_control_service",
        "claude_code_remote_control_spawn",
        "claude_code_version",
        "claude_signin_code_seconds",
        "claude_ssh_config",
        "claude_ssh_config_include",
        "claude_ssh_forward_agent",
        "claude_ssh_host_domain",
        "configure_wait_for_cloud_init",
        "destroy_allow_unrecorded",
        "destroy_confirm",
        "destroy_sessions_max_size",
        "editor_files_dir",
        "git_user_email",
        "git_user_name",
        "github_auth",
        "github_auth_method",
        "github_login_scopes",
        "github_app_api_url",
        "github_projects_api_url",
        "github_projects_clone_protocol",
        "github_projects_home",
        "github_projects_include_archived",
        "github_projects_include_forks",
        "login_desktop",
        "machine_claims",
        "network_proxy",
        "proxmox_audit_scope",
        "proxmox_bridge",
        "proxmox_nic",
        "proxmox_node",
        "proxmox_pool",
        "proxmox_storage",
        "proxmox_template_bridge",
        "proxmox_template_cores",
        "proxmox_template_cpu_type",
        "proxmox_template_custom",
        "proxmox_template_customize_packages",
        "proxmox_template_file_storage",
        "proxmox_template_golden",
        "proxmox_template_golden_cores",
        "proxmox_template_golden_disk_size",
        "proxmox_template_golden_memory_mb",
        "proxmox_template_image_checksum",
        "proxmox_template_image_dir",
        "proxmox_template_image_fingerprint",
        "proxmox_template_image_key",
        "proxmox_template_image_signature",
        "proxmox_template_image_url",
        "proxmox_template_install_guest_agent",
        "proxmox_template_manage_libguestfs",
        "proxmox_template_memory_mb",
        "proxmox_template_name",
        "proxmox_template_ostype",
        "proxmox_template_rebuild",
        "proxmox_template_route",
        "proxmox_template_storage",
        "proxmox_template_vmid",
        "proxmox_vm_disk",
        "repo_sync_exclude",
        "run_detached_limit",
        "run_lock",
        "tailscale_accept_dns",
        "tailscale_accept_routes",
        "tailscale_advertise_tags",
        "tailscale_api_auth_method",
        "tailscale_auth_method",
        "tailscale_daemon_flags",
        "tailscale_hostname",
        "tailscale_login_server",
        "tailscale_ssh",
        "tailscale_up_args",
        "tailscale_upload_logs",
        "tls_ca_file",
        "vm_automation_user",
        "vm_extra_packages",
        "vm_first_boot_upgrade",
        "vm_ipconfig",
        "vm_nameservers",
        "vm_projects_dir",
        "vm_searchdomain",
        "vm_ssh_public_keys",
        "vm_ssh_route",
        "vm_user",
        "vpn",
        "vscode_remote",
    }
)
SETTING: Final = "name"
ON: Final = "on"
NAMES_ONE: Final = frozenset({Reason.REPOSITORIES, Reason.PUSH})
SETTINGS: Final = "settings"
READS: Final = frozenset({SETTINGS})


async def unread() -> Fleet:
    """No fleet read: what Approvals is given until the service's wiring reads the fleet's settings and machines."""
    return UNREAD


def reads(verb: str | None, arguments: Mapping[str, object]) -> bool:
    """Whether the list's answer for verb with arguments rests on the fleet: a deploy that gives repos, push on or
    start, or settings."""
    given = bool(arguments.get("repos")) or arguments.get("push") == ON or arguments.get("start") is True
    return verb in READS or (verb == "deploy" and given)


def whole(verb: str | None, arguments: Mapping[str, object]) -> bool:
    """Whether a request of verb changes every machine of the fleet: a deploy naming none that configures (only
    configure) or runs roles (tags)."""
    changes = arguments.get("only") == "configure" or arguments.get("tags") is not None
    return verb == "deploy" and not arguments.get("names") and changes


def _destroy(arguments: Mapping[str, object], fleet: Fleet) -> Reason | None:
    return Reason.DESTROY


def _deploy(arguments: Mapping[str, object], fleet: Fleet) -> Reason | None:
    if arguments.get("check") is True:
        return None
    named = arguments.get("names")
    each = list(named) if isinstance(named, (list, tuple)) else [named] if named else []
    if arguments.get("start") is True and fleet.stopped(each):
        return Reason.START
    if fleet.app and arguments.get("repos") and (not each or any(fleet.holds(name) for name in each)):
        return Reason.REPOSITORIES
    if fleet.app and arguments.get("push") == ON:
        return Reason.PUSH
    return Reason.FLEET if whole("deploy", arguments) else None


def _settings(arguments: Mapping[str, object], fleet: Fleet) -> Reason | None:
    changes = _sets(arguments)
    name = arguments.get(SETTING)
    widens = name == "edit" or (changes and name in WIDENS)
    if fleet.app and widens:
        return Reason.REPOSITORIES
    return Reason.SETTING if changes and isinstance(name, str) and listed_setting(name) else None


def _app(arguments: Mapping[str, object], fleet: Fleet) -> Reason | None:
    return Reason.SECRET if arguments.get(REPLACING) is True else None


def _handback(arguments: Mapping[str, object], fleet: Fleet) -> Reason | None:
    return Reason.SECRET


def _spending(act: Act, given: Mapping[str, object], approval: str) -> Mapping[str, object]:
    return {**given, APPROVAL: approval} if act.named else given


def listed_setting(name: str) -> bool:
    """Whether a change of name waits for an approval whatever the opt-in says: one of LISTED, or a role's option passed
    through, which runs on every machine as its role does."""
    return name in LISTED or name in _passed()


@functools.cache
def _passed() -> frozenset[str]:
    from claude_vm.fleet import passthrough

    return frozenset(option.name for option in passthrough.options() if option.refused is None)


APP: Final = "github-app"
HANDBACK: Final = "hand-back"
REPLACING: Final = "replace"
LIST: Final = MappingProxyType(
    {"destroy": _destroy, "deploy": _deploy, "settings": _settings, APP: _app, HANDBACK: _handback}
)
OWN: Final = MappingProxyType({names.MAKE_GITHUB_APP: APP, names.RETIRE_HANDED: HANDBACK})


@dataclass(frozen=True)
class Machine:
    """A machine an operation reaches: its name, its identity and its VMID."""

    name: str
    identity: str
    vmid: int


Machines = Callable[[str, Mapping[str, object]], Awaitable[Sequence[Machine]]]


@dataclass(frozen=True)
class Placed:
    """Where a destroy's names its machines lack may be (card L88, review 728's M1): the host the service chose for its
    run (each host read, where it chose none), the names of the VMs its newest reads found on any other host, and the
    names of the machines machines.yml lists."""

    host: str = ""
    elsewhere: frozenset[str] = frozenset()
    listed: frozenset[str] = frozenset()


Place = Callable[[Mapping[str, object]], Awaitable[Placed]]


async def unplaced(arguments: Mapping[str, object]) -> Placed:
    return Placed()


Read = Callable[[], Awaitable[Fleet]]
ACTS: Final = "control"


@dataclass(frozen=True)
class Act:
    """An act of the service's own on the list, run when RUNS says for its reason: check, in the transaction that
    admits it (the approval's or the asker's repeat's), the refusal's code that stops it, None where it may run; run,
    after that transaction, its answer; named, whether run is given the approval it spent, under APPROVAL; subject,
    the argument the asker's spend's audit row names as its subject."""

    check: Callable[[Mapping[str, object], sqlite3.Connection], str | None]
    run: Callable[[Mapping[str, object], api.Caller], Awaitable[Mapping[str, object]]]
    reason: Reason = Reason.DEVICE
    named: bool = False
    subject: str | None = None


@dataclass(frozen=True)
class Asserted:
    """A passkey's assertion that fido2 verified: the passkey's ID, the counter it gives and the one stored, and its
    user presence and verification and backup flags."""

    passkey: bytes
    counter: int
    last: int
    verified: bool
    backed_up: bool


def counted(asserted: Asserted) -> tuple[str, str | None] | None:
    """The refusal of an assertion verified, its code and detail: presence and verification both required, then a
    counter that rises, or 0 where 0 is stored; None where it passes."""
    if not asserted.verified:
        return "assertion.invalid", "user presence and verification are both required"
    if not (asserted.counter == 0 and asserted.last == 0) and asserted.counter <= asserted.last:
        return COUNTER, f"stored {asserted.last}, assertion {asserted.counter}"
    return None


def keep_counter(asserted: Asserted, connection: sqlite3.Connection) -> None:
    """The passkey's counter and backup flag stored as the assertion gives them."""
    connection.execute(
        "UPDATE passkeys SET counter = ?, backed_up = ? WHERE id = ?",
        (asserted.counter, int(asserted.backed_up), asserted.passkey),
    )


def listed(verb: str | None, arguments: Mapping[str, object], fleet: Fleet) -> Reason | None:
    """Why a request of verb with arguments waits for a person's approval, whoever asked, in fleet: its GitHub App
    opt-in and the machines it holds, a first list for a machine named no change; None where it does not."""
    row = None if verb is None else LIST.get(verb)
    return None if row is None else row(arguments, fleet)


def _sets(arguments: Mapping[str, object]) -> bool:
    return arguments.get("value") is not None or arguments.get("reset") is True


def changes(verb: str | None, arguments: Mapping[str, object]) -> bool:
    """Whether a request of verb with arguments changes anything: a setting's, a value or a reset; another's, its
    verb's run is a job, and it is no dry run."""
    if verb == SETTINGS:
        return _sets(arguments)
    row = None if verb is None else VERBS.get(verb)
    return row is not None and row.changes and arguments.get("check") is not True


def differs(typed: str, names: Sequence[str]) -> str | None:
    """The first name that differs between the names a person typed, comma-separated and - and _ alike as aw destroy
    compares them, and the machines' names: a name typed that is no machine's, else a machine's not typed; None where
    the two are the same."""
    said, known = rules._set_of(typed), {name.replace("_", "-") for name in names}
    return next(iter([*sorted(said - known), *sorted(known - said)]), None)


def unfound(given: object, names: Sequence[str]) -> list[str]:
    """The names a request gives that are no machine's of names, the machines the service's newest read found for it,
    in its order, compared as differs compares them (card L88)."""
    said = [str(one).replace("_", "-") for one in given] if isinstance(given, list) else []
    known = {name.replace("_", "-") for name in names}
    return [one for one in dict.fromkeys(said) if one not in known]


def placing(missing: Sequence[str], placed: Placed) -> tuple[str, dict[str, str]]:
    """The refusal of a destroy whose machines lack missing, and its facts: LISTED_NAMED where machines.yml lists one,
    else ELSEWHERE where another host's VM carries one, else NOT_READ (card L88, review 728's M1)."""

    def among(names: frozenset[str]) -> list[str]:
        known = {patterns.named_vm(name) for name in names}
        return [one for one in missing if patterns.named_vm(one) in known]

    listed, elsewhere = among(placed.listed), among(placed.elsewhere)
    if listed:
        return LISTED_NAMED, {"names": ", ".join(listed)}
    named = elsewhere or list(missing)
    return ELSEWHERE if elsewhere else NOT_READ, {"host": placed.host, "names": ", ".join(named)}


def canonical(method: str, verb: str, arguments: Mapping[str, object], machines: Sequence[Machine], device: str) -> str:
    """The operation as its digest is taken: the method, the verb, the arguments, every machine's name, identity and
    VMID, and the device that asked, as canonical JSON."""
    reached = [{"name": one.name, "identity": one.identity, "vmid": one.vmid} for one in machines]
    given = {"arguments": dict(arguments), jobs.MACHINES: reached, "device": device}
    operation = {"method": method, "verb": verb, **given}
    return json.dumps(operation, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def digest_of(operation: str) -> bytes:
    return hashlib.sha256(operation.encode()).digest()


def challenge_of(nonce: bytes, digest: bytes) -> bytes:
    return hashlib.sha256(nonce + digest).digest()


def subject(passkey: bytes) -> str:
    """A passkey as an audit row's subject names it."""
    return f"{PASSKEY}{passkey.hex()}"


def _now() -> int:
    return int(time.time())


def _parsed(response: str) -> dict[str, Any]:
    def pairs(given: list[tuple[str, Any]]) -> dict[str, Any]:
        members = dict(given)
        if len(members) != len(given):
            raise ValueError("a member given twice")
        return members

    parsed = json.loads(response, object_pairs_hook=pairs)
    if not isinstance(parsed, dict):
        raise ValueError("no JSON object")
    return parsed


def _sweep(now: int, connection: sqlite3.Connection) -> None:
    connection.execute("DELETE FROM approvals WHERE state IN (?, ?) AND expires_at <= ?", (PENDING, APPROVED, now))


def usable(connection: sqlite3.Connection) -> list[tuple[bytes, bytes, int, int]]:
    """The passkeys that may sign, each ID, credential, counter and device's row: a computer's not revoked, of a
    device not revoked."""
    return [
        (bytes(row[0]), bytes(row[1]), row[2], row[3])
        for row in connection.execute(
            "SELECT passkeys.id, passkeys.credential, passkeys.counter, passkeys.device FROM passkeys "
            "JOIN devices ON devices.id = passkeys.device WHERE passkeys.revoked_at IS NULL "
            "AND devices.revoked_at IS NULL AND devices.kind = ? ORDER BY passkeys.id",
            (APPROVER,),
        )
    ]


def _every(name: str | None, connection: sqlite3.Connection) -> bool:
    query = "SELECT 1 FROM devices WHERE name = ? AND kind = ? AND revoked_at IS NULL AND approve = ?"
    return connection.execute(query, (name, AGENT, EVERY)).fetchone() is not None


def _written(caller: api.Caller, request: str, connection: sqlite3.Connection) -> bool:
    device = jobs._asker(caller, connection)[0]
    return connection.execute(jobs._REPEAT, (device or 0, request)).fetchone() is not None


def _unchecked(given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
    return None


async def _unrun(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
    return {}


def _device(name: str | None, connection: sqlite3.Connection) -> tuple[int, str, int | None] | None:
    return connection.execute("SELECT id, kind, revoked_at FROM devices WHERE name = ?", (name,)).fetchone()


def _ready(method: str, said: str, request: str, device: str | None, now: int, connection: sqlite3.Connection) -> bool:
    query = (
        f"SELECT approvals.operation FROM {_ASKED} "
        "WHERE devices.name = ? AND approvals.request_id = ? AND approvals.state = ? AND approvals.expires_at > ?"
    )
    row = connection.execute(query, (device, request, APPROVED, now)).fetchone()
    kept = None if row is None else json.loads(row[0])
    return kept is not None and kept["method"] == method and _said(kept["arguments"]) == said


def _said(arguments: Mapping[str, object]) -> str:
    return json.dumps(dict(arguments), sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class _Asked:
    method: str
    verb: str
    given: Mapping[str, object]
    request: str
    caller: api.Caller
    machines: tuple[Machine, ...]
    reason: Reason
    placed: Placed = Placed()


@dataclass(frozen=True)
class _Marked:
    approval: str


@dataclass(frozen=True)
class _Spent:
    approval: str


@dataclass(frozen=True)
class _Admitted:
    method: str
    given: Mapping[str, object]
    approved: Mapping[str, object]
    asked: Mapping[str, object]
    caller: api.Caller


@dataclass(frozen=True)
class _Typed:
    made: jobs.Jobs
    job: str
    admitted: _Admitted


class Approvals:
    """The approvals of store, verified for the relying party rp_id at its one origin, https:// and rp_id; audit
    writes an act's row in the act's own transaction; machines gives the machines a listed request reaches; an
    approval expires ttl seconds after it is made, by clock; fleet reads what the list reads of the fleet at each
    ask; told is given each new approval that waits, with its asking device, once its row is committed."""

    def __init__(
        self,
        store: Store,
        audit: jobs.Audit,
        machines: Machines,
        rp_id: str,
        clock: Callable[[], int] = _now,
        ttl: int = TTL,
        fleet: Read = unread,
        placed: Place = unplaced,
        told: Callable[[str, str | None], None] | None = None,
    ) -> None:
        self.store = store
        self.audit = audit
        self.told = told
        self.machines = machines
        self.placed = placed
        self.rp_id = rp_id
        self.origin = f"https://{rp_id}"
        self.clock = clock
        self.ttl = ttl
        self.fleet = fleet
        self.acts: dict[str, Act] = {}
        self._registrations: dict[str, tuple[str, Mapping[str, object], int]] = {}

    @functools.cached_property
    def server(self) -> Fido2Server:
        """fido2's server for the relying party, made at its first use, so that the list's gate needs no fido2: one
        exact origin, and no response made in a frame of another site."""
        from fido2.server import Fido2Server, reject_cross_origin
        from fido2.webauthn import PublicKeyCredentialRpEntity

        rp = PublicKeyCredentialRpEntity(id=self.rp_id, name=RP_NAME)
        return Fido2Server(rp, verify_origin=self._exact, verify_top_origin=reject_cross_origin)

    def _exact(self, origin: str) -> bool:
        return origin == self.origin

    def operations(self, made: jobs.Jobs) -> tuple[api.Operation, ...]:
        """approval.get, an approval's operation and the options a passkey signs it by; approval.approve, the
        assertion as it arrived checked against the approval's stored row and its job admitted by made; approval.read,
        the asking device's read of its own approval by its ID, or a person's computer's of any, auditing nothing; and a
        person's computer's approval.list of the approvals that wait and approval.refuse of one, with no passkey."""
        held = api.Own("value", _ID.fullmatch, True)
        names = api.Own("value", functools.partial(patterns.full, "vm_names"))
        own = {APPROVAL: held, RESPONSE: api.Own("value", None, True), CONFIRM: names}
        approve = api.Operation(APPROVE, None, functools.partial(self._approve, made), REFUSALS, own)
        read = api.Operation(READ, None, self._read, own={APPROVAL: held})
        listed = api.Operation(WAITING, None, self._listed)
        request = api.Own("value", api._ID.fullmatch, True)
        refuse = api.Operation(REFUSE, None, self._refuse, own={APPROVAL: held, jobs.REQUEST_ID: request})
        return api.Operation(GET, None, self._get, own={APPROVAL: held}), approve, read, listed, refuse

    def link(self, approval: str) -> str:
        """The page an approval is approved on, by its ID."""
        return f"{self.origin}{PAGE}{approval}"

    def act(
        self,
        method: str,
        act: Act,
        own: Mapping[str, api.Own],
        refusals: Mapping[str, api.Error],
        verb: str | None = None,
    ) -> api.Operation:
        """The operation of an act on the list: its arguments own (with verb, that verb's too) and a request_id, each
        ask answered as gate answers a listed job's; run by approval.approve once its approval is given, or by its
        asker's repeat once approved, as RUNS says for its reason. With verb, one the list names no reason for runs now,
        but a change an agent's device at every_change asks (reason change)."""
        self.acts[method] = act

        async def asked(arguments: Mapping[str, object], caller: api.Caller) -> object:
            given = {name: value for name, value in arguments.items() if name != jobs.REQUEST_ID}
            reason = act.reason
            if verb is not None and listed(verb, given, await self.fleet() if reads(verb, given) else UNREAD) is None:
                if not (changes(verb, given) and await self.every(caller)):
                    return {APPROVAL: None, **await act.run(given, caller)}
                reason = Reason.CHANGE
            answer = await self._ask(method, ACTS, given, str(arguments[jobs.REQUEST_ID]), caller, reason)
            if not isinstance(answer, _Spent):
                raise api.Refused("request.reused")
            return {APPROVAL: answer.approval, **await act.run(_spending(act, given, answer.approval), caller)}

        taken = {**own, jobs.REQUEST_ID: api.Own("value", api._ID.fullmatch, True)}
        return api.Operation(method, verb, asked, refusals, taken)

    async def ready(self, method: str, given: Mapping[str, object], request: str, caller: api.Caller) -> bool:
        """Whether caller's request of the act method with given waits approved, so that its repeat spends it."""
        ready = functools.partial(_ready, method, _said(given), request, caller.device, self.clock())
        return await self.store.read(ready)

    async def gate(
        self,
        method: str,
        verb: str | None,
        given: Mapping[str, object],
        request: str,
        caller: api.Caller,
        made: jobs.Jobs | None = None,
    ) -> Mapping[str, object] | None:
        """jobs' Gate: None where the request is not listed (by its verb, or OWN's for a method of none); else the job
        a repeat of its request_id made, or one approvals_cli typed admits and made starts, or a refusal:
        approval.required with the approval it waits for, written where it is the first ask."""
        verb = OWN.get(method) if verb is None else verb
        reason = listed(verb, given, await self.fleet() if reads(verb, given) else UNREAD)
        if reason is None and changes(verb, given) and await self.every(caller):
            reason = Reason.CHANGE
        if reason is None or verb is None:
            return None
        answer = await self._ask(method, verb, given, request, caller, reason, made)
        if isinstance(answer, _Spent):
            raise api.Refused("request.reused")
        return answer

    async def _ask(
        self,
        method: str,
        verb: str,
        given: Mapping[str, object],
        request: str,
        caller: api.Caller,
        reason: Reason,
        made: jobs.Jobs | None = None,
    ) -> Mapping[str, object] | _Spent:
        machines = () if verb in (ACTS, APP, HANDBACK) else tuple(await self.machines(verb, given))
        lacking = verb in TYPED and unfound(given.get("names"), [one.name for one in machines])
        placed = await self.placed(given) if lacking else Placed()
        asked = _Asked(method, verb, dict(given), request, caller, machines, reason, placed)
        approval, nonce = secrets.token_hex(16), secrets.token_bytes(NONCE)
        job = secrets.token_hex(runs.ID_HEX // 2)
        requested = functools.partial(self._requested, asked, approval, nonce, self.clock(), made=made, job=job)
        answer = await self.store.write(requested)
        if isinstance(answer, api.Refused):
            if answer.code == REQUIRED and answer.facts.get(APPROVAL) == approval and self.told is not None:
                self.told(approval, caller.device)
            raise answer
        if not isinstance(answer, _Typed):
            return answer
        admitted = answer.admitted
        try:
            return await answer.made.launch(answer.job, admitted.method, admitted.given, admitted.approved)
        except api.Refused as refused:
            if refused.code != api.BUSY:
                raise
            spent = jobs.Act(None, None, method, answer.job, SPENT, approval)
            await self.store.write(lambda connection: self.audit(connection, spent))
            raise api.Refused(SPENT) from None

    async def every(self, caller: api.Caller) -> bool:
        """Whether caller is an agent's device at every_change, each change it asks waiting for a person."""
        return caller.agent and await self.store.read(functools.partial(_every, caller.device))

    def changing(self, method: str) -> Callable[[Mapping[str, object], str, api.Caller], Awaitable[None]]:
        """The hold on method, an operation of no verb that changes something: for a device at every_change, its ask
        answered as an act's (approval.required, then, once a person approved it, its repeat let through once, and a
        repeat of one whose job is written let through to method's own answer); for any other caller, nothing."""
        self.acts[method] = Act(_unchecked, _unrun, Reason.CHANGE)

        async def held(given: Mapping[str, object], request: str, caller: api.Caller) -> None:
            if not await self.every(caller) or await self.store.read(functools.partial(_written, caller, request)):
                return
            await self._ask(method, ACTS, given, request, caller, Reason.CHANGE)

        return held

    async def enrol(self, device: str) -> tuple[str, Mapping[str, object]]:
        """A registration of a passkey for device, a computer's not revoked: its ID and the options the browser makes
        the passkey by, resident and with user verification required, excluding device's own passkeys alone (§16.11);
        ValueError where device may hold none."""
        from fido2.webauthn import (
            PublicKeyCredentialUserEntity,
            ResidentKeyRequirement,
            UserVerificationRequirement,
        )

        row, held = await self.store.read(lambda connection: (_device(device, connection), usable(connection)))
        if row is None or row[2] is not None or row[1] != APPROVER:
            raise ValueError("no computer of that name to hold a passkey")
        user = PublicKeyCredentialUserEntity(name=device, id=secrets.token_bytes(USER_ID), display_name=device)
        options, state = self.server.register_begin(
            user,
            credentials=[_credential(credential) for _, credential, _, owner in held if owner == row[0]],
            resident_key_requirement=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        )
        registration = secrets.token_hex(16)
        now = self.clock()
        self._registrations = {key: kept for key, kept in self._registrations.items() if kept[2] > now}
        self._registrations[registration] = (device, state, now + self.ttl)
        return registration, dict(options)["publicKey"]

    async def enrolled(
        self,
        registration: str,
        response: str,
        within: Callable[[str, sqlite3.Connection], str | None] | None = None,
    ) -> bytes:
        """The passkey of a registration's response, as it arrived, stored with its device, counter and backup flags:
        its credential ID; ValueError where the registration is unknown or expired, the response is not verified or
        says crossOrigin, the passkey is enrolled already, the device may no longer hold one, or within, given the
        device in the storing transaction, says why not."""
        from fido2.webauthn import RegistrationResponse

        device, state, expires = self._registrations.pop(registration, ("", {}, 0))
        if expires <= self.clock():
            raise ValueError("no registration of that ID")
        try:
            made = RegistrationResponse.from_dict(_parsed(response))
        except Exception:
            raise ValueError("the response is not a WebAuthn registration") from None
        if made.response.client_data.cross_origin is not False:
            raise ValueError("a registration made in a frame of another site")
        data = self.server.register_complete(state, made)
        credential = data.credential_data
        if credential is None:
            raise ValueError("no credential in the registration")
        row = (bytes(credential.credential_id), bytes(credential), data.counter)
        flags = (int(data.is_backup_eligible()), int(data.is_backed_up()))
        refused = await self.store.write(functools.partial(_stored, device, row, flags, self.clock(), within))
        if refused is not None:
            raise ValueError(refused)
        return row[0]

    async def _get(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        from fido2.webauthn import UserVerificationRequirement

        approval, now = str(arguments[APPROVAL]), self.clock()
        asker, row, held = await self.store.read(functools.partial(_shown, approval, caller.device, now))
        if asker is None or asker[2] is not None or asker[1] != APPROVER:
            raise api.Refused("method.not_admitted")
        if row is None:
            raise api.Refused("approval.unknown")
        operation, stored, nonce, expires = row
        digest = digest_of(operation)
        if digest != stored:
            raise api.Refused("approval.digest")
        options, _ = self.server.authenticate_begin(
            credentials=[_credential(credential) for _, credential, _, _ in held],
            user_verification=UserVerificationRequirement.REQUIRED,
            challenge=challenge_of(nonce, digest),
        )
        said = {"operation": json.loads(operation), "digest": digest.hex(), "expires_at": expires}
        return {APPROVAL: approval, **said, "publicKey": dict(options)["publicKey"]}

    async def _read(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        approval = str(arguments[APPROVAL])
        found = await self.store.read(functools.partial(_own, approval, caller.device, self.clock()))
        if found is None:
            raise api.Refused("approval.unknown")
        operation, digest, state, expires, job, ended, spent, refused = found
        said: dict[str, object] = {APPROVAL: approval, "operation": json.loads(operation), "digest": digest.hex()}
        if state == PENDING:
            return {**said, "state": PENDING, "link": self.link(approval), "expires_at": expires}
        if refused:
            return {**said, "state": REFUSED_STATE}
        return {**said, "state": APPROVED, JOB: job, "job_state": ended, **({"refused": SPENT} if spent else {})}

    async def waiting(self, device: str | None) -> list[dict[str, object]] | None:
        """approval.list's approvals for device, newest first and at most LISTED_MOST: those pending, unexpired and of
        an asker not revoked; None where device is not a person's computer, not revoked."""
        asker, rows = await self.store.read(functools.partial(_waiting, device, self.clock()))
        if asker is None or asker[2] is not None or asker[1] != APPROVER:
            return None
        return [_item(row, self.ttl) for row in rows]

    async def _listed(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        listed = await self.waiting(caller.device)
        if listed is None:
            raise api.Refused("method.not_admitted")
        return {"approvals": listed}

    async def _refuse(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        approval, request, now = str(arguments[APPROVAL]), str(arguments[jobs.REQUEST_ID]), self.clock()
        role = None if caller.role is None else str(caller.role)
        refusing = functools.partial(self._refusing, approval, request, caller.device, role, now)
        answer = await self.store.write(refusing)
        if answer is not None:
            raise answer
        return {APPROVAL: approval, "state": REFUSED_STATE}

    def _refusing(
        self,
        approval: str,
        request: str,
        device: str | None,
        role: str | None,
        now: int,
        connection: sqlite3.Connection,
    ) -> api.Refused | None:
        """approval refused by device's page in one transaction: api.HELD under a retire's hold; else pending and
        unexpired, of an asker not revoked, it is consumed and its approval.refused audit row written, the request's
        ID its detail, so that the same refusal sent again under that ID is answered as the first was."""
        refuser = _device(device, connection)
        if refuser is None or refuser[2] is not None or refuser[1] != APPROVER:
            return api.Refused("method.not_admitted")
        if jobs.holder(connection) is not None:
            return api.Refused(api.HELD)
        asker = connection.execute(
            f"SELECT devices.name FROM {_ASKED} WHERE approvals.id = ? AND approvals.state = ? "
            "AND approvals.expires_at > ?",
            (approval, PENDING, now),
        ).fetchone()
        if asker is None:
            again = connection.execute(
                "SELECT 1 FROM audit "
                "WHERE approval = ? AND operation = ? AND outcome = ? AND device = ? AND detail = ?",
                (approval, REFUSE, REFUSED, refuser[0], request),
            ).fetchone()
            return None if again is not None else api.Refused("approval.unknown")
        changed = connection.execute(
            "UPDATE approvals SET state = ?, consumed_at = ? WHERE id = ? AND state = ? AND expires_at > ?",
            (CONSUMED, now, approval, PENDING, now),
        ).rowcount
        if changed != 1:
            return api.Refused("approval.unknown")
        self.audit(connection, jobs.Act(refuser[0], role, REFUSE, None, REFUSED, approval, asker[0], request))
        return None

    async def _approve(self, made: jobs.Jobs, arguments: Mapping[str, object], caller: api.Caller) -> object:
        approval, response, given = str(arguments[APPROVAL]), str(arguments[RESPONSE]), arguments.get(CONFIRM)
        typed = given if isinstance(given, str) else None
        job, fresh = secrets.token_hex(runs.ID_HEX // 2), secrets.token_bytes(NONCE)
        stored = await self.store.read(functools.partial(_operation, approval))
        kept = None if stored is None else json.loads(stored[0])
        capped = None if kept is None else await made.capping(kept["method"], jobs.owned(kept["arguments"]))
        check = functools.partial(self._approved, made, approval, response, typed, caller, job, fresh, self.clock())
        check = functools.partial(check, capped=capped)
        answer = await self.store.write(check)
        if isinstance(answer, api.Refused):
            raise answer
        if isinstance(answer, _Marked):
            return {APPROVAL: approval, "state": APPROVED}
        act = self.acts.get(answer.method)
        if act is not None:
            return {APPROVAL: approval, **await act.run(_spending(act, answer.given, approval), answer.caller)}
        try:
            launched = await made.launch(job, answer.method, answer.given, answer.approved)
        except api.Refused as refused:
            if refused.code != api.BUSY:
                raise
            spent = jobs.Act(None, None, APPROVE, job, SPENT, approval)
            await self.store.write(lambda connection: self.audit(connection, spent))
            raise api.Refused(SPENT) from None
        return {APPROVAL: approval, **made.followed(launched, answer.asked, answer.caller)}

    def asserted(
        self, response: str, challenge: bytes, held: Mapping[bytes, tuple[bytes, int]]
    ) -> Asserted | tuple[str, str]:
        """The assertion of response, as it arrived, verified by fido2 for challenge against held (each passkey's
        credential and stored counter), user verification required and crossOrigin refused; else the refusal's
        code and detail."""
        from fido2.utils import websafe_encode
        from fido2.webauthn import AuthenticationResponse, UserVerificationRequirement

        try:
            given = AuthenticationResponse.from_dict(_parsed(response))
        except Exception:
            return "assertion.invalid", "the response is not a WebAuthn assertion"
        if given.response.client_data.cross_origin is not False:
            return "assertion.invalid", "the assertion was made in a frame of another site"
        fido = {"challenge": websafe_encode(challenge), "user_verification": UserVerificationRequirement.REQUIRED}
        try:
            found = self.server.authenticate_complete(fido, [_credential(one) for one, _ in held.values()], given)
        except ValueError as error:
            return "assertion.invalid", str(error)
        flags, passkey = given.response.authenticator_data, bytes(found.credential_id)
        present = flags.is_user_present() and flags.is_user_verified()
        return Asserted(passkey, flags.counter, held[passkey][1], present, flags.is_backed_up())

    def _requested(
        self,
        asked: _Asked,
        approval: str,
        nonce: bytes,
        now: int,
        connection: sqlite3.Connection,
        *,
        made: jobs.Jobs | None = None,
        job: str = "",
    ) -> Mapping[str, object] | _Spent | _Typed | api.Refused:
        _sweep(now, connection)
        caller, method = asked.caller, asked.method
        role = None if caller.role is None else str(caller.role)
        row = _device(caller.device, connection)
        device = None if row is None else row[0]

        def refused(code: str, kept: str | None = None, **facts: str) -> api.Refused:
            self.audit(connection, jobs.Act(device, role, method, None, code, kept, detail=str(asked.reason)))
            return api.Audited(code, **({} if kept is None else {APPROVAL: kept}), **facts)

        def required(kept: str, digest: bytes) -> api.Refused:
            self.audit(connection, jobs.Act(device, role, method, None, REQUIRED, kept, detail=str(asked.reason)))
            facts = {"link": self.link(kept), "operation": method, "digest": digest.hex()}
            return api.Audited(REQUIRED, **{APPROVAL: kept}, **facts)

        if caller.device is None:
            return refused(UNATTENDED)
        if row is None or row[2] is not None or role is None:
            return refused("method.not_admitted")
        if asked.verb in TYPED:
            if not asked.given.get("names"):
                return refused(UNNAMED)
            missing = unfound(asked.given["names"], [one.name for one in asked.machines])
            if missing:
                code, facts = placing(missing, asked.placed)
                return refused(code, **facts)
            typed = asked.given.get(CONFIRM)
            if row[1] == AGENT and typed is not None:
                return refused("confirm.agent")
            if row[1] != AGENT and not isinstance(typed, str):
                return refused("confirm.needed")
            if isinstance(typed, str) and differs(typed, [one.name for one in asked.machines]) is not None:
                return refused("confirm.differs")
        if asked.reason in NAMES_ONE and asked.verb == "deploy" and not asked.given.get("names"):
            return refused(UNNAMED_LIST)
        said = _said(jobs.owned(asked.given))
        done = connection.execute(jobs._REPEAT, (row[0], asked.request)).fetchone()
        if done is not None:
            return {"id": done[0], "state": done[3]} if done[1:3] == (method, said) else refused("request.reused")
        query = f"SELECT id, operation, state, digest, {_SIGNED} FROM approvals WHERE device = ? AND request_id = ?"
        waiting = connection.execute(query, (row[0], asked.request)).fetchone()
        act = self.acts.get(method) if asked.verb == ACTS else None
        asker = act is not None and RUNS[act.reason] is Runs.ASKER
        if waiting is not None:
            kept = json.loads(waiting[1])
            if not waiting[4]:
                why = str(asked.reason)
                unsigned = jobs.Act(device, role, method, None, "approval.unknown", waiting[0], detail=why)
                self.audit(connection, unsigned)
                return api.Audited("approval.unknown")
            if (
                waiting[2] == APPROVED
                and asker
                and kept["method"] == method
                and _said(kept["arguments"]) == _said(asked.given)
            ):
                return self._spent(act, asked, waiting[0], now, device, role, refused, connection)
            if waiting[2] == PENDING and kept["method"] == method:
                if _said(kept["arguments"]) == _said(asked.given):
                    return required(waiting[0], bytes(waiting[3]))
                if _said(jobs.owned(kept["arguments"])) == said:
                    return refused(THEN_DIFFERS, waiting[0])
            if (
                waiting[2] == CONSUMED
                and kept["method"] == method
                and _said(kept["arguments"]) == _said(asked.given)
                and _refused(waiting[0], connection)
            ):
                return refused(REFUSED, waiting[0])
            return refused("request.reused")
        operation = canonical(method, asked.verb, asked.given, asked.machines, caller.device)
        digest = digest_of(operation)
        named = typed_device(_setting(CLI, connection))
        at_once = admits_typed(named, asked.reason, asked.given, caller.device, row[1], caller.agent, caller.role)
        connection.execute(
            "INSERT INTO approvals (id, device, role, request_id, operation, digest, nonce, state, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (approval, row[0], role, asked.request, operation, digest, nonce, PENDING, now + self.ttl),
        )
        if not at_once:
            return required(approval, digest)
        by_typed = jobs.Act(device, role, method, None, APPROVED, approval, BY_TYPED, str(asked.reason))
        if act is not None and asker:
            connection.execute("UPDATE approvals SET state = ? WHERE id = ?", (APPROVED, approval))
            spent = self._spent(act, asked, approval, now, device, role, refused, connection)
            if isinstance(spent, _Spent):
                self.audit(connection, by_typed)
            return spent
        if made is None or act is not None:
            return required(approval, digest)
        own = jobs.owned(asked.given)
        refusal = made.admitted(job, method, own, asked.request, caller, approval, connection)
        if refusal is not None:
            connection.execute("DELETE FROM approvals WHERE id = ?", (approval,))
            return refusal
        connection.execute("UPDATE approvals SET state = ?, consumed_at = ? WHERE id = ?", (CONSUMED, now, approval))
        self.audit(connection, dataclasses.replace(by_typed, job=job))
        reached = [{"name": one.name, "identity": one.identity, "vmid": one.vmid} for one in asked.machines]
        approved = {APPROVAL: approval, jobs.MACHINES: reached}
        admitted = _Admitted(method, _confirmed(asked.verb, own, reached), approved, asked.given, caller)
        return _Typed(made, job, admitted)

    def _spent(
        self,
        act: Act,
        asked: _Asked,
        approval: str,
        now: int,
        device: int | None,
        role: str | None,
        refused: Callable[[str, str | None], api.Refused],
        connection: sqlite3.Connection,
    ) -> _Spent | api.Refused:
        stopped = act.check(dict(asked.given), connection)
        if stopped is not None:
            return refused(stopped, approval)
        connection.execute("UPDATE approvals SET state = ?, consumed_at = ? WHERE id = ?", (CONSUMED, now, approval))
        named = None if act.subject is None else str(asked.given.get(act.subject))
        self.audit(connection, jobs.Act(device, role, asked.method, None, "admitted", approval, named))
        return _Spent(approval)

    def _approved(
        self,
        made: jobs.Jobs,
        approval: str,
        response: str,
        typed: str | None,
        caller: api.Caller,
        job: str,
        fresh: bytes,
        now: int,
        connection: sqlite3.Connection,
        capped: jobs.Capped | None = None,
    ) -> _Admitted | _Marked | api.Refused:
        _sweep(now, connection)
        role = None if caller.role is None else str(caller.role)
        approver = _device(caller.device, connection)
        device = None if approver is None else approver[0]

        def refused(code: str, detail: str | None = None, passkey: bytes | None = None) -> api.Refused:
            named = None if passkey is None else subject(passkey)
            self.audit(connection, jobs.Act(device, role, APPROVE, None, code, approval, named, detail))
            return api.Audited(code)

        if approver is None or approver[2] is not None or approver[1] != APPROVER:
            return refused("method.not_admitted")
        row = connection.execute(
            "SELECT approvals.role, approvals.request_id, approvals.operation, approvals.digest, approvals.nonce, "
            f"approvals.state, devices.name, devices.kind FROM {_ASKED} WHERE approvals.id = ?",
            (approval,),
        ).fetchone()
        if row is None:
            return refused("approval.unknown")
        asker, request, operation, stored, nonce, state, name, kind = row
        if state != PENDING:
            return refused("approval.unknown" if _refused(approval, connection) else "approval.used")
        digest = digest_of(operation)
        if digest != bytes(stored):
            return refused("approval.digest")
        kept = json.loads(operation)
        wrong = _typed(kept, typed)
        if wrong is not None:
            return refused(wrong)
        held = {passkey: (credential, counter) for passkey, credential, counter, _ in usable(connection)}
        verified = self.asserted(response, challenge_of(bytes(nonce), digest), held)
        if not isinstance(verified, Asserted):
            return refused(*verified)
        connection.execute("UPDATE approvals SET nonce = ? WHERE id = ?", (fresh, approval))
        wrong = counted(verified)
        if wrong is not None:
            return refused(*wrong, verified.passkey if wrong[0] == COUNTER else None)
        keep_counter(verified, connection)
        passkey, new, last = verified.passkey, verified.counter, verified.last
        detail = f"counter {last} to {new}"
        marked = self.acts.get(kept["method"]) if kept["verb"] == ACTS else None
        if marked is not None and RUNS[marked.reason] is Runs.ASKER:
            connection.execute(
                "UPDATE approvals SET state = ?, expires_at = ?, passkey = ? WHERE id = ?",
                (APPROVED, now + self.ttl, passkey, approval),
            )
            self.audit(connection, jobs.Act(device, role, APPROVE, None, APPROVED, approval, subject(passkey), detail))
            return _Marked(approval)
        asking = api.Caller(frozenset(), None, Role(asker), name)
        own = jobs.owned(kept["arguments"])
        act = self.acts.get(kept["method"])
        if act is not None:
            stopped = act.check(own, connection)
            if stopped is not None:
                return refused(stopped)
        else:
            refusal = made.admitted(job, kept["method"], own, request, asking, approval, connection, capped)
            if refusal is not None:
                return refusal
        connection.execute(
            "UPDATE approvals SET state = ?, consumed_at = ?, passkey = ? WHERE id = ?",
            (CONSUMED, now, passkey, approval),
        )
        made_job = None if act is not None else job
        self.audit(connection, jobs.Act(device, role, APPROVE, made_job, APPROVED, approval, subject(passkey), detail))
        machines, agent = kept[jobs.MACHINES], {jobs.AGENT: True} if kind == "agent" else {}
        approved = {APPROVAL: approval, jobs.MACHINES: machines, **agent}
        return _Admitted(kept["method"], _confirmed(kept["verb"], own, machines), approved, kept["arguments"], asking)


def _confirmed(verb: str, own: Mapping[str, object], machines: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    """A job's arguments as approved: a destroy's confirm the names of the machines the approval names."""
    given = dict(own)
    if verb in TYPED:
        given[CONFIRM] = ",".join(str(one["name"]) for one in machines)
    return given


def _setting(name: str, connection: sqlite3.Connection) -> object:
    row = connection.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
    return None if row is None else json.loads(row[0])


def _typed(kept: Mapping[str, Any], typed: str | None) -> str | None:
    if kept["verb"] not in TYPED:
        return None if typed is None else "confirm.unasked"
    stated = kept["arguments"].get(CONFIRM)
    if stated is not None and typed is not None:
        return "confirm.unasked"
    confirmed = typed if stated is None else stated
    if confirmed is None:
        return "confirm.needed"
    machines = kept[jobs.MACHINES]
    return None if differs(confirmed, [one["name"] for one in machines]) is None else "confirm.differs"


def _credential(data: bytes) -> AttestedCredentialData:
    from fido2.webauthn import AttestedCredentialData

    return AttestedCredentialData(data)


def _shown(
    approval: str, device: str | None, now: int, connection: sqlite3.Connection
) -> tuple[
    tuple[int, str, int | None] | None, tuple[str, bytes, bytes, int] | None, list[tuple[bytes, bytes, int, int]]
]:
    row = connection.execute(
        "SELECT approvals.operation, approvals.digest, approvals.nonce, approvals.expires_at FROM "
        f"{_ASKED} WHERE approvals.id = ? AND approvals.state = ? AND approvals.expires_at > ?",
        (approval, PENDING, now),
    ).fetchone()
    kept = None if row is None else (row[0], bytes(row[1]), bytes(row[2]), row[3])
    return _device(device, connection), kept, usable(connection)


def _operation(approval: str, connection: sqlite3.Connection) -> tuple[str] | None:
    return connection.execute("SELECT operation FROM approvals WHERE id = ?", (approval,)).fetchone()


def _own(
    approval: str, device: str | None, now: int, connection: sqlite3.Connection
) -> tuple[str, bytes, str, int, str | None, str | None, bool, bool] | None:
    """The approval device asked, or any where device is a person's computer, which approves it (card L10/L38)."""
    mine = _device(device, connection)
    person = mine is not None and mine[1] == APPROVER and mine[2] is None
    row = connection.execute(
        "SELECT approvals.operation, approvals.digest, approvals.state, approvals.expires_at, jobs.id, jobs.state, "
        "EXISTS (SELECT 1 FROM audit WHERE audit.approval = approvals.id AND audit.outcome = ?), "
        "EXISTS (SELECT 1 FROM audit WHERE audit.approval = approvals.id AND audit.outcome = ?) "
        f"FROM {_ASKED} LEFT JOIN jobs ON jobs.approval = approvals.id "
        "WHERE approvals.id = ? AND (devices.name = ? OR ?) "
        "AND (approvals.state = ? OR approvals.expires_at > ?)",
        (SPENT, REFUSED, approval, device, person, CONSUMED, now),
    ).fetchone()
    if row is None:
        return None
    return (row[0], bytes(row[1]), row[2], row[3], row[4], row[5], bool(row[6]), bool(row[7]))


def _refused(approval: str, connection: sqlite3.Connection) -> bool:
    """Whether approval was refused: its approval.refused row in the append-only audit."""
    query = "SELECT 1 FROM audit WHERE approval = ? AND outcome = ? LIMIT 1"
    return connection.execute(query, (approval, REFUSED)).fetchone() is not None


def _waiting(
    device: str | None, now: int, connection: sqlite3.Connection
) -> tuple[tuple[int, str, int | None] | None, list[tuple[str, int, str, str, str, str | None]]]:
    """device's row and, newest first and at most LISTED_MOST, the approvals that wait: pending, unexpired, of an
    asker not revoked, each with its asker's name and kind and the reason its first ask was audited with."""
    rows = connection.execute(
        "SELECT approvals.id, approvals.expires_at, approvals.operation, devices.name, devices.kind "
        f"FROM {_ASKED} WHERE approvals.state = ? AND approvals.expires_at > ? "
        "ORDER BY approvals.expires_at DESC, approvals.id LIMIT ?",
        (PENDING, now, LISTED_MOST),
    ).fetchall()
    ids = [row[0] for row in rows]
    marks = ", ".join("?" * len(ids))
    reasons: dict[str, str | None] = {}
    if ids:
        query = f"SELECT approval, detail FROM audit WHERE outcome = ? AND approval IN ({marks}) ORDER BY seq"
        for approval, detail in connection.execute(query, (REQUIRED, *ids)):
            reasons.setdefault(approval, detail)
    return _device(device, connection), [(*row, reasons.get(row[0])) for row in rows]


def _item(row: tuple[str, int, str, str, str, str | None], ttl: int) -> dict[str, object]:
    """An approval of approval.list: its ID, when it was asked and ends, why it waits, the method, verb, names and
    host of the operation it signs, decoded from the stored JSON, and the device that asked."""
    approval, expires, operation, device, kind, reason = row
    kept = json.loads(operation)
    given = kept["arguments"]
    machines = [str(one["name"]) for one in kept[jobs.MACHINES]]
    named = given.get("names")
    listed = machines or ([str(one) for one in named] if isinstance(named, list) else [])
    host = given.get("host")
    said = {"method": kept["method"], "verb": kept["verb"], "names": listed}
    said["host"] = host if isinstance(host, str) else None
    asked = {APPROVAL: approval, "asked_at": expires - ttl, "expires_at": expires, "reason": reason}
    return {**asked, "operation": said, "asker": {"device": device, "kind": kind}}


def _stored(
    device: str,
    row: tuple[bytes, bytes, int],
    flags: tuple[int, int],
    now: int,
    within: Callable[[str, sqlite3.Connection], str | None] | None,
    connection: sqlite3.Connection,
) -> str | None:
    found = _device(device, connection)
    if found is None or found[2] is not None or found[1] != APPROVER:
        return "no computer of that name to hold a passkey"
    stopped = None if within is None else within(device, connection)
    if stopped is not None:
        return stopped
    if connection.execute("SELECT 1 FROM passkeys WHERE id = ?", (row[0],)).fetchone() is not None:
        return "a passkey enrolled already"
    connection.execute(
        "INSERT INTO passkeys (id, device, credential, counter, backup_eligible, backed_up, added_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (row[0], found[0], row[1], row[2], *flags, now),
    )
    return None
