"""The fleet-wide screens, /settings, /hosts and /credentials: the settings the controller keeps, by group and found by
the page's own search, each changed or reset through settings.set behind the approval its list names; each host's
machines, storage, CPU, memory and template from the status read jobs' newest documents; and each secret of the vault's
list with what jobs said of it and its Test, a new one sent to the key holder's secret.put only once secret.replace's
approval is spent, kept in no row, log line or audit row, a removable one taken out behind secret.remove's (§16.11)."""

from __future__ import annotations

import json
import math
import secrets
import time
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from claude_vm.control.job.github import CHECK
from claude_vm.control.job.status_read import REFRESH
from claude_vm.control.keys import store
from claude_vm.control.keys.service import DEVICE_METHODS, PUT, REMOVABLE
from claude_vm.control.names import RENEW_GITHUB
from claude_vm.control.service import api, approvals, capacity
from claude_vm.control.service import credentials as secret
from claude_vm.control.service import settings as kept
from claude_vm.control.service.audit import ADMITTED
from claude_vm.control.service.page import screens, shell
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import PLACEHOLDER
from claude_vm.text import one_line

if TYPE_CHECKING:
    from collections.abc import Collection

    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    from claude_vm.control.service.holder import Names
    from claude_vm.control.service.listing import Renewal
    from claude_vm.control.service.page.app import Page
    from claude_vm.control.service.page.shell import Nav
    from claude_vm.fleet.registry import Row

SETTINGS: Final = "/settings"
HOSTS: Final = "/hosts"
CREDENTIALS: Final = "/credentials"
CHANGE: Final = ("name", "value", "do", "request_id")
REPLACE: Final = ("name", "value", "do", "request_id")
ASK: Final = "ask"
SET: Final = "set"
REMOVE: Final = "remove"
TEST: Final = "test"
SIGN_IN: Final = "signin"
RESET: Final = "reset"
JSON: Final = "application/json"
ABOUT_MOST: Final = 400
BUILT_MOST: Final = 100 * 365 * 86400
VALUE_MOST: Final = 200
WORKED_OUT: Final = "worked out at each run"
SETTINGS_UNASKED: Final = "The controller did not answer which settings it keeps: {said}"
WAITS: Final = "This change waits for an approval: give it with your passkey, and the same request runs once."
SCRIPTED: Final = "The page's script asks the passkey: open this page with scripts allowed, then save again."
NOW: Final = "{name} is {value} now."
DEFAULT: Final = "{name} is at its default now."
STORE_UNREAD: Final = "The key holder did not say which secrets it keeps: each is shown as not known."
TAKEN: Final = "{name} is kept: this page never shows it again."
NOT_TAKEN: Final = "The key holder did not take it: {said}. Nothing was kept."
ASKED: Final = "Replacing {name} waits for your passkey: the new value is sent only once you approve."
UNAPPROVED: Final = "Not approved, so nothing was sent: {said}."
UNSENT: Final = "Approved, but no value came with it, so nothing was kept: replace it again."
UNASKED: Final = "no approval of it waits approved and unspent: ask, approve it with your passkey, then send it"
REMOVING: Final = "Removing {name} waits for your passkey: the key holder takes it out once you approve."
REMOVED: Final = "{name} is removed: the key holder keeps it no longer."
NOT_REMOVED: Final = "Not removed: {said}."
FIND_MOST: Final = 64
GROUPS: Final = {
    "proxmox_vm": "VMs",
    "proxmox_template": "Templates",
    "common": "Everything else",
    "github_projects": "GitHub",
    "dev_tools": "Developer tools",
    "vscode_server": "Editor",
    "claude_code": "Claude Code",
    "tailscale": "Tailscale",
}
HOSTS_UNREAD: Final = "The hosts were not read, so no host's token is listed: {said}"
TOKEN: Final = "token"
READ: Final = "read"
REFUSED: Final = "refused"
ENDS: Final = "ends"
UNCHECKED: Final = "unchecked"
AUDIT_ABOUT: Final = (
    "The read-only API token the controller's status reads use on this host, made beside the host's token by control at"
    " your computer."
)
LOGIN_ABOUT: Final = (
    "The controller's own sign-in to GitHub, made by GitHub's device flow: renewed here and delivered to the VMs, never"
    " pasted. Test asks GitHub whether it still takes it, and renews and delivers nothing."
)
HOST_TOKEN: Final = (
    "Made for each host by control at your computer, which holds the administrator's credential: no road at the"
    " controller makes a new one yet."
)
LABELS: Final = MappingProxyType(
    {
        "token": "API token",
        "vm_password": "VMs' password",
        "anthropic_api_key": "Anthropic API key",
        "github_token": "GitHub token",
        "tailscale_auth_key": "Tailscale auth key",
        "tailscale_api_token": "Tailscale API token",
        "tailscale_oauth_client_id": "Tailscale OAuth client ID",
        "tailscale_oauth_client_secret": "Tailscale OAuth client secret",
        store.AUDIT_TOKEN: "Read-only API token",
        store.GITHUB_LOGIN: "GitHub sign-in",
    }
)
CHECKED: Final = frozenset({store.AUDIT_TOKEN, store.GITHUB_LOGIN})
WORKING: Final = "Working"
ENDED: Final = "Ended"
REFUSED_WORDS: Final = "Refused"
NOT_CHECKED: Final = "Not checked"
SET_WORDS: Final = "Set"
NOT_SET: Final = "Not set"
NOT_KNOWN: Final = "Not known"
AHEAD: Final = "at a time to come, by this controller's clock"
FIRST: Final = "first"
AGAIN: Final = "again"
OFFERED: Final = (REFRESH, RENEW_GITHUB, secret.REPLACE, secret.REMOVE)

Caller = Callable[["Request"], Awaitable[api.Caller | None]]
Posted = Callable[["Request", str], "int | None"]


@dataclass(frozen=True)
class Setting:
    """A setting as its row draws it, every string one line: its value and where it is set, whether a change waits for
    an approval or an agent may make it, the three lines: the one that sets the value the controller holds (none
    where it holds none), the form --value takes, and the reset; its form's own request ID; and the words a search
    finds it by, its name, its group's label and its description, case-folded."""

    name: str
    about: str
    value: str
    held: bool
    listed: bool
    agent: bool
    held_line: str
    value_form: str
    reset_line: str
    request_id: str
    words: str


@dataclass(frozen=True)
class Group:
    """A registry group's settings under its label, and how many of them the controller holds a value of."""

    role: str
    label: str
    settings: tuple[Setting, ...]
    changed: int

    @property
    def fragment(self) -> str:
        """The id of the group's section, which group_href names."""
        return group_href(self.role).removeprefix("#")


@dataclass(frozen=True)
class StorageRow:
    """A storage row as its meter draws it: its name (with its node where the host's rows are of several), the bytes
    in use of those in all in words and as a percent, the fleet's own in words ("" where not read), and whether it is
    shared."""

    name: str
    used: str
    percent: int
    ours: str
    shared: bool


@dataclass(frozen=True)
class TemplateRow:
    """The host's template as its card says it: its name, how long ago it was made at the page's clock ("" where not
    said, or past BUILT_MOST ago), and whether it is missing or the person's own."""

    name: str
    age: str
    missing: bool
    custom: bool


@dataclass(frozen=True)
class Host:
    """A host as its card draws it: its age, its machines, how many run and how many VMs there are not the fleet's
    (None where not read), its storage rows, its nodes' CPU and memory where read, and its template."""

    name: str
    age: screens.Age
    machines: int
    running: int
    threads: int
    busy: int
    memory: str
    used: int
    read: bool
    others: int | None
    storages: tuple[StorageRow, ...]
    template: TemplateRow | None


@dataclass(frozen=True)
class Health:
    """What a job already said of a credential, never its value: READ where the newest status read read its host with
    it, REFUSED where Proxmox refused it, or GitHub its login, ENDS where the newest renewal or check of GitHub's login
    said when it ends (ends, in seconds since the epoch), UNCHECKED where no job says; at, when it was said, None where
    no job says when."""

    state: str = UNCHECKED
    at: float | None = None
    ends: float | None = None


@dataclass(frozen=True)
class Credential:
    """A secret of the vault's list, or a host's audit token or GitHub's login, as its row draws it: whether the key
    holder keeps it (None: unsaid), may be given a new one here (taken) or let go (removable); the method of its Test
    ("" for none) and the sign-in it offers (FIRST where GitHub's login is missing or refused, AGAIN where it is taken,
    "" for none), each with its form's request ID; its pill, when it was last checked (an age, then ISO 8601) and
    ends, its note where no road here makes one, and what jobs said of it."""

    entry: str
    name: str
    host: str
    label: str
    about: str
    kind: str
    set: bool | None
    taken: bool
    removable: bool
    test: str
    signin: str
    request_id: str
    signin_id: str
    pill: str
    mark: str
    checked: str
    checked_at: str
    ends: str
    note: str
    health: Health = field(default_factory=Health)

    @property
    def remove_dialog(self) -> str:
        """The id of its Remove's confirming dialog."""
        return f"remove-{self.entry}"

    @property
    def remove_form(self) -> str:
        """The id of its Remove's form."""
        return f"removing-{self.entry}"


def _value_text(row: Row, value: object) -> str | None:
    """value as --value types it for row, where the controller would type it back the same; None otherwise."""
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, (list, dict)):
        text = json.dumps(value, separators=(", ", ": "))
    elif isinstance(value, (str, int)):
        text = str(value)
    else:
        return None
    try:
        return text if kept.typed(row, text) == value else None
    except (kept.Secret, ValueError):
        return None


def _shown_value(row: Row, value: object, held: bool) -> str:
    if not held and callable(row.default):
        return WORKED_OUT
    if isinstance(value, (list, dict, bool)):
        return one_line(json.dumps(value), VALUE_MOST)
    return one_line(value, VALUE_MOST) if isinstance(value, (str, int)) else ""


def _line(values: Mapping[str, object], refused: bool) -> str:
    try:
        return printer.line("settings", values, refused=refused)
    except ValueError:
        return ""


def setting(row: Row, held: Mapping[str, object]) -> Setting:
    """row as /settings draws it, held what the controller keeps."""
    from claude_vm.fleet import registry

    has = row.name in held
    value = held[row.name] if has else registry.plain(row.default)
    text = _value_text(row, value) if has else None
    about = one_line(printer.said(row.description), ABOUT_MOST)
    return Setting(
        name=row.name,
        about=about,
        value=_shown_value(row, value, has),
        held=has,
        listed=approvals.listed_setting(row.name),
        agent=row.agent,
        held_line="" if text is None else _line({"name": row.name, "value": text}, False),
        value_form=_line({"name": row.name, "value": PLACEHOLDER}, True),
        reset_line=_line({"name": row.name, "reset": True}, False),
        request_id=secrets.token_hex(16),
        words=" ".join((row.name, GROUPS[row.group], about)).casefold(),
    )


def groups(held: Mapping[str, object], find: str = "", changed: bool = False) -> tuple[Group, ...]:
    """Every fleet-wide setting the controller keeps or may keep, by group in the table's order, a secret's never: of
    them only those whose words hold find, case-folded, and where changed, those the controller holds a value of."""
    from claude_vm.fleet import registry

    wanted = find.casefold()
    found: dict[str, list[Setting]] = {}
    for row in registry.rows():
        if kept.row_of(row.name) is not row or row.secret or (changed and row.name not in held):
            continue
        made = setting(row, held)
        if wanted in made.words:
            found.setdefault(row.group, []).append(made)
    return tuple(Group(role, GROUPS[role], tuple(rows), sum(one.held for one in rows)) for role, rows in found.items())


def group_href(group: object) -> str:
    """The fragment of a group's section on /settings, #group-<its name, - for _>, for a group of GROUPS; refused with
    ValueError otherwise."""
    if not isinstance(group, str) or group not in GROUPS:
        raise ValueError("a group's section is named by one of the settings' groups")
    return "#group-" + group.replace("_", "-")


def settings_path(name: object) -> str:
    """The page's path of one setting found on /settings, /settings?q=<name>, for a fleet-wide setting's own name, never
    a secret's; refused with ValueError otherwise."""
    row = kept.row_of(name)
    if row is None or row.secret or row.name != name:
        raise ValueError("a setting is named by a fleet-wide setting's name")
    return f"{SETTINGS}?{urllib.parse.urlencode({'q': row.name})}"


def found(query: Mapping[str, str]) -> tuple[str, bool]:
    """What a search of /settings asks, from its query: q as one line of at most FIND_MOST characters, clipped, and
    whether changed=1 asks for the settings the controller holds alone."""
    return one_line(query.get("q", ""), None)[:FIND_MOST].strip(), query.get("changed") == "1"


def hosts(answer: Mapping[str, object], now: float) -> tuple[tuple[Host, ...], tuple[screens.Said, ...]]:
    """Each host of the status operation's answer at now (the answer's own, as each host's age is), and the fleet's
    notices."""
    fleet = screens.fleet(answer, now)
    result = answer.get("result")
    found, kept = capacity.rooms(result), capacity.stored(result)
    at = (screens._number(result.get("now")) if isinstance(result, Mapping) else None) or now
    shown = []
    for group in fleet.groups:
        room = found.get(group.host) or capacity.Room(group.host)
        held = kept.get(group.host) or capacity.Stored(group.host)
        threads, memory, used = room.threads, room.memory, room.memory_used
        shown.append(
            Host(
                name=group.host,
                age=group.age,
                machines=len(group.machines),
                running=sum(machine.state == "Running" for machine in group.machines),
                threads=threads,
                busy=_percent(room.busy, threads),
                memory=f"{_gib(used)} of {_gib(memory)} GiB used" if memory else "",
                used=_percent(used, memory),
                read=room.read,
                others=held.others,
                storages=_storages(held.storages),
                template=_template(held.template, at),
            )
        )
    return tuple(shown), fleet.notices


def _storages(rows: Sequence[capacity.Storage]) -> tuple[StorageRow, ...]:
    several = len({row.node for row in rows}) > 1
    return tuple(
        StorageRow(
            name=f"{row.storage} on {row.node}" if several and row.node else row.storage,
            used=f"{_gib(row.used)} of {_gib(row.total)} GiB used",
            percent=_percent(row.used, row.total),
            ours=_ours(row.ours),
            shared=row.shared,
        )
        for row in rows
    )


def _percent(part: float, whole: float) -> int:
    """part's share of whole as a meter draws it, held to 0 to 100; 0 where whole is none or the share is no number."""
    try:
        share = part / whole if whole > 0 else 0.0
    except OverflowError:
        return 0
    return 0 if math.isnan(share) else round(100 * min(max(share, 0.0), 1.0))


def _ours(ours: float | None) -> str:
    if ours is None:
        return ""
    return f"{_gib(ours)} GiB the fleet's own" if ours > 0 else "none the fleet's own"


def _template(template: capacity.Template | None, now: float) -> TemplateRow | None:
    from claude_vm.status import model

    if template is None:
        return None
    built = template.built
    age = "" if built is None or now - built > BUILT_MOST else model.ago(now - built)
    return TemplateRow(template.name, f"built {age}" if age else "", template.missing, template.custom)


def _gib(value: float) -> str:
    from claude_vm.status import model

    return model.fmt_gib(value)


def add_line() -> str:
    """The form of init's line that adds a host, at a computer: its name and address as their placeholders."""
    return _verb_line("init", {"host": PLACEHOLDER, "address": PLACEHOLDER})


def _verb_line(verb: str, values: Mapping[str, object]) -> str:
    try:
        return printer.line(verb, values, refused=True)
    except ValueError:
        return ""


def credentials(
    names: Names | None,
    host_names: Sequence[str],
    put: bool,
    said: Mapping[str, Health] = MappingProxyType({}),
    *,
    now: float,
    offered: Collection[str] = (),
) -> tuple[Credential, ...]:
    """Each secret of the vault's list, the fleet's once and a host's per host named, each host's audit token, and
    GitHub's login where kept, said of or signed in from here; by the key holder's names (None: unsaid), put whether
    the device may hand it a new one, said health()'s, now the page's clock, offered the methods of OFFERED the caller
    may ask now: a Test (REFRESH for an audit token, RENEW_GITHUB for a kept login), GitHub's sign-in (RENEW_GITHUB),
    Replace and Remove (a REMOVABLE kept secret), these two with put, only where offered."""
    from claude_vm.fleet import secrets as listed

    found = []
    rows = [(row.name, row.scope == "host", row.description, row.kind) for row in listed.ROWS]
    rows += [(store.AUDIT_TOKEN, True, AUDIT_ABOUT, "uuid"), (store.GITHUB_LOGIN, False, LOGIN_ABOUT, "login")]
    for name, hosted, about, kind in rows:
        for host in sorted(host_names) if hosted else [""]:
            entry = f"{name}{listed.AT}{host}" if host else name
            known = None if names is None else entry in names.kept
            health = said.get(entry, Health())
            signin = ""
            if name == store.GITHUB_LOGIN:
                if not known and entry not in said and (names is None or RENEW_GITHUB not in offered):
                    continue
                health = _login(names, health)
                if known is not None and RENEW_GITHUB in offered:
                    signin = AGAIN if known and health.state != REFUSED else FIRST
            pill, mark = _pill(name, known, health, now)
            checked, checked_at = _checked(health.at, now)
            test = ""
            if name == store.AUDIT_TOKEN and REFRESH in offered:
                test = REFRESH
            elif name == store.GITHUB_LOGIN and known and RENEW_GITHUB in offered:
                test = RENEW_GITHUB
            found.append(
                Credential(
                    entry=entry,
                    name=name,
                    host=host,
                    label=f"{LABELS[name]} on {host}" if host else LABELS[name],
                    about=one_line(about, ABOUT_MOST),
                    kind=kind,
                    set=known,
                    taken=put and entry in secret.entries() and secret.REPLACE in offered,
                    removable=put and bool(known) and entry in REMOVABLE and secret.REMOVE in offered,
                    test=test,
                    signin=signin,
                    request_id=secrets.token_hex(16),
                    signin_id=secrets.token_hex(16),
                    pill=pill,
                    mark=mark,
                    checked=checked,
                    checked_at=checked_at,
                    ends=_clock(health.ends) if health.state == ENDS else "",
                    note=HOST_TOKEN if hosted and name != store.AUDIT_TOKEN else "",
                    health=health,
                )
            )
    return tuple(found)


def _login(names: Names | None, health: Health) -> Health:
    """What jobs said of GitHub's login, held to what the key holder says now: nothing of one it does not keep, and
    REFUSED where it keeps GitHub's refusal of this one, which a check's refusal alone is not kept as."""
    if names is None:
        return health
    if store.GITHUB_LOGIN in names.kept & names.refused:
        return Health(REFUSED, health.at)
    return health if store.GITHUB_LOGIN in names.kept else Health()


def _pill(name: str, known: bool | None, health: Health, now: float) -> tuple[str, str]:
    """A credential's pill, its words and mark: what a job said of it where one did (an end past is ENDED, any other
    end WORKING, as the controller renews GitHub's login hours before it ends), else whether the key holder keeps it,
    NOT_CHECKED for one a job checks (CHECKED) and no job has."""
    if health.state == READ:
        return WORKING, "ok"
    if health.state == REFUSED:
        return REFUSED_WORDS, "bad"
    if health.state == ENDS:
        return (ENDED, "bad") if health.ends is not None and health.ends <= now else (WORKING, "ok")
    if known is None:
        return NOT_KNOWN, "warn"
    if not known:
        return NOT_SET, ""
    return (NOT_CHECKED, "") if name in CHECKED and health.at is None else (SET_WORDS, "ok")


def _checked(at: float | None, now: float) -> tuple[str, str]:
    """When a job last said of a credential, as an age at now and as ISO 8601; NOT_CHECKED and "" where none did."""
    from claude_vm.status import model

    if at is None:
        return NOT_CHECKED, ""
    try:
        iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))
    except (OverflowError, OSError, ValueError):
        iso = ""
    if at - now > screens.SKEW:
        return AHEAD, iso
    return model.ago(max(now - at, 0)), iso


def _clock(at: float | None) -> str:
    try:
        return "" if at is None else time.strftime("%d %b %Y %H:%M UTC", time.gmtime(at))
    except (OverflowError, OSError, ValueError):
        return ""


def health(answer: Mapping[str, object], renewed: Renewal | None) -> dict[str, Health]:
    """What jobs said of each credential they use, by its entry: each host's audit token by the status operation's
    answer (its newest document read, or Proxmox's refusal of the token there or in a read failed since), and GitHub's
    login by the newest renewal or check that said when it ends or that GitHub refuses it. States and dates alone: no
    value is read."""
    from claude_vm.fleet import secrets as listed

    result = screens._mapping(answer.get("result"))
    failed = screens._mapping(result.get("failed"))
    hosts = screens._mapping(result.get("hosts"))
    said: dict[str, Health] = {}
    for host in sorted(set(hosts) | set(screens._mapping(failed.get("hosts")))):
        if not patterns.full("current_host", str(host)):
            continue
        held = screens._mapping(hosts.get(host))
        newest = _token(held.get("report"), held.get("read_at"))
        since = _token(screens._mapping(failed.get("hosts")).get(host), failed.get("ended_at"))
        said[f"{store.AUDIT_TOKEN}{listed.AT}{host}"] = since if since.state == REFUSED else newest
    if renewed is not None and renewed.refused:
        said[store.GITHUB_LOGIN] = Health(REFUSED, renewed.said_at)
    elif renewed is not None:
        try:
            said[store.GITHUB_LOGIN] = Health(ENDS, renewed.said_at, _ends(renewed.expires))
        except ValueError:
            said[store.GITHUB_LOGIN] = Health()
    return said


def _token(report: object, at: object) -> Health:
    """A host's audit token as one document of its read says it: REFUSED where its unread line is Proxmox's refusal of
    the token, READ where it was read, else UNCHECKED."""
    from claude_vm.status import model

    unread = screens._mapping(screens._mapping(report).get("proxmox")).get("unread")
    when = screens._number(at)
    if when is None or not isinstance(report, Mapping):
        return Health()
    if isinstance(unread, str) and unread.startswith(model.TOKEN_REFUSED):
        return Health(REFUSED, when)
    return Health(READ, when) if not unread else Health()


def _ends(expires: str) -> float:
    from datetime import UTC, datetime

    return datetime.strptime(expires[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=UTC).timestamp()


def routes(page: Page, caller_of: Caller, posted: Posted, clock: Callable[[], float]) -> list[Route]:
    """The three screens' routes, each served to a session's caller alone, every request of the service's made through
    the API's one dispatch as that caller: a new secret handed to the key holder's put where the session's device kind
    may put one and its replacement's approval was spent at this request, a secret removed by secret.remove behind its
    own approval where that kind may put, and GitHub asked of its login at its Test, or signed in to at its Sign in,
    the run's page next."""
    from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse
    from starlette.routing import Route

    from claude_vm.control.service.page import runs
    from claude_vm.control.service.page.app import FORM, INTERNAL, form, refusal, render

    def refused(status: int) -> Response:
        return PlainTextResponse("Not admitted.\n" if status in (401, 403) else "Refused.\n", status)

    async def shown(request: Request, name: str, code: int = 200, *, active: Nav, **said: object) -> Response:
        return await render(request, name, {"ceremony": "", **said}, active=active, code=code)

    def scripted(request: Request) -> bool:
        return request.headers.get("accept") == JSON

    async def settings_drawn(
        request: Request,
        caller: api.Caller,
        said: str = "",
        opened: str = "",
        code: int = 200,
        find: tuple[str, bool] = ("", False),
    ) -> Response:
        answer = await page.api.dispatch(api.Request(kept.SHOWN, {}), caller)
        result = answer.get("result")
        held = screens._mapping(result.get("settings")) if isinstance(result, Mapping) else None
        notice = ""
        if held is None:
            message = screens._mapping(answer.get("error")).get("message")
            notice = SETTINGS_UNASKED.format(said=screens._text(message) or "no answer")
        return await shown(
            request,
            "settings.html",
            code if held is not None else 503,
            active="settings",
            title="Settings",
            read=held is not None,
            groups=() if held is None else groups(held, *find),
            find=find[0],
            changed=find[1],
            notice=notice,
            said=said,
            opened=opened,
        )

    async def settings_page(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        return await settings_drawn(request, caller, find=found(request.query_params))

    async def settings_changed(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        given = form(await request.body(), CHANGE)
        if given is None or given["do"] not in (SET, RESET) or kept.row_of(given["name"]) is None:
            return refused(400)
        name = given["name"]
        params: dict[str, object] = {"name": name, "request_id": given["request_id"]}
        params |= {"value": given["value"]} if given["do"] == SET else {"reset": True}
        answer = await page.api.dispatch(api.Request(kept.SET, params), caller)
        result, error = answer.get("result"), screens._mapping(answer.get("error"))
        if isinstance(result, Mapping):
            go = f"{SETTINGS}#{name}"
            if scripted(request):
                return JSONResponse({"go": go})
            return RedirectResponse(go, 303)
        data = screens._mapping(error.get("data"))
        approval = data.get(approvals.APPROVAL)
        if data.get("code") == approvals.REQUIRED and isinstance(approval, str) and approvals._ID.fullmatch(approval):
            if scripted(request):
                return JSONResponse({"approval": approval, "said": WAITS}, 202)
            return await settings_drawn(request, caller, f"{WAITS} {SCRIPTED}", name, 202)
        said = f"{name}: {screens._text(error.get('message'), screens.LINE_MOST) or 'refused'}"
        if scripted(request):
            return JSONResponse({"said": said}, 422)
        return await settings_drawn(request, caller, said, name, 422)

    async def hosts_page(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        answer = await page.api.dispatch(api.Request(screens.STATUS, {}), caller)
        found, notices = hosts(answer, clock())
        code = 200 if isinstance(answer.get("result"), Mapping) else 503
        said = {"title": "Hosts", "hosts": found, "notices": notices, "add_line": add_line()}
        return await shown(request, "hosts.html", code, active="hosts", **said)

    async def may_put(caller: api.Caller) -> bool:
        kind = None if caller.device is None else await page.admission.kind(caller.device)
        return kind is not None and PUT in DEVICE_METHODS[kind]

    async def credentials_drawn(
        request: Request, caller: api.Caller, said: str = "", code: int = 200, holding: str = ""
    ) -> Response:
        answer = await page.api.dispatch(api.Request(screens.STATUS, {}), caller)
        result = answer.get("result")
        named = screens._mapping(result.get("hosts")) if isinstance(result, Mapping) else {}
        names: Names | None = None
        notices = []
        if not isinstance(result, Mapping):
            message = screens._text(screens._mapping(answer.get("error")).get("message"), screens.LINE_MOST)
            notices.append(HOSTS_UNREAD.format(said=message or "no answer"))
            code = max(code, 503)
        try:
            names = None if page.held is None else await page.held()
        except Exception as error:
            if page.fault is not None:
                page.fault(CREDENTIALS, error)
        if names is None:
            notices.append(STORE_UNREAD)
        hosted = [str(host) for host in named if patterns.full("current_host", str(host))]
        renewed = None
        try:
            renewed = None if page.renewed is None else await page.renewed()
        except Exception as error:
            if page.fault is not None:
                page.fault(CREDENTIALS, error)
        offered = [method for method in OFFERED if shell.may(caller, method)]
        put = await may_put(caller)
        made = credentials(names, hosted, put, health(answer, renewed), now=clock(), offered=offered)
        return await shown(
            request,
            "credentials.html",
            code,
            active="credentials",
            title="Credentials",
            credentials=made,
            notices=notices,
            said=said,
            holding=holding,
            refresh=REFRESH,
            renew=RENEW_GITHUB,
            first=FIRST,
            again=AGAIN,
        )

    async def credentials_page(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        return await credentials_drawn(request, caller)

    def said_back(request: Request, said: str, code: int) -> Response | None:
        return JSONResponse({"said": said}, code) if scripted(request) else None

    async def of_github(request: Request, caller: api.Caller, given: Mapping[str, str]) -> Response:
        if given["name"] != store.GITHUB_LOGIN or given["value"]:
            return refused(400)
        asked = {CHECK if given["do"] == TEST else SIGN_IN: True, "request_id": given["request_id"]}
        answer = await page.api.dispatch(api.Request(RENEW_GITHUB, asked), caller)
        job = screens._job(answer)
        if job:
            go = runs.path(job)
            return JSONResponse({"go": go}) if scripted(request) else RedirectResponse(go, 303)
        message = screens._text(screens._mapping(answer.get("error")).get("message"), screens.LINE_MOST)
        said = screens.REFUSED.format(said=message or "no answer")
        held = runs.holding(answer)
        return said_back(request, said, 422) or await credentials_drawn(request, caller, said, 422, held)

    async def removed(request: Request, caller: api.Caller, given: Mapping[str, str]) -> Response:
        name = given["name"]
        if given["value"]:
            return refused(400)
        params = {secret.NAME: name, "request_id": given["request_id"]}
        answer = await page.api.dispatch(api.Request(secret.REMOVE, params), caller)
        result, error = answer.get("result"), screens._mapping(answer.get("error"))
        data = screens._mapping(error.get("data"))
        approval = data.get(approvals.APPROVAL)
        if data.get("code") == approvals.REQUIRED and isinstance(approval, str) and approvals._ID.fullmatch(approval):
            if scripted(request):
                return JSONResponse({"approval": approval, "said": REMOVING.format(name=name)}, 202)
            return await credentials_drawn(request, caller, f"{REMOVING.format(name=name)} {SCRIPTED}", 202)
        if isinstance(result, Mapping):
            if scripted(request):
                return JSONResponse({"go": f"{CREDENTIALS}#{name}"})
            return await credentials_drawn(request, caller, REMOVED.format(name=name))
        said = NOT_REMOVED.format(said=screens._text(error.get("message"), screens.LINE_MOST) or "no answer")
        return said_back(request, said, 422) or await credentials_drawn(request, caller, said, 422)

    async def credential_replaced(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        given = form(await request.body(), REPLACE)
        if given is None or not approvals._ID.fullmatch(given["request_id"]):
            return refused(400)
        if given["do"] in (TEST, SIGN_IN):
            return await of_github(request, caller, given)
        if not await may_put(caller):
            return refused(403)
        if given["do"] == REMOVE:
            return await removed(request, caller, given)
        if given["name"] not in secret.entries() or given["do"] not in (ASK, SET):
            return refused(400)
        name, value, asking = given["name"], given["value"], given["do"] == ASK
        if asking and value:
            return refused(400)
        if not asking and not value:
            said = NOT_TAKEN.format(said="nothing was pasted")
            return said_back(request, said, 422) or await credentials_drawn(request, caller, said, 422)
        if not asking and not secret.fits(name, value):
            said = NOT_TAKEN.format(said=screens._text(refusal("secret.value")["message"], screens.LINE_MOST))
            return said_back(request, said, 422) or await credentials_drawn(request, caller, said, 422)
        if not asking and (page.ready is None or not await page.ready(caller, name, given["request_id"])):
            said = UNAPPROVED.format(said=UNASKED)
            return said_back(request, said, 409) or await credentials_drawn(request, caller, said, 409)
        params = {secret.NAME: name, "request_id": given["request_id"]}
        answer = await page.api.dispatch(api.Request(secret.REPLACE, params), caller)
        result, error = answer.get("result"), screens._mapping(answer.get("error"))
        data = screens._mapping(error.get("data"))
        approval = data.get(approvals.APPROVAL)
        message = screens._text(error.get("message"), screens.LINE_MOST) or "no answer"
        if data.get("code") == approvals.REQUIRED and isinstance(approval, str) and approvals._ID.fullmatch(approval):
            if asking and scripted(request):
                return JSONResponse({"approval": approval, "said": ASKED.format(name=name)}, 202)
            said = ASKED.format(name=name) if asking else UNAPPROVED.format(said="it waits for your passkey")
            said = f"{said} {SCRIPTED}"
            return said_back(request, said, 409) or await credentials_drawn(request, caller, said, 409)
        if not isinstance(result, Mapping):
            said = UNAPPROVED.format(said=message)
            return said_back(request, said, 422) or await credentials_drawn(request, caller, said, 422)
        if asking:
            return said_back(request, UNSENT, 409) or await credentials_drawn(request, caller, UNSENT, 409)
        try:
            await page.holder.put(name, value)
            outcome = ADMITTED
        except api.Refused as error:
            outcome = error.code
        except Exception as error:
            outcome = INTERNAL
            if page.fault is not None:
                page.fault(PUT, error)
        await page.act(caller, PUT, outcome, name if outcome == ADMITTED else None)
        if outcome == ADMITTED:
            if scripted(request):
                return JSONResponse({"said": TAKEN.format(name=name), "kept": name})
            return await credentials_drawn(request, caller, TAKEN.format(name=name))
        said = NOT_TAKEN.format(said=screens._text(refusal(outcome)["message"], screens.LINE_MOST))
        return said_back(request, said, 422) or await credentials_drawn(request, caller, said, 422)

    return [
        Route(SETTINGS, settings_page, methods=["GET"]),
        Route(SETTINGS, settings_changed, methods=["POST"]),
        Route(HOSTS, hosts_page, methods=["GET"]),
        Route(CREDENTIALS, credentials_page, methods=["GET"]),
        Route(CREDENTIALS, credential_replaced, methods=["POST"]),
    ]
