"""A job's two units, the text the controller's role writes for names.JOB_SOCKET_UNIT and names.JOB_UNIT, and the
bounds the job, the program after its stop and the service's starter share (§16.11)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from claude_vm import checks, route
from claude_vm.control import names

MAIN: Final = "claude_vm.control.job.main"
EXIT: Final = "claude_vm.control.job.exit"
CONNECTIONS: Final = 32
START: Final = 20
GRACE: Final = 30
STOP: Final = 45
WATCHDOG: Final = 60
RUNTIME: Final = "2h"
SLICE_MEMORY_MIB: Final = 3072  # §16.11
SHELL: Final = "/bin/sh"  # §16.11
OOM: Final = "oom-kill"
CONTROL: Final = "/tmp/cp"
RUN: Final = f"{names.in_unit(names.JOBS_RUN)}/%i"
RESULT: Final = "result"
READ_ONLY: Final = "/run"
SHM: Final = "/dev/shm:mode=1777,nosuid,nodev,noexec"
SSH_PORT: Final = 22
SANDBOX: Final = (
    "NoNewPrivileges=yes",
    "ProtectSystem=strict",
    "ProtectHome=yes",
    "PrivateTmp=yes",
    "PrivateDevices=yes",
    "PrivateUsers=yes",
    "ProtectKernelTunables=yes",
    "ProtectKernelModules=yes",
    "ProtectKernelLogs=yes",
    "ProtectControlGroups=yes",
    "ProtectClock=yes",
    "ProtectHostname=yes",
    "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK",
    "RestrictNamespaces=yes",
    "RestrictSUIDSGID=yes",
    "RestrictRealtime=yes",
    "LockPersonality=yes",
    "MemoryDenyWriteExecute=yes",
    "SystemCallArchitectures=native",
    "SystemCallFilter=@system-service",
    "CapabilityBoundingSet=",
    "UMask=0077",
    "LimitCORE=0",
    "CoredumpFilter=0",
    "MemorySwapMax=0",
)
PRIVATE_PIDS: Final = ("PrivatePIDs=yes",)
PRIVATE_PIDS_FROM: Final = 257


def control_path(account: str, port: int = SSH_PORT, control: str = CONTROL) -> str:
    """The path of a job's shared connection to a machine reached as account at port, in control: as long as any such
    socket the SSH runner names there, whatever the machine."""
    return f"{control}/{checks.vm_control_name('', '')}-{account}-{port}"


def fits(account: str, port: int = SSH_PORT, control: str = CONTROL) -> bool:
    """Whether a job's shared connection to a machine reached as account at port can be bound (route.socket_fits)."""
    return route.socket_fits(control_path(account, port, control))


def units(python: str, private_pids: bool = False) -> Mapping[str, str]:
    """The job's socket, one instance of the template a connection, which the service alone may open; and the template,
    run by python (the release's interpreter) as names.JOB, the jobs' folder out of its reach; /run read-only but its
    runtime directory, a tmpfs no other job sees and its HOME and TMPDIR; SHELL /bin/sh, as ssh's ProxyCommand runs
    under it; /dev/shm its own; other units' descriptors, roots and environments out of reach (PrivateUsers=), their
    signals too where private_pids (PrivatePIDs=, systemd 257 on); its stop leaving systemd's result."""
    service = (
        "[Unit]\n"
        "Description=agent-warehouse job %i\n"
        "CollectMode=inactive-or-failed\n\n"
        "[Service]\n"
        "Type=notify\n"
        "NotifyAccess=main\n"
        f"User={names.JOB}\n"
        f"Group={names.JOB}\n"
        f"ExecStart={python} -I -m {MAIN} --unit %n\n"
        f"ExecStopPost={python} -I -m {EXIT}\n"
        "StandardInput=null\n"
        "StandardOutput=journal\n"
        "StandardError=journal\n"
        f"RuntimeDirectory={names.JOBS_RUNTIME}/%i\n"
        "RuntimeDirectoryMode=0700\n"
        f"TemporaryFileSystem={names.in_unit(names.JOBS_RUN)}\n"
        f"BindPaths={RUN}\n"
        f"InaccessiblePaths={names.in_unit(names.JOBS_STATE)}\n"
        f"ReadOnlyPaths={READ_ONLY}\n"
        f"TemporaryFileSystem={SHM}\n"
        f"Environment=HOME={RUN}\n"
        f"Environment=TMPDIR={RUN}\n"
        f"Environment=SSH_AUTH_SOCK={names.in_unit(names.AGENT_SOCKET)}\n"
        f"Environment=SHELL={SHELL}\n"
        f"TimeoutStartSec={START}\n"
        f"RuntimeMaxSec={RUNTIME}\n"
        f"WatchdogSec={WATCHDOG}\n"
        "WatchdogSignal=SIGKILL\n"
        "KillMode=mixed\n"
        f"TimeoutStopSec={STOP}\n"
        "Restart=no\n"
        "OOMPolicy=kill\n"
        f"Slice={names.JOBS_SLICE}\n" + "".join(f"{line}\n" for line in (*SANDBOX, *(PRIVATE_PIDS * private_pids)))
    )
    return {
        names.JOB_SOCKET_UNIT: (
            "[Unit]\n"
            "Description=agent-warehouse: the job socket, one job a connection\n\n"
            "[Socket]\n"
            f"ListenStream={names.in_unit(names.JOB_SOCKET)}\n"
            "Accept=yes\n"
            f"SocketUser={names.SERVICE}\n"
            f"SocketGroup={names.SERVICE}\n"
            "SocketMode=0600\n"
            "DirectoryMode=0755\n"
            f"MaxConnections={CONNECTIONS}\n"
            "RemoveOnStop=yes\n\n"
            "[Install]\n"
            "WantedBy=sockets.target\n"
        ),
        names.JOB_UNIT: service,
    }
