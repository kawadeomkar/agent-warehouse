"""A fleet secret replaced by a person, at the page or a computer's vault <name>: REPLACE asks the passkey's approval
for its entry alone, never its value, and its asker's repeat spends that approval; the page then hands the value to
the key holder's secret.put, and for a computer's bridge the key holder is told to take that entry from its device
once (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import sqlite3
from collections.abc import Awaitable, Callable, Mapping
from typing import Final

from claude_vm.control.names import Role
from claude_vm.control.service import api, approvals
from claude_vm.fleet import secrets

REPLACE: Final = "secret.replace"
NAME: Final = "name"
UNTOLD: Final = "secret.untold"
REFUSALS: Final = {
    UNTOLD: api.Error(
        api.LIVE, "the approval is spent, but the controller's key holder was not told of it, so nothing can be put"
    ),
}

Approved = Callable[[str, str], Awaitable[None]]


def entries() -> frozenset[str]:
    """The entries a person may replace: each secret of the vault's list kept for the whole fleet."""
    return frozenset(row.name for row in secrets.ROWS if row.scope != "host")


def _free(given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
    return None


def operation(approving: approvals.Approvals, approved: Approved) -> api.Operation:
    """REPLACE, the page's and a computer's: its entry, one of entries(), with a request_id; answered
    approval.required until a passkey approves it, then, at the asker's repeat of that request_id, the entry it named,
    approved told for a bridge's device and the entry first (UNTOLD where the key holder was not told)."""

    async def named(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        entry = str(given[NAME])
        if caller.role is Role.BRIDGE and caller.device is not None:
            try:
                await approved(caller.device, entry)
            except (OSError, api.Refused):
                raise api.Refused(UNTOLD) from None
        return {NAME: entry}

    act = approvals.Act(_free, named, approvals.Reason.SECRET)
    return approving.act(REPLACE, act, {NAME: api.Own("value", entries().__contains__, True)}, REFUSALS)
