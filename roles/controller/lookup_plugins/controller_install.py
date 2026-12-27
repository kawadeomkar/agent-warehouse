"""The controller's role's one lookup: the whole install as lib/claude_vm/control/install.py's plan makes it, for the
release, the control VM's name, the agents' bridge, the owner's interface, sshd's addresses, systemd's version, the
distribution, the file system /run is on, the machine's architecture and whether it is the person's own (own) given,
from the checkout or release this role is part of (§16.11)."""

import sys
from pathlib import Path

from ansible.errors import AnsibleLookupError
from ansible.plugins.lookup import LookupBase

_LIB = str(Path(__file__).resolve().parents[3] / "lib")
TAKES = frozenset(
    {"release", "name", "agents", "owner", "listen", "systemd", "distribution", "codename", "run", "machine", "own"}
)


class LookupModule(LookupBase):
    def run(self, terms: list[object], variables: dict[str, object] | None = None, **kwargs: object) -> list[object]:
        if terms or set(kwargs) - TAKES:
            raise AnsibleLookupError(f"controller_install takes {', '.join(sorted(TAKES))} by name, and nothing else")
        if _LIB not in sys.path:
            sys.path.insert(0, _LIB)
        import claude_vm

        try:
            claude_vm.own(_LIB)
        except ImportError as other:
            raise AnsibleLookupError(f"controller_install: {other}") from None
        from claude_vm.control import install  # noqa: TID251

        try:
            return [install.plan(**kwargs)]
        except install.Refused as refused:
            raise AnsibleLookupError(f"controller_install: {refused}") from None
