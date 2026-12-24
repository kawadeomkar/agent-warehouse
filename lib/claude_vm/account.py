"""The account this process runs as, as the account database names it, never as the environment says: its login shell,
for the MCP server's runs and the install's line that puts ~/.local/bin on PATH (§16.3). Standard library only."""

from __future__ import annotations

import os
import pwd


def login_shell() -> str:
    """The shell of the account this process runs as, from the account database, or /bin/sh where it names none that
    can be run: what a terminal's SHELL is, and never the session's, which ssh would start a proxy command with."""
    try:
        shell = pwd.getpwuid(os.getuid()).pw_shell
    except KeyError:
        shell = ""
    return shell if os.path.isabs(shell) and os.access(shell, os.X_OK) else "/bin/sh"
