"""init's administrator's API login (card E9, the add-on's): with --api-login at a terminal, the objects E1's list names
made through Proxmox's API in place of the script over root SSH, as an administrator whose password, one-time code or
token is typed hidden and held in memory for the run alone; the token's secret sealed in the vault at once
(docs/architecture/engine/4-engine.md §16.4)."""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from ..checks import proxmox_name
from ..fleet import hosts, mark, record
from ..pve import pin, privileges
from ..schema.patterns import full
from ..schema.printer import said
from ..schema.words import Line
from ..secret import Secret
from ..text import one_line
from . import access
from . import init as engine_init

if TYPE_CHECKING:
    from ..pve.access import FoundEntry

__all__ = ["RENEW_AFTER", "Login", "offer", "signed_in"]

# §16.4
RENEW_AFTER = 3600.0
ADMINISTRATOR = engine_init._Words(
    "Administrator",
    (
        "The Proxmox administrator to log in to the API as, for this run alone: user@realm (root@pam, or a user of",
        "another realm), or an administrator's API token as user@realm!name. Enter leaves it: nothing is made.",
    ),
)
PASSWORD = engine_init._Words(
    "Password",
    ("The administrator's password, held in memory for this run alone. Enter leaves it: nothing is made.",),
)
CODE = engine_init._Words(
    "One-time code",
    ("Proxmox asks a one-time code of this administrator's realm: the digits your authenticator shows now.",),
)
TOKEN_SECRET = engine_init._Words(
    "Administrator's token secret",
    ("The administrator's token's secret, held in memory for this run alone. Enter leaves it: nothing is made.",),
)
NEEDED = tuple(sorted({call.privilege for call in privileges.ACCESS_CALLS if isinstance(call.privilege, str)}))


@dataclasses.dataclass
class Login:
    """The administrator's client, who it is, and when its ticket was given (None for a token, which lasts)."""

    admin: Any
    who: str
    at: float | None


class _Stopped(Exception):
    """The making stopped: the sentence that says where, what was made before it staying."""

    def __init__(self, sentence: str) -> None:
        super().__init__(sentence)
        self.sentence = sentence


def _administrator(text: str) -> str:
    """A typed administrator held to its form: user@realm, or a token's full ID, user@realm!name; "" for neither."""
    user, bang, name = text.partition("!")
    named, _, realm = user.partition("@")
    if not (named and realm and full("token_user", user)):
        return ""
    return text if not bang or (name and full("proxmox_id", name)) else ""


def _held_code(typed: Secret) -> Secret | None:
    """A one-time code held to the form the login's second step sends (pve/access.py's): None where it is not."""
    from ..pve import access as calls

    try:
        calls._answer(typed)
    except ValueError:
        return None
    return typed


async def _hidden(asking: engine_init._Asking, words: engine_init._Words, held: Callable[[Secret], Any]) -> Any:
    """A hidden answer, held by held (its kept form, or None), asked once more where it does not fit; None where it was
    left or a second does not fit."""
    for again in (False, True):
        lines = words.text if not again else ("That is not one Proxmox takes here.", words.text[-1])
        nothing = Secret("")
        typed = await asking.ask(engine_init._question(lines, words.label), nothing, hidden=True)
        if typed is nothing or not isinstance(typed, Secret):
            return None
        kept = held(typed)
        if kept is not None:
            return kept
    return None


class _Handed:
    """A client a login's thread hands over, under its lock: the one it gave, and whether its waiter is gone."""

    def __init__(self) -> None:
        import threading

        self.lock = threading.Lock()
        self.client: Any = None
        self.dropped = False

    def give(self, client: Any) -> Any:
        """client kept for the waiter; closed at once where the waiter is gone."""
        with self.lock:
            if not self.dropped:
                self.client = client
                return client
        client.close()
        return client

    def drop(self) -> None:
        """The waiter gone: a client given already closed, one given later closed by give."""
        with self.lock:
            self.dropped, client = True, self.client
        if client is not None:
            client.close()


async def _logged_in(*args: Any) -> Any:
    """pve/access.py's login(*args) in a thread; a client it gives once its waiter is cancelled is closed (_Handed)."""
    import asyncio

    from ..pve.access import login

    handed = _Handed()
    try:
        return await asyncio.to_thread(lambda: handed.give(login(*args)))
    except BaseException:
        handed.drop()
        raise


async def signed_in(
    asking: engine_init._Asking, url: str, pinned: pin.Pin, through: str | None, address: str
) -> Login | None:
    """The administrator's client: a session its login gave, the one-time code asked where its realm asks one, or its
    token; None where a question was left. Refused (init's, its sentence said), nothing made, where Proxmox does not
    take the login, Unanswered where it gives no connection or none in time (a certificate that does not verify is
    an answer). init's and control's (control/bootstrap.py, card L18)."""
    from ..pve.access import Administrator, CodeNeeded
    from ..pve.answers import ProxmoxError
    from ..pve.client import Token
    from ..vendors.transport import TimedOut, TransportError, Unreachable, Untrusted

    who = await asking.typed(ADMINISTRATOR, _administrator, "user@realm or user@realm!name")
    if not who:
        return None
    if "!" in who:
        secret = await _hidden(asking, TOKEN_SECRET, lambda typed: engine_init._kind_of(typed, "uuid"))
        return None if secret is None else Login(Administrator(url, pinned, Token(who, secret), through), who, None)
    password = await _hidden(asking, PASSWORD, lambda typed: typed)
    code = None
    while password is not None:
        try:
            admin = await _logged_in(url, pinned, who, password, code, through)
        except CodeNeeded:
            code = None if code is not None else await _hidden(asking, CODE, _held_code)
            if code is None:
                return None
            continue
        except (ProxmoxError, TransportError) as error:
            sentence = f"{one_line(str(error), 300)}: nothing was made on {address}, and nothing was written"
            unanswered = isinstance(error, (Unreachable, TimedOut)) and not isinstance(error, Untrusted)
            raise (engine_init.Unanswered if unanswered else engine_init.Refused)(sentence) from None
        return Login(admin, who, time.monotonic())
    return None


def _lacking(admin: Any) -> list[str]:
    """What the administrator lacks on / of the privileges the access calls ask (privileges.ACCESS_CALLS)."""
    held = admin.permissions("/").privileges
    return [privilege for privilege in NEEDED if privilege not in held]


def _names(admin: Any, what: str, node: str) -> list[str]:
    """The names the host lists of what to the administrator: its nodes online, or node's storages for VM disks or
    bridges, each a name Proxmox gives one, once, in the listing's order."""
    if what == "node":
        listed = [each.node for each in admin.resources("node") if each.status == "online"]
    elif what == "storage":
        listed = [each.storage for each in admin.storages(node)]
    else:
        listed = [each.iface for each in admin.bridges(node)]
    return list(dict.fromkeys(name for name in listed if proxmox_name(name, what)))


async def _chosen(
    asking: engine_init._Asking, admin: Any, what: str, where: str, node: str, default: str, who: str
) -> str:
    """The node, the storage or the bridge the access is set up on, where none is given or set: the only one the host
    lists, taken and said, else a menu, the default in effect first, which Enter leaves. "" where none was chosen."""
    import asyncio

    from claude_vm.runs.ask import Choice

    names = await asyncio.to_thread(_names, admin, what, node)
    title = engine_init.LISTED[what][2]
    if len(names) == 1:
        asking.say(f"{title} {names[0]}: the only {what} {where} lists to {who}")
        return names[0]
    if not names:
        return ""
    names = sorted(names, key=lambda name: name != default)
    notes = [engine_init.DEFAULT_SAID if name == default else "" for name in names]
    text = (engine_init.QUESTIONED[what].format(where=f"on {where}"), f"{where} lists, as {who} sees it:")
    rows = [
        f"  {number}) {name}{f'  ({note})' if note else ''}"
        for number, (name, note) in enumerate(zip(names, notes, strict=True), 1)
    ]
    choices = [Choice(name, name, note) for name, note in zip(names, notes, strict=True)]
    return str(await asking.ask(engine_init._question([*text, *rows], title, colon=False), "", choices))


async def _settled(
    asking: engine_init._Asking,
    admin: Any,
    found: engine_init._Set,
    typed: engine_init.Given,
    own: Mapping[str, object],
    who: str,
) -> tuple[str, dict[str, str], bool]:
    """The node, the storage and the bridge the access is set up on, each given, set or chosen (_chosen), and whether
    the bridge is the template's; _NotOffered where one is not chosen (§16.8: loops out of _offered's try)."""
    address = typed.address
    node = str(own.get("proxmox_node") or typed.node) or await _chosen(asking, admin, "node", address, "", "", who)
    chosen = {
        what: getattr(typed, what) or engine_init._named(found.values[engine_init.LISTED[what][0]])
        for what in ("storage", "bridge")
    }
    templated = False
    if not chosen["bridge"] and (template_bridge := engine_init._named(found.values["proxmox_template_bridge"])):
        chosen["bridge"], templated = template_bridge, True
    for what in chosen:
        if node and not chosen[what]:
            in_effect = str(found.values[engine_init.LISTED[what][0]].value)
            chosen[what] = await _chosen(asking, admin, what, node, node, in_effect, who)
    for what, value in (("node", node), *chosen.items()):
        if not value:
            raise engine_init._NotOffered(f"No {what} was chosen, so nothing was made on {address}.")
    return node, chosen, templated


def _found(admin: Any, pool: str) -> access.Found:
    """What the host holds of the kinds E1's list makes, as the administrator reads it: the pool by its name, absent
    only where Proxmox says so (client.NO_POOL, card B14's review 463, 6), never for another refusal; every role, user,
    token and ACL entry of a user or a token."""
    from ..pve.client import NO_POOL, Refused

    pools = {}
    try:
        pools[pool] = admin.pool(pool).comment
    except Refused as refused:
        absent = NO_POOL.fullmatch(refused.reason)
        if absent is None or absent.group(1) != pool:
            raise
    users = admin.users()
    tokens = [token for user in users for token in user.tokens]
    return access.Found(
        pools=pools,
        roles={role.roleid: role.privileges for role in admin.roles()},
        users=[user.userid for user in users],
        tokens={token.id: token.privsep for token in tokens},
        grants=[
            access.Grant(entry.path, entry.role, entry.subject, entry.propagate)
            for entry in admin.acl()
            if entry.kind in ("user", "token")
        ],
        token_comments={token.id: token.comment for token in tokens},
    )


def _ours(found: access.Found, full_id: str, fleet_id: str) -> bool:
    """Whether the token full_id there is this fleet's by what the host holds of it: privilege separation on, and its
    comment's mark this fleet's, as every token this road makes carries; a mark that cannot be read is not."""
    try:
        marked = mark.parse(found.token_comments.get(full_id, ""))
    except mark.Refused:
        return False
    return bool(found.tokens.get(full_id)) and marked == mark.Mark(fleet_id, mark.NONE)


def _unmarked(found: access.Found, pool: str) -> bool:
    """Whether the pool is there and its comment carries no mark of a fleet (one that cannot be read is plan's)."""
    try:
        return pool in found.pools and mark.parse(found.pools[pool]) is None
    except mark.Refused:
        return False


def _without(found: access.Found, full_id: str) -> access.Found:
    """found with the token full_id gone, and every grant naming it, as _gone leaves the host: the grants taken away
    first, since Proxmox's token delete leaves them in user.cfg (card L43's finding 34)."""
    return dataclasses.replace(
        found,
        tokens={name: privsep for name, privsep in found.tokens.items() if name != full_id},
        grants=[grant for grant in found.grants if grant.subject != full_id],
        token_comments={name: comment for name, comment in found.token_comments.items() if name != full_id},
    )


def _call(step: access.Step) -> str:
    """The API call one step sends, as the plan and the run's lines say it."""
    obj = step.object
    if isinstance(obj, access.Pool):
        return f"POST /pools {obj.name}"
    if isinstance(obj, access.Role):
        return (
            f"PUT /access/roles/{obj.name} append {','.join(step.append)}"
            if step.append
            else f"POST /access/roles {obj.name}"
        )
    if isinstance(obj, access.User):
        return f"POST /access/users {obj.name}"
    if isinstance(obj, access.Token):
        return f"POST /access/users/{obj.user}/token/{obj.name}"
    return f"PUT /access/acl {obj.path} {obj.role} {obj.subject}"


def _taken(path: str, role: str, subject: str) -> str:
    """The API call that takes a grant away, as the plan and the run's lines say it."""
    return f"PUT /access/acl {path} {role} {subject} delete"


def _send(admin: Any, step: access.Step) -> None:
    """One step's call, the token's apart (_mint)."""
    obj = step.object
    if isinstance(obj, access.Pool):
        admin.pool_make(obj.name, obj.comment)
    elif isinstance(obj, access.Role) and step.append:
        admin.role_append(obj.name, step.append)
    elif isinstance(obj, access.Role):
        admin.role_make(obj.name, obj.privileges)
    elif isinstance(obj, access.User):
        admin.user_make(obj.name, obj.comment)
    elif isinstance(obj, access.Grant):
        admin.acl_set(obj.path, obj.role, obj.subject)
    else:
        raise TypeError(f"no call makes a {type(obj).__name__} but the token's")


def _own(made: Sequence[hosts.Made]) -> tuple[hosts.Made, ...]:
    """Of made, the engine's own names alone (init's _own_name): §16.8, a filter out of the y's phase."""
    return tuple(each for each in made if engine_init._own_name(each.what, each.id))


def _lines(listed: Sequence[access.Object], steps: Sequence[access.Step], scope: str) -> list[str]:
    """E1's list rendered for people, as the offer's plan renders it: each object with its privileges and what is done
    of it; then what proxmox_audit_scope lets the token read."""
    states = {
        (step.object.what, step.object.id): f"lacks {', '.join(step.append)}, given it"
        if step.append
        else "missing, made"
        for step in steps
    }
    lines = [f"  {engine_init._described(obj)}: {states.get((obj.what, obj.id), 'there')}" for obj in listed]
    return [*lines, f"  {engine_init.SCOPE_SAID[scope]}"]


def _unrecorded(home: Any, found: Any, full_id: str, environ: Mapping[str, str]) -> None:
    """host.yml's made without the token full_id, which the run recorded before it asked for it and never held;
    Refused where it cannot be written."""
    layout = hosts.Layout(home, environ)

    def change(raw: dict[object, object]) -> None:
        listed = raw.get("made") or ()
        assert isinstance(listed, (list, tuple))
        raw["made"] = [
            entry
            for entry in listed
            if not (isinstance(entry, dict) and entry.get("what") == "token" and str(entry.get("id")) == full_id)
        ]

    try:
        hosts.write(layout, found.name, layout.state(found.name).digest, change=change, anchor=hosts.UNCHANGED)
    except engine_init.WRITERS_REFUSE as error:
        raise engine_init.Refused(f"{str(error).removeprefix('error: ')}: made still records {full_id}") from None
    except OSError as error:
        raise engine_init.Refused(f"host.yml could not be written ({error.strerror or error})") from None


def _left(user: str, name: str, host_flag: str) -> str:
    """How a token a run may leave unheld is deleted: by the next run on that host for the engine's own name alone, the
    one recorded in made before it is made; else as root, by the line that deletes it."""
    if engine_init._own_name("token", f"{user}!{name}"):
        return said("the next {init} deletes it", {"init": Line("init", {"api_login": True}, host_flag=host_flag)})
    return f"as root there, pveum user token delete {user} {name} deletes it"


async def _gone(admin: Any, user: str, token: str, progress: _Progress) -> None:
    """The token user!token deleted, each grant naming it taken away first (outside.token_deleted): each call in
    progress's sent before it goes, and in its ran once taken."""
    import asyncio

    from ..pve import outside

    def call(entry: FoundEntry | None) -> str:
        if entry is None:
            return f"DELETE /access/users/{user}/token/{token}"
        return _taken(entry.path, entry.role, entry.subject)

    def sending(entry: FoundEntry | None) -> None:
        progress.sent = call(entry)

    await asyncio.to_thread(
        outside.token_deleted, admin, user, token, sending=sending, sent=lambda entry: progress.ran.append(call(entry))
    )


async def _deleted(admin: Any, user: str, token: str, address: str, progress: _Progress) -> tuple[str, bool]:
    """The token this run made deleted again, its grants first (_gone), its secret held nowhere: the sentence that says
    it was, or how it is, and whether it was."""
    from ..pve.answers import ProxmoxError
    from ..vendors.transport import TransportError

    try:
        await _gone(admin, user, token, progress)
    except (ProxmoxError, TransportError) as error:
        return (
            f"the token {user}!{token} this run made could not be deleted on {address} ({one_line(str(error), 200)}):"
            f" {_left(user, token, progress.host_flag)}"
        ), False
    return f"the token {user}!{token} this run made was deleted on {address} again, so none is left unheld", True


@dataclasses.dataclass
class _Progress:
    """What the making did so far: what it made, by this engine; the calls it sent; what it wrote; the token's secret,
    sealed in the vault, None where it made none; whether no token of the run's is held nowhere; the call sent last,
    and whether it is the token's, unanswered."""

    made: list[hosts.Made] = dataclasses.field(default_factory=list)
    ran: list[str] = dataclasses.field(default_factory=list)
    wrote: list[str] = dataclasses.field(default_factory=list)
    secret: Secret | None = None
    secured: list[bool] = dataclasses.field(default_factory=lambda: [False])
    sent: str = ""
    minting: bool = False
    left: str = ""
    host_flag: str = ""


@dataclasses.dataclass(frozen=True)
class _Hands:
    """What the making does on this computer: keep, the token's secret sealed in the vault; recorded, made written in
    host.yml; forget, a token taken out of made again."""

    keep: Callable[[Secret], list[str]]
    recorded: Callable[[Sequence[hosts.Made]], list[str]]
    forget: Callable[[str], None]


async def _mint(admin: Any, token: access.Token, progress: _Progress, hands: _Hands, address: str) -> None:
    """The token made, recorded in made before it is asked for, so that a run ended before its secret is sealed has the
    next run delete it; its secret sealed at once, or the token deleted again and _Stopped."""
    import asyncio

    from ..pve.client import Denied, Exists, Refused

    own = engine_init._own_name("token", token.id)
    if own:
        progress.wrote += hands.recorded(_own([*progress.made, hosts.Made("token", token.id, engine_init.BY_ENGINE)]))
    try:
        progress.minting, progress.left = True, _left(token.user, token.name, progress.host_flag)
        minted = await asyncio.to_thread(admin.token_make, token.user, token.name, token.comment, token.privsep)
    except (Refused, Denied, Exists):
        progress.minting, progress.secured[0] = False, True
        if own:
            hands.forget(token.id)
        raise
    progress.ran.append(progress.sent)
    try:
        progress.wrote += hands.keep(minted.secret)
    except engine_init.Refused as refused:
        sentence, gone = await _deleted(admin, token.user, token.name, address, progress)
        if own and gone:
            hands.forget(token.id)
        progress.secured[0] = True
        raise _Stopped(f"{refused.sentence.removeprefix('error: ')}: {sentence}.") from None
    progress.secured[0], progress.minting = True, False
    progress.secret = minted.secret


async def _steps(admin: Any, steps: Sequence[access.Step], progress: _Progress, hands: _Hands, address: str) -> None:
    """Each step's call in the plan's order, into progress (§16.8: a loop of its own, out of _make's try)."""
    import asyncio

    for step in steps:
        progress.sent, obj = _call(step), step.object
        if isinstance(obj, access.Token):
            await _mint(admin, obj, progress, hands, address)
        else:
            await asyncio.to_thread(_send, admin, step)
            progress.ran.append(progress.sent)
        if not step.append:
            progress.made.append(hosts.Made(obj.what, obj.id, engine_init.BY_ENGINE))


async def _make(
    admin: Any, steps: Sequence[access.Step], progress: _Progress, hands: _Hands, *, stale: str, address: str
) -> None:
    """Each step's call in the plan's order, after the deletion of stale, a token an ended run left unheld, where named:
    into progress (_gone, _steps, _mint). _Stopped at a refusal, what was made before it staying."""
    from ..pve.answers import ProxmoxError
    from ..vendors.transport import TransportError

    try:
        if stale:
            user, _, name = stale.partition("!")
            await _gone(admin, user, name, progress)
        await _steps(admin, steps, progress, hands, address)
    except (ProxmoxError, TransportError) as error:
        unsaid = f" The token may be there with its secret unsaid: {progress.left}." if progress.minting else ""
        raise _Stopped(
            f"Proxmox did not take {progress.sent} on {address} ({one_line(str(error), 300)}).{unsaid}"
            + said(
                " What was made before it stays; the next {init} makes only what is still missing.", engine_init.NEXT
            )
        ) from None


async def offer(
    asking: engine_init._Asking,
    found: engine_init._Set,
    typed: engine_init.Given,
    held: Secret | None,
    *,
    home: Any,
    environ: Mapping[str, str],
    url: str,
    pinned: pin.Pin,
    token_user: str,
    token_id: str,
    pool: str,
    fleet_id: str,
) -> tuple[engine_init.Given, engine_init._Offered | None]:
    """init's offer through the API (the module's docstring), with the contract of init's _offer over root SSH: the
    given values with what it settled, and what it did, None where it made nothing; Refused where the login is refused,
    a read fails or the pool or the token is another's, with nothing made; the client and its ticket dropped at its end
    (§16.4)."""
    from ..vendors import proxy

    try:
        through = proxy.choose(str(found.values["network_proxy"].value), environ, url)
    except ValueError as error:
        raise engine_init.Refused(str(error)) from None
    asking.step("access")
    login = None
    try:
        try:
            if found.values["proxmox_template_custom"].value:
                by_hand = engine_init._by_hand(typed.address, typed.host)
                raise engine_init._NotOffered(
                    "proxmox_template_custom names a template of your own, which the access script looks up on the"
                    f" host: init makes nothing on {typed.address} through the API. {by_hand[:1].upper()}{by_hand[1:]}."
                )
            login = await signed_in(asking, url, pinned, through, typed.address)
            return await _offered(
                asking,
                found,
                typed,
                held,
                login,
                home=home,
                environ=environ,
                token_user=token_user,
                token_id=token_id,
                pool=pool,
                fleet_id=fleet_id,
            )
        except engine_init._NotOffered as why:
            asking.say(why.sentence)
            asking.step("access", "skipped")
            return typed, None
    finally:
        if login is not None:
            login.admin.close()
        del login


async def _offered(
    asking: engine_init._Asking,
    found: engine_init._Set,
    typed: engine_init.Given,
    held: Secret | None,
    login: Login | None,
    *,
    home: Any,
    environ: Mapping[str, str],
    token_user: str,
    token_id: str,
    pool: str,
    fleet_id: str,
) -> tuple[engine_init.Given, engine_init._Offered | None]:
    """offer's body once the administrator is signed in (login, None where a question was left)."""
    import asyncio

    from ..pve.answers import ProxmoxError
    from ..vendors.transport import TransportError

    address, host_flag = typed.address, typed.host
    by_hand = engine_init._by_hand(address, host_flag)
    if login is None:
        raise engine_init._NotOffered(f"No administrator was logged in, so nothing was made on {address}: {by_hand}.")
    admin, who = login.admin, login.who
    own: Mapping[str, object] = {} if found.layers.host is None else found.layers.host.settings
    full_id = f"{token_user}!{token_id}"
    known = typed.secret is not None or held is not None
    nothing = f"nothing was made on {address}, and nothing was written"
    try:
        lacking = await asyncio.to_thread(_lacking, admin)
        if lacking:
            raise engine_init._NotOffered(
                f"{who} lacks {', '.join(lacking)} on /, which init's calls ask, so nothing was made on {address}:"
                f" {by_hand}."
            )
        node, chosen, templated = await _settled(asking, admin, found, typed, own, who)
        there = await asyncio.to_thread(_found, admin, pool)
    except (ProxmoxError, TransportError) as error:
        raise engine_init.Refused(f"{one_line(str(error), 300)}: {nothing}") from None
    settings = {name: value.value for name, value in found.values.items()}
    settings.update(proxmox_node=node, proxmox_storage=chosen["storage"], proxmox_bridge=chosen["bridge"])
    settings.update(proxmox_pool=pool)
    try:
        host = access.Host.of(settings, fleet=fleet_id, user=token_user, token=token_id)
    except access.Refused as error:
        raise engine_init.Refused(f"the access cannot be set up on the host {found.name}: {error}") from None
    if _unmarked(there, pool):
        raise engine_init._NotOffered(
            said(
                "The pool {pool} on {address} carries no fleet's mark, and init takes no such pool through the API:"
                " {init}, over root SSH, shows it and asks whether to take it. Nothing was made.",
                {"pool": pool, "address": address, "init": Line("init", {"pool": pool}, host_flag=host_flag)},
            )
        )
    recorded = () if found.state.fields is None else found.state.fields.made
    noted = hosts.Made("token", full_id, engine_init.BY_ENGINE) in recorded
    stale = not known and full_id in there.tokens and noted and _ours(there, full_id, fleet_id)
    granted = [grant for grant in there.grants if grant.subject == full_id] if stale else []
    if stale:
        there = _without(there, full_id)
    if known and full_id not in there.tokens:
        raise engine_init._NotOffered(
            f"The token {full_id} is not on {address}, and its secret is held here: init makes nothing there through"
            " the API while it is. Run init again without that secret, or with the token's own."
        )
    if not known and full_id in there.tokens:
        why = "made records no such token" if not noted else "it lacks privilege separation or this fleet's mark"
        raise engine_init._NotOffered(
            f"The token {full_id} is on {address} already, and its secret is held nowhere here: init makes nothing"
            f" there while it is, since {why}. Type its secret at the next question, or"
            f" delete it, and run init again: as root there, pveum user token delete {token_user} {token_id}."
        )
    listed = access.objects(host)
    try:
        planned = access.plan(listed, there, host_flag=host_flag)
    except access.NotOwn as error:
        raise engine_init.Refused(f"{str(error).removeprefix('error: ')}: {nothing}") from None
    if not planned.steps and not stale:
        if planned.said:
            asking.say("\n".join([f"The API access is set up on {address} already:", *planned.said]))
        asking.step("access", "done")
        return typed, None

    appended = any(step.append for step in planned.steps)
    lines = [
        said(
            "{init} can set up the API access the engine uses on {address}, through its API, logged in as {who}.",
            {"init": engine_init._init(), "address": address, "who": who},
        ),
        "What it uses there, each object with its privileges, and what is there already:",
        *_lines(listed, planned.steps, host.audit_scope),
        *(
            [
                f"  the token {full_id}: there, this fleet's by its mark, recorded in made, its secret held nowhere"
                " here: deleted and made again, each grant naming it taken away first"
            ]
            if stale
            else []
        ),
        f"It would send there, as {who}, adding only what is missing:",
        *(f"  {_taken(grant.path, grant.role, grant.subject)}" for grant in granted),
        *([f"  DELETE /access/users/{token_user}/token/{token_id}"] if stale else []),
        *(f"  {_call(step)}" for step in planned.steps),
        *(["It says:", *(f"  {each}" for each in planned.said)] if planned.said else []),
        *(["What is added to a role reaches every user it is granted to, wherever it is granted."] if appended else []),
        "Nothing else on the host changes"
        + ("." if known else ", and the token's secret goes straight into the encrypted vault."),
        f"n, or Enter, {by_hand.replace('to set it up yourself', 'to do it yourself', 1)}.",
    ]
    answer = await asking.ask(
        engine_init._question(lines, engine_init.SET_UP, colon=False), engine_init.NO, engine_init._yes_no()
    )
    if answer != engine_init.YES:
        asking.say(f"Nothing was made on {address}: {by_hand}")
        asking.step("access", "skipped")
        return typed, None
    if login.at is not None and time.monotonic() - login.at >= RENEW_AFTER:
        try:
            await asyncio.to_thread(admin.renew)
        except (ProxmoxError, TransportError) as error:
            raise engine_init.Refused(
                f"{who}'s login could not be renewed ({one_line(str(error), 200)}): a ticket lasts two hours, and the"
                f" question waited. {nothing[:1].upper()}{nothing[1:]}; run init again"
            ) from None

    early: list[str] = []
    if found.fleet is None:
        try:
            record.write(home, record.first(fleet_id))
        except engine_init.WRITERS_REFUSE as error:
            raise engine_init.Refused(f"{str(error).removeprefix('error: ')}: nothing was made on {address}") from None
        except OSError as error:
            wrong = error.strerror or error
            raise engine_init.Refused(
                f"fleet.json could not be written ({wrong}): nothing was made on {address}"
            ) from None
        early.append(engine_init._written(home, record.path(home)))
        found = dataclasses.replace(found, fleet=record.first(fleet_id))

    def recorded_made(made: Sequence[hosts.Made]) -> list[str]:
        return engine_init._record(home, found, address, token_user, token_id, made, environ)

    progress = _Progress(secured=[known], host_flag=host_flag)
    ended = (
        f"The run was ended while the access was set up on {address}: the token {full_id} may be there with its"
        f" secret held nowhere: {_left(token_user, token_id, host_flag)}."
    )
    async with (
        asking.running.shield(f"setting up the API access on {address}"),
        engine_init._said_if_ended(asking, ended, progress.secured),
    ):
        stop = ""
        try:
            hands = _Hands(
                keep=lambda secret: engine_init._keep(home, found, secret, fleet_id, environ),
                recorded=recorded_made,
                forget=lambda gone: _unrecorded(home, found, gone, environ),
            )
            await _make(admin, planned.steps, progress, hands, stale=full_id if stale else "", address=address)
        except _Stopped as stopped:
            stop = stopped.sentence
        except engine_init.Refused as refused:
            stop = refused.sentence.removeprefix("error: ")
        if progress.ran:
            asking.say("\n".join([f"Sent to {address}, as {who}:", *(f"+ {each}" for each in progress.ran)]))
        made = _own(progress.made)
        wrote = [*early, *progress.wrote]
        try:
            wrote += recorded_made(made) if made else []
        except engine_init.Refused as refused:
            if not stop:
                raise
            stop += f" Its record in made could not be written: {refused.sentence.removeprefix('error: ')}"
        if stop:
            raise engine_init.Refused(stop)
    asking.step("access", "done")
    bridge = typed.bridge if templated else chosen["bridge"]
    typed = dataclasses.replace(typed, node=node, storage=chosen["storage"], bridge=bridge)
    if progress.secret is not None:
        typed = dataclasses.replace(typed, secret=progress.secret, secret_from="the token's secret the API login made")
    return typed, engine_init._Offered(
        made, tuple(progress.ran), progress.secret, tuple(dict.fromkeys(wrote)), fleet_id
    )
