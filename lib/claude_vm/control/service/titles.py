"""What a person reads for a job, in one place: each kind of names.JOB_KINDS in plain words, and a run's title, its
kind's words (a GitHub renewal's by what it asks) and the machines it names, the same on its row, its page and the
line that says it failed
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Final

from claude_vm.control import names
from claude_vm.control.service import listing

KINDS: Final = {
    names.DEPLOY: "Create or configure",
    names.DESTROY: "Delete",
    names.START_SIGNIN: "Sign in to Claude",
    names.COMPLETE_SIGNIN: "Send Claude's code",
    names.CANCEL_SIGNIN: "Cancel Claude's sign-in",
    names.START_TAILSCALE: "Sign in to Tailscale",
    names.CHECK_TAILSCALE: "Check Tailscale's sign-in",
    names.RENEW_GITHUB: "Renew GitHub's sign-in",
    names.MINT_GITHUB: "Renew VMs' GitHub tokens",
    names.MAKE_GITHUB_APP: "Make the GitHub App",
    names.COMPLETE_GITHUB_APP: "Finish the GitHub App",
    names.LIST_GITHUB: "List GitHub repositories",
    names.CHECK_API_KEY: "Check the Anthropic API key",
    names.READ_STATUS: "Read status",
    names.BUILD_IMAGES: "Build golden images",
    names.COLLECT_IMAGES: "Remove old golden images",
    names.READ_POOLS: "Check who each host's pool belongs to",
    names.EXPORT_BACKUP: "Export a backup",
    names.TAKE_MACHINE: "Take over a VM from a computer",
    names.SCAN_MACHINE: "Read a machine's host keys",
    names.PROVE_MACHINE: "Check a machine's login",
    names.RETIRE_KEYED: "Give a VM back its keys",
    names.RETIRE_HANDED: "Hand the fleet back",
}
RENEWALS: Final = {"signin": "Sign in to GitHub", "check": "Check GitHub's sign-in"}


def worded(kind: str) -> str:
    """kind in plain words; a later release's, which this one has no words for, as it is."""
    return KINDS.get(kind, kind)


def titled(kind: str, machines: Sequence[str] = ()) -> str:
    """A run's title: its kind's words, then the machines it names."""
    return " ".join(filter(None, (worded(kind), ", ".join(machines))))


def stored(kind: str, arguments: str) -> str:
    """A job's title from its stored arguments, by the machines logs lists of them."""
    if kind == names.RENEW_GITHUB:
        return _renewal(arguments)
    machines = listing._reached(kind, arguments)["machines"]
    return titled(kind, machines if isinstance(machines, list) else ())


def _renewal(arguments: str) -> str:
    try:
        given = json.loads(arguments)
    except (ValueError, RecursionError):
        given = None
    asked = given if isinstance(given, dict) else {}
    return next((words for flag, words in RENEWALS.items() if asked.get(flag) is True), worded(names.RENEW_GITHUB))
