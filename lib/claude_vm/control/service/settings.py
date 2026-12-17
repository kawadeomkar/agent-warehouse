"""aw settings at a controller (§16.11): SHOWN, the fleet's settings the controller keeps in its store, each a name of
a fleet-wide row and its value; SET, one changed or reset, behind the approval the list names for it (approvals.LIST),
and an agent's only where the agents' server lets an agent change it. cap reads agents_vm_cap from them."""

from __future__ import annotations

import dataclasses
import functools
import json
import os
import sqlite3
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Final

from claude_vm.control.service import api, approvals

if TYPE_CHECKING:
    from claude_vm.control.service.store import Store
    from claude_vm.fleet.registry import Row

SHOWN: Final = "settings"
SET: Final = "settings.set"
CAP: Final = "agents_vm_cap"
UNKNOWN: Final = "setting.unknown"
VALUE: Final = "setting.value"
AGENT: Final = "setting.agent"
UNCHANGED: Final = "setting.unchanged"
REFUSALS: Final[Mapping[str, api.Error]] = {
    UNKNOWN: api.Error(api.LIVE, "that is no setting the controller keeps: the fleet's, one value for every host"),
    VALUE: api.Error(api.LIVE, "that value is not one the setting takes"),
    AGENT: api.Error(api.LIVE, "an agent changes only the settings the agents' server lets it"),
    UNCHANGED: api.Error(api.LIVE, "settings.set takes --value or --reset"),
}


def operations(opened: Store, approving: approvals.Approvals) -> tuple[api.Operation, api.Operation]:
    """SHOWN, every setting the controller keeps; SET, one changed (value, typed as the row takes it) or reset, checked
    before the list is asked, again where its approval is spent and again in the transaction that writes it."""
    shown = api.Operation(SHOWN, "settings", functools.partial(_shown, opened))
    act = approvals.Act(_check, functools.partial(_set, opened), approvals.Reason.SETTING)
    asked = approving.act(SET, act, {}, REFUSALS, verb="settings")

    async def checked(given: Mapping[str, object], caller: api.Caller) -> object:
        refused = await opened.read(functools.partial(_checked, given, caller))
        if refused is not None:
            raise api.Refused(refused)
        return await asked.handler(given, caller)

    return shown, dataclasses.replace(asked, handler=checked)


async def cap(opened: Store, otherwise: Callable[[], Awaitable[int]]) -> int:
    """agents_vm_cap as the controller keeps it; otherwise's where it keeps none."""
    found = await opened.read(functools.partial(_held, CAP))
    return found if isinstance(found, int) and not isinstance(found, bool) and found >= 0 else await otherwise()


async def _shown(opened: Store, given: Mapping[str, object], caller: api.Caller) -> object:
    rows = await opened.read(lambda connection: connection.execute("SELECT name, value FROM settings").fetchall())
    return {"settings": {name: json.loads(value) for name, value in sorted(rows)}}


def _held(name: str, connection: sqlite3.Connection) -> object:
    row = connection.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
    return None if row is None else json.loads(row[0])


def row_of(name: object) -> Row | None:
    """The fleet-wide row name is, where settable takes it: one a client's settings --value changes here."""
    from claude_vm.fleet import overrides, settings_verb

    if not isinstance(name, str) or name == settings_verb.EDIT:
        return None
    row, _, _ = settings_verb.settable(name)
    return row if row is not None and row.home == overrides.FLEET and row.scope != "host" else None


def typed(row: Row, text: str) -> object:
    """text as row takes it (overrides.typed), refused (ValueError) where it holds an age key."""
    from claude_vm.fleet import overrides, secrets

    if secrets.typed_in([text]):
        raise ValueError(text)
    value = overrides.typed(row, text, environ=os.environ)
    if secrets.typed_in(overrides.strings(value)):
        raise ValueError(text)
    return value


def _check(given: Mapping[str, object], connection: sqlite3.Connection, agent: bool = False) -> str | None:
    """The code that refuses the change given, None where it may be made."""
    from claude_vm.fleet import overrides

    row = row_of(given.get("name"))
    if row is None:
        return UNKNOWN
    if agent and not row.agent:
        return AGENT
    value = given.get("value")
    if isinstance(value, str):
        try:
            typed(row, value)
        except (overrides.Refused, ValueError):
            return VALUE
    elif given.get("reset") is not True:
        return UNCHANGED
    return None


def _checked(given: Mapping[str, object], caller: api.Caller, connection: sqlite3.Connection) -> str | None:
    query = "SELECT kind FROM devices WHERE name = ? AND revoked_at IS NULL"
    kind = connection.execute(query, (caller.device,)).fetchone() if caller.device is not None else None
    return _check(given, connection, agent=kind is not None and kind[0] == "agent")


async def _set(opened: Store, given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
    return await opened.write(functools.partial(_written, given, caller))


def _written(given: Mapping[str, object], caller: api.Caller, connection: sqlite3.Connection) -> Mapping[str, object]:
    refused = _checked(given, caller, connection)
    if refused is not None:
        raise api.Refused(refused)
    name, value = str(given["name"]), given.get("value")
    row = row_of(name)
    if not isinstance(value, str) or row is None:
        connection.execute("DELETE FROM settings WHERE name = ?", (name,))
        return {"name": name, "value": None, "set": False}
    kept = typed(row, value)
    connection.execute(
        "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)"
        " ON CONFLICT (name) DO UPDATE SET value = excluded.value, changed_at = excluded.changed_at",
        (name, json.dumps(kept, sort_keys=True), int(time.time())),
    )
    return {"name": name, "value": kept, "set": True}
