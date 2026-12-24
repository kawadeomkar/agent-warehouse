"""The controller's install, as the controller's role applies it (§16.11): its packages, accounts and groups, the
folders it makes, the tree root reads the updater and the key files' check from, its files and every unit of
names.UNITS, each read from names.py and from the text the job's units and the upkeep write. plan is the whole of it,
the one value the role's lookup returns, of which the updater applies the units, the tree and the restarts after its
switch to a release."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from types import ModuleType
from typing import Any, Final

from claude_vm.control import names, upkeep
from claude_vm.control.bridge import forced
from claude_vm.control.job import units as job_units
from claude_vm.control.service.main import NAME, RELEASE
from claude_vm.control.updater import updater

PACKAGES: Final = (
    "git",
    "libtss2-esys-3.0.2-0t64",
    "libtss2-mu-4.0.1-0t64",
    "libtss2-rc0t64",
    "needrestart",
    "nftables",
    "openssh-server",
    "polkitd",
    "python3",
    "unattended-upgrades",
)
SYSTEM_UNITS: Final = updater.SYSTEM_UNITS
PYTHON: Final = upkeep.PYTHON
SHELL: Final = "/bin/sh"
NOLOGIN: Final = "/usr/sbin/nologin"
HOME: Final = "/"
SSHD: Final = "/usr/sbin/sshd"
LIB_PATH: Final = updater.LIB_PATH
SSHD_RUN: Final = "/run/sshd"
RUN_FILESYSTEM: Final = "tmpfs"
FOLDER: Final = 0o755
FILE: Final = 0o644
PROGRAM: Final = 0o755
JOBS_MODE: Final = 0o2700
SOCKET: Final = 0o660
OWN_SOCKET: Final = 0o600
KEYS_MEMORY: Final = "1200M"
AGENT_WAIT: Final = "'i=0; until [ -S \"$$0\" ]; do i=$$((i+1)); [ $$i -lt 100 ] || exit 1; sleep 0.1; done'"
START_LIMIT: Final = (60, 5)
MAX_SESSIONS: Final = 10
ALIVE: Final = (15, 3)
UPDATER_CONNECTIONS: Final = 8
UPDATER_RUNTIME: Final = "3h"
KICK_AFTER_BOOT: Final = "1min"
SANDBOX: Final = (
    "NoNewPrivileges=yes",
    "ProtectSystem=strict",
    "ProtectHome=yes",
    "PrivateTmp=yes",
    "PrivateDevices=yes",
    "ProtectKernelTunables=yes",
    "ProtectKernelModules=yes",
    "ProtectKernelLogs=yes",
    "ProtectControlGroups=yes",
    "ProtectClock=yes",
    "ProtectHostname=yes",
    "RestrictSUIDSGID=yes",
    "RestrictRealtime=yes",
    "LockPersonality=yes",
    "SystemCallArchitectures=native",
)


class Refused(ValueError):
    """A release, a name or an interface the install cannot take, said in one sentence."""


def _module(module: ModuleType) -> str:
    return f"{module.__name__.replace('.', '/')}.py"


TREE_FILES: Final = (
    *updater.CHECK_IMPORTS,
    str(updater.CHECK_IN_TREE),
    _module(updater),
    _module(forced),
)
UPDATER: Final = f"{names.TREE}/{_module(updater)}"
FORCED: Final = f"{names.TREE}/{_module(forced)}"


def tree_folders() -> tuple[str, ...]:
    """Each folder of the tree, from names.TREE down, each before the folders it holds."""
    found = {names.TREE}
    for relative in TREE_FILES:
        parts = relative.split("/")[:-1]
        found |= {"/".join((names.TREE, *parts[: depth + 1])) for depth in range(len(parts))}
    return tuple(sorted(found, key=lambda path: (path.count("/"), path)))


def release_folder(release: str) -> str:
    """The folder of release under names.RELEASES; Refused where release is not of a release folder's form."""
    if not RELEASE.fullmatch(release):
        raise Refused("A release is 1 to 64 letters, digits, dots, pluses or dashes, a letter or digit first.")
    return f"{names.RELEASES}/{release}"


def python(release: str) -> str:
    """The interpreter of release's own environment."""
    return f"{release_folder(release)}/{updater.ENVIRONMENT}/bin/python"


def groups() -> tuple[str, ...]:
    """Every group the role makes: each account's own, then the sockets' (names.GROUPS)."""
    return (*names.ACCOUNTS, *names.GROUPS)


def accounts() -> tuple[dict[str, Any], ...]:
    """The five accounts, each a system account in its own group, home / (no account can write it), the bridge's shell
    sh (sshd runs its forced command through it) and every other nologin, with the groups names.GROUPS and
    names.OWN_GROUPS put it in."""
    member: dict[str, list[str]] = {account: [] for account in names.ACCOUNTS}
    for group, members in (*names.GROUPS.items(), *names.OWN_GROUPS.items()):
        for account in members:
            member[account].append(group)
    return tuple(
        {
            "name": account,
            "group": account,
            "groups": sorted(member[account]),
            "shell": SHELL if account == names.BRIDGE else NOLOGIN,
            "home": HOME,
        }
        for account in names.ACCOUNTS
    )


def _folder(path: str, owner: str = names.ROOT, group: str = names.ROOT, mode: int = FOLDER) -> dict[str, str]:
    return {"path": path, "owner": owner, "group": group, "mode": f"{mode:04o}"}


def folders() -> tuple[dict[str, str], ...]:
    """Every folder the role makes, each after its parent: root's alone but the jobs' folder, the service's and the
    jobs' group's at JOBS_MODE (L13's starter refuses any other); and sshd's run folder, which sshd -t needs."""
    made = [
        _folder(names.INSTALL),
        _folder(names.RELEASES),
        _folder(names.PYTHONS),
        _folder(names.PROGRAMS),
        *(_folder(path) for path in tree_folders()),
        _folder(names.CONFIG),
        _folder(names.KEYS_DROP_INS),
        _folder(names.STATE),
        _folder(names.JOBS_STATE, names.SERVICE, names.JOB, JOBS_MODE),
        _folder(names.CACHE),
        _folder(names.UV_CACHE),
        _folder(SSHD_RUN),
    ]
    return tuple(made)


def tree(release: str) -> tuple[dict[str, str], ...]:
    """Each file of the tree, copied from release's lib/: root's, 0644."""
    lib = f"{release_folder(release)}/lib"
    return tuple(
        {"src": f"{lib}/{relative}", "path": f"{names.TREE}/{relative}", "mode": f"{FILE:04o}"}
        for relative in TREE_FILES
    )


def drop_in(listen: Sequence[str] = (), own: bool = False) -> str:
    """sshd's drop-in: no password, keepalives, a ListenAddress for each of listen; the bridge's and the jump's
    accounts each reading the key file the updater writes for it, with no AuthorizedKeysCommand; the bridge forwarding
    nothing and the jump nothing but local TCP and no session; Match all closing the blocks. Where own (control --on),
    no line outside the two accounts' blocks: the password and keepalive lines within them (card L20g)."""
    sshd = ["PasswordAuthentication no", "KbdInteractiveAuthentication no"]
    sshd += [f"ClientAliveInterval {ALIVE[0]}", f"ClientAliveCountMax {ALIVE[1]}"]
    head = [f"ListenAddress {address}" for address in listen] + ([] if own else sshd)
    bridge = [
        f"AuthorizedKeysFile {names.AUTHORIZED_KEYS}",
        "AuthenticationMethods publickey",
        "DisableForwarding yes",
        "PermitTTY no",
        "PermitUserRC no",
        "ExposeAuthInfo yes",
        f"MaxSessions {MAX_SESSIONS}",
    ]
    jump = [
        f"AuthorizedKeysFile {names.JUMP_AUTHORIZED_KEYS}",
        "AuthenticationMethods publickey",
        "AllowTcpForwarding local",
        "AllowStreamLocalForwarding no",
        "AllowAgentForwarding no",
        "X11Forwarding no",
        "PermitTTY no",
        "PermitUserRC no",
        "MaxSessions 0",
    ]
    if own:
        bridge, jump = [*sshd, *bridge], [*sshd, *jump]
    blocks = [f"Match User {names.BRIDGE}", *(f"    {line}" for line in bridge)]
    blocks += [f"Match User {names.JUMP}", *(f"    {line}" for line in jump), "Match all"]
    return "".join(f"{line}\n" for line in (*head, *blocks))


def bridge_command() -> str:
    """names.BRIDGE_COMMAND's text: the forced program of the tree run by the distribution's python3 -I -S."""
    return f'#!{SHELL}\nexec {PYTHON} -I -S {FORCED} "$@"\n'


def polkit() -> str:
    """names.POLKIT's rule: the service's account may stop an instance of the job's template, and nothing else."""
    return (
        "polkit.addRule(function (action, subject) {\n"
        f'    if (action.id !== "org.freedesktop.systemd1.manage-units" || subject.user !== "{names.SERVICE}") {{\n'
        "        return polkit.Result.NOT_HANDLED;\n"
        "    }\n"
        '    var unit = String(action.lookup("unit") || "");\n'
        '    var at = unit.indexOf("@");\n'
        '    var template = at < 1 ? "" : unit.slice(0, at + 1) + unit.slice(unit.lastIndexOf("."));\n'
        '    var instance = at < 1 ? "" : unit.slice(at + 1, unit.lastIndexOf("."));\n'
        f'    if (template === "{names.JOB_UNIT}" && /^[A-Za-z0-9_-]+$/.test(instance)\n'
        '        && action.lookup("verb") === "stop") {\n'
        "        return polkit.Result.YES;\n"
        "    }\n"
        "    return polkit.Result.NOT_HANDLED;\n"
        "});\n"
    )


def arp(bridge: str) -> tuple[str, str]:
    """The key, in sysctl's slash form that keeps a VLAN interface's dot, and the value of the agents' bridge's ARP
    setting: no answer for an address of another interface (an inet table cannot filter ARP)."""
    return f"net/ipv4/conf/{bridge}/arp_ignore", "1"


def sysctl(bridge: str) -> str:
    """names.SYSCTL's text: the agents' bridge's ARP setting."""
    key, value = arp(bridge)
    return f"{key} = {value}\n"


def _file(path: str, content: str, mode: int = FILE, validate: str = "") -> dict[str, str]:
    return {"path": path, "content": content, "mode": f"{mode:04o}", "validate": validate}


def files(
    bridge: str, owner: str | None = None, listen: Sequence[str] = (), own: bool = False
) -> tuple[dict[str, str], ...]:
    """Every file the role writes, root's: sshd's drop-in, the bridge's command, the firewall's table, needrestart's
    line, unattended-upgrades', the bridge's ARP setting and polkit's rule; where own (control --on), own's drop-in and
    neither the table nor unattended-upgrades' (review 692's H3, M2). Refused for an interface the table cannot name."""
    try:
        table = None if own else upkeep.table(bridge, owner)
    except upkeep.Refused as refused:
        raise Refused(str(refused)) from None
    machine_wide = () if table is None else (
        _file(names.FIREWALL, table, validate=f"{upkeep.NFT} -c -f %s"),
        _file(names.UNATTENDED, upkeep.UNATTENDED),
    )  # fmt: skip
    return (
        _file(names.SSHD_DROP_IN, drop_in(listen, own), validate=f"{SSHD} -t -f %s"),
        _file(names.BRIDGE_COMMAND, bridge_command(), PROGRAM),
        *machine_wide,
        _file(names.NEEDRESTART, upkeep.needrestart()),
        _file(names.SYSCTL, sysctl(bridge)),
        _file(names.POLKIT, polkit()),
    )


def inputs(**given: Any) -> dict[str, str]:
    """names.INPUTS, root's: each of INPUTS given, every input of plan by its name but the release, systemd's version
    and the file system /run lies on, which the role and the updater each read on the machine, from which the updater
    makes the running and the next release's plans."""
    return _file(names.INPUTS, json.dumps({key: given[key] for key in INPUTS}) + "\n")


def _socket(description: str, path: str, service: tuple[str, str], group: str | None) -> str:
    owned = f"SocketGroup={group}\nSocketMode={SOCKET:04o}\n" if group else f"SocketMode={OWN_SOCKET:04o}\n"
    return (
        "[Unit]\n"
        f"Description=agent-warehouse: {description}\n\n"
        "[Socket]\n"
        f"ListenStream={names.in_unit(path)}\n"
        f"FileDescriptorName={service[0]}\n"
        f"Service={service[1]}\n"
        f"SocketUser={names.ROOT}\n"
        f"{owned}"
        "DirectoryMode=0755\n"
        "RemoveOnStop=yes\n\n"
        "[Install]\n"
        "WantedBy=sockets.target\n"
    )


def _limits() -> str:
    return f"StartLimitIntervalSec={START_LIMIT[0]}\nStartLimitBurst={START_LIMIT[1]}\n"


def _sandbox() -> str:
    return "".join(f"{line}\n" for line in SANDBOX)


def units(release: str, name: str, systemd: int) -> dict[str, str]:
    """Every unit of names.UNITS by name, for release and the control VM's full name name under systemd's version
    systemd: the service's two sockets and the service; the kick, its timer and its one-shot unit; the job's (L13's);
    the key holder's two sockets, the key holder and OpenSSH's agent behind it; the updater's socket and template; the
    upkeep's (L16's)."""
    run = python(release)
    if not NAME.fullmatch(name):
        raise Refused("The control VM's full name is a host name of two labels or more.")
    made = {
        names.API_SOCKET_UNIT: _socket(
            "the API's socket", names.API_SOCKET, (names.API_SOCKET_UNIT, names.SERVICE_UNIT), names.API_CLIENTS
        ),
        names.PAGE_SOCKET_UNIT: _socket(
            "the page's socket, Tailscale Serve's",
            names.PAGE_SOCKET,
            (names.PAGE_SOCKET_UNIT, names.SERVICE_UNIT),
            None,
        ),
        names.SERVICE_UNIT: (
            "[Unit]\n"
            "Description=agent-warehouse: the service, its API, page and scheduler\n"
            f"{_limits()}\n"
            "[Service]\n"
            "Type=notify\n"
            "NotifyAccess=main\n"
            f"User={names.SERVICE}\n"
            f"Group={names.SERVICE}\n"
            f"ExecStart={run} -I -m claude_vm.control.service.main --name {name} --release {release}\n"
            f"Sockets={names.API_SOCKET_UNIT} {names.PAGE_SOCKET_UNIT}\n"
            f"StateDirectory={names.SERVICE_STATE_DIRECTORY}\n"
            "StateDirectoryMode=0700\n"
            f"ReadWritePaths={names.in_unit(names.JOBS_STATE)}\n"
            f"ImportCredential={names.PUSH_CREDENTIAL_NAME}\n"
            "Restart=on-failure\n"
            "RestartSec=1\n" + _sandbox()
        ),
        names.KICK_TIMER: (
            "[Unit]\n"
            "Description=agent-warehouse: the kick of the service after a boot and hourly\n\n"
            "[Timer]\n"
            f"OnBootSec={KICK_AFTER_BOOT}\n"
            "OnCalendar=hourly\n"
            "Persistent=true\n\n"
            "[Install]\n"
            "WantedBy=timers.target\n"
        ),
        names.KICK_UNIT: (
            "[Unit]\n"
            "Description=agent-warehouse: the service's sockets started again and its scheduler kicked\n\n"
            "[Service]\n"
            "Type=oneshot\n"
            f"ExecStartPre=-/usr/bin/systemctl reset-failed {names.SERVICE_UNIT} {names.API_SOCKET_UNIT} "
            f"{names.PAGE_SOCKET_UNIT}\n"
            f"ExecStartPre=/usr/bin/systemctl start {names.API_SOCKET_UNIT} {names.PAGE_SOCKET_UNIT}\n"
            f"ExecStart={run} -I -m claude_vm.control.service.kick\n"
        ),
        **job_units.units(run, systemd >= job_units.PRIVATE_PIDS_FROM),
        names.JOBS_SLICE: (
            f"[Unit]\nDescription=agent-warehouse: the jobs\n\n[Slice]\nMemoryMax={job_units.SLICE_MEMORY_MIB}M\n"
        ),
        names.KEYS_SOCKET_UNIT: _socket(
            "the key holder's socket", names.KEYS_SOCKET, (names.KEYS_SOCKET_UNIT, names.KEYS_UNIT), names.KEY_CLIENTS
        ),
        names.AGENT_SOCKET_UNIT: _socket(
            "the key holder's relay to the agent",
            names.AGENT_SOCKET,
            (names.AGENT_SOCKET_UNIT, names.KEYS_UNIT),
            names.JOB,
        ),
        names.KEYS_UNIT: (
            "[Unit]\n"
            "Description=agent-warehouse: the key holder\n"
            f"Wants={names.SSH_AGENT_UNIT}\n"
            f"After={names.SSH_AGENT_UNIT}\n"
            f"PartOf={names.SSH_AGENT_UNIT}\n"
            f"{_limits()}\n"
            "[Service]\n"
            "Type=notify\n"
            "NotifyAccess=main\n"
            f"User={names.KEYS}\n"
            f"Group={names.KEYS}\n"
            f"ExecStart={run} -I -m claude_vm.control.keys.main\n"
            f"Sockets={names.KEYS_SOCKET_UNIT} {names.AGENT_SOCKET_UNIT}\n"
            f"StateDirectory={names.KEYS_STATE_DIRECTORY}\n"
            "StateDirectoryMode=0700\n"
            "FileDescriptorStoreMax=1\n"
            "Restart=on-failure\n"
            "RestartSec=1\n"
            f"MemoryMax={KEYS_MEMORY}\n"
            "ProtectProc=invisible\n" + _sandbox()
        ),
        names.SSH_AGENT_UNIT: (
            "[Unit]\n"
            "Description=agent-warehouse: OpenSSH's agent behind the key holder's relay\n\n"
            "[Service]\n"
            f"User={names.KEYS}\n"
            f"Group={names.KEYS}\n"
            f"RuntimeDirectory={names.SSH_AGENT_RUNTIME}\n"
            "RuntimeDirectoryMode=0700\n"
            f"ExecStart=/usr/bin/ssh-agent -D -a {names.in_unit(names.SSH_AGENT_SOCKET)}\n"
            f"ExecStartPost={SHELL} -c {AGENT_WAIT} {names.in_unit(names.SSH_AGENT_SOCKET)}\n"
            "Restart=on-failure\n" + _sandbox()
        ),
        names.UPDATER_SOCKET_UNIT: (
            "[Unit]\n"
            "Description=agent-warehouse: the updater's socket, one request a connection\n\n"
            "[Socket]\n"
            f"ListenStream={names.in_unit(names.UPDATER_SOCKET)}\n"
            "Accept=yes\n"
            f"SocketUser={names.ROOT}\n"
            f"SocketGroup={names.SERVICE}\n"
            f"SocketMode={SOCKET:04o}\n"
            "DirectoryMode=0755\n"
            f"MaxConnections={UPDATER_CONNECTIONS}\n"
            "RemoveOnStop=yes\n\n"
            "[Install]\n"
            "WantedBy=sockets.target\n"
        ),
        names.UPDATER_UNIT: (
            "[Unit]\n"
            "Description=agent-warehouse: the updater, one request\n"
            "CollectMode=inactive-or-failed\n\n"
            "[Service]\n"
            f"ExecStart={PYTHON} -I -S {UPDATER}\n"
            "StandardInput=socket\n"
            "StandardOutput=socket\n"
            "StandardError=journal\n"
            "Environment=UV_PYTHON_INSTALL_BIN=0\n"
            f"RuntimeMaxSec={UPDATER_RUNTIME}\n"
        ),
        **upkeep.units(UPDATER),
    }
    return {unit: made[unit] for unit in names.UNITS}


STARTED: Final = (
    names.FIREWALL_UNIT,
    names.API_SOCKET_UNIT,
    names.PAGE_SOCKET_UNIT,
    names.JOB_SOCKET_UNIT,
    names.KEYS_SOCKET_UNIT,
    names.AGENT_SOCKET_UNIT,
    names.UPDATER_SOCKET_UNIT,
    names.KICK_TIMER,
    names.PATCH_TIMER,
)
RESTARTED: Final = (names.SSH_AGENT_UNIT, names.SERVICE_UNIT, names.KEYS_UNIT)
INPUTS: Final = ("name", "agents", "owner", "listen", "distribution", "codename", "machine", "own")
REPOSITORY_PACKAGES: Final = ("python3-debian",)
PUSH_KEY: Final = "claude_vm.control.service.push"
MACHINE_WIDE: Final = ("nftables", "unattended-upgrades")
SOURCES: Final = "/etc/apt/sources.list.d"
KEYS: Final = {
    "tailscale.asc": "53c6f7dfbd774839d9f37e6c5022ba952108aba9a0e556a56f292a9eb605d7cf",
    "github-cli.asc": "646d8f1c22253108b85a6d4e9f7e4294fd77985079e990a933846ae96cd866b9",
}


def deb_arch(machine: str) -> str:
    """Debian's name for the architecture machine names, as the apt repositories list it."""
    return "arm64" if machine == "aarch64" else "amd64"


def repositories(distribution: str, codename: str, machine: str = "x86_64") -> list[dict[str, str]]:
    """The apt repositories of Tailscale's and GitHub's CLI for distribution's release codename on machine, each with
    its component, its architecture, and the name and SHA-256 of the role's vendored key file."""
    found = [
        {"name": "tailscale", "uris": f"https://pkgs.tailscale.com/stable/{distribution.lower()}", "suites": codename},
        {"name": "github-cli", "uris": "https://cli.github.com/packages", "suites": "stable"},
    ]
    return [
        {**each, "components": "main", "architectures": deb_arch(machine), "key": key, "sha256": KEYS[key]}
        | {"file": f"{SOURCES}/{each['name']}.sources", "held": "^[^#]*" + each["uris"].replace(".", "[.]")}
        for each, key in zip(found, KEYS, strict=True)
    ]


def plan(
    release: str,
    name: str,
    agents: str,
    owner: str | None = None,
    listen: Sequence[str] = (),
    systemd: int = 0,
    distribution: str = "ubuntu",
    codename: str = "noble",
    run: str = RUN_FILESYSTEM,
    machine: str = "x86_64",
    own: bool = False,
) -> Mapping[str, Any]:
    """The whole install for release on the control VM named name, its agents' bridge agents and the owner's interface
    owner, sshd listening on listen, under systemd's version systemd, on distribution's release codename and machine's
    architecture, on a machine of the person's own where own (control --on): what the role applies, as plain data.
    Refused where /run is on run, a file system but a tmpfs."""
    if run != RUN_FILESYSTEM:
        raise Refused(
            f"/run on this machine lies on {run}, not a {RUN_FILESYSTEM}: a job's "
            f"short-lived files live in its unit's runtime directory under /run, and would reach a disk. Mount /run as "
            f"a {RUN_FILESYSTEM}, as systemd does by default, then install again."
        )
    key, value = arp(agents)
    given = {"name": name, "agents": agents, "owner": owner or None, "listen": list(listen)}
    given |= {"distribution": distribution, "codename": codename, "machine": machine, "own": own}
    firewall = {"path": names.FIREWALL, "unit": names.FIREWALL_UNIT, "family": "inet", "table": names.TABLE}
    return {
        "repository_packages": list(REPOSITORY_PACKAGES),
        "repositories": repositories(distribution, codename, machine),
        "packages": [*(each for each in PACKAGES if not (own and each in MACHINE_WIDE)), "tailscale", "gh"],
        "groups": list(groups()),
        "accounts": [dict(each) for each in accounts()],
        "folders": list(folders()),
        "tree": list(tree(release)),
        "lib": {"python": python(release), "name": LIB_PATH, "content": f"{release_folder(release)}/lib\n"},
        "signers": {"src": f"{release_folder(release)}/{names.SIGNERS_NAME}", "path": names.SIGNERS},
        "push": {"path": names.PUSH_CREDENTIAL, "argv": [python(release), "-I", "-m", PUSH_KEY]},
        "files": [*files(agents, owner or None, listen, own), inputs(**given)],
        "units": [
            {"name": unit, "path": f"{SYSTEM_UNITS}/{unit}", "content": text}
            for unit, text in units(release, name, systemd).items()
            if not (own and unit == names.FIREWALL_UNIT)
        ],
        "started": [unit for unit in STARTED if not (own and unit == names.FIREWALL_UNIT)],
        "restarted": list(RESTARTED),
        "key_files": {names.BRIDGE: names.AUTHORIZED_KEYS, names.JUMP: names.JUMP_AUTHORIZED_KEYS},
        "admin": names.ROOT,
        "drop_in": names.SSHD_DROP_IN,
        "firewall": None if own else firewall,
        "sysctl": {"path": names.SYSCTL, "key": key, "value": value},
        "current": names.CURRENT,
        "release": release_folder(release),
    }
