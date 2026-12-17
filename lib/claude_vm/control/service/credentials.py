"""A fleet secret replaced at the page: REPLACE asks the passkey's approval for its entry alone, never its value, and
its asker's repeat spends that approval, after which the page hands the value to the key holder's secret.put and keeps
it nowhere (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from typing import Final

from claude_vm.control.service import api, approvals
from claude_vm.fleet import secrets

REPLACE: Final = "secret.replace"
NAME: Final = "name"


def entries() -> frozenset[str]:
    """The entries a person may replace at the page: each secret of the vault's list kept for the whole fleet."""
    return frozenset(row.name for row in secrets.ROWS if row.scope != "host")


def _free(given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
    return None


async def _named(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
    return {NAME: given[NAME]}


def operation(approving: approvals.Approvals) -> api.Operation:
    """REPLACE, the page's alone: its entry, one of entries(), with a request_id; answered approval.required until a
    passkey approves it, then, at the asker's repeat of that request_id, the entry it named."""
    act = approvals.Act(_free, _named, approvals.Reason.SECRET)
    return approving.act(REPLACE, act, {NAME: api.Own("value", entries().__contains__, True)}, {})
