"""Every name the add-on gives a controller, spelled here once: its accounts and groups, its units, its sockets, its
directories and files, the roles a peer can have, and the job kind that renews GitHub's login (§16.11).

Constants alone, of the standard library alone, so that the bridge's programs and the updater read them with no package
of the release installed."""

from __future__ import annotations

import enum
from types import MappingProxyType
from typing import Final

PREFIX: Final = "aw-"

WEB: Final = "aw-web"
ENGINE: Final = "aw-engine"
KEYS: Final = "aw-keys"
READER: Final = "aw-reader"
BRIDGE: Final = "aw-bridge"
JUMP: Final = "aw-jump"
LOOKUP: Final = "aw-lookup"
ROOT: Final = "root"
ACCOUNTS: Final = (WEB, ENGINE, KEYS, READER, BRIDGE, JUMP, LOOKUP)

API_CLIENTS: Final = "aw-api"
KEY_CLIENTS: Final = "aw-keyclients"
GROUPS: Final = MappingProxyType(
    {
        API_CLIENTS: (WEB, BRIDGE, LOOKUP, READER),
        KEY_CLIENTS: (WEB, BRIDGE, ENGINE, READER),
    }
)


class Role(enum.StrEnum):
    """What a peer is to the socket it connects to, told by its account (ROLE_ACCOUNTS)."""

    WEB = "web"
    BROKER = "broker"
    BRIDGE = "bridge"
    LOOKUP = "lookup"
    READER = "reader"
    UPDATER = "updater"
    ROOT = "root"


ROLE_ACCOUNTS: Final = MappingProxyType(
    {
        Role.WEB: WEB,
        Role.BROKER: ENGINE,
        Role.BRIDGE: BRIDGE,
        Role.LOOKUP: LOOKUP,
        Role.READER: READER,
        Role.UPDATER: ROOT,
        Role.ROOT: ROOT,
    }
)

BROKER_SOCKET_UNIT: Final = "aw-broker.socket"
BROKER_UNIT: Final = "aw-broker.service"
KICK_TIMER: Final = "aw-kick.timer"
KICK_UNIT: Final = "aw-kick.service"
JOB_SOCKET_UNIT: Final = "aw-job.socket"
JOB_UNIT: Final = "aw-job@.service"
JOBS_SLICE: Final = "aw-jobs.slice"
KEYS_SOCKET_UNIT: Final = "aw-keys.socket"
AGENT_SOCKET_UNIT: Final = "aw-keys-agent.socket"
KEYS_UNIT: Final = "aw-keys.service"
SSH_AGENT_UNIT: Final = "aw-ssh-agent.service"
READER_UNIT: Final = "aw-reader.service"
WEB_SOCKET_UNIT: Final = "aw-web.socket"
WEB_UNIT: Final = "aw-web.service"
UPDATER_SOCKET_UNIT: Final = "aw-updater.socket"
UPDATER_UNIT: Final = "aw-updater@.service"
NOTIFIER_SOCKET_UNIT: Final = "aw-notify.socket"
NOTIFIER_UNIT: Final = "aw-notify@.service"
PATCH_TIMER: Final = "aw-python-patch.timer"
PATCH_UNIT: Final = "aw-python-patch.service"
UNITS: Final = (
    BROKER_SOCKET_UNIT,
    BROKER_UNIT,
    KICK_TIMER,
    KICK_UNIT,
    JOB_SOCKET_UNIT,
    JOB_UNIT,
    JOBS_SLICE,
    KEYS_SOCKET_UNIT,
    AGENT_SOCKET_UNIT,
    KEYS_UNIT,
    SSH_AGENT_UNIT,
    READER_UNIT,
    WEB_SOCKET_UNIT,
    WEB_UNIT,
    UPDATER_SOCKET_UNIT,
    UPDATER_UNIT,
    NOTIFIER_SOCKET_UNIT,
    NOTIFIER_UNIT,
    PATCH_TIMER,
    PATCH_UNIT,
)

RUN: Final = "/run/agent-warehouse"
JOBS_RUN: Final = f"{RUN}/jobs"
READER_RUN: Final = f"{RUN}/reader"
SSH_AGENT_RUN: Final = f"{RUN}/ssh-agent"
STATE: Final = "/var/lib/agent-warehouse"
BROKER_STATE: Final = f"{STATE}/broker"
JOBS_STATE: Final = f"{STATE}/jobs"
KEYS_STATE: Final = f"{STATE}/keys"
READER_STATE: Final = f"{STATE}/reader"
CACHE: Final = "/var/cache/agent-warehouse"
UV_CACHE: Final = f"{CACHE}/uv"
INSTALL: Final = "/opt/agent-warehouse"
RELEASES: Final = f"{INSTALL}/releases"
CURRENT: Final = f"{INSTALL}/current"
PYTHONS: Final = f"{INSTALL}/python"
PROGRAMS: Final = "/usr/lib/agent-warehouse"
CONFIG: Final = "/etc/agent-warehouse"
DIRECTORIES: Final = (
    RUN,
    JOBS_RUN,
    READER_RUN,
    SSH_AGENT_RUN,
    STATE,
    BROKER_STATE,
    JOBS_STATE,
    KEYS_STATE,
    READER_STATE,
    CACHE,
    UV_CACHE,
    INSTALL,
    RELEASES,
    PYTHONS,
    PROGRAMS,
    CONFIG,
)

API_SOCKET: Final = f"{RUN}/api.sock"
JOB_SOCKET: Final = f"{RUN}/job.sock"
KEYS_SOCKET: Final = f"{RUN}/keys.sock"
AGENT_SOCKET: Final = f"{RUN}/agent.sock"
PAGE_SOCKET: Final = f"{RUN}/page.sock"
UPDATER_SOCKET: Final = f"{RUN}/updater.sock"
NOTIFIER_SOCKET: Final = f"{RUN}/notify.sock"
SSH_AGENT_SOCKET: Final = f"{SSH_AGENT_RUN}/agent.sock"
JOURNAL_SOCKET: Final = "/run/systemd/journal/socket"
SOCKETS: Final = (
    API_SOCKET,
    JOB_SOCKET,
    KEYS_SOCKET,
    AGENT_SOCKET,
    PAGE_SOCKET,
    UPDATER_SOCKET,
    NOTIFIER_SOCKET,
    SSH_AGENT_SOCKET,
    JOURNAL_SOCKET,
)
SOCKET_UNITS: Final = MappingProxyType(
    {
        BROKER_SOCKET_UNIT: API_SOCKET,
        JOB_SOCKET_UNIT: JOB_SOCKET,
        KEYS_SOCKET_UNIT: KEYS_SOCKET,
        AGENT_SOCKET_UNIT: AGENT_SOCKET,
        WEB_SOCKET_UNIT: PAGE_SOCKET,
        UPDATER_SOCKET_UNIT: UPDATER_SOCKET,
        NOTIFIER_SOCKET_UNIT: NOTIFIER_SOCKET,
    }
)

KEYS_COMMAND: Final = f"{PROGRAMS}/authorized-keys"
BRIDGE_COMMAND: Final = f"{PROGRAMS}/bridge"
SIGNERS: Final = f"{CONFIG}/release_signers"
SSHD_DROP_IN: Final = "/etc/ssh/sshd_config.d/50-agent-warehouse.conf"
NEEDRESTART: Final = "/etc/needrestart/conf.d/50-agent-warehouse.conf"
FILES: Final = (CURRENT, KEYS_COMMAND, BRIDGE_COMMAND, SIGNERS, SSHD_DROP_IN, NEEDRESTART)

RENEW_GITHUB: Final = "credentials.renew"
