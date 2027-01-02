"""The base's verbs as kinds of job (cards L21a, L21c): names.DEPLOY and names.DESTROY run engine/deploy.py's and
engine/destroy.py's own reading and run on the host the job opens for it, under the job's account and its grant; the
drawing, words and end carried as events (control/job/drawn.py), so the client says and exits what the run would at a
computer; a destroy deletes only the machines approved, by identity and VMID; a stop is the run's first Ctrl-C, its
body left to its own end within the job's grace, which waits out the run's shield (engine/11-control.md §16.11)."""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import io
import json
import os
import re
import threading
import time
from collections.abc import Awaitable, Callable, Generator, Mapping, Sequence
from types import MappingProxyType
from typing import IO, TYPE_CHECKING, Any, Final, override

from claude_vm.control import names
from claude_vm.control.job import drawn, images
from claude_vm.control.service import api, jobs
from claude_vm.schema import patterns, printer, switches
from claude_vm.schema.words import EXITS
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.control.job.main import Context

HOST: Final = "host"
HOSTED: Final = "hosted"
# §16.11
NAMED_VMS: Final = "named_vms"
# §16.11
NAMED_MACHINES: Final = "named_machines"
# §16.11
APPROVED: Final = jobs.MACHINES
# §16.11
REPAIRS: Final = "repairs"
# §16.11
OFFERED: Final = "offered"
OFFER_CAN: Final = "can"
OFFER_LEFT: Final = "left"
OFFER_MADE: Final = "made"
OFFERS: Final = (OFFER_CAN, OFFER_LEFT, OFFER_MADE)
REPAIR: Final = "repair"
REPAIR_FACTS: Final = ("host", "text", "command")
MANY: Final = "many"
SEALED: Final = "sealed"
RECIPIENT: Final = re.compile(r"age1[02-9ac-hj-np-z]{58}")
RECIPIENTS_MOST: Final = 4
VM: Final = "vm:{host}/{name}"
VMS: Final = "vms:{host}"
HOSTING: Final[Mapping[str, str]] = MappingProxyType(
    {
        "unopened": "the controller holds no fleet yet, so it has no host to run it on",
        "unhosted": "the controller's fleet holds several hosts: name the one with --host",
        "host_unknown": "the controller's fleet holds no host of that name",
    }
)


# §16.11
HOSTLESS: Final = (
    "the controller's fleet has no Proxmox host, so a deploy there names only machines machines.yml lists: any other"
    " name is a VM, which needs a host"
)
ALONE: Final = "machines"
# §16.11
WAITS: Final = (
    "the base template of the deploy's host waits for its repair, which a computer makes with the administrator's"
    " credential: the computer builds it first, then asks the deploy again"
)


def refusals(method: str) -> dict[str, api.Error]:
    """The codes a verb's ask is refused with where the service cannot name its host, each <method>.<HOSTING's>; a
    deploy's too where a computer is offered its host's base template's repair first (REPAIR, card L82)."""
    found = {f"{method}.{code}": api.Error(api.LIVE, sentence) for code, sentence in HOSTING.items()}
    if method == names.DEPLOY:
        found[f"{method}.{REPAIR}"] = api.Error(api.LIVE, WAITS, REPAIR_FACTS)
        found[f"{method}.hostless"] = api.Error(api.LIVE, HOSTLESS)
    return found


HELD: Final = (
    "error: deploy --repos: {name} is a machine the fleet holds by now, so its list of repositories is a change, which"
    " waits for a person's approval while the GitHub App's opt-in is on: nothing was changed on it. Ask again, and the"
    " request waits for that approval."
)
STOPPED: Final = (
    "error: deploy --start: {name} runs no longer, and the job was let in with no person's approval because each VM it"
    " names ran then: nothing was started. The controller's status read starts as this job ends and finds it stopped:"
    " ask again once that read ends, in about half a minute, and the request waits for a person's approval of the"
    " start."
)
ROUTED: Final[Mapping[str, str]] = MappingProxyType(
    {
        "github_projects_api_url": "github_token, to the server that lists the repositories",
        "tailscale_login_server": "tailscale_auth_key, to the control server a VM joins",
        "tailscale_up_args": "tailscale_auth_key, to the control server a join's flags may name",
        "tls_ca_file": "the host's token, vm_password, github_token and tailscale_auth_key, to a server it vouches for",
    }
)
DEPLOY_SETTABLE: Final = frozenset(
    {
        "claude_code_login_approval_timeout",
        "claude_code_login_timeout",
        "claude_code_remote_control",
        "claude_extensions_sync",
        "claude_history_sync",
        "claude_instructions_sync",
        "claude_memory_sync",
        "claude_plugins_sync",
        "claude_sessions_sync",
        "claude_sessions_sync_max_size",
        "claude_sessions_sync_subagents",
        "claude_settings_sync",
        "deploy_code",
        "deploy_sign_in",
        "destroy_release",
        "destroy_save_sessions",
        "dev_tools_install_docker",
        "dev_tools_install_gh",
        "dev_tools_install_node",
        "dev_tools_install_rust",
        "dev_tools_install_uv",
        "dev_tools_node_major",
        "editor",
        "editor_claude_terminal",
        "editor_session_notes",
        "github_login_auto_start",
        "github_projects_clone_jobs",
        "github_projects_depth",
        "github_projects_update_existing",
        "proxmox_vm_force_update",
        "repo_sync",
        "repo_sync_ignored",
        "repo_sync_max_size",
        "run_forks",
        "tailscale_login_auto_start",
        "tailscale_login_timeout",
        "vm_cores",
        "vm_default_name",
        "vm_disk_size",
        "vm_label",
        "vm_memory_mb",
        "vm_memory_min_mb",
    }
)
PROGRAM: Final = (
    "it names a program, a file or ssh's options on the machine the job runs on, which would run or be read there"
    " beside the job's grant"
)
REPOSITORIES: Final = (
    "it decides which repositories each VM gets and how it reaches GitHub, which the fleet's settings decide, and"
    " under the GitHub App's opt-in a person's approval"
)
HOSTS: Final = (
    "it is the host's or its template's, which every VM shares, or a check on the image the template is built from,"
    " which the fleet's settings decide"
)
REACH: Final = "it decides who and what reaches the VMs and how: their accounts, keys, addresses, network and VPN"
GUEST: Final = "it decides what runs on the VMs, as root or as their Claude Code, and what that may do"
GUARD: Final = (
    "it is a guard of the fleet's (a lock, a limit, a cap, a confirmation or a wait) or the asking computer's own"
    " (its aliases, its pages), which a job's run neither loosens nor writes"
)
_REFUSED: Final = (
    (
        PROGRAM,
        "claude_settings_sync_keys claude_ssh_identity_file claude_ssh_options control_export_dir destroy_sessions_dir"
        " ssh_executable ssh_identity_file vault_key_command vault_key_file vm_ssh_options vscode_user_settings_file",
    ),
    (
        REPOSITORIES,
        "github_app github_app_api_url github_auth github_auth_method github_login_scopes github_projects"
        " github_projects_clone_protocol github_projects_exclude github_projects_home github_projects_include_archived"
        " github_projects_include_forks github_username repo_sync_exclude",
    ),
    (
        HOSTS,
        "proxmox_audit_scope proxmox_bridge proxmox_nic proxmox_node proxmox_pool proxmox_storage"
        " proxmox_template_bridge proxmox_template_cores proxmox_template_cpu_type proxmox_template_custom"
        " proxmox_template_customize_packages proxmox_template_file_storage proxmox_template_golden"
        " proxmox_template_golden_cores proxmox_template_golden_disk_size proxmox_template_golden_memory_mb"
        " proxmox_template_image_checksum proxmox_template_image_dir proxmox_template_image_fingerprint"
        " proxmox_template_image_key proxmox_template_image_signature proxmox_template_image_url"
        " proxmox_template_install_guest_agent proxmox_template_manage_libguestfs proxmox_template_memory_mb"
        " proxmox_template_name proxmox_template_ostype proxmox_template_rebuild proxmox_template_route"
        " proxmox_template_storage proxmox_template_vmid proxmox_vm_disk",
    ),
    (
        REACH,
        "network_proxy tailscale_accept_dns tailscale_accept_routes tailscale_advertise_tags tailscale_api_auth_method"
        " tailscale_auth_method tailscale_daemon_flags tailscale_hostname tailscale_ssh tailscale_upload_logs"
        " vm_automation_user vm_ipconfig vm_nameservers vm_searchdomain vm_ssh_public_keys vm_ssh_route vm_user vpn"
        " vscode_remote",
    ),
    (
        GUEST,
        "claude_code_global_instructions claude_code_login_args claude_code_remote_control_dir"
        " claude_code_remote_control_name claude_code_remote_control_permission_mode claude_code_remote_control_service"
        " claude_code_remote_control_spawn claude_code_version editor_files_dir git_user_email git_user_name"
        " vm_extra_packages vm_first_boot_upgrade vm_projects_dir",
    ),
    (
        GUARD,
        "agents_vm_cap agents_vm_idle_shutdown_minutes approvals_cli claude_signin_code_seconds claude_ssh_config"
        " claude_ssh_config_include claude_ssh_forward_agent claude_ssh_host_domain configure_wait_for_cloud_init"
        " destroy_allow_unrecorded destroy_confirm destroy_sessions_max_size login_desktop machine_claims"
        " run_detached_limit run_lock",
    ),
)
DEPLOY_REFUSED: Final[Mapping[str, str]] = MappingProxyType(
    {
        **{name: why for why, named in _REFUSED for name in named.split()},
        **{name: f"it chooses where the vault sends {sent}" for name, sent in ROUTED.items()},
    }
)
DESTROY_SETTABLE: Final = frozenset({"destroy_allow_unrecorded", "destroy_release", "destroy_save_sessions"})
MADE: Final = "it shapes what a deploy makes, configures or signs in, which a destroy never reads"
NAMED: Final = "a destroy at a controller deletes only the VMs it names, so the default VM's name is never read"
DESTROY_REFUSED: Final[Mapping[str, str]] = MappingProxyType(
    {
        **{name: why for name, why in DEPLOY_REFUSED.items() if name not in DESTROY_SETTABLE},
        **{name: MADE for name in DEPLOY_SETTABLE - DESTROY_SETTABLE - {"vm_default_name"}},
        "vm_default_name": NAMED,
    }
)
SETTABLE: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {names.DEPLOY: DEPLOY_SETTABLE, names.DESTROY: DESTROY_SETTABLE}
)
REFUSED: Final[Mapping[str, Mapping[str, str]]] = MappingProxyType(
    {names.DEPLOY: DEPLOY_REFUSED, names.DESTROY: DESTROY_REFUSED}
)
LISTED: Final = (
    "error: {names} {be} listed in machines.yml, and a controller's job reaches a listed machine by its name typed"
    " alone, which its lock is taken by: nothing was run. {line} names {them}."
)
UNKNOWN_SET: Final = "it is not among the settings a run takes for itself at a controller"
UNSET: Final = "error: --set {name} is refused at a controller: {why}. Nothing was run."
ADOPTING: Final = (
    "error: deploy --adopt writes a machine's marker, which at a fleet with a controller the person's computer alone"
    " writes: nothing was run. A deploy of the machine at your computer, with no --adopt, adopts it and hands it over"
    " in one command."
)
ALIASES: Final = (
    "error: deploy --only ssh-config writes this computer's SSH aliases, which a controller's job would write into its"
    " own home there, never yours: nothing was written. code <name> at this computer writes the alias of a machine"
    " your editor device holds."
)
UNALLOWED: Final = (
    "error: --set {name} is not an agent's to give as given: an agent's job gives only a setting of the switch-off"
    " list, at the one value that switches it off ({listed}); any other value is a person's: nothing was run."
)
UNNAMED: Final = "error: a destroy at a controller names the VMs it deletes: nothing was deleted."
UNAPPROVED: Final = (
    "error: a destroy at a controller deletes only the VMs a person approved, and no approval names one for this job:"
    " nothing was deleted."
)
UNTYPED: Final = (
    "error: no VM's names were typed for this deletion, which a person types to approve it: nothing was deleted."
)
UNLISTED: Final = (
    "error: the VMs a person approved deleting are {approved}, but the job names {given} ({differs}): nothing was"
    " deleted."
)
UNSEALED: Final = (
    "error: the controller holds no key to seal a VM's Claude Code sessions to, and destroy_save_sessions is on:"
    " nothing was deleted. Ask again with --set destroy_save_sessions=false to delete them unsaved."
)
RUN_WORDS: Final = ("set", "verbosity")
DONE: Final = "done"
UNHANDLED: Final = "an error the run did not handle: {error}"

Open = Callable[["Context", str, Sequence[str]], Awaitable[images.Opened]]
Opted = Callable[["Context"], Awaitable[bool]]
Homed = Callable[["Context"], Any]


class Failed(Exception):
    """A job of these kinds that could not run its verb: why, one sentence."""


async def unopened(ctx: Context, host: str, words: Sequence[str]) -> images.Opened:
    """No host opened: the refusing default of a kind built with no reach (§16.11)."""
    raise Failed(f"no host is opened for a run from a job yet, so {ctx.method} runs on none")


async def unknown(ctx: Context) -> bool:
    """The opt-in unread: taken for on, so a list's change is never let through unapproved."""
    return True


def grant(method: str, arguments: Mapping[str, object]) -> tuple[str, str] | None:
    """The grant a deploy or a destroy is opened with (starter.Grants): its kind, for the host the service named
    (HOSTED)."""
    host = arguments.get(HOSTED)
    if method not in (names.DEPLOY, names.DESTROY) or not isinstance(host, str):
        return None
    return (method, host) if patterns.full("current_host", host) else None


Machines = Callable[[str, Mapping[str, object]], Awaitable[Sequence[Any]]]
Repairs = Callable[[], Awaitable[Sequence[Any]]]
Repaired = Callable[[str, api.Caller], Awaitable[object]]
Listed = Callable[[str], Mapping[str, object] | None]


async def named(machines: Machines, repairs: Repairs | None, arguments: Mapping[str, object]) -> Mapping[str, object]:
    """What a deploy's inputs hold beside (NAMED_VMS): the VMs it reaches by name on its host as the service's newest
    read found them (machines, Fleet.machines), each's name, identity and VMID, none where it reaches no VM it names
    (reaches_none); the listed machines the service fixed at the ask (NAMED_MACHINES, its arguments'; card L44c);
    and the line of each repair of its host's base template the service's list holds, none made since its build
    (REPAIRS, attention.Attention.items; cards L59b and L82)."""
    host = arguments.get(HOSTED)
    kept: Sequence[Any] = [] if repairs is None else await repairs()
    waiting = [dict(item.line) for item in kept if (item.kind, item.machine) == (images.REPAIR, host) and _unmade(item)]
    fixed = arguments.get(NAMED_MACHINES)
    mine = {} if fixed is None else {NAMED_MACHINES: list(fixed) if isinstance(fixed, list) else []}
    if reaches_none(arguments):
        return {NAMED_VMS: [], REPAIRS: waiting, **mine}
    found = await machines(names.DEPLOY, arguments)
    named = [{"name": one.name, "identity": one.identity, "vmid": one.vmid} for one in found]
    return {NAMED_VMS: named, REPAIRS: waiting, **mine}


def listed_of(listed: Listed, arguments: Mapping[str, object]) -> list[str]:
    """The identity of each name arguments type (names) that listed, Fleet.listed, knows as a listed machine, each
    once in their order: those a deploy's grant and locks name (card L44c)."""
    from claude_vm.ssh import runner

    typed = arguments.get("names")
    found: dict[str, None] = {}
    for name in typed if isinstance(typed, list) else ():
        try:
            identity = runner.listed_identity(str(name))
        except runner.Refused:
            continue
        if listed(identity) is not None:
            found[identity] = None
    return list(found)


def repairs_of(ctx: Context, host: str) -> list[Any]:
    """The repairs of host's base template a deploy's inputs hold (REPAIRS), as the service's list items; one out of
    form passed over."""
    from claude_vm.control.service.attention import Item

    given = ctx.input(REPAIRS)
    lines = [one for one in given if isinstance(one, Mapping)] if isinstance(given, list) else []
    return [Item(images.REPAIR, host, {str(key): value for key, value in one.items()}) for one in lines]


def reached(asked: Mapping[str, object], key: str = NAMED_VMS) -> tuple[str, ...]:
    """The identities of the VMs a deploy's inputs name (NAMED_VMS), then of its listed machines (NAMED_MACHINES, card
    L44c), each once and HOSTS_MOST at most: those its grant is opened with, so host.key answers for them alone
    (service.Allowed.handed and listed, card L59); none out of form. key APPROVED, a destroy's: the machines its
    approval names, no listed machine among them (card L46r)."""
    from claude_vm import checks
    from claude_vm.control.keys.service import HOSTS_MOST
    from claude_vm.ssh import runner

    given, machines = asked.get(key), asked.get(NAMED_MACHINES) if key == NAMED_VMS else None
    listed = given if isinstance(given, list) else []
    each = [one.get("identity") if isinstance(one, Mapping) else None for one in listed]
    found = dict.fromkeys(one for one in each if isinstance(one, str) and checks.HOST_KEY_ALIAS_RE.fullmatch(one))
    mine = machines if isinstance(machines, list) else []
    found.update(dict.fromkeys(one for one in mine if isinstance(one, str) and runner.LISTED_IDENTITY.fullmatch(one)))
    return tuple(found)[:HOSTS_MOST]


def reaches_none(arguments: Mapping[str, object]) -> bool:
    """Whether a deploy of arguments reaches no VM it names: its template's or aliases' stage alone (card L59); a
    --check reads the VMs it names over SSH, as a run that changes them does (review 683's M2)."""
    from claude_vm.engine import deploy, template

    return deploy.stage_of(arguments) in (template.STAGE, deploy.ALIASES)


def plan() -> jobs.Plan:
    """What a deploy holds, as a run at a computer does (runs/lock_sets.py): its host's VMs (VMS) exclusively where it
    names none and for --only template, else shared beside each VM it names, exclusively, and each listed machine the
    service fixed at the ask (NAMED_MACHINES) by its identity (jobs.machine), as a sign-in and a proof lock it; its
    host's base template, shared, exclusively for --only template; --check nothing; on no host (ALONE), each listed
    machine's row alone. Its stages, its links' (engine/deploy.py's LINKS)."""
    from claude_vm.engine import deploy, template

    def locks(arguments: Mapping[str, object]) -> jobs.Locks:
        host = arguments.get(HOSTED)
        if not isinstance(host, str) or arguments.get("check") is True:
            return {}
        stage = deploy.stage_of(arguments)
        named = arguments.get("names")
        typed = [str(name) for name in named] if isinstance(named, list) and stage != template.STAGE else []
        fixed = arguments.get(NAMED_MACHINES)
        mine = [str(each) for each in fixed] if isinstance(fixed, list) and typed else []
        vms = [patterns.named_vm(name) for name in typed if _listed_identity(name) not in mine]
        exclusive, shared = jobs.Mode.EXCLUSIVE, jobs.Mode.SHARED
        if host == ALONE:
            return {jobs.machine(identity): exclusive for identity in mine}
        held = {
            VMS.format(host=host): shared if typed else exclusive,
            images.TEMPLATE.format(host=host): exclusive if stage == template.STAGE else shared,
        }
        held.update({VM.format(host=host, name=name): exclusive for name in vms})
        held.update({jobs.machine(identity): exclusive for identity in mine})
        return held

    def stages(arguments: Mapping[str, object]) -> Sequence[str]:
        return list(deploy.LINKS.get(deploy.stage_of(arguments), ()))

    return jobs.Plan(locks, stages)


def _listed_identity(name: str) -> str:
    from claude_vm.ssh import runner

    try:
        return runner.listed_identity(name)
    except runner.Refused:
        return ""


def placed(place: object) -> jobs.Locks:
    """What a job of one VM given its place (service/main.py's Fleet.place) holds as a deploy naming it holds it: its
    host's VMs (VMS) shared and the VM (VM) exclusively, its name taken as a run takes it; none for a place that names
    no host and VM."""
    held = place if isinstance(place, Mapping) else {}
    host, name = held.get(HOST), held.get("name")
    if not isinstance(host, str) or not isinstance(name, str):
        return {}
    return {
        VMS.format(host=host): jobs.Mode.SHARED,
        VM.format(host=host, name=patterns.named_vm(name)): jobs.Mode.EXCLUSIVE,
    }


def destroying() -> jobs.Plan:
    """What a destroy holds, as a run at a computer does (runs/lock_sets.py's machines): its host's VMs (VMS) shared
    beside each VM it names, exclusively, and exclusively where it names none, so never beside a sign-in of one
    (placed). Its stages, every one it may run; its grant opened with the machines its approval names (APPROVED)."""
    from claude_vm.engine import destroy

    def locks(arguments: Mapping[str, object]) -> jobs.Locks:
        host = arguments.get(HOSTED)
        if not isinstance(host, str):
            return {}
        named = arguments.get("names")
        vms = [patterns.named_vm(str(name)) for name in named] if isinstance(named, list) else []
        held = {VMS.format(host=host): jobs.Mode.SHARED if vms else jobs.Mode.EXCLUSIVE}
        held.update({VM.format(host=host, name=name): jobs.Mode.EXCLUSIVE for name in vms})
        return held

    def stages(arguments: Mapping[str, object]) -> Sequence[str]:
        return [stage.key for stage in destroy.declared(destroy.How(release=True)).stages]

    return jobs.Plan(locks, stages, reached=functools.partial(reached, key=APPROVED))


def operation(
    made: jobs.Jobs,
    hosts: Callable[[], Awaitable[Sequence[str] | None]],
    method: str = names.DEPLOY,
    sealed: Callable[[], Awaitable[str | None]] | None = None,
    machines: Machines | None = None,
    repairs: Repairs | None = None,
    *,
    listed: Listed | None = None,
    repaired: Repaired | None = None,
) -> api.Operation:
    """method (names.DEPLOY or names.DESTROY) as the service serves it: made's job-starting operation of its verb, its
    host named at the ask (HOSTED: ALONE for listed machines alone; else --host's, else the fleet's one), MANY where
    it holds several; a destroy given the recipients sealed reads (SEALED); a deploy the VMs machines reads
    (NAMED_VMS), the listed ones listed knows fixed at the ask (NAMED_MACHINES), its repairs (REPAIRS) and a computer
    offered its repair first (_offered, repaired marking one made); refused with refusals(method)'s codes."""
    planned = plan() if method == names.DEPLOY else destroying()
    if method == names.DEPLOY and machines is not None:
        inputs = functools.partial(named, machines, repairs)
        planned = dataclasses.replace(planned, inputs=inputs, reached=reached)
    own = {HOSTED: api.Own("value", _host), MANY: api.Own("flag")}
    if method == names.DEPLOY:
        own[OFFERED] = api.Own("value", OFFERS.__contains__)
    if method == names.DESTROY:
        own[SEALED] = api.Own("value", recipients_of)
    served = made.operation(method, method, planned, own)

    async def asked(given: Mapping[str, object], caller: api.Caller) -> object:
        found = await hosts()
        if found is None:
            raise api.Refused(f"{method}.unopened")
        named = given.get(HOST)
        alone = method == names.DEPLOY and _listed_alone(listed, given)
        if alone:
            host = ALONE
        elif isinstance(named, str):
            if named not in found:
                raise api.Refused(f"{method}.host_unknown")
            host = named
        elif len(found) == 1:
            host = found[0]
        elif found or method != names.DEPLOY:
            raise api.Refused(f"{method}.unhosted" if found else f"{method}.unopened")
        else:
            raise api.Refused(f"{method}.hostless")
        if method == names.DEPLOY:
            await _offered(repairs, repaired, listed, given, host, caller)
        own = {name: value for name, value in given.items() if name not in (MANY, SEALED, NAMED_MACHINES, OFFERED)}
        keys = await sealed() if sealed is not None and method == names.DESTROY else None
        many = {MANY: True} if len(found) > 1 and not alone else {}
        given = {**own, HOSTED: host, **many, **({SEALED: keys} if keys else {})}
        if method == names.DEPLOY and listed is not None:
            fixed: list[str] = [] if reaches_none(given) else listed_of(listed, given)
            given[NAMED_MACHINES] = fixed
        return await served.handler(given, caller)

    return dataclasses.replace(served, handler=asked, refusals={**served.refusals, **refusals(method)})


def _host(value: str) -> bool:
    return patterns.full("current_host", value)


async def _offered(
    repairs: Repairs | None,
    repaired: Repaired | None,
    listed: Listed | None,
    given: Mapping[str, object],
    host: str,
    caller: api.Caller,
) -> None:
    """Refused with REPAIR and the item's line where a computer (a bridge's device that is no agent's) whose ask says
    it can be offered (OFFER_CAN) asks a deploy that builds the template (no --check, stage or listed machines alone
    that skips it) while the list holds host's repair, undismissed and not made since its build; such an ask saying
    OFFER_MADE marks it made, as caller's, by repaired (card L82)."""
    from claude_vm.engine import deploy, template

    if repairs is None or caller.role is not names.Role.BRIDGE or caller.agent or given.get("check") is True:
        return
    if deploy.stage_of(given) not in (None, template.STAGE) or _listed_alone(listed, given):
        return
    if given.get(OFFERED) == OFFER_MADE and repaired is not None:
        await repaired(host, caller)
    if given.get(OFFERED) != OFFER_CAN:
        return
    for item in await repairs():
        text, command = item.line.get("text"), item.line.get("command")
        waits = item.dismissed_at is None and _unmade(item)
        if (item.kind, item.machine) == (images.REPAIR, host) and waits and isinstance(text, str) and command:
            raise api.Refused(f"{names.DEPLOY}.{REPAIR}", host=host, text=text, command=str(command))


def _unmade(item: Any) -> bool:
    return getattr(item, "made_at", None) is None


def _listed_alone(listed: Listed | None, given: Mapping[str, object]) -> bool:
    typed = given.get("names")
    if listed is None or not isinstance(typed, list) or not typed:
        return False
    return all(listed_of(listed, {"names": [name]}) for name in typed)


@dataclasses.dataclass(frozen=True)
class Deploy:
    """The kind names.DEPLOY: engine/deploy.py's parsed, asked_of and walk, on the host opened opens for the run, the
    opt-in read by opted, an agent's job run as an agents' server's (starter mcp); its drawing, each line the run says
    and its end with its exit status the job's events; a stop the run's first Ctrl-C, the body left to its own end.
    homed is the fleet's home of the job's own (opening.home), whose machines.yml a deploy is held to before its host
    is opened."""

    opened: Open = unopened
    opted: Opted = unknown
    homed: Homed = dataclasses.field(kw_only=True)

    async def __call__(self, ctx: Context) -> str:
        import asyncio

        from claude_vm.engine import deploy

        host = ctx.arguments.get(HOSTED)
        values = {name: value for name, value in ctx.arguments.items() if name not in (HOSTED, MANY, NAMED_MACHINES)}
        if not isinstance(host, str) or not patterns.full("current_host", host):
            raise Failed(f"{ctx.method} takes the host the service named for it")
        with _said(ctx) as forward:
            refused = deploy.refusal(values)
            if refused is not None:
                return _ended(ctx, _refused(refused))
            words = values.get("set")
            try:
                read = deploy.parsed(values, words if isinstance(words, list) else ())
            except ValueError as error:
                return _ended(ctx, _refused(_error(error)))
            unset = _unset(read.words, ctx.agent, ctx.method)
            if unset is not None:
                return _ended(ctx, _refused(unset))
            if read.stage == deploy.ALIASES:
                return _ended(ctx, _refused(ALIASES))
            if values.get("adopt") is True:
                return _ended(ctx, _refused(ADOPTING))
            try:
                where = await asyncio.to_thread(self.homed, ctx)
            except _opening() as error:
                return _ended(ctx, _refused(_error(error)))
            chosen = _chosen(ctx, host, read)
            machines = await asyncio.to_thread(_listed, values, where, read, chosen, host)
            if machines is not None:
                return _ended(ctx, _refused(machines))
            try:
                opened = await self.opened(ctx, host, read.words)
            except _opening() as error:
                return _ended(ctx, _refused(_error(error)))
            ctx.register(opened.run.job)
            opened.run.job.listen(forward)
            with _closing(opened.host):
                return _ended(ctx, await self._walked(ctx, opened, values, read, ctx.arguments.get(MANY) is True))

    async def _walked(
        self, ctx: Context, opened: images.Opened, values: Mapping[str, object], read: Any, many: bool
    ) -> int:
        import asyncio

        from claude_vm.control.service import approvals
        from claude_vm.engine import deploy, fleet, template

        settings, name = opened.host.values, opened.host.name
        starter = "mcp" if ctx.agent else "terminal"
        try:
            asked = deploy.asked_of(
                values,
                read,
                settings,
                os.environ,
                listing=_listing(opened.host.home, read.stage),
                many=many,
                host_name=name,
                starter=starter,
            )
        except deploy.Unread as unread:
            return _refused(unread.sentence)
        unapproved = not asked.check and ctx.input(approvals.APPROVAL) is None
        asked = dataclasses.replace(asked, marking=False)
        if unapproved:
            asked = _unstarting(asked)
        title = deploy.title_of(values, name, many)
        began = _began(opened.run)
        declared = deploy.drawn(asked, settings, controller=True)
        drawing = drawn.Drawing(declared, title, name if many else "", asked.check, began)
        ctx.emit(drawn.DECLARED, None, "", **drawn.data(drawing))
        repairs = repairs_of(ctx, name)
        if asked.stage == template.STAGE or repairs:
            try:
                await asyncio.to_thread(fleet.marked, opened.host)
            except _opening() as error:
                return _refused(_error(error))
        await images.said(opened.run, repairs, opened.host)
        if read.repos and not asked.check and await self.opted(ctx):
            held = await _held(opened.host, asked.chosen, ctx.approved)
            if held is not None:
                return _refused(printer.said(HELD, {"name": held}))
        if values.get("start") is True and unapproved:
            try:
                stopped = await _halted(opened.host, asked.chosen)
            except _opening() as error:
                return _refused(_error(error))
            if stopped is not None:
                return _refused(printer.said(STOPPED, {"name": stopped}))
        return await _guarded(ctx, opened.run, deploy.walk(opened.run, opened.host, asked))


@dataclasses.dataclass(frozen=True)
class Destroy:
    """The kind names.DESTROY: engine/destroy.py's reading and deletion on the host opened opens for the run, only of
    the machines the job's approval named, each held to its identity and VMID, its typed names (confirm) checked again;
    its drawing, each line the run says and its end with its exit status the job's events; a stop the run's first
    Ctrl-C, its deletion's shield waited out. homed, where given, the fleet's home of the job's own (opening.home),
    whose machines.yml a destroy is held to before its host is opened, as a deploy's (review 707's L2)."""

    opened: Open = unopened
    homed: Homed | None = dataclasses.field(default=None, kw_only=True)

    async def __call__(self, ctx: Context) -> str:
        host = ctx.arguments.get(HOSTED)
        values = {
            name: value for name, value in ctx.arguments.items() if name not in (HOSTED, MANY, SEALED, *RUN_WORDS)
        }
        if not isinstance(host, str) or not patterns.full("current_host", host):
            raise Failed(f"{ctx.method} takes the host the service named for it")
        with _said(ctx) as forward:
            refused = _unapproved(values, ctx.machines)
            given = ctx.arguments.get("set")
            words = tuple(str(word) for word in given) if isinstance(given, list) else ()
            unset = _unset(words, ctx.agent, ctx.method) if refused is None else None
            if refused is not None or unset is not None:
                return _ended(ctx, _refused(refused or unset or ""))
            listed = await self._listed(ctx, values)
            if listed is not None:
                return _ended(ctx, listed)
            try:
                opened = await self.opened(ctx, host, words)
            except _opening() as error:
                return _ended(ctx, _refused(_error(error)))
            ctx.register(opened.run.job)
            opened.run.job.listen(forward)
            with _closing(opened.host):
                many = ctx.arguments.get(MANY) is True
                return _ended(ctx, await self._deleted(ctx, opened, values, words, many, forward))

    async def _listed(self, ctx: Context, values: Mapping[str, object]) -> int | None:
        """The refusal of a destroy naming a machine the home homed makes lists, or that home's; None for neither."""
        import asyncio

        from claude_vm.engine import destroy

        if self.homed is None:
            return None
        try:
            where = await asyncio.to_thread(self.homed, ctx)
            machines = await asyncio.to_thread(destroy.listed_of, values, where)
        except _opening() as error:
            return _refused(_error(error))
        return None if machines is None else _refused(machines)

    async def _deleted(
        self,
        ctx: Context,
        opened: images.Opened,
        values: Mapping[str, object],
        words: Sequence[str],
        many: bool,
        forward: Callable[[Any], None],
    ) -> int:
        import asyncio

        from claude_vm.engine import destroy, fleet

        settings, name = opened.host.values, opened.host.name
        try:
            machines = await asyncio.to_thread(destroy.listed_of, values, opened.host.home)
        except fleet.Refused as error:
            return _refused(_error(error))
        if machines is not None:
            return _refused(machines)
        sealing = None
        if settings["destroy_save_sessions"].value is not False:
            recipients = recipients_of(ctx.arguments.get(SEALED))
            if not recipients:
                return _refused(UNSEALED)
            sealing = Saves(ctx, recipients, forward)
        try:
            how = destroy.how_of(values, settings, words, name, many, os.environ, sealing=sealing)
        except ValueError as error:
            return _refused(f"error: {error}")
        how = dataclasses.replace(how, held={one.name: (one.identity, one.vmid) for one in ctx.machines})
        title = destroy.title_of(values, name, many)
        drawing = drawn.Drawing(destroy.declared(how), title, name if many else "", False, _began(opened.run))
        ctx.emit(drawn.DECLARED, None, "", **drawn.data(drawing))
        chosen = destroy.chosen_of(values, settings)

        async def deleting() -> int:
            try:
                return await destroy.delete(opened.run, opened.host, chosen, how)
            except fleet.Refused as error:
                return _refused(_error(error))

        return await _guarded(ctx, opened.run, deleting())


class Saves:
    """Where a destroy job seals each VM's save (guest/export.py's Sealing): to recipients, in the job's folder as
    save-<n>.age, its record beside it as save-<n>.json for the service (control/service/saves.py), and said as a
    drawn.SAVED event, by which the client collects it; the save's name is the job's ID and n."""

    def __init__(self, ctx: Context, recipients: tuple[str, ...], said: Callable[[Any], None]) -> None:
        self.ctx, self.recipients, self.said, self.made = ctx, recipients, said, 0

    def opened(self, vm: str) -> tuple[str, IO[bytes]]:
        self.made += 1
        return f"{self.ctx.id}-{self.made}", self.ctx.created(f"save-{self.made}.age")

    def dropped(self, name: str) -> None:
        self.ctx.removed(f"save-{name.rpartition('-')[2]}.age")

    def kept(self, sealed: Any) -> None:
        from claude_vm.runs.job import Event

        record = {
            "save": sealed.name, "vm": sealed.vm, "host": sealed.host, "at": sealed.at, "size": sealed.size,
            "digest": sealed.digest, "opened": sealed.opened, "sessions": sealed.sessions,
        }  # fmt: skip
        self.ctx.write(f"save-{sealed.name.rpartition('-')[2]}.json", json.dumps(record))
        said = {name: record[name] for name in ("save", "size", "digest")}
        self.said(Event(time.time(), drawn.SAVED, sealed.vm, "", said))


def recipients_of(given: object) -> tuple[str, ...]:
    """The age recipients the service gives a destroy job (SEALED), one to RECIPIENTS_MOST joined by a space, each
    whole; none for anything else."""
    if not isinstance(given, str):
        return ()
    found = tuple(given.split(" "))
    if not 0 < len(found) <= RECIPIENTS_MOST or not all(RECIPIENT.fullmatch(each) for each in found):
        return ()
    return found


def _unapproved(values: Mapping[str, object], machines: Sequence[Any]) -> str | None:
    """The sentence that refuses a destroy job before anything is opened: no names, no machine approved, no names
    typed, typed names that differ from those given, or a name given that no machine approved; None for none."""
    from claude_vm.engine import confirm, destroy

    named = values.get("names")
    given = [str(name) for name in named] if isinstance(named, list) else []
    if not given:
        return UNNAMED
    if not machines:
        return UNAPPROVED
    if not values.get("confirm"):
        return UNTYPED
    differs = destroy.confirm_refusal(values)
    if differs is not None:
        return differs
    approved = [one.name for one in machines]
    differs = confirm.names(",".join(approved), given)
    if differs:
        return printer.said(UNLISTED, {"approved": ",".join(approved), "given": ",".join(given), "differs": differs})
    return None


def _began(run: Any) -> float | None:
    """When the engine's run began, as its record says (None where it says nothing)."""
    record = run.job.read()
    began = record.get("started") if isinstance(record, dict) else None
    return float(began) if isinstance(began, (int, float)) and not isinstance(began, bool) else None


async def _guarded(ctx: Context, run: Any, work: Awaitable[int]) -> int:
    """work, the engine's run, awaited inside the job's shield, outlasting a stop's grace while the run's own shield is
    up, a stop of the job made the run's first Ctrl-C; an error the run did not handle said as its failed end, and
    raised."""
    import asyncio

    shielding = getattr(run, "shielding", None)
    with ctx.shielded(), ctx.outlasted(shielding if callable(shielding) else _unshielded):
        stop = asyncio.create_task(_stopped(ctx, run))
        try:
            return await work
        except Exception as error:
            why = UNHANDLED.format(error=one_line(f"{type(error).__name__}: {error}", None))
            ctx.emit("end", None, why, outcome="failed", exit=EXITS["failed"])
            raise
        finally:
            stop.cancel()


def _chosen(ctx: Context, host: str, read: Any) -> tuple[str, ...]:
    """The names a deploy chooses as asked_of chooses them, the default VM's from a --set word over the layer's
    (vm_default_name; review 676's L1): none for a template's or a configure's stage."""
    from claude_vm.control.job.main import Refused
    from claude_vm.engine import configure, deploy, template
    from claude_vm.fleet import overrides

    if read.stage in (template.STAGE, configure.STAGE, deploy.ALIASES) or read.names:
        return tuple(read.names)
    try:
        default = overrides.run_values(read.words, secrets=(), environ=os.environ).get("vm_default_name")
    except overrides.Refused:
        default = None
    if not isinstance(default, str) or not default:
        try:
            default = ctx.settings(host).get("vm_default_name")
        except Refused:
            return ()
    return (default,) if isinstance(default, str) and default else ()


def _listed(values: Mapping[str, object], home: Any, read: Any, chosen: Sequence[str], host: str) -> str | None:
    """Of the names a deploy chose, any machines.yml lists that were not typed (the default VM's, or every listed
    machine for a configure naming none), which a job reaches none of (LISTED: its lock is taken by the name typed,
    card L44c), as home holds the text the service handed in place of the file (paths.Handed), after what a computer
    refuses of the typed (fleet.listed_refusal); then a VM to create whose name another host may hold (fleet.unasked):
    the sentence, or None. A home handed nothing is refused (UNLISTED)."""
    from claude_vm.control.job import opening
    from claude_vm.engine import configure, create, fleet, template

    if getattr(home, "handed", None) is None:
        return f"error: {opening.UNLISTED}"
    if read.stage == template.STAGE:
        return None
    typed = tuple(read.names)
    asked = typed or tuple(chosen)
    if not asked and read.stage != configure.STAGE:
        return None
    try:
        every = fleet.listed(home, asked)
    except fleet.Refused as error:
        return _error(error)
    refused = fleet.listed_refusal("deploy", values, every, proxmox=True) if typed else None
    if refused is not None:
        return refused
    if every and not typed:
        return _listed_said([each.name for each in every], read.stage)
    if values.get("check") is True or read.stage not in (None, create.STAGE):
        return None
    mine = {each.name.lower() for each in every}
    return fleet.unasked(home, host, [name for name in asked if name.lower() not in mine])


def _listed_said(found: Sequence[str], stage: str | None) -> str:
    from claude_vm.engine import configure

    one = len(found) == 1
    only = {"only": stage} if stage == configure.STAGE else {}
    line = printer.Line("deploy", {"names": list(found), **only}, host_flag="")
    return printer.said(LISTED, {"names": ", ".join(found), "be": "is" if one else "are", "line": line,
                                 "them": "it" if one else "them"})  # fmt: skip


def _listing(home: Any, stage: str | None) -> Callable[[tuple[str, ...]], tuple[str, ...]]:
    """asked_of's listing in a job: the machines machines.yml lists among chosen, the names typed, which the walk
    reaches as a computer's run does (card L44c); every one where none is chosen refused (LISTED), so the walk is handed
    none it holds no lock of; none for a template's stage, which reaches no machine."""
    from claude_vm.engine import deploy, fleet, template

    def listing(chosen: tuple[str, ...]) -> tuple[str, ...]:
        if stage == template.STAGE:
            return ()
        try:
            found = fleet.listed_names(home, chosen)
        except fleet.Refused as error:
            raise deploy.Unread(f"error: {error.sentence}") from None
        if found and not chosen:
            raise deploy.Unread(_listed_said(found, stage))
        return found

    return listing


def _opening() -> tuple[type[Exception], ...]:
    """What opening a host refuses with, which a run at a computer says as one sentence (engine/deploy.py's deploy)."""
    from claude_vm.engine import fleet
    from claude_vm.fleet import overrides, paths, sealed

    return (fleet.Refused, overrides.Refused, sealed.Refused, paths.Refused)


def _error(error: Exception) -> str:
    return f"error: {one_line(str(error), None).removeprefix('error: ')}"


def _unset(words: Sequence[str], agent: bool, verb: str) -> str | None:
    """The sentence that refuses a --set word of a setting the verb's allow-list (SETTABLE) does not hold, with why
    (REFUSED), or, for an agent's job, one that is not a setting of the switch-off list at the value that switches it
    off (schema/switches.py's, which the agents' server holds a call to); else None. An agent's deploy alone may give
    one only a VM it creates takes (switches.CREATES), which the engine holds to such a VM (engine/deploy.py)."""
    settable, refused = SETTABLE.get(verb, frozenset()), REFUSED.get(verb, {})
    for word in words:
        name = word.partition("=")[0].strip()
        if agent and verb == names.DEPLOY and name in switches.CREATES and switches.off(word):
            continue
        if name not in settable:
            return printer.said(UNSET, {"name": name, "why": refused.get(name, UNKNOWN_SET)})
        if agent and not switches.off(word):
            return printer.said(UNALLOWED, {"name": name, "listed": switches.LISTED})
    return None


def _refused(sentence: str) -> int:
    import sys

    print(sentence, file=sys.stderr)
    return EXITS["refused"]


def _ended(ctx: Context, status: int) -> str:
    """The run's end said as a run at a computer says it (runs/attached.py's), its exit status among its data: the
    job's outcome."""
    outcome = "succeeded" if status == 0 else "cancelled" if status == EXITS["cancelled"] else "failed"
    why = DONE if status == 0 else f"exit {status}"
    ctx.emit("end", None, why, outcome=outcome, exit=status)
    return outcome


async def _stopped(ctx: Context, run: Any) -> None:
    """A stop of the job made the run's first Ctrl-C (runs/attached.py's _Ladder.stop): cancelled and stopping set,
    which a workflow checks between its steps and a blocking call in a thread is handed."""
    from claude_vm.runs.whole import HOLD

    await ctx.stopping.wait()
    run.cancelled.set()
    stopping = getattr(run, "stopping", None)
    if stopping is not None:
        with HOLD:  # §16.8
            stopping.set()


def _unshielded() -> bool:
    return False


async def _held(host: Any, chosen: Sequence[str], approved: Sequence[str]) -> str | None:
    """The first VM of chosen the host's pools hold by now that no approval named, names taken as a run takes them (case
    and - and _ alike): its name; None for none."""
    import asyncio

    from claude_vm.engine import fleet

    found = await asyncio.to_thread(fleet.requested, host, change=False, addresses=False)
    holding, named = (
        {patterns.named_vm(name) for name in found.names},
        {patterns.named_vm(name) for name in approved},
    )
    return next((name for name in chosen if patterns.named_vm(name) in holding - named), None)


async def _halted(host: Any, chosen: Sequence[str]) -> str | None:
    """The first VM of chosen the host's pools do not hold running by now, its name exactly as a run takes it; None for
    none."""
    import asyncio

    from claude_vm.engine import fleet

    found = await asyncio.to_thread(fleet.requested, host, change=False, addresses=False)
    running = {target.name for target in found.targets if target.running}
    return next((name for name in chosen if name not in running), None)


def _unstarting(asked: Any) -> Any:
    """asked walked with no start, and no stopped VM it did not create started (create.Plan's kept_stopped): a run no
    person approved (§16.11)."""
    plan = dataclasses.replace(asked.plan, start=False, kept_stopped=True)
    return dataclasses.replace(asked, plan=plan, configuring=dataclasses.replace(asked.configuring, start=False))


@contextlib.contextmanager
def _closing(host: Any) -> Generator[None]:
    with host:
        yield


class _Lines(io.TextIOBase):
    """A stream whose every whole line is a drawn.SAID event of its stream's name."""

    def __init__(self, emit: Callable[..., object], stream: str) -> None:
        self.emit, self.stream, self.left = emit, stream, ""

    @override
    def writable(self) -> bool:
        return True

    @override
    def write(self, text: str) -> int:
        lines = (self.left + text).split("\n")
        self.left = lines.pop()
        for each in lines:
            self.emit(drawn.SAID, None, each, stream=self.stream)
        return len(text)

    def rest(self) -> None:
        if self.left:
            self.emit(drawn.SAID, None, self.left, stream=self.stream)
            self.left = ""


@contextlib.contextmanager
def _said(ctx: Context) -> Generator[Callable[[Any], None]]:
    """Standard output and error the job's events while the verb runs, each line said once; the run's own events
    forwarded (the listener given), one writer at a time."""
    lock = threading.Lock()

    def emit(kind: str, machine: str | None, text: str, **data: object) -> None:
        with lock:
            ctx.emit(kind, machine, text, **data)

    def forward(event: Any) -> None:
        emit(event.kind, event.machine, event.text, **dict(event.data))

    out, err = _Lines(emit, drawn.STREAMS[0]), _Lines(emit, drawn.STREAMS[1])
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            yield forward
    finally:
        out.rest()
        err.rest()
