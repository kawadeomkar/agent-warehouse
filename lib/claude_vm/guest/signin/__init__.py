"""The sign-ins a person attends on a machine (docs/architecture/engine.md §16.10): tailscale.py, Tailscale's web
login, one tailscale up an attempt and its page read once; github.py, GitHub's device flow, and claude.py, Claude
Code's, each held as an ssh child, and forward.py, Claude's callback forwarded from this computer. Here, what they
share: X26's wrapper of a held sign-in's command, a page opened here, a pasted code made an answer. Imported by
engine/; nothing of today's product imports it."""

from __future__ import annotations

import contextlib
import shutil
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from claude_vm import desktop
from claude_vm.runs import children
from claude_vm.secret import Secret

if TYPE_CHECKING:
    from claude_vm.runs.job import Job

# §16.10
WRAPPER = ("bash", "-c", 'exec "$@" < <(exec 2>/dev/null; cat; kill -TERM 0)')


def wrapped(name: str, command: Sequence[str]) -> list[str]:
    """command as a held sign-in runs it on a machine: under WRAPPER, bash's $0 name (the sign-in's own), so that the
    end of its channel ends its whole group there, however the channel ends."""
    return [*WRAPPER, name, *command]


def opener(page: str, env: Mapping[str, str]) -> list[str]:
    """The command that opens page in this computer's browser, desktop.page_opener's over env's BROWSER and the openers
    on its PATH; [] where none is found."""
    found = [where for name in desktop.OPENERS if (where := shutil.which(name, path=env.get("PATH")))]
    return desktop.page_opener(page, env.get("BROWSER"), found)


def open_page(job: Job, page: str, env: Mapping[str, str]) -> None:
    """page opened in this computer's browser (opener) as a child meant to outlive the run; nothing where none is found
    or it cannot start."""
    argv = opener(page, env)
    if argv:
        # §16.10
        with contextlib.suppress(OSError):
            children.outlive(job, argv, env)


def pasted(code: Secret) -> Secret | None:
    """code as pasted at a hidden question, the space around it taken off and wrapped again at once; None where nothing
    is left: a blank code is no answer, and is never sent on."""
    kept = code.reveal().strip()
    return Secret(kept) if kept else None
