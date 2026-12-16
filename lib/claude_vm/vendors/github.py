"""GitHub's REST API on the one transport: a token's account, an account's profile, its repositories with their pages,
the rate limit, and a GitHub App made from its manifest, its installation and narrowed token (§16.7). Which repositories
are kept is roles/github_projects/library/github_repos.py's. A token is a Secret that no answer, repr or error says: a
public call's error leaves as a fresh copy, with no frame, chain or note below the call, and any failure but GitHub's,
the transport's or an interrupt's is Malformed, naming the call's first request. Thread-safe as the transport is."""

from __future__ import annotations

import copy
import dataclasses
import json
import os
import re
import urllib.parse
from collections.abc import Callable, Iterable, Mapping, Sequence
from types import MappingProxyType
from typing import Any

from ..secret import Secret
from ..text import one_line
from . import trust
from .transport import Answer, Transport, TransportError

__all__ = [
    "Account",
    "Denied",
    "GitHub",
    "GitHubError",
    "Listing",
    "Made",
    "Malformed",
    "Minted",
    "RateLimit",
    "Refused",
    "Repository",
    "Unfollowed",
    "made",
    "narrowed",
    "select",
]

API = "https://api.github.com"
VERSION = "2026-03-10"
ACCEPT = "application/vnd.github+json"
USER_AGENT = "agent-warehouse"
DEADLINE = 60.0
PER_PAGE = 100
PAGES = 1000
WORDS = 200
SHOWN = 200
NAME = re.compile(r"[A-Za-z0-9._-]+")
SURROGATE = re.compile(r"[\ud800-\udfff]")
NEXT_LINK = re.compile(r'<([^>]+)>;\s*rel="next"')
NAMES = ("name", "full_name")
LINKS = ("clone_url", "ssh_url", "default_branch")
FLAGS = ("fork", "archived", "private")
FIELDS = NAMES + LINKS + FLAGS
COUNTS = ("limit", "remaining", "used", "reset")
MINTED = 201
CONVERTED = 201
CODE = re.compile(r"[A-Za-z0-9_-]{1,255}")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,99}")
PEM_ARMOR = "(?:RSA )?PRIVATE " + "KEY-----"
PEM = re.compile(rf"-----BEGIN {PEM_ARMOR}\n[A-Za-z0-9+/=\n]{{1,16384}}-----END {PEM_ARMOR}\n?")
TOKEN = re.compile(r"[!-~]{1,4096}")
EXPIRES = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
DOTS = (".", "..")
READ = MappingProxyType({"contents": "read", "metadata": "read"})
PUSH = MappingProxyType({"contents": "write", "metadata": "read"})


class GitHubError(Exception):
    """A call to GitHub's API refused, in this module's words, which never say a token."""


class Denied(GitHubError):
    """GitHub did not take the token it was sent (401): by its status alone, never its words."""

    def __init__(self, asked: str) -> None:
        self.asked = asked
        super().__init__(f"GitHub did not take the token for {asked} (401)")

    def __reduce__(self) -> tuple[type[Denied], tuple[str]]:
        return type(self), (self.asked,)


class Refused(GitHubError):
    """Any other answer but the call's own: its status and GitHub's words, the token struck from them, made one line
    of plain text. A 3xx is one, never followed."""

    def __init__(self, status: int, reason: str, asked: str) -> None:
        self.status = status
        self.reason = reason
        self.asked = asked
        if 300 <= status < 400:
            said = f"GitHub answered {asked} with a redirect ({status}), which is never followed"
        else:
            said = f"GitHub answered {asked} with {status}" + (f": {reason}" if reason else "")
        super().__init__(said)

    def __reduce__(self) -> tuple[type[Refused], tuple[int, str, str]]:
        return type(self), (self.status, self.reason, self.asked)


class Unfollowed(GitHubError):
    """A page linked its next page to another address than the API's, which is never asked."""

    def __init__(self, asked: str) -> None:
        self.asked = asked
        super().__init__(f"GitHub linked the next page of {asked} to another address than its own: not following it")

    def __reduce__(self) -> tuple[type[Unfollowed], tuple[str]]:
        return type(self), (self.asked,)


class Malformed(GitHubError):
    """GitHub answered 200 with something that is not the answer asked for, which is never quoted."""


@dataclasses.dataclass(frozen=True)
class Account:
    """An account as GitHub gives it: the login in GitHub's spelling, the display name or None, the numeric ID, and
    the type, User or Organization, or None where GitHub gives none."""

    login: str
    name: str | None
    id: int
    type: str | None


@dataclasses.dataclass(frozen=True)
class Repository:
    """A repository kept, with github_repos.py's fields, None or False where GitHub gives none, and whether it is
    empty: no branch to clone."""

    name: str
    full_name: str
    clone_url: str | None
    ssh_url: str | None
    default_branch: str | None
    fork: bool
    archived: bool
    private: bool
    empty: bool


@dataclasses.dataclass(frozen=True)
class Listing:
    """The repositories kept, sorted by name in any case; how many GitHub listed; and the token's own account where a
    token was given, else None."""

    repositories: tuple[Repository, ...]
    total: int
    account: Account | None


@dataclasses.dataclass(frozen=True)
class Minted:
    """A token of a GitHub App's installation as GitHub minted it: the token, its expiry as GitHub wrote it, the
    repositories it is narrowed to, by name, and whether it may push to them (PUSH's permissions, else READ's)."""

    token: Secret
    expires: str
    repositories: tuple[str, ...]
    push: bool = False


@dataclasses.dataclass(frozen=True)
class Made:
    """A GitHub App as the conversion of its manifest's code gave it: its numeric ID, its slug, its private key in
    PEM, and the account GitHub made it under where its answer names one; the client and webhook secrets GitHub sends
    beside them are never kept."""

    id: int
    slug: str
    key: Secret
    owner: str | None = None


@dataclasses.dataclass(frozen=True)
class RateLimit:
    """The caller's core budget as GitHub saw it: the limit, what remains, what was used, the reset's epoch second."""

    limit: int
    remaining: int
    used: int
    reset: int


def select(
    found: Iterable[Mapping[str, Any]],
    include_forks: bool,
    include_archived: bool,
    no_branch: Callable[[Mapping[str, Any]], bool] = lambda repo: False,
) -> list[Repository]:
    """github_repos.py's filter_repos, of repositories _repository took: forks and archived ones out unless asked for,
    each kept with whether it is empty (never pushed, or no_branch, asked only of one GitHub sizes at 0), by name."""
    kept = []
    for repo in found:
        if repo.get("fork") and not include_forks:
            continue
        if repo.get("archived") and not include_archived:
            continue
        empty = repo.get("pushed_at") is None or (repo.get("size") == 0 and no_branch(repo))
        names = (repo["name"], repo["full_name"])
        links = (repo.get("clone_url"), repo.get("ssh_url"), repo.get("default_branch"))
        flags = (bool(repo.get("fork")), bool(repo.get("archived")), bool(repo.get("private")))
        kept.append(Repository(*names, *links, *flags, empty))
    return sorted(kept, key=lambda repo: repo.name.lower())


def _next(link: str | None) -> str | None:
    """The address a Link header gives as rel="next", or None."""
    found = NEXT_LINK.search(link) if link else None
    return found.group(1) if found else None


def _headers(token: Secret | None) -> dict[str, str | tuple[str | Secret, ...]]:
    headers: dict[str, str | tuple[str | Secret, ...]] = {"Accept": ACCEPT, "X-GitHub-Api-Version": VERSION}
    if token is not None:
        headers["Authorization"] = ("Bearer ", token)
    return headers


def _token(token: object) -> Secret | None:
    if token is not None and not isinstance(token, Secret):
        raise TypeError("a token is a Secret")
    return token


def _login(name: object) -> str:
    if not isinstance(name, str) or not name:
        raise ValueError("an account's name is a str, not empty")
    if SURROGATE.search(name):
        raise ValueError("an account's name has no lone surrogate")
    if any(part in DOTS for part in re.split(r"[/\\]", name)):
        raise ValueError("an account's name has no . or .. part")
    return urllib.parse.quote(name, safe="")


def _fresh(error: BaseException) -> BaseException:
    """A copy of error with its words alone, no frame, chain or note; its bare kind where it cannot be copied."""
    try:
        fresh = copy.copy(error)
    except Exception:
        fresh = type(error).__new__(type(error))
    vars(fresh).pop("__notes__", None)
    return fresh


def _split(link: str) -> tuple[urllib.parse.SplitResult, int] | None:
    """link split, and its port; None where the standard library refuses it, whose words would quote it."""
    try:
        parts = urllib.parse.urlsplit(link)
        return parts, parts.port or 443
    except ValueError:
        return None


def _asked(path: str) -> str:
    return f"GET /{path[:SHOWN]}" + ("…" if len(path) > SHOWN else "")


def _json(body: bytes) -> Any:
    try:
        return json.loads(body, parse_constant=lambda name: None)
    except (RecursionError, UnicodeDecodeError, ValueError):
        return None


def _count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _text(value: object) -> bool:
    return value is None or (isinstance(value, str) and SURROGATE.search(value) is None)


def _name(value: object) -> bool:
    return isinstance(value, str) and NAME.fullmatch(value) is not None and value not in DOTS


def _account(found: Any) -> Account | None:
    login = found.get("login") if isinstance(found, dict) else None
    if not isinstance(login, str) or not _name(login.removesuffix("[bot]")):
        return None
    if not _count(found.get("id")) or not _text(found.get("name")) or not _text(found.get("type")):
        return None
    return Account(found["login"], found.get("name"), found["id"], found.get("type"))


def _segment(segment: str) -> bool:
    """Whether a path's segment stays where it is: no . or .., and no slash, once its escapes are read."""
    plain = urllib.parse.unquote(segment)
    return plain not in DOTS and "/" not in plain and "\\" not in plain


def _repository(found: Any) -> bool:
    """Whether a page's item is a repository: its name, and its full name's owner and name either side of a /, each of
    GitHub's characters and neither . nor ..; its other fields of their kinds or not given."""
    if not isinstance(found, dict) or not isinstance(found.get("full_name"), str):
        return False
    owner, _slash, name = found["full_name"].partition("/")
    return (
        _name(found.get("name"))
        and _name(owner)
        and _name(name)
        and all(_text(found.get(link)) for link in LINKS)
        and all(found.get(flag) is None or isinstance(found[flag], bool) for flag in FLAGS)
        and _text(found.get("pushed_at"))
        and (found.get("size") is None or _count(found["size"]))
    )


def _words(answer: Answer, token: Secret | None) -> str:
    """GitHub's words of a refusal, its JSON's message else its status line's, the token struck from them as they came
    and once made plain, then cut."""
    found = _json(answer.body)
    words = found["message"] if isinstance(found, dict) and isinstance(found.get("message"), str) else answer.reason
    words = one_line(token.struck(words) if token is not None else words, None)
    return one_line(token.struck(words) if token is not None else words, WORDS)


class GitHub:
    """The client of GitHub's REST API at base_url (GitHub's, or an Enterprise server's, with its path), verified
    against the computer's certificates and the file tls_ca_file names, through proxy where there is one. Raises
    ValueError for an address that is not https://, and trust.Unusable where the certificates cannot be used."""

    def __init__(
        self, base_url: str = API, tls_ca_file: str | os.PathLike[str] | None = None, proxy: str | None = None
    ) -> None:
        if not isinstance(base_url, str):
            raise TypeError("the API's address is a str")
        self._base = base_url.rstrip("/")
        self._transport = Transport(self._base, context=trust.context(tls_ca_file), user_agent=USER_AGENT, proxy=proxy)
        parts = urllib.parse.urlsplit(self._base)
        self._where = (parts.hostname, parts.port or 443, parts.path.rstrip("/") + "/")

    def __enter__(self) -> GitHub:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        """Close every connection kept: for when no request is in flight."""
        self._transport.close()

    def __repr__(self) -> str:
        return f"GitHub({self._base!r})"

    def _get(
        self, path: str, query: list[tuple[str, Any]] | None, token: Secret | None, asked: str | None = None
    ) -> Answer:
        """The 200 GET path answers; Denied for a 401 to a token, Refused for any other answer, each saying asked,
        the call as its caller wrote it (path where None), never a path GitHub gave."""
        answer = self._transport.request("GET", path, headers=_headers(token), query=query, deadline=DEADLINE)
        if answer.status == 200:
            return answer
        said = _asked(path) if asked is None else asked
        if answer.status == 401 and token is not None:
            raise Denied(said)
        raise Refused(answer.status, _words(answer, token), said)

    def _following(self, link: str, asked: str) -> tuple[str, list[tuple[str, str]]]:
        """The path under the base address, and the query, of a next page; Unfollowed where it is elsewhere."""
        split = _split(link) if link.isascii() and link.isprintable() else None
        if split is None:
            raise Unfollowed(asked)
        parts, port = split
        if parts.scheme != "https" or parts.username is not None or parts.fragment:
            raise Unfollowed(asked)
        if (parts.hostname, port) != self._where[:2] or not parts.path.startswith(self._where[2]):
            raise Unfollowed(asked)
        if not all(_segment(segment) for segment in parts.path.split("/")):
            raise Unfollowed(asked)
        return parts.path[len(self._where[2]) :], urllib.parse.parse_qsl(parts.query, keep_blank_values=True)

    def _pages(self, path: str, query: list[tuple[str, Any]], token: Secret | None) -> list[dict[str, Any]]:
        """Every repository of a listing, each page's next link followed to the API's own address alone."""
        found: list[dict[str, Any]] = []
        asked = _asked(path)
        for _ in range(PAGES):
            answer = self._get(path, query, token, asked)
            page = _json(answer.body)
            if not isinstance(page, list) or not all(_repository(item) for item in page):
                raise Malformed(f"GitHub answered {asked} with something that is not a page of repositories")
            found += page
            link = _next(answer.header("Link"))
            if link is None:
                return found
            path, query = self._following(link, asked)
        raise Malformed(f"GitHub's listing of {asked} ran past {PAGES} pages")

    def _branchless(self, repo: Mapping[str, Any], token: Secret | None) -> bool:
        """Whether GitHub lists no branch for repo; an answer that is not a list of branches says nothing."""
        owner, _slash, name = repo["full_name"].partition("/")
        if not owner or not name:
            return False
        path = f"repos/{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(name, safe='')}/branches"
        answer = self._transport.request(
            "GET", path, headers=_headers(token), query=[("per_page", 1)], deadline=DEADLINE
        )
        return answer.status == 200 and _json(answer.body) == []

    def _held[T](self, asked: str, call: Callable[[], T]) -> T:
        """§16.7: call's GitHub and transport errors, and an interrupt (a BaseException no Exception), raised afresh
        with no frame, chain or note below this one; any other failure Malformed."""
        fresh: BaseException | None = None
        kind = ""
        try:
            return call()
        except (GitHubError, TransportError) as error:
            fresh = _fresh(error)
        except Exception as error:
            kind = type(error).__name__
        except BaseException as error:
            fresh = _fresh(error)
        if fresh is None:
            said = f"GitHub answered {asked}, or a request after it, with what could not be read ({kind})"
            raise Malformed(said) from None
        raise fresh from None

    def _whose(self, token: Secret) -> Account:
        found = _account(_json(self._get("user", None, token).body))
        if found is None:
            raise Malformed(f"GitHub answered {_asked('user')} with something that is not an account")
        return found

    def _profile(self, path: str) -> Account:
        found = _account(_json(self._get(path, None, None).body))
        if found is None:
            raise Malformed(f"GitHub answered {_asked(path)} with something that is not an account")
        return found

    def _listing(
        self, name: str, login: str, token: Secret | None, include_forks: bool, include_archived: bool
    ) -> Listing:
        path, query = f"users/{login}/repos", [("type", "owner"), ("per_page", PER_PAGE)]
        account = self._whose(token) if token is not None else None
        if account is not None and name.isascii() and account.login.lower() == name.lower():
            path, query = "user/repos", [("affiliation", "owner"), ("per_page", PER_PAGE)]
        found = self._pages(path, query, token)
        kept = select(found, include_forks, include_archived, lambda repo: self._branchless(repo, token))
        return Listing(tuple(kept), len(found), account)

    def account(self, token: Secret) -> Account:
        """GET /user: the account token belongs to. Raises Denied where GitHub did not take it, Refused for any other
        answer but a 200, Malformed for a 200 that is no account; TypeError for a token not a Secret."""
        if _token(token) is None:
            raise TypeError("a token is a Secret")
        return self._held(_asked("user"), lambda: self._whose(token))

    def user(self, name: str) -> Account:
        """GET /users/<name>, with no token: the account's public profile. Raises Refused for any answer but a 200, a
        404 for an account GitHub has none of; Malformed for a 200 that is no account (a bot's, name[bot], is);
        ValueError for a name empty or with a . or .. part or a lone surrogate. An interrupt leaves as a fresh copy."""
        path = f"users/{_login(name)}"
        return self._held(_asked(path), lambda: self._profile(path))

    def repositories(
        self, name: str, token: Secret | None = None, include_forks: bool = False, include_archived: bool = False
    ) -> Listing:
        """name's repositories as github_repos.py lists them: every one, private included, where token is name's own
        (its account read first), else the public ones; forks and archived ones out unless asked for. Raises Denied,
        Refused, Malformed, Unfollowed for a next page elsewhere, the transport's errors; ValueError for a name empty or
        with a . or .. part or a lone surrogate. Each, and an interrupt, leaves as a fresh copy, no frame below."""
        login, token = _login(name), _token(token)
        asked = _asked("user" if token is not None else f"users/{login}/repos")
        return self._held(asked, lambda: self._listing(name, login, token, include_forks, include_archived))

    def rate_limit(self, token: Secret | None = None) -> RateLimit:
        """GET /rate_limit: the core budget of token, or of this address with none, which costs none of it. Raises
        Denied, Refused, or Malformed for a 200 that holds no budget."""
        token = _token(token)
        return self._held(_asked("rate_limit"), lambda: self._budget(token))

    def _budget(self, token: Secret | None) -> RateLimit:
        found = _json(self._get("rate_limit", None, token).body)
        resources = found.get("resources") if isinstance(found, dict) else None
        core = resources.get("core") if isinstance(resources, dict) else None
        if not isinstance(core, dict) or not all(_count(core.get(count)) for count in COUNTS):
            raise Malformed(f"GitHub answered {_asked('rate_limit')} with something that is not a rate limit")
        return RateLimit(*(core[count] for count in COUNTS))

    def installation(self, owner: str, jwt: Secret) -> int:
        """GET /users/<owner>/installation with a GitHub App's JWT: the ID of the App's installation on owner's account.
        Raises Denied where GitHub did not take the JWT, Refused for any other answer but a 200 (a 404 where the App is
        not installed there), Malformed for a 200 with no ID; ValueError for a name as user's; TypeError, no Secret."""
        if _token(jwt) is None:
            raise TypeError("a JWT is a Secret")
        path = f"users/{_login(owner)}/installation"
        return self._held(_asked(path), lambda: self._installed(path, jwt))

    def minted(self, jwt: Secret, installation: int, repositories: Sequence[str], push: bool = False) -> Minted:
        """POST /app/installations/<installation>/access_tokens with a GitHub App's JWT: a token narrowed to
        repositories, names of the installation's account, and to PUSH's permissions where push, else READ's. Raises
        Denied, Refused (a 422 for a repository the installation lacks), Malformed for an answer that is not a token
        narrowed to exactly those; ValueError for a name not GitHub's, or no ID; TypeError, a JWT not a Secret."""
        if _token(jwt) is None:
            raise TypeError("a JWT is a Secret")
        if not _count(installation) or installation < 1:
            raise ValueError("an installation is GitHub's numeric ID")
        if isinstance(repositories, str) or not repositories or not all(_name(name) for name in repositories):
            raise ValueError("a token is narrowed to one repository's name or more, each of GitHub's characters")
        path = f"app/installations/{installation}/access_tokens"
        if not isinstance(push, bool):
            raise TypeError("push is True or False")
        return self._held(f"POST /{path}", lambda: self._mint(path, jwt, tuple(repositories), push))

    def converted(self, code: Secret, deadline: float = DEADLINE) -> Made:
        """POST /app-manifests/<code>/conversions within deadline seconds, with no credential but the code GitHub's
        redirect brought: the App the manifest flow made. Raises Refused for any answer but a 201 (a 404 for a code
        spent or past its hour), Malformed for one that is no App; ValueError for a code not of GitHub's characters;
        TypeError, no Secret."""
        if _token(code) is None:
            raise TypeError("a manifest's code is a Secret")
        asked = "POST /app-manifests/<code>/conversions"
        if not CODE.fullmatch(code.reveal()):
            raise ValueError("a manifest's code is of GitHub's characters")
        return self._held(asked, lambda: self._convert(code, asked, deadline))

    def _convert(self, code: Secret, asked: str, deadline: float) -> Made:
        path = f"app-manifests/{code.reveal()}/conversions"
        answer = self._transport.request("POST", path, headers=_headers(None), deadline=deadline)
        if answer.status != CONVERTED:
            raise Refused(answer.status, _words(answer, code), asked)
        found = made(_json(answer.body))
        if found is None:
            raise Malformed(f"GitHub answered {asked} with something that is not an App")
        return found

    def _installed(self, path: str, jwt: Secret) -> int:
        found = _json(self._get(path, None, jwt).body)
        ident = found.get("id") if isinstance(found, dict) else None
        if not isinstance(ident, int) or isinstance(ident, bool) or ident < 1:
            raise Malformed(f"GitHub answered {_asked(path)} with something that is not an installation")
        return ident

    def _mint(self, path: str, jwt: Secret, repositories: tuple[str, ...], push: bool) -> Minted:
        asked = f"POST /{path}"
        body = {"repositories": list(repositories), "permissions": dict(PUSH if push else READ)}
        answer = self._transport.request("POST", path, headers=_headers(jwt), json=body, deadline=DEADLINE)
        if answer.status == 401:
            raise Denied(asked)
        if answer.status != MINTED:
            raise Refused(answer.status, _words(answer, jwt), asked)
        found = narrowed(_json(answer.body), repositories, push)
        if found is None:
            raise Malformed(
                f"GitHub answered {asked} with something that is not a token narrowed to those repositories and"
                " permissions"
            )
        return found


def made(found: Any) -> Made | None:
    """GitHub's answer to a manifest's conversion as a Made, where it holds an App's ID, its slug and an RSA key in
    PEM, with its owner's login where that is GitHub's; None for any other."""
    if not isinstance(found, dict):
        return None
    ident, slug, pem = found.get("id"), found.get("slug"), found.get("pem")
    if not isinstance(ident, int) or isinstance(ident, bool) or ident < 1:
        return None
    if not isinstance(slug, str) or not SLUG.fullmatch(slug):
        return None
    if not isinstance(pem, str) or not PEM.fullmatch(pem):
        return None
    owner = found.get("owner")
    login = owner.get("login") if isinstance(owner, dict) else None
    return Made(ident, slug, Secret(pem), login if isinstance(login, str) and _name(login) else None)


def narrowed(found: Any, repositories: Sequence[str], push: bool = False) -> Minted | None:
    """GitHub's answer to a mint as a Minted, where it is a token whose selection is the repositories named, exactly
    those in any case, and whose permissions are exactly PUSH's where push, else READ's; None for any other, whose
    token is never kept."""
    if not isinstance(found, dict) or found.get("repository_selection") != "selected":
        return None
    token, expires, listed = found.get("token"), found.get("expires_at"), found.get("repositories")
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        return None
    if not isinstance(expires, str) or not EXPIRES.fullmatch(expires) or not isinstance(listed, list):
        return None
    names = [one.get("name") if isinstance(one, dict) else None for one in listed]
    if not all(_name(name) for name in names) or len(names) != len(set(repositories)):
        return None
    if {str(name).lower() for name in names} != {name.lower() for name in repositories}:
        return None
    if found.get("permissions") != dict(PUSH if push else READ):
        return None
    return Minted(Secret(token), expires, tuple(str(name) for name in names), push)
