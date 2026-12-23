"""aw settings at a controller (§16.11): SHOWN, the fleet's settings the controller keeps in its store, each a name of
a fleet-wide row and its value, and stale, and to a computer naming a host (LAYER) the layer its jobs read; SET, one
changed or reset, behind the approval the list names, an agent's only where the agents' server lets it. Each change and
each refusal of SET's own is audited, naming the setting, never its value (api.Audited). kept is them as the fleet's
layer reads them; handed and last, each kind's last job's; cap reads agents_vm_cap from them."""

from __future__ import annotations

import dataclasses
import functools
import json
import os
import re
import sqlite3
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.service import api, approvals, jobs

if TYPE_CHECKING:
    from claude_vm.control.service.store import Store
    from claude_vm.fleet.registry import Row

SHOWN: Final = "settings"
SET: Final = "settings.set"
SHOWN_TOOL: Final = "settings"
SET_TOOL: Final = "settings_set"
LAYER: Final = "layer"
CAP: Final = "agents_vm_cap"
CODE_SECONDS: Final = "claude_signin_code_seconds"
UNKNOWN: Final = "setting.unknown"
VALUE: Final = "setting.value"
SECRET: Final = "setting.secret"
AGENT: Final = "setting.agent"
UNCHANGED: Final = "setting.unchanged"
REFUSED: Final = "setting.refused"
NOT_BUILT: Final = "setting.not_built"
NO_DEVICE: Final = "setting.device"
NOT_ADMITTED: Final = "method.not_admitted"
CHANGED: Final = "set"
RESET: Final = "reset"
_NONE: Final = object()
Layered = Callable[[Mapping[str, object]], Awaitable[Mapping[str, object]]]
SHAPES: Final = re.compile(
    r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|tskey-[A-Za-z0-9-]{10,}|sk-ant-[A-Za-z0-9_-]{20,}"
)
REFUSALS: Final[Mapping[str, api.Error]] = {
    UNKNOWN: api.Error(api.LIVE, "that is no setting the controller keeps: the fleet's, one value for every host"),
    VALUE: api.Error(api.LIVE, "that value is not one the setting takes"),
    SECRET: api.Error(
        api.LIVE,
        "that value has the shape of a secret the vault holds (a GitHub token, a Tailscale key, an Anthropic key or an"
        " age key), which no setting keeps: it was neither kept nor said back",
    ),
    AGENT: api.Error(api.LIVE, "an agent changes only the settings the agents' server lets it"),
    UNCHANGED: api.Error(api.LIVE, "settings.set takes --value or --reset"),
    REFUSED: api.Error(
        api.LIVE, "that setting names a program, a file or ssh's options on the machine a job runs on: no job takes it"
    ),
    NOT_BUILT: api.Error(
        api.LIVE,
        "approvals_cli: key, a FIDO key touched at the terminal, is not built yet (it waits for experiment 12's second"
        " half): page and typed:<a computer's device> are",
    ),
    NO_DEVICE: api.Error(
        api.LIVE,
        "approvals_cli: typed names one computer that reaches the controller with its SSH key (a terminal's device, not"
        " a page's) and is not revoked, by its device's name",
    ),
}


def operations(
    opened: Store, approving: approvals.Approvals, layered: Layered | None = None
) -> tuple[api.Operation, api.Operation]:
    """SHOWN, every setting the controller keeps and its stale, against the fleet's layer layered gives (none opened:
    alone); SET, one changed or reset. The rules rest on the check before the list is asked, the agents' with the
    caller's device; the spend's and the write's hold them again. Each tool its MCP tool's at the API."""
    from claude_vm.control import layer

    shown = api.Operation(SHOWN, "settings", functools.partial(_shown, opened, layered or alone), tool=SHOWN_TOOL)
    shown = dataclasses.replace(shown, own={LAYER: api.Own("value", _named), layer.FLEET: api.Own("flag")})
    run = functools.partial(_set, opened, approving.audit)
    act = approvals.Act(_spent, run, approvals.Reason.SETTING, named=True)
    asked = approving.act(SET, act, {}, REFUSALS, verb="settings")

    async def checked(given: Mapping[str, object], caller: api.Caller) -> object:
        refused = await opened.write(functools.partial(_audited, approving.audit, given, caller))
        if refused is not None:
            raise api.Audited(refused)
        return await asked.handler(given, caller)

    return shown, dataclasses.replace(asked, handler=checked, tool=SET_TOOL)


async def cap(opened: Store, otherwise: Callable[[], Awaitable[int]]) -> int:
    """agents_vm_cap as the controller keeps it; otherwise's where it keeps none."""
    return await whole(opened, CAP, otherwise)


async def whole(opened: Store, name: str, otherwise: Callable[[], Awaitable[int]]) -> int:
    """The whole-number setting name as the controller keeps it, within its row's least and most; otherwise's where it
    keeps none or one past them."""
    from claude_vm.fleet import registry

    found, row = await opened.read(functools.partial(_held, name)), registry.row(name)
    within = isinstance(found, int) and not isinstance(found, bool)
    within = within and (row.least is None or found >= row.least) and (row.most is None or found <= row.most)
    return found if within and isinstance(found, int) else await otherwise()


def kept(connection: sqlite3.Connection) -> dict[str, object]:
    """The rows kept that the fleet's layer reads (control/layer.py), by name: each settings.set would take now."""
    found: dict[str, object] = {}
    for name, value in connection.execute("SELECT name, value FROM settings ORDER BY name").fetchall():
        if _check({"name": name, "reset": True}) is None:
            try:
                found[name] = json.loads(value)
            except ValueError:
                continue
    return found


def handed(kind: str, fleet: Mapping[str, object], at: int, connection: sqlite3.Connection) -> None:
    """fleet, the fleet-wide values of the layer a job of kind was handed at at, kept as that kind's last."""
    query = (
        "INSERT INTO settings_handed (kind, fleet, handed_at) VALUES (?, ?, ?)"
        " ON CONFLICT (kind) DO UPDATE SET fleet = excluded.fleet, handed_at = excluded.handed_at"
    )
    connection.execute(query, (kind, json.dumps(dict(fleet), sort_keys=True), at))


def last(connection: sqlite3.Connection) -> dict[str, dict[str, object]]:
    """Each kind's last, the fleet-wide values its last job was handed (handed), by the kind."""
    rows = connection.execute("SELECT kind, fleet FROM settings_handed ORDER BY kind").fetchall()
    return {kind: json.loads(fleet) for kind, fleet in rows}


def stale(held: Mapping[str, object], handed: Mapping[str, Mapping[str, object]]) -> dict[str, list[str]]:
    """Each row the table may hold (settings.set takes it) whose value in held, the fleet-wide values the layer gives
    now, is another than a kind's last of handed gave (none on either side counted), with those kinds."""
    named = {*held, *(name for each in handed.values() for name in each)}
    found = {
        name: [kind for kind in sorted(handed) if handed[kind].get(name, _NONE) != held.get(name, _NONE)]
        for name in sorted(named)
        if _check({"name": name, "reset": True}) is None
    }
    return {name: kinds for name, kinds in found.items() if kinds}


async def alone(kept: Mapping[str, object]) -> Mapping[str, object]:
    """The layer of no fleet opened, kept alone (control/layer.py): what show reads where it is given no fleet."""
    from claude_vm.control import layer

    return layer.of(None, kept)


async def _shown(opened: Store, layered: Layered, given: Mapping[str, object], caller: api.Caller) -> object:
    from claude_vm.control import layer

    rows = await opened.read(lambda connection: connection.execute("SELECT name, value FROM settings").fetchall())
    shown = {name: json.loads(value) for name, value in sorted(rows) if row_of(name) is not None}
    held, handed = await opened.read(lambda connection: (kept(connection), last(connection)))
    try:
        whole: Mapping[str, object] | str = await layered(held)
    except layer.Unread as error:
        whole = str(error)
    fleet = whole.get(layer.FLEET) if isinstance(whole, Mapping) else None
    said = stale(fleet, handed) if isinstance(fleet, Mapping) else {}
    host, person = given.get(LAYER), caller.role is names.Role.BRIDGE and not caller.agent
    answer: dict[str, object] = {"settings": shown, "stale": said}
    if person and given.get(layer.FLEET) is True:
        answer[layer.FLEET] = fleet if isinstance(fleet, Mapping) else whole if isinstance(whole, str) else None
    if not isinstance(host, str) or not person:
        return answer
    return {**answer, LAYER: _narrowed(whole, host)}


def _narrowed(whole: Mapping[str, object] | str, host: str) -> object:
    """whole, the layer the fleet's jobs read (control/layer.py's of), with host's settings alone (none where its folder
    is none, None where unread), as a computer's repair reads it (card L82); why it is unread where it is."""
    from claude_vm.control import layer

    if isinstance(whole, str):
        return whole
    hosts = whole.get(layer.HOSTS)
    own = {host: hosts[host]} if isinstance(hosts, Mapping) and host in hosts else {}
    return {layer.FLEET: whole.get(layer.FLEET), layer.MACHINES: whole.get(layer.MACHINES), layer.HOSTS: own}


def _named(value: str) -> bool:
    from claude_vm.hosts import model

    return not model.name_refusal(value)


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


class Secret(ValueError):
    """A value with the shape of a secret the vault holds; never says the value."""


def secret(texts: list[str]) -> bool:
    """Whether any of texts holds a secret's shape: a GitHub token, a Tailscale key, an Anthropic key (SHAPES) or an age
    key."""
    from claude_vm.fleet import secrets

    return secrets.typed_in(texts) or any(SHAPES.search(text) for text in texts)


def typed(row: Row, text: str) -> object:
    """text as row takes it (overrides.typed): Secret where it holds a secret's shape, as typed or once typed."""
    from claude_vm.fleet import overrides

    if secret([text]):
        raise Secret()
    value = overrides.typed(row, text, environ=os.environ)
    if secret(overrides.strings(value)):
        raise Secret()
    return value


def _check(given: Mapping[str, object], agent: bool = False) -> str | None:
    """The code that refuses the change given, None where it may be made: a pure function of given and agent, which
    reads no state, so the spend's check (approvals.Act's, given a connection) is it with agent False."""
    from claude_vm.control.job import verbs
    from claude_vm.fleet import overrides

    name = given.get("name")
    if isinstance(name, str) and name in verbs.DEPLOY_REFUSED and name not in approvals.WIDENS:
        if not approvals.listed_setting(name):
            return REFUSED
    row = row_of(name)
    if row is None:
        return UNKNOWN
    if agent and not row.agent:
        return AGENT
    value = given.get("value")
    if name == approvals.CLI and value == "key":
        return NOT_BUILT
    if isinstance(value, str):
        try:
            typed(row, value)
        except Secret:
            return SECRET
        except overrides.Refused:
            return VALUE
    elif given.get("reset") is not True:
        return UNCHANGED
    return None


def _asker(caller: api.Caller, connection: sqlite3.Connection) -> tuple[int | None, bool]:
    """The asking device's row, and whether it is an agent's (by its kind or the caller's flag)."""
    query = "SELECT id, kind FROM devices WHERE name = ? AND revoked_at IS NULL"
    found = connection.execute(query, (caller.device,)).fetchone() if caller.device is not None else None
    return (None if found is None else int(found[0])), caller.agent or (found is not None and found[1] == "agent")


def _audit(
    audit: jobs.Audit,
    caller: api.Caller,
    given: Mapping[str, object],
    outcome: str,
    device: int | None,
    connection: sqlite3.Connection,
) -> None:
    name, spent = given.get("name"), given.get(approvals.APPROVAL)
    subject = name if isinstance(name, str) and row_of(name) is not None else None
    role = None if caller.role is None else str(caller.role)
    approval = spent if isinstance(spent, str) else None
    audit(connection, jobs.Act(device, role, SET, None, outcome, approval, subject=subject))


def _audited(
    audit: jobs.Audit, given: Mapping[str, object], caller: api.Caller, connection: sqlite3.Connection
) -> str | None:
    """The code that refuses given, audited where it refuses; None where it may be asked. A caller naming a device no
    row holds unrevoked (revoked in flight) is refused as the API refuses it, method.not_admitted."""
    device, agent = _asker(caller, connection)
    refused = NOT_ADMITTED if caller.device is not None and device is None else _check(given, agent=agent)
    if refused is None and given.get("name") == approvals.CLI and not _computer(given.get("value"), connection):
        refused = NO_DEVICE
    if refused is not None:
        _audit(audit, caller, given, refused, device, connection)
    return refused


def _computer(value: object, connection: sqlite3.Connection) -> bool:
    """Whether approvals_cli's value names no device, or one computer enrolled with a key and not revoked."""
    named = approvals.typed_device(value)
    query = "SELECT 1 FROM devices WHERE name = ? AND kind = ? AND public_key IS NOT NULL AND revoked_at IS NULL"
    return named is None or connection.execute(query, (named, approvals.APPROVER)).fetchone() is not None


def _spent(given: Mapping[str, object], connection: sqlite3.Connection) -> str | None:
    return _check(given)


async def _set(
    opened: Store, audit: jobs.Audit, given: Mapping[str, object], caller: api.Caller
) -> Mapping[str, object]:
    written = await opened.write(functools.partial(_written, audit, given, caller))
    if isinstance(written, str):
        raise api.Audited(written)
    return written


def _written(
    audit: jobs.Audit, given: Mapping[str, object], caller: api.Caller, connection: sqlite3.Connection
) -> Mapping[str, object] | str:
    """The change made and audited (set or reset), or the code that refuses it, audited."""
    refused = _audited(audit, given, caller, connection)
    if refused is not None:
        return refused
    name, value, row = str(given["name"]), given.get("value"), row_of(given["name"])
    device = _asker(caller, connection)[0]
    if given.get("reset") is True and value is None:
        connection.execute("DELETE FROM settings WHERE name = ?", (name,))
        _audit(audit, caller, given, RESET, device, connection)
        return {"name": name, "value": None, "set": False}
    if not isinstance(value, str) or row is None:
        _audit(audit, caller, given, UNCHANGED, device, connection)
        return UNCHANGED
    kept = typed(row, value)
    connection.execute(
        "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)"
        " ON CONFLICT (name) DO UPDATE SET value = excluded.value, changed_at = excluded.changed_at",
        (name, json.dumps(kept, sort_keys=True), int(time.time())),
    )
    _audit(audit, caller, given, CHANGED, device, connection)
    return {"name": name, "value": kept, "set": True}
