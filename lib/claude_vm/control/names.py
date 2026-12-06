"""Every name the add-on gives a controller, spelled here once: its accounts and groups, its units, its sockets, its
directories and files, the roles a peer can have, and the job kind that renews GitHub's login (§16.11). A directory a
unit makes is also in the form its RuntimeDirectory=, StateDirectory= or CacheDirectory= takes, a socket and a file by
its own name too, and in_unit says a path as a unit's line writes it. The standard library alone, so that the bridge's
programs and the updater read it with no package of the release installed."""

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

DIRECTORY: Final = "agent-warehouse"
JOBS_RUNTIME: Final = f"{DIRECTORY}/jobs"
READER_RUNTIME: Final = f"{DIRECTORY}/reader"
SSH_AGENT_RUNTIME: Final = f"{DIRECTORY}/ssh-agent"
BROKER_STATE_DIRECTORY: Final = f"{DIRECTORY}/broker"
JOBS_STATE_DIRECTORY: Final = f"{DIRECTORY}/jobs"
KEYS_STATE_DIRECTORY: Final = f"{DIRECTORY}/keys"
READER_STATE_DIRECTORY: Final = f"{DIRECTORY}/reader"
UV_CACHE_DIRECTORY: Final = f"{DIRECTORY}/uv"
RUNTIME_DIRECTORIES: Final = (JOBS_RUNTIME, READER_RUNTIME, SSH_AGENT_RUNTIME)
STATE_DIRECTORIES: Final = (
    BROKER_STATE_DIRECTORY,
    JOBS_STATE_DIRECTORY,
    KEYS_STATE_DIRECTORY,
    READER_STATE_DIRECTORY,
)
CACHE_DIRECTORIES: Final = (UV_CACHE_DIRECTORY,)

RUN: Final = f"/run/{DIRECTORY}"
JOBS_RUN: Final = f"/run/{JOBS_RUNTIME}"
READER_RUN: Final = f"/run/{READER_RUNTIME}"
SSH_AGENT_RUN: Final = f"/run/{SSH_AGENT_RUNTIME}"
STATE: Final = f"/var/lib/{DIRECTORY}"
BROKER_STATE: Final = f"/var/lib/{BROKER_STATE_DIRECTORY}"
JOBS_STATE: Final = f"/var/lib/{JOBS_STATE_DIRECTORY}"
KEYS_STATE: Final = f"/var/lib/{KEYS_STATE_DIRECTORY}"
READER_STATE: Final = f"/var/lib/{READER_STATE_DIRECTORY}"
CACHE: Final = f"/var/cache/{DIRECTORY}"
UV_CACHE: Final = f"/var/cache/{UV_CACHE_DIRECTORY}"
INSTALL: Final = f"/opt/{DIRECTORY}"
RELEASES: Final = f"{INSTALL}/releases"
PYTHONS: Final = f"{INSTALL}/python"
PROGRAMS: Final = f"/usr/lib/{DIRECTORY}"
CONFIG: Final = f"/etc/{DIRECTORY}"
UNIT_DIRECTORIES: Final = (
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
)
INSTALLED_DIRECTORIES: Final = (INSTALL, RELEASES, PYTHONS, PROGRAMS, CONFIG)
DIRECTORIES: Final = (*UNIT_DIRECTORIES, *INSTALLED_DIRECTORIES)

API_SOCKET_NAME: Final = "api.sock"
JOB_SOCKET_NAME: Final = "job.sock"
KEYS_SOCKET_NAME: Final = "keys.sock"
AGENT_SOCKET_NAME: Final = "agent.sock"
PAGE_SOCKET_NAME: Final = "page.sock"
UPDATER_SOCKET_NAME: Final = "updater.sock"
NOTIFIER_SOCKET_NAME: Final = "notify.sock"
API_SOCKET: Final = f"{RUN}/{API_SOCKET_NAME}"
JOB_SOCKET: Final = f"{RUN}/{JOB_SOCKET_NAME}"
KEYS_SOCKET: Final = f"{RUN}/{KEYS_SOCKET_NAME}"
AGENT_SOCKET: Final = f"{RUN}/{AGENT_SOCKET_NAME}"
PAGE_SOCKET: Final = f"{RUN}/{PAGE_SOCKET_NAME}"
UPDATER_SOCKET: Final = f"{RUN}/{UPDATER_SOCKET_NAME}"
NOTIFIER_SOCKET: Final = f"{RUN}/{NOTIFIER_SOCKET_NAME}"
SSH_AGENT_SOCKET: Final = f"{SSH_AGENT_RUN}/{AGENT_SOCKET_NAME}"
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

CURRENT_NAME: Final = "current"
KEYS_COMMAND_NAME: Final = "authorized-keys"
BRIDGE_COMMAND_NAME: Final = "bridge"
SIGNERS_NAME: Final = "release_signers"
DROP_IN_NAME: Final = f"50-{DIRECTORY}.conf"
CURRENT: Final = f"{INSTALL}/{CURRENT_NAME}"
KEYS_COMMAND: Final = f"{PROGRAMS}/{KEYS_COMMAND_NAME}"
BRIDGE_COMMAND: Final = f"{PROGRAMS}/{BRIDGE_COMMAND_NAME}"
SIGNERS: Final = f"{CONFIG}/{SIGNERS_NAME}"
SSHD_DROP_IN: Final = f"/etc/ssh/sshd_config.d/{DROP_IN_NAME}"
NEEDRESTART: Final = f"/etc/needrestart/conf.d/{DROP_IN_NAME}"
FILES: Final = (CURRENT, KEYS_COMMAND, BRIDGE_COMMAND, SIGNERS, SSHD_DROP_IN, NEEDRESTART)

SPECIFIERS: Final = MappingProxyType({"/run/": "%t/", "/var/lib/": "%S/", "/var/cache/": "%C/"})


def in_unit(path: str) -> str:
    """path as a system unit's line writes it: under /run, /var/lib or /var/cache by systemd's specifier for that
    directory (%t, %S, %C), any other path as it is."""
    for base, specifier in SPECIFIERS.items():
        if path.startswith(base):
            return specifier + path.removeprefix(base)
    return path


RENEW_GITHUB: Final = "credentials.renew"
