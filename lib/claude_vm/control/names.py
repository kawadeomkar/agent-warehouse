"""Every name the add-on gives a controller, spelled here once: its accounts and groups, its units, its sockets, its
directories and files, its firewall's table, needrestart's one line, the roles a peer can have, and the job kinds the
base's checks run as (§16.11). A directory a unit makes is also in the form its RuntimeDirectory=, StateDirectory= or
CacheDirectory= takes, a socket and a file by its own name too; in_unit says a path as a unit's line writes it, is_unit
whether a unit's name is of the add-on's form. The standard library alone, for the bridge's programs and the updater."""

from __future__ import annotations

import enum
import re
from types import MappingProxyType
from typing import Final

PREFIX: Final = "aw-"

SERVICE: Final = "aw-service"
JOB: Final = "aw-job"
KEYS: Final = "aw-keys"
BRIDGE: Final = "aw-bridge"
JUMP: Final = "aw-jump"
ROOT: Final = "root"
BOOTSTRAP: Final = "aw-bootstrap"
BOOTSTRAP_RULE: Final = "/etc/sudoers.d/90-aw-bootstrap"
CONTROL_VM: Final = "aw-control"
EXPORT: Final = "aw-fleet"
OUTSIDE: Final = (BOOTSTRAP, CONTROL_VM, EXPORT)
ACCOUNTS: Final = (SERVICE, JOB, KEYS, BRIDGE, JUMP)

API_CLIENTS: Final = "aw-api"
KEY_CLIENTS: Final = "aw-keyclients"
GROUPS: Final = MappingProxyType({API_CLIENTS: (JOB, BRIDGE), KEY_CLIENTS: (SERVICE, JOB, BRIDGE)})
# §16.11
OWN_GROUPS: Final = MappingProxyType({JOB: (SERVICE,)})


class Role(enum.StrEnum):
    """What a peer is to the socket it connects to, told by its account (ROLE_ACCOUNTS)."""

    SERVICE = "service"
    JOB = "job"
    KEYS = "keys"
    BRIDGE = "bridge"
    JUMP = "jump"
    ROOT = "root"


ROLE_ACCOUNTS: Final = MappingProxyType(
    {
        Role.SERVICE: SERVICE,
        Role.JOB: JOB,
        Role.KEYS: KEYS,
        Role.BRIDGE: BRIDGE,
        Role.JUMP: JUMP,
        Role.ROOT: ROOT,
    }
)

API_SOCKET_UNIT: Final = "aw-api.socket"
PAGE_SOCKET_UNIT: Final = "aw-page.socket"
SERVICE_UNIT: Final = "aw-service.service"
KICK_TIMER: Final = "aw-kick.timer"
KICK_UNIT: Final = "aw-kick.service"
JOB_SOCKET_UNIT: Final = "aw-job.socket"
JOB_UNIT: Final = "aw-job@.service"
JOBS_SLICE: Final = "aw-jobs.slice"
KEYS_SOCKET_UNIT: Final = "aw-keys.socket"
AGENT_SOCKET_UNIT: Final = "aw-keys-agent.socket"
KEYS_UNIT: Final = "aw-keys.service"
SSH_AGENT_UNIT: Final = "aw-ssh-agent.service"
UPDATER_SOCKET_UNIT: Final = "aw-updater.socket"
UPDATER_UNIT: Final = "aw-updater@.service"
PATCH_TIMER: Final = "aw-python-patch.timer"
PATCH_UNIT: Final = "aw-python-patch.service"
FIREWALL_UNIT: Final = "aw-firewall.service"
UNITS: Final = (
    API_SOCKET_UNIT,
    PAGE_SOCKET_UNIT,
    SERVICE_UNIT,
    KICK_TIMER,
    KICK_UNIT,
    JOB_SOCKET_UNIT,
    JOB_UNIT,
    JOBS_SLICE,
    KEYS_SOCKET_UNIT,
    AGENT_SOCKET_UNIT,
    KEYS_UNIT,
    SSH_AGENT_UNIT,
    UPDATER_SOCKET_UNIT,
    UPDATER_UNIT,
    PATCH_TIMER,
    PATCH_UNIT,
    FIREWALL_UNIT,
)

DIRECTORY: Final = "agent-warehouse"
JOBS_RUNTIME: Final = f"{DIRECTORY}/jobs"
SSH_AGENT_RUNTIME: Final = f"{DIRECTORY}/ssh-agent"
SERVICE_STATE_DIRECTORY: Final = f"{DIRECTORY}/service"
KEYS_STATE_DIRECTORY: Final = f"{DIRECTORY}/keys"
UV_CACHE_DIRECTORY: Final = f"{DIRECTORY}/uv"
RUNTIME_DIRECTORIES: Final = (JOBS_RUNTIME, SSH_AGENT_RUNTIME)
STATE_DIRECTORIES: Final = (SERVICE_STATE_DIRECTORY, KEYS_STATE_DIRECTORY)
CACHE_DIRECTORIES: Final = (UV_CACHE_DIRECTORY,)

RUN: Final = f"/run/{DIRECTORY}"
JOBS_RUN: Final = f"/run/{JOBS_RUNTIME}"
SSH_AGENT_RUN: Final = f"/run/{SSH_AGENT_RUNTIME}"
STATE: Final = f"/var/lib/{DIRECTORY}"
SERVICE_STATE: Final = f"/var/lib/{SERVICE_STATE_DIRECTORY}"
JOBS_STATE: Final = f"{STATE}/jobs"
KEYS_STATE: Final = f"/var/lib/{KEYS_STATE_DIRECTORY}"
CACHE: Final = f"/var/cache/{DIRECTORY}"
UV_CACHE: Final = f"/var/cache/{UV_CACHE_DIRECTORY}"
INSTALL: Final = f"/opt/{DIRECTORY}"
RELEASES: Final = f"{INSTALL}/releases"
PYTHONS: Final = f"{INSTALL}/python"
PROGRAMS: Final = f"/usr/lib/{DIRECTORY}"
TREE: Final = f"{PROGRAMS}/tree"
CONFIG: Final = f"/etc/{DIRECTORY}"
CREDSTORE: Final = "/etc/credstore.encrypted"
KEYS_DROP_INS: Final = f"/etc/systemd/system/{KEYS_UNIT}.d"
UNIT_DIRECTORIES: Final = (
    RUN,
    JOBS_RUN,
    SSH_AGENT_RUN,
    STATE,
    SERVICE_STATE,
    KEYS_STATE,
    CACHE,
    UV_CACHE,
)
INSTALLED_DIRECTORIES: Final = (INSTALL, RELEASES, PYTHONS, PROGRAMS, TREE, CONFIG, JOBS_STATE, KEYS_DROP_INS)
SYSTEMD_DIRECTORIES: Final = (CREDSTORE,)
DIRECTORIES: Final = (*UNIT_DIRECTORIES, *INSTALLED_DIRECTORIES, *SYSTEMD_DIRECTORIES)

API_SOCKET_NAME: Final = "api.sock"
PAGE_SOCKET_NAME: Final = "page.sock"
JOB_SOCKET_NAME: Final = "job.sock"
KEYS_SOCKET_NAME: Final = "keys.sock"
AGENT_SOCKET_NAME: Final = "agent.sock"
UPDATER_SOCKET_NAME: Final = "updater.sock"
API_SOCKET: Final = f"{RUN}/{API_SOCKET_NAME}"
PAGE_SOCKET: Final = f"{RUN}/{PAGE_SOCKET_NAME}"
JOB_SOCKET: Final = f"{RUN}/{JOB_SOCKET_NAME}"
KEYS_SOCKET: Final = f"{RUN}/{KEYS_SOCKET_NAME}"
AGENT_SOCKET: Final = f"{RUN}/{AGENT_SOCKET_NAME}"
UPDATER_SOCKET: Final = f"{RUN}/{UPDATER_SOCKET_NAME}"
SSH_AGENT_SOCKET: Final = f"{SSH_AGENT_RUN}/{AGENT_SOCKET_NAME}"
JOURNAL_SOCKET: Final = "/run/systemd/journal/socket"
SOCKETS: Final = (
    API_SOCKET,
    PAGE_SOCKET,
    JOB_SOCKET,
    KEYS_SOCKET,
    AGENT_SOCKET,
    UPDATER_SOCKET,
    SSH_AGENT_SOCKET,
    JOURNAL_SOCKET,
)
SOCKET_UNITS: Final = MappingProxyType(
    {
        API_SOCKET_UNIT: API_SOCKET,
        PAGE_SOCKET_UNIT: PAGE_SOCKET,
        JOB_SOCKET_UNIT: JOB_SOCKET,
        KEYS_SOCKET_UNIT: KEYS_SOCKET,
        AGENT_SOCKET_UNIT: AGENT_SOCKET,
        UPDATER_SOCKET_UNIT: UPDATER_SOCKET,
    }
)

CURRENT_NAME: Final = "current"
BRIDGE_COMMAND_NAME: Final = "bridge"
SIGNERS_NAME: Final = "release_signers"
INPUTS_NAME: Final = "install.json"
HANDED_NAME: Final = "handed.json"
AUTHORIZED_KEYS_NAME: Final = "authorized_keys"
JUMP_AUTHORIZED_KEYS_NAME: Final = "jump_authorized_keys"
DROP_IN_NAME: Final = f"50-{DIRECTORY}.conf"
FIREWALL_NAME: Final = "firewall.nft"
UNATTENDED_NAME: Final = f"52{DIRECTORY}"
POLKIT_NAME: Final = f"50-{DIRECTORY}.rules"
SLOT_CREDENTIAL_NAME: Final = f"{DIRECTORY}-slot"
SLOT_KEY_NAME: Final = "slot-key"
PUSH_CREDENTIAL_NAME: Final = f"{DIRECTORY}-push"
CURRENT: Final = f"{INSTALL}/{CURRENT_NAME}"
BRIDGE_COMMAND: Final = f"{PROGRAMS}/{BRIDGE_COMMAND_NAME}"
SIGNERS: Final = f"{CONFIG}/{SIGNERS_NAME}"
INPUTS: Final = f"{CONFIG}/{INPUTS_NAME}"
HANDED: Final = f"{CONFIG}/{HANDED_NAME}"
AUTHORIZED_KEYS: Final = f"{CONFIG}/{AUTHORIZED_KEYS_NAME}"
JUMP_AUTHORIZED_KEYS: Final = f"{CONFIG}/{JUMP_AUTHORIZED_KEYS_NAME}"
SSHD_DROP_IN: Final = f"/etc/ssh/sshd_config.d/{DROP_IN_NAME}"
SLOT_CREDENTIAL: Final = f"{CREDSTORE}/{SLOT_CREDENTIAL_NAME}"
SLOT_KEY: Final = f"{CONFIG}/{SLOT_KEY_NAME}"
PUSH_CREDENTIAL: Final = f"{CREDSTORE}/{PUSH_CREDENTIAL_NAME}"
SLOT_DROP_IN: Final = f"{KEYS_DROP_INS}/{DROP_IN_NAME}"
NEEDRESTART: Final = f"/etc/needrestart/conf.d/{DROP_IN_NAME}"
FIREWALL: Final = f"{CONFIG}/{FIREWALL_NAME}"
UNATTENDED: Final = f"/etc/apt/apt.conf.d/{UNATTENDED_NAME}"
SYSCTL: Final = f"/etc/sysctl.d/{DROP_IN_NAME}"
POLKIT: Final = f"/etc/polkit-1/rules.d/{POLKIT_NAME}"
FILES: Final = (
    CURRENT,
    BRIDGE_COMMAND,
    SIGNERS,
    INPUTS,
    HANDED,
    AUTHORIZED_KEYS,
    JUMP_AUTHORIZED_KEYS,
    SSHD_DROP_IN,
    NEEDRESTART,
    FIREWALL,
    UNATTENDED,
    SYSCTL,
    POLKIT,
    SLOT_CREDENTIAL,
    SLOT_KEY,
    SLOT_DROP_IN,
    PUSH_CREDENTIAL,
)

TABLE: Final = "agent_warehouse"
NEEDRESTART_OVERRIDE: Final = f"$nrconf{{override_rc}}{{qr(^{PREFIX})}} = 0;"

SPECIFIERS: Final = MappingProxyType({"/run/": "%t/", "/var/lib/": "%S/", "/var/cache/": "%C/"})
UNIT_FORM: Final = re.compile(rf"{re.escape(PREFIX)}[a-z0-9]+(-[a-z0-9]+)*@?\.(service|socket|timer|slice)\Z")


def is_unit(name: str) -> bool:
    """Whether name is a unit's of the add-on's form, its own or a later release's: PREFIX, words of letters and
    digits joined by dashes, an @ for a template, and a service's, socket's, timer's or slice's type."""
    return UNIT_FORM.match(name) is not None


def in_unit(path: str) -> str:
    """path as a system unit's line writes it: under /run, /var/lib or /var/cache by systemd's specifier for that
    directory (%t, %S, %C), any other path as it is."""
    for base, specifier in SPECIFIERS.items():
        if path.startswith(base):
            return specifier + path.removeprefix(base)
    return path


RENEW_GITHUB: Final = "credentials.renew"
MINT_GITHUB: Final = "credentials.mint"
MAKE_GITHUB_APP: Final = "credentials.app"
COMPLETE_GITHUB_APP: Final = "credentials.app.complete"
READ_STATUS: Final = "status.read"
CHECK_API_KEY: Final = "apikey.check"
DEPLOY: Final = "deploy"
DESTROY: Final = "destroy"
START_SIGNIN: Final = "signin.start"
COMPLETE_SIGNIN: Final = "signin.complete"
CANCEL_SIGNIN: Final = "signin.cancel"
READ_SIGNIN: Final = "signin.read"
NOT_WAITING_SIGNIN: Final = "signin.not_waiting"
SIGNIN_WORDS: Final = (READ_SIGNIN, NOT_WAITING_SIGNIN)
BUILD_IMAGES: Final = "image.build"
COLLECT_IMAGES: Final = "image.collect"
READ_POOLS: Final = "pool.read"  # §16.11
EXPORT_BACKUP: Final = "backup.export"
RETIRE_KEYED: Final = "retire.keyed"  # §16.11
RETIRE_HANDED: Final = "retire.handed"  # §16.11
TAKE_MACHINE: Final = "machine.take"
SCAN_MACHINE: Final = "machine.scan"
PROVE_MACHINE: Final = "machine.prove"
START_TAILSCALE: Final = "tailscale.start"
CHECK_TAILSCALE: Final = "tailscale.check"
LIST_GITHUB: Final = "github.repos"
JOB_KINDS: Final = (
    RENEW_GITHUB,
    MINT_GITHUB,
    MAKE_GITHUB_APP,
    COMPLETE_GITHUB_APP,
    READ_STATUS,
    CHECK_API_KEY,
    START_SIGNIN,
    COMPLETE_SIGNIN,
    CANCEL_SIGNIN,
    BUILD_IMAGES,
    COLLECT_IMAGES,
    READ_POOLS,
    EXPORT_BACKUP,
    RETIRE_HANDED,
    RETIRE_KEYED,
    DEPLOY,
    DESTROY,
    TAKE_MACHINE,
    SCAN_MACHINE,
    PROVE_MACHINE,
    START_TAILSCALE,
    CHECK_TAILSCALE,
    LIST_GITHUB,
)
