"""The Proxmox client's access calls: an administrator's login held in memory for one run, what init makes with that
authority, and the reads that say what exists, for init to decide from (docs/architecture/engine/5-pve.md §16.5)."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Mapping
from typing import Any

from ..checks import proxmox_name
from ..schema.patterns import full
from ..secret import Secret, struck_all
from ..text import one_line
from ..vendors.transport import Answer
from . import answers, pin
from .answers import Malformed, ProxmoxError
from .client import ACL_PATH, CSRF, Denied, Proxmox, Refused, Session, Token

__all__ = [
    "Administrator",
    "CodeNeeded",
    "FoundEntry",
    "FoundRole",
    "FoundToken",
    "FoundUser",
    "LoginRefused",
    "login",
]

TICKET = "access/ticket"
# test: tests/unit/test_aw_pve_access.py::test_each_value_is_held_to_its_form_before_anything_is_sent
TOKEN_NAME = re.compile(r"[A-Za-z][A-Za-z0-9._-]+")
PRIVILEGE = re.compile(r"[A-Z][A-Za-z]*(?:\.[A-Z][A-Za-z]*)+")
COMMENT = re.compile(r"[^\x00-\x1f\x7f]*")
CODE = re.compile(r"[0-9]{6,8}")
SENT = re.compile(r"[!-:<-~]+")
KINDS = frozenset({"user", "token", "group"})


class LoginRefused(ProxmoxError):
    """Proxmox did not take the administrator's login: its user, its password or its one-time code."""

    def __init__(self, status: int) -> None:
        self.status = status
        super().__init__(
            f"Proxmox refused the administrator's login ({status}): the user, the password or the one-time code is"
            " not one it takes"
        )


class CodeNeeded(ProxmoxError):
    """The administrator's realm asks a one-time code, and none was given: nothing was made."""

    def __init__(self) -> None:
        super().__init__("Proxmox asks a one-time code of this administrator's realm, and none was given")


@dataclasses.dataclass(frozen=True)
class FoundRole:
    """A role as GET /access/roles lists it: its ID, its privileges, and whether it is Proxmox's own (special)."""

    roleid: str
    privileges: frozenset[str]
    special: bool


@dataclasses.dataclass(frozen=True)
class FoundToken:
    """A user's token as GET /access/users?full=1 lists it: its full ID, its comment, privilege separation and
    expire."""

    id: str
    comment: str
    privsep: bool
    expire: int


@dataclasses.dataclass(frozen=True)
class FoundUser:
    """A user as GET /access/users?full=1 lists it: its ID, its comment and its tokens."""

    userid: str
    comment: str
    tokens: tuple[FoundToken, ...]


@dataclasses.dataclass(frozen=True)
class FoundEntry:
    """An ACL entry as GET /access/acl lists it: its path, its role, whom it is for (a user's ID, a token's full ID or a
    group's) and of which kind, and whether it propagates."""

    path: str
    role: str
    kind: str
    subject: str
    propagate: bool


def _userid(userid: str) -> str:
    if not (isinstance(userid, str) and "@" in userid and full("token_user", userid)):
        raise ValueError("a user is user@realm, of the names Proxmox gives")
    return userid


def _token_name(name: str) -> str:
    if not (isinstance(name, str) and TOKEN_NAME.fullmatch(name)):
        raise ValueError("a token's name is a letter and then letters, digits, dots, underscores and hyphens")
    return name


def _roleid(roleid: str) -> str:
    if not (isinstance(roleid, str) and roleid and full("proxmox_id", roleid)):
        raise ValueError("a role's ID is a name as Proxmox gives one")
    return roleid


def _pool(poolid: str) -> str:
    if not proxmox_name(poolid, "pool"):
        raise ValueError("a pool is named as Proxmox names one")
    return poolid


def _comment(comment: str) -> str:
    if not (isinstance(comment, str) and COMMENT.fullmatch(comment)):
        raise ValueError("a comment is one line of text")
    return comment


def _privileges(privileges: Iterable[str]) -> str:
    held = sorted(set(privileges)) if not isinstance(privileges, str) else [privileges]
    if not held or not all(isinstance(one, str) and PRIVILEGE.fullmatch(one) for one in held):
        raise ValueError("a role's privileges are one or more, each named as Proxmox names one (VM.Audit)")
    return ",".join(held)


def _subject(subject: str) -> tuple[str, str]:
    user, mark, name = subject.partition("!") if isinstance(subject, str) else ("", "", "")
    _userid(user)
    return ("tokens", f"{user}!{_token_name(name)}") if mark else ("users", user)


def _answer(code: Secret) -> Secret:
    """The second step's password for a one-time code: totp:<code>, the code read here alone and wrapped again."""
    if not isinstance(code, Secret):
        raise TypeError("a one-time code is a Secret")
    plain = code.reveal()
    if not CODE.fullmatch(plain):
        raise ValueError("a one-time code is six to eight digits")
    return Secret(f"totp:{plain}")


def _sendable(value: Any) -> Secret | None:
    return Secret(value) if isinstance(value, str) and SENT.fullmatch(value) else None


def _signed(body: bytes) -> tuple[bool, Secret | None, Secret | None] | None:
    """A login's 200: whether it asks a one-time code, its ticket, its CSRF value, each a Secret or None; None for no
    object. In a frame of its own, so that no frame an error is raised through holds the ticket plain."""
    try:
        found = answers.data(body, TICKET)
    except Malformed:
        return None
    if not isinstance(found, Mapping):
        return None
    return bool(found.get("NeedTFA")), _sendable(found.get("ticket")), _sendable(found.get(CSRF))


def _minted(body: bytes, full_id: str) -> Token | None:
    """A token's making or regeneration's 200 as a Token, or None where it holds no secret for full_id. In a frame of
    its own, so that no frame an error is raised through holds the secret plain."""
    try:
        found = answers.data(body, "a token's secret")
    except Malformed:
        return None
    secret = _sendable(found.get("value")) if isinstance(found, Mapping) else None
    if secret is None or found.get("full-tokenid") != full_id:
        return None
    return Token(full_id, secret)


def _entries(value: Any, asked: str) -> list[Mapping[str, Any]]:
    if not isinstance(value, list) or not all(isinstance(one, Mapping) for one in value):
        raise Malformed(f"Proxmox answered {asked} with no list of objects")
    return value


def _text(entry: Mapping[str, Any], key: str, asked: str, empty: bool = True) -> str:
    value = entry.get(key, "" if empty else None)
    if not isinstance(value, str) or not (value or empty):
        raise Malformed(f"Proxmox answered {asked} with an entry whose {key} is no text")
    return value


def _number(entry: Mapping[str, Any], key: str, asked: str) -> int:
    value = entry.get(key, 0)
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int):
        raise Malformed(f"Proxmox answered {asked} with an entry whose {key} is no number")
    return value


def _role(entry: Mapping[str, Any]) -> FoundRole:
    asked = "GET access/roles"
    privileges = frozenset(one for one in _text(entry, "privs", asked).split(",") if one)
    return FoundRole(_text(entry, "roleid", asked, empty=False), privileges, bool(_number(entry, "special", asked)))


def _user(entry: Mapping[str, Any]) -> FoundUser:
    asked = "GET access/users"
    userid = _text(entry, "userid", asked, empty=False)
    listed = entry.get("tokens")
    tokens = tuple(
        FoundToken(
            f"{userid}!{_text(one, 'tokenid', asked, empty=False)}",
            _text(one, "comment", asked),
            bool(_number(one, "privsep", asked)),
            _number(one, "expire", asked),
        )
        for one in _entries([] if listed is None else listed, asked)
    )
    return FoundUser(userid, _text(entry, "comment", asked), tokens)


def _entry(entry: Mapping[str, Any]) -> FoundEntry:
    asked = "GET access/acl"
    kind = _text(entry, "type", asked, empty=False)
    if kind not in KINDS:
        raise Malformed(f"Proxmox answered {asked} with an entry of no kind it grants to")
    return FoundEntry(
        _text(entry, "path", asked, empty=False),
        _text(entry, "roleid", asked, empty=False),
        kind,
        _text(entry, "ugid", asked, empty=False),
        bool(_number(entry, "propagate", asked)),
    )


class Administrator(Proxmox):
    """The client with an administrator's authority for one run: a Session its login made (login, renew), or an
    administrator's Token. Each write is sent once and answers nothing but what it says; init decides from the reads
    which to send, and this class decides nothing (§16.5)."""

    def __init__(self, url: str, pinned: pin.Pin, token: Token | None = None, proxy: str | None = None) -> None:
        super().__init__(url, pinned, token, proxy)

    def ticket(self, user: str, password: Secret, one_time_code: Secret | None = None) -> Session:
        """POST access/ticket for user with password, and the second step with one_time_code where the realm asks
        one: the Session. LoginRefused where Proxmox does not take them, CodeNeeded where a code is asked and none
        given, each with nothing made."""
        user = _userid(user)
        if not isinstance(password, Secret) or not isinstance(one_time_code, Secret | None):
            raise TypeError("a password and a one-time code are each a Secret")
        given = _answer(one_time_code) if one_time_code is not None else None
        asks, ticket, csrf = self._ticket({"username": user, "password": password, "new-format": 1}, (password,))
        if asks:
            if given is None:
                raise CodeNeeded()
            if ticket is None:
                raise Malformed("Proxmox answered the login with no ticket it could be sent back as")
            form = {"username": user, "tfa-challenge": ticket, "password": given, "new-format": 1}
            asks, ticket, csrf = self._ticket(form, (password, ticket, given))
        if asks:
            raise Malformed("Proxmox asked a second one-time code of the administrator's login")
        if ticket is None or csrf is None:
            raise Malformed("Proxmox answered the login with no ticket and CSRF value it could be sent back as")
        return Session(user, ticket, csrf)

    def _ticket(
        self, form: Mapping[str, Any], secrets: tuple[Secret, ...]
    ) -> tuple[bool, Secret | None, Secret | None]:
        asked = f"POST {TICKET}"
        answer = self._request("POST", TICKET, form=form)
        if answer.status in (401, 403):
            raise LoginRefused(answer.status)
        if answer.status != 200:
            said = one_line(struck_all(self._words(struck_all(answer.reason, secrets), None), secrets), 200)
            raise Refused(answer.status, said, asked)
        signed = _signed(answer.body)
        del answer
        if signed is None:
            raise Malformed(f"Proxmox answered {asked} with no object")
        return signed

    def hold(self, session: Session) -> None:
        """Send session from now on: a login's, or its renewal's in place of the one before. Never in place of a
        token."""
        if not isinstance(session, Session):
            raise TypeError("an administrator's client holds a Session")
        with self._lock:
            if isinstance(self._token, Token):
                raise TypeError("a client sent with a token holds no session in its place")
            self._token = session
            self._said = f"Proxmox(session={session.user!r})"

    def renew(self) -> None:
        """A new ticket for the session held, its ticket sent as the password, held from now on: a ticket lasts two
        hours. The one before is still taken by Proxmox until it ends."""
        held = self._token
        if not isinstance(held, Session):
            raise TypeError("only a session is renewed")
        self.hold(self.ticket(held.user, held.ticket))

    def _sent(self, method: str, path: str, form: Mapping[str, Any] | None = None) -> Answer:
        self.version()
        asked = f"{method} {path}"
        answer = self._request(method, path, form=form)
        if answer.status == 200:
            return answer
        if answer.status in (401, 403):
            raise Denied(answer.status, asked)
        raise Refused(answer.status, self._words(answer.reason, 200), asked)

    def _administer(self, method: str, path: str, form: Mapping[str, Any] | None = None) -> Any:
        return answers.data(self._sent(method, path, form).body, f"{method} {path}")

    def _mint(self, method: str, userid: str, name: str, form: Mapping[str, Any]) -> Token:
        path = self._token_path(userid, name)
        answer = self._sent(method, path, form)
        token = _minted(answer.body, f"{userid}!{name}")
        del answer
        if token is None:
            raise Malformed(f"Proxmox answered {method} {path} with no secret for that token")
        return token

    def pool_make(self, poolid: str, comment: str) -> None:
        """POST pools: the pool, with its comment."""
        self._administer("POST", "pools", {"poolid": _pool(poolid), "comment": _comment(comment)})

    def pool_comment(self, poolid: str, comment: str) -> None:
        """PUT pools: the pool's comment, in place of the one it has."""
        self._administer("PUT", "pools", {"poolid": _pool(poolid), "comment": _comment(comment)})

    def role_make(self, roleid: str, privileges: Iterable[str]) -> None:
        """POST access/roles: the role, holding privileges."""
        self._administer("POST", "access/roles", {"roleid": _roleid(roleid), "privs": _privileges(privileges)})

    def role_append(self, roleid: str, privileges: Iterable[str]) -> None:
        """PUT access/roles/<roleid> with append: privileges added to the role's, none taken away."""
        self._administer("PUT", f"access/roles/{_roleid(roleid)}", {"privs": _privileges(privileges), "append": 1})

    def user_make(self, userid: str, comment: str) -> None:
        """POST access/users: the user, with its comment and no password."""
        self._administer("POST", "access/users", {"userid": _userid(userid), "comment": _comment(comment)})

    def acl_set(self, path: str, role: str, subject: str) -> None:
        """PUT access/acl: role granted subject, a user's ID or a token's full ID, on path, propagating."""
        if not (isinstance(path, str) and ACL_PATH.fullmatch(path)):
            raise ValueError("an ACL path is / or its parts, each a name Proxmox gives")
        key, whom = _subject(subject)
        self._administer("PUT", "access/acl", {"path": path, "roles": _roleid(role), key: whom})

    def acl_delete(self, path: str, role: str, subject: str) -> None:
        """PUT access/acl with delete: role taken from subject, a user's ID or a token's full ID, on path."""
        if not (isinstance(path, str) and ACL_PATH.fullmatch(path)):
            raise ValueError("an ACL path is / or its parts, each a name Proxmox gives")
        key, whom = _subject(subject)
        self._administer("PUT", "access/acl", {"path": path, "roles": _roleid(role), key: whom, "delete": 1})

    def token_make(self, userid: str, name: str, comment: str, privsep: bool = True) -> Token:
        """POST access/users/<userid>/token/<name>: the token, its secret, which Proxmox says once, a Secret at once."""
        return self._mint("POST", userid, name, {"privsep": int(bool(privsep)), "comment": _comment(comment)})

    def token_regenerate(self, userid: str, name: str) -> Token:
        """PUT access/users/<userid>/token/<name> with regenerate: its new secret, the old one refused from now on, its
        settings and grants kept."""
        return self._mint("PUT", userid, name, {"regenerate": 1})

    def token_delete(self, userid: str, name: str) -> None:
        """DELETE access/users/<userid>/token/<name>: the token alone, its grants left in user.cfg (acl_delete)."""
        self._administer("DELETE", self._token_path(userid, name))

    @staticmethod
    def _token_path(userid: str, name: str) -> str:
        return f"access/users/{_userid(userid)}/token/{_token_name(name)}"

    def roles(self) -> tuple[FoundRole, ...]:
        """GET access/roles: every role, with its privileges."""
        return tuple(_role(one) for one in _entries(self._get("access/roles"), "GET access/roles"))

    def users(self) -> tuple[FoundUser, ...]:
        """GET access/users with full: every user, with its comment and its tokens."""
        listed = self._get("access/users", {"full": "1"})
        return tuple(_user(one) for one in _entries(listed, "GET access/users"))

    def acl(self) -> tuple[FoundEntry, ...]:
        """GET access/acl: every ACL entry."""
        return tuple(_entry(one) for one in _entries(self._get("access/acl"), "GET access/acl"))


def login(
    url: str,
    pinned: pin.Pin,
    user: str,
    password: Secret,
    one_time_code: Secret | None = None,
    proxy: str | None = None,
) -> Administrator:
    """The administrator's client at url, its connections verified as pinned says, holding the session user's login
    gave, held in memory for the run: Administrator.ticket's refusals, the client closed first."""
    admin = Administrator(url, pinned, None, proxy)
    try:
        admin.hold(admin.ticket(user, password, one_time_code))
    except BaseException:
        admin.close()
        raise
    return admin
