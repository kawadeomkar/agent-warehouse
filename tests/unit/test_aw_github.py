"""GitHub's REST calls (lib/claude_vm/vendors/github.py; docs/architecture/engine/7-vendors.md §16.7).

Every call goes to the fake GitHub (tests/molecule/fake_github_api.py) over TLS, serving a certificate that
tests/unit/pki.py made, whose CA the client is given as the setting tls_ca_file gives one; the fake keeps every request
made of it, with its version header and the login its token belongs to (/fake/asked). The cases of
tests/unit/test_github_repos.py are carried by name, each against the fake where what goes on the wire is the point, and
through a stand-in transport where the answer is one the fake never gives; two are carried under a name of their own,
where the engine's rule is another (a token over plain http, and one with a trailing newline). The machine's listing
(guest/layer2/clones.py's LISTING, which K28 made of that module) and the client list the same fake alike. The rules
with a test of their own: `bad-token` is the typed refusal, every request carries the version header, no exception, log
line or repr says the token, and a page that links its next page to another address is never followed.
"""

from __future__ import annotations

import copy
import dataclasses
import io
import itertools
import json
import logging
import pickle
import ssl
import sys
import traceback
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from aw_kit import searched_for
from harness import FAKES, _start
from pki import proxmox_pki
from test_aw_transport import _said

from claude_vm.guest.layer2 import clones
from claude_vm.secret import MARK, Secret
from claude_vm.vendors import github
from claude_vm.vendors.github import (
    VERSION,
    Account,
    Denied,
    GitHub,
    Listing,
    Malformed,
    RateLimit,
    Refused,
    Repository,
    Unfollowed,
    select,
)
from claude_vm.vendors.transport import Answer, NotMade, Transport, Unreachable

# The module's certificate authority, cheap enough to make again on each worker (tests/unit/conftest.py).
EACH_WORKER = {"pki"}
FAKE = FAKES / "fake_github_api.py"
# The fake's account, and its repositories: two of each kind it serves, so that every listing runs to several of its
# pages of two.
USERNAME = "dev"
ACCOUNT = Account(USERNAME, "Molecule Tester", 4242, "User")
SPECS = (
    "Zeta",
    "alpha",
    "forked:fork",
    "old:archived",
    "never:empty",
    "fresh:fresh",
    "secret:private",
    "draft:private:fresh",
)
PUBLIC = 6
TOKEN = "unit-test-github-token-value"
# The one token the fake refuses.
BAD_TOKEN = "bad-token"
# A secret no output may show: low in entropy, so that gitleaks takes it for no key.
CANARY = "unit-test-github-canary-value"
API = "https://api.github.test"


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    return proxmox_pki(tmp_path_factory.mktemp("pki"), key_usage=True)


@dataclasses.dataclass
class Fake:
    """The fake GitHub at base, over TLS with the certificate pki made; ca, the file of its CA."""

    base: str
    ca: Path

    def asked(self) -> list[dict]:
        """Every request made of the API, read through a context of the fake's CA alone."""
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=self.ca)
        with Transport(self.base, context=context, user_agent="test") as reader:
            return json.loads(reader.request("GET", "fake/asked").body)

    def paths(self) -> list[str]:
        return [one["path"] for one in self.asked()]

    def client(self, base: str | None = None) -> GitHub:
        return GitHub(base or self.base, tls_ca_file=self.ca)


@pytest.fixture
def fake(tmp_path, pki):
    ca = tmp_path / "ca.pem"
    ca.write_text(pki["ca"])
    server, port = _start(FAKE, "--tls", str(pki["cert"]), str(pki["key"]), USERNAME, str(tmp_path / "git"), *SPECS)
    try:
        yield Fake(f"https://127.0.0.1:{port}", ca)
    finally:
        server.terminate()
        server.wait(timeout=10)


def repo(name, **overrides):
    """A repository as GitHub lists one, with a field the listing drops."""
    data = {
        "name": name,
        "full_name": f"octo/{name}",
        "clone_url": f"https://github.com/octo/{name}.git",
        "ssh_url": f"git@github.com:octo/{name}.git",
        "default_branch": "main",
        "fork": False,
        "archived": False,
        "private": False,
        "pushed_at": "2026-01-01T00:00:00Z",
        "html_url": f"https://github.com/octo/{name}",
    }
    data.update(overrides)
    return data


class _Answers:
    """A transport that answers each request with the next of answers, or raises it, and keeps what each was asked."""

    def __init__(self, *given: Answer | BaseException) -> None:
        self.given = list(given)
        self.asked: list = []

    def request(self, method: str, path: str, **kwargs) -> Answer:
        self.asked.append((method, path, kwargs.get("query"), kwargs.get("headers")))
        one = self.given.pop(0)
        if isinstance(one, BaseException):
            raise one
        return one

    def close(self) -> None:
        pass


def _below(error: BaseException) -> BaseException:
    """error with its traceback from the call down, the test's own frame left out."""
    return error.with_traceback(error.__traceback__.tb_next if error.__traceback__ else None)


def _ok(body, link: str | None = None) -> Answer:
    payload = body if isinstance(body, bytes) else json.dumps(body).encode()
    return Answer(200, (("Link", link),) if link else (), payload, "OK")


def _stand_in(*given: Answer | BaseException, base: str = API) -> tuple[GitHub, _Answers]:
    client = GitHub(base)
    answers = _Answers(*given)
    client._transport = answers  # type: ignore[assignment]
    return client, answers


# ------------------------------------------------------------------------------------------- the helpers ----


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, None),
        ("", None),
        ('<https://x/repos?page=2>; rel="next", <https://x/repos?page=5>; rel="last"', "https://x/repos?page=2"),
        ('<https://x/repos?page=1>; rel="prev", <https://x/repos?page=1>; rel="first"', None),
        ('<https://x/a?page=3>;rel="next"', "https://x/a?page=3"),
    ],
)
def test_parse_next_link(header, expected) -> None:
    assert github._next(header) == expected


def test_filter_repos_drops_forks_and_archived_by_default() -> None:
    repos = [repo("b"), repo("a", fork=True), repo("c", archived=True)]
    assert [r.name for r in select(repos, False, False)] == ["b"]
    assert [r.name for r in select(repos, True, False)] == ["a", "b"]
    assert [r.name for r in select(repos, False, True)] == ["b", "c"]


def test_filter_repos_returns_only_known_fields_sorted_case_insensitively() -> None:
    result = select([repo("Zeta"), repo("alpha")], False, False)
    assert [r.name for r in result] == ["alpha", "Zeta"]
    assert tuple(field.name for field in dataclasses.fields(Repository)) == github.FIELDS + ("empty",)
    assert github.FIELDS == clones.FIELDS


def test_filter_repos_flags_never_pushed_repositories_as_empty() -> None:
    result = select([repo("fresh", pushed_at=None), repo("used")], False, False)
    assert [(r.name, r.empty) for r in result] == [("fresh", True), ("used", False)]


def test_filter_repos_asks_for_branches_only_of_a_repository_sized_at_zero() -> None:
    asked = []

    def no_branch(entry):
        asked.append(entry["name"])
        return entry["name"] == "created"

    repos = [repo("created", size=0), repo("unsized", size=0), repo("sized", size=12), repo("never", pushed_at=None)]
    result = select(repos, False, False, no_branch)

    assert [(r.name, r.empty) for r in result] == [
        ("created", True),
        ("never", True),
        ("sized", False),
        ("unsized", False),
    ]
    assert asked == ["created", "unsized"]


def test_the_selection_is_github_repos_py_s_and_the_machine_s_listing_s() -> None:
    """The one decision, held equal where it is written twice: the listing on a machine (guest/layer2/clones.py, which
    K28 made of github_repos.py), and this client, for every kind of repository and both switches."""
    repos = [
        repo("created", size=0),
        repo("unsized", size=0),
        repo("Sized", size=12),
        repo("never", pushed_at=None),
        repo("forked", fork=True, size=0),
        repo("old", archived=True),
        repo("both", fork=True, archived=True, private=True),
    ]

    def no_branch(entry):
        return entry["name"] == "created"

    for forks, archived in itertools.product((False, True), repeat=2):
        ours = [dataclasses.asdict(r) for r in select(repos, forks, archived, no_branch)]
        assert ours == clones.filter_repos(repos, forks, archived, no_branch)


def test_build_headers_with_and_without_token() -> None:
    token = Secret(TOKEN)
    assert github._headers(None) == {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": VERSION}
    assert github._headers(token)["Authorization"] == ("Bearer ", token)
    assert github._headers(token)["Authorization"][1] is token


# --------------------------------------------------------------------------------------- against the fake ----


def test_lists_public_repos_with_pagination(fake) -> None:
    with fake.client() as client:
        listing = client.repositories(USERNAME)

    assert listing.total == PUBLIC
    assert [r.name for r in listing.repositories] == ["alpha", "fresh", "never", "Zeta"]
    assert listing.account is None
    asked = fake.asked()
    listed = [one["path"] for one in asked if "/repos?" in one["path"]]
    assert listed == [
        "/users/dev/repos?type=owner&per_page=100",
        "/users/dev/repos?per_page=2&page=2",
        "/users/dev/repos?per_page=2&page=3",
    ]
    assert {one["account"] for one in asked} == {None}


def test_the_account_is_not_fetched_unless_asked(fake) -> None:
    with fake.client() as client:
        client.repositories(USERNAME)
    assert not [path for path in fake.paths() if path in ("/user", f"/users/{USERNAME}")]


def test_returns_the_account_without_extra_fields_when_asked(fake) -> None:
    with fake.client() as client:
        assert client.user(USERNAME) == ACCOUNT
        assert client.account(Secret(TOKEN)) == ACCOUNT
    assert fake.paths() == [f"/users/{USERNAME}", "/user"]


def test_an_account_without_a_display_name_reports_none() -> None:
    client, _ = _stand_in(_ok({"login": "octo", "id": 1, "type": "User"}))
    assert client.user("octo") == Account("octo", None, 1, "User")


def test_an_organization_says_so(fake) -> None:
    with fake.client() as client:
        assert client.user("acme-org") == Account("acme-org", "Acme", 99, "Organization")


def test_uses_authenticated_endpoint_when_token_matches_user(fake) -> None:
    with fake.client() as client:
        listing = client.repositories("DEV", Secret(TOKEN))

    assert [r.name for r in listing.repositories] == ["alpha", "draft", "fresh", "never", "secret", "Zeta"]
    assert [r.private for r in listing.repositories if r.name in ("draft", "secret")] == [True, True]
    assert listing.total == len(SPECS) and listing.account == ACCOUNT
    paths = fake.paths()
    assert paths[:2] == ["/user", "/user/repos?affiliation=owner&per_page=100"]
    assert {one["account"] for one in fake.asked()} == {USERNAME}


def test_token_for_other_user_falls_back_to_public_listing_and_names_its_own_account(fake) -> None:
    with fake.client() as client:
        listing = client.repositories("acme-org", Secret(TOKEN))
    assert listing == Listing((), 0, ACCOUNT)
    assert fake.paths() == ["/user", "/users/acme-org/repos?type=owner&per_page=100"]


def test_a_token_with_a_trailing_newline_is_never_sent_and_never_said(fake, caplog, capsys) -> None:
    """test_github_repos.py's test_a_token_with_a_trailing_newline_is_sent_without_it_and_masked: the module strips
    the token; here it is a Secret this module never reads, and the transport refuses the header before anything is
    sent, saying none of it."""
    with fake.client() as client, pytest.raises(NotMade) as refused:
        client.account(Secret(f"{CANARY}\n"))
    assert fake.paths() == []
    assert CANARY not in "\n".join(_said(refused.value, caplog, capsys))


def test_custom_api_url_and_trailing_slash(fake) -> None:
    with fake.client(f"{fake.base}/") as client:
        assert client.repositories(USERNAME).total == PUBLIC
        assert repr(client) == f"GitHub({fake.base!r})"
    client, _ = _stand_in(_ok([]), base="https://ghe.example.test/api/v3/")
    assert client.repositories("octo").total == 0
    assert repr(client) == "GitHub('https://ghe.example.test/api/v3')"


def test_a_listing_that_fails_is_reported() -> None:
    rows = [
        (Answer(403, (), b'{"message": "rate limit exceeded"}', "Forbidden"), Refused, "with 403: rate limit exceeded"),
        (_ok({"oops": True}), Malformed, "not a page of repositories"),
        (_ok([{"name": 1}]), Malformed, "not a page of repositories"),
        # A full name GitHub never gives, whose branches would be asked outside the API's path.
        (_ok([repo("x", full_name="../..")]), Malformed, "not a page of repositories"),
        (_ok([repo("x", full_name="octo/..")]), Malformed, "not a page of repositories"),
        (_ok([repo("x", full_name="../octo")]), Malformed, "not a page of repositories"),
        (_ok([repo("x", full_name="octo/../../login")]), Malformed, "not a page of repositories"),
        (_ok([repo("x", full_name="octo/..\\..\\login")]), Malformed, "not a page of repositories"),
        (_ok([repo("x", full_name="octo")]), Malformed, "not a page of repositories"),
        # Of GitHub's characters alone: a lone surrogate's quote would raise an error that says the name.
        (_ok([repo("x", full_name="octo/\ud800", size=0)]), Malformed, "not a page of repositories"),
        (_ok([repo("x", full_name="octo/we ird")]), Malformed, "not a page of repositories"),
        (_ok([repo("x", default_branch="\ud800")]), Malformed, "not a page of repositories"),
        (Unreachable("connection refused"), Unreachable, "connection refused"),
        (_ok(b"<html>captive portal</html>"), Malformed, "not a page of repositories"),
        (Answer(502, (), b"Bad Gateway", "Bad Gateway"), Refused, "with 502: Bad Gateway"),
    ]
    for given, kind, said in rows:
        client, _ = _stand_in(given)
        with pytest.raises(kind) as failed:
            client.repositories("octo")
        assert said in str(failed.value)
        assert "GET /users/octo/repos" in str(failed.value) or kind is Unreachable
    kept = ["octo/.github", "octo/.dotfiles", "octo/a..b", "Octo-Org/My.Repo_name-1"]
    client, _ = _stand_in(_ok([repo("x", full_name=full_name) for full_name in kept]))
    assert client.repositories("octo").total == 4
    client, _ = _stand_in(_ok([repo("x", size=0)]), _ok([{"name": "\ud800"}]))
    assert [found.empty for found in client.repositories("octo").repositories] == [False]
    for name in ("..", "../../login", "x/../..", "..\\x"):
        with pytest.raises(ValueError, match=r"no \. or \.\. part"):
            client.repositories(name)


def test_unknown_user_is_reported(fake) -> None:
    with fake.client() as client, pytest.raises(Refused) as refused:
        client.user("nobody")
    assert refused.value.status == 404
    assert str(refused.value) == "GitHub answered GET /users/nobody with 404: Not Found"


def test_per_page_is_clamped() -> None:
    """The module clamps a per_page it is given to 1..100; the client takes none, and asks for GitHub's most."""
    client, answers = _stand_in(_ok([]), _ok([]))
    client.repositories("octo")
    client.repositories("octo", include_forks=True)
    assert [query for _, _, query, _ in answers.asked] == [[("type", "owner"), ("per_page", 100)]] * 2


def test_include_archived_through_module_entry_point(fake) -> None:
    with fake.client() as client:
        listing = client.repositories(USERNAME, include_archived=True)
    assert [r.name for r in listing.repositories] == ["alpha", "fresh", "never", "old", "Zeta"]


def test_a_repository_created_with_no_commit_is_listed_as_empty(fake) -> None:
    with fake.client() as client:
        listing = client.repositories(USERNAME)
    empty = {r.name: r.empty for r in listing.repositories}
    assert empty == {"alpha": False, "fresh": True, "never": True, "Zeta": False}
    assert [path for path in fake.paths() if "/branches" in path] == ["/repos/dev/fresh/branches?per_page=1"]


def test_a_branches_answer_that_fails_leaves_the_repository_to_clone() -> None:
    limited = Answer(403, (), b'{"message": "API rate limit exceeded"}', "Forbidden")
    client, answers = _stand_in(_ok([repo("created", size=0)]), limited)
    assert [(r.name, r.empty) for r in client.repositories("octo").repositories] == [("created", False)]
    assert answers.asked[-1][:3] == ("GET", "repos/octo/created/branches", [("per_page", 1)])


def test_branches_are_asked_of_the_api_with_the_token(fake) -> None:
    with fake.client() as client:
        listing = client.repositories(USERNAME, Secret(TOKEN))
    assert {r.name: r.empty for r in listing.repositories if r.private} == {"draft": True, "secret": False}
    branches = [one for one in fake.asked() if "/branches" in one["path"]]
    assert [(one["path"], one["account"]) for one in branches] == [
        ("/repos/dev/fresh/branches?per_page=1", USERNAME),
        ("/repos/dev/draft/branches?per_page=1", USERNAME),
    ]


def test_username_is_url_escaped(fake) -> None:
    with fake.client() as client:
        with pytest.raises(Refused):
            client.user("we/ird?x")
        with pytest.raises(Refused):
            client.repositories("we/ird?x")
    assert fake.paths() == ["/users/we%2Fird%3Fx", "/users/we%2Fird%3Fx/repos?type=owner&per_page=100"]


def test_bad_token_is_reported_from_user_lookup(fake) -> None:
    """`bad-token` is the typed refusal, by GitHub's 401 alone, from each call that sends a token, and nothing is
    listed past it."""
    with fake.client() as client:
        with pytest.raises(Denied) as denied:
            client.account(Secret(BAD_TOKEN))
        assert str(denied.value) == "GitHub did not take the token for GET /user (401)"
        with pytest.raises(Denied) as listed:
            client.repositories(USERNAME, Secret(BAD_TOKEN))
        assert str(listed.value) == str(denied.value)
        with pytest.raises(Denied, match="GET /rate_limit"):
            client.rate_limit(Secret(BAD_TOKEN))
    assert fake.paths() == ["/user", "/user", "/rate_limit"]


def test_token_over_plain_http_is_refused_loopback_too() -> None:
    """test_github_repos.py's test_token_over_plain_http_is_refused_except_loopback: the one transport takes an
    https:// address alone, loopback's too, so no token ever goes in the clear."""
    for base in ("http://127.0.0.1:8000", "http://ghe.example.test"):
        with pytest.raises(ValueError, match="https:// address only"):
            GitHub(base)


def test_invalid_scheme_is_refused() -> None:
    with pytest.raises(ValueError, match="https:// address only"):
        GitHub("ftp://api.github.com")
    with pytest.raises(TypeError):
        GitHub(None)  # type: ignore[arg-type]


# -------------------------------------------------------------------------------------- the card's own rules ----


@pytest.mark.parametrize(
    "given",
    [
        {},
        {"token": TOKEN},
        # Every kind kept: forks and archived ones, the branches asked of each fresh one, private or public.
        {"token": TOKEN, "include_forks": True, "include_archived": True},
    ],
    ids=["no token", "a token", "a token, every kind"],
)
def test_the_machine_s_listing_and_the_client_list_the_same_fake_alike(fake, monkeypatch, capsys, given) -> None:
    """The machine's listing run here as layer 2 runs it there - asked by its one argument, the token on its standard
    input, its opener trusting the fake's CA - its repositories put through the engine's selection, as the step puts
    them; and the client, on the same fake, with the same token and switches."""
    flags = {key: value for key, value in given.items() if key.startswith("include_")}
    namespace: dict = {"__name__": "listing"}
    exec(compile(clones.LISTING, "listing", "exec"), namespace)
    trusted = urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(fake.ca)))
    monkeypatch.setitem(namespace, "OPENER", urllib.request.build_opener(namespace["Unfollowed"], trusted))
    asked = {
        "api_url": fake.base,
        "username": USERNAME,
        "account": False,
        "include_forks": False,
        "include_archived": False,
    }
    asked.update(flags)
    monkeypatch.setattr(sys, "argv", ["listing", json.dumps(asked)])
    monkeypatch.setattr(sys, "stdin", io.StringIO(given.get("token", "")))
    namespace["main"]()
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    machine = clones.filter_repos(
        [line["repo"] for line in lines[:-1]], asked["include_forks"], asked["include_archived"], clones.no_branch
    )
    token = Secret(given["token"]) if "token" in given else None
    with fake.client() as client:
        listing = client.repositories(USERNAME, token, **flags)

    assert [dataclasses.asdict(r) for r in listing.repositories] == machine
    assert listing.total == lines[-1]["total"]
    assert (dataclasses.asdict(listing.account) if listing.account else {}) == lines[-1]["user"]
    versions = [one["version"] for one in fake.asked()]
    assert versions == ["2022-11-28"] * (len(versions) // 2) + [VERSION] * (len(versions) // 2)


def test_every_request_carried_the_version_header(fake) -> None:
    with fake.client() as client:
        client.account(Secret(TOKEN))
        client.user(USERNAME)
        client.repositories(USERNAME, Secret(TOKEN), True, True)
        client.rate_limit(Secret(TOKEN))
        client.rate_limit()
    asked = fake.asked()
    assert len(asked) > 10
    assert {one["version"] for one in asked} == {VERSION} == {"2026-03-10"}


def test_the_rate_limit_is_read_and_costs_none_of_it(fake) -> None:
    with fake.client() as client:
        assert client.rate_limit() == RateLimit(60, 60, 0, 4102444800)
        client.account(Secret(TOKEN))
        assert client.rate_limit(Secret(TOKEN)) == RateLimit(5000, 4999, 1, 4102444800)
        assert client.rate_limit(Secret(TOKEN)).used == 1
    truthful = {"limit": True, "remaining": 1, "used": 0, "reset": 0}
    for body in ({"resources": {"core": {"limit": 5000}}}, {"resources": []}, [], {"resources": {"core": truthful}}):
        client, _ = _stand_in(_ok(body))
        with pytest.raises(Malformed, match="not a rate limit"):
            client.rate_limit()


def test_a_page_that_links_to_another_address_is_never_followed() -> None:
    """test_github_repos.py's test_a_next_page_on_another_host_or_scheme_is_never_asked_for, and every other part of
    an address that takes the token elsewhere: the token goes with every page."""
    elsewhere = [
        "https://api.github.test.example/repos?page=2",
        "http://api.github.test/repos?page=2",
        "https://api.github.test:8443/repos?page=2",
        "https://someone@api.github.test/repos?page=2",
        "https://api.github.test:x/repos?page=2",
        "//api.github.test/repos?page=2",
        "/repos?page=2",
        # Dot segments, raw or escaped, and an escaped slash, which a server may read as climbing out of the path.
        "https://api.github.test/user/../login/oauth?page=2",
        "https://api.github.test/user/%2e%2E/repos?page=2",
        "https://api.github.test/./user/repos?page=2",
        "https://api.github.test/user/..%2Fx?page=2",
        # A bracketed host the standard library cannot read, whose ValueError would say it.
        "https://[api.github.test]/user/repos?page=2",
        "https://x@[api.github.test]/user/repos?page=2",
        "https://[::1]@api.github.test/user/repos?page=2",
        # Not printable ASCII: never followed.
        "https://api.github.test/user/repos?page=\ud800",
        "https://api.github.test/user/repos?page=\x00",
    ]
    for link in elsewhere:
        client, answers = _stand_in(_ok({"login": "octo", "id": 1}), _ok([repo("one")], f'<{link}>; rel="next"'))
        with pytest.raises(Unfollowed) as unfollowed:
            client.repositories("octo", Secret(TOKEN))
        assert str(unfollowed.value) == (
            "GitHub linked the next page of GET /user/repos to another address than its own: not following it"
        )
        assert [path for _, path, _, _ in answers.asked] == ["user", "user/repos"]
    under = "https://ghe.example.test/api/v3"
    octo = _ok({"login": "octo", "id": 1})
    for link in (
        "https://ghe.example.test/api/v4/user/repos?page=2",
        "https://ghe.example.test/user/repos?page=2",
        "https://ghe.example.test/api/v3/../../login/oauth?page=2",
    ):
        client, _ = _stand_in(octo, _ok([repo("one")], f'<{link}>; rel="next"'), base=under)
        with pytest.raises(Unfollowed):
            client.repositories("octo", Secret(TOKEN))
    client, answers = _stand_in(
        octo,
        _ok([repo("one")], '<https://ghe.example.test/api/v3/user/repos?per_page=100&page=2&x=>; rel="next"'),
        _ok([repo("two")]),
        base=under,
    )
    assert client.repositories("octo", Secret(TOKEN)).total == 2
    assert answers.asked[-1][1:3] == ("user/repos", [("per_page", "100"), ("page", "2"), ("x", "")])


def test_a_login_is_compared_as_github_compares_one() -> None:
    """In ASCII: a name with the Kelvin sign, which Unicode's lower case folds to k, is not the token's own account, and
    its public repositories alone are asked."""
    client, answers = _stand_in(_ok({"login": "kate", "id": 1}), _ok([]))
    listing = client.repositories("\u212aate", Secret(TOKEN))
    assert listing.account == Account("kate", None, 1, None)
    assert [path for _, path, _, _ in answers.asked] == ["user", "users/%E2%84%AAate/repos"]


def test_a_listing_is_held_to_its_most_pages(monkeypatch) -> None:
    monkeypatch.setattr(github, "PAGES", 2)
    again = '<https://api.github.test/users/octo/repos?page=2>; rel="next"'
    client, answers = _stand_in(*[_ok([repo("one")], again)] * 3)
    with pytest.raises(Malformed, match="ran past 2 pages"):
        client.repositories("octo")
    assert len(answers.asked) == 2


def test_a_bot_s_profile_is_an_account() -> None:
    client, _ = _stand_in(_ok({"login": "dependabot[bot]", "id": 2, "type": "Bot"}))
    assert client.user("dependabot[bot]") == Account("dependabot[bot]", None, 2, "Bot")
    for login in ("[bot]", "../[bot]", "x[bot][bot]"):
        client, _ = _stand_in(_ok({"login": login, "id": 2, "type": "Bot"}))
        with pytest.raises(Malformed):
            client.user("x")
    with pytest.raises(ValueError, match="no lone surrogate"):
        client.user("dev\ud800")


def test_a_redirect_is_an_answer_never_followed() -> None:
    moved = Answer(301, (("Location", "https://elsewhere.test/user"),), b"", "Moved Permanently")
    client, answers = _stand_in(moved)
    with pytest.raises(Refused) as refused:
        client.account(Secret(TOKEN))
    assert str(refused.value) == "GitHub answered GET /user with a redirect (301), which is never followed"
    assert len(answers.asked) == 1


def test_a_200_that_is_no_account_is_malformed_and_never_quoted() -> None:
    for body in ([], {"login": "", "id": 1}, {"login": "octo", "id": "1"}, {"login": "octo", "id": True}, b"\xff"):
        client, _ = _stand_in(_ok(body))
        with pytest.raises(Malformed) as malformed:
            client.account(Secret(TOKEN))
        assert str(malformed.value) == "GitHub answered GET /user with something that is not an account"


@pytest.mark.parametrize(
    "error",
    [Denied("GET /user"), Refused(500, "boom", "GET /user"), Refused(302, "", "GET /user"), Unfollowed("GET /x")],
    ids=["Denied", "Refused", "a redirect", "Unfollowed"],
)
def test_each_error_survives_a_copy_and_a_pickle_and_says_its_sentence_once(error) -> None:
    for again in (copy.copy(error), pickle.loads(pickle.dumps(error))):
        assert type(again) is type(error) and str(again) == str(error) and again.args == error.args


def test_a_failure_on_a_value_of_github_s_is_malformed_and_quotes_none_of_it(tmp_path, monkeypatch, caplog, capsys):
    """Each place a value of GitHub's is read, made to raise a standard-library error that quotes the canary: every
    public call that reaches it raises Malformed naming its first request, with no cause, context or frame below the
    call's that holds it."""
    places = [(github, name) for name in ("_json", "_next", "_split", "_segment", "_repository", "_account", "_text")]
    places += [(github, name) for name in ("_name", "_count", "_words", "one_line", "select")]
    places += [(urllib.parse, "quote"), (urllib.parse, "parse_qsl")]
    octo = _ok({"login": "octo", "id": 1})
    budget = _ok({"resources": {"core": {"limit": 60, "remaining": 60, "used": 0, "reset": 1}}})
    pages = [_ok([repo("one")], f'<{API}/users/dev/repos?page=2>; rel="next"'), _ok([repo("two", size=0)]), _ok([])]
    calls = [
        (lambda client: client.repositories("dev", Secret(TOKEN)), [octo, *pages], "GET /user"),
        (lambda client: client.user("dev"), [octo], "GET /users/dev"),
        (lambda client: client.user("dev"), [Answer(403, (), b'{"message": "no"}', "Forbidden")], "GET /users/dev"),
        (lambda client: client.account(Secret(TOKEN)), [octo], "GET /user"),
        (lambda client: client.rate_limit(), [budget], "GET /rate_limit"),
    ]
    said: list[str] = []
    kinds = [
        lambda: UnicodeEncodeError("utf-8", f"octo/{CANARY}\ud800", 34, 35, "surrogates not allowed"),
        lambda: KeyError(f"octo/{CANARY}"),
    ]
    for (module, name), made in itertools.product(places, kinds):
        original = getattr(module, name)

        def quoting(*args, original=original, made=made, **kwargs):
            if args[:1] == ("dev",):
                return original(*args, **kwargs)
            raise made()

        monkeypatch.setattr(module, name, quoting)
        malformed = []
        for call, given, asked in calls:
            client, _ = _stand_in(*given)
            try:
                call(client)
            except (Malformed, Refused) as failed:
                error = failed
            else:
                continue
            if isinstance(error, Malformed):
                words = f"GitHub answered {asked}, or a request after it, with what could not be read"
                assert str(error) == f"{words} ({type(made()).__name__})"
                assert error.__cause__ is None and error.__context__ is None
                malformed.append(name)
            said += _said(_below(error), caplog, capsys)
        monkeypatch.setattr(module, name, original)
        assert malformed, name
    written = tmp_path / "said.txt"
    written.write_text("\n".join(said), errors="surrogatepass")
    parts = {CANARY[at : at + 10] for at in range(len(CANARY) - 9)}
    assert searched_for([CANARY, *parts], written) == []


def test_the_token_appears_in_no_exception_log_line_or_repr(fake, tmp_path, caplog, capsys) -> None:
    """Against the fake and where GitHub's words echo it: every error, its traceback and its frames' names (but where
    the frames hold the peer's own words), every log line, what was printed, and the repr of the client and of every
    answer, written to one file that aw_kit.searched_for reads."""
    caplog.set_level(logging.DEBUG)
    said: list[str] = []
    with fake.client() as client:
        token = Secret(CANARY)
        answers = [client.repositories(USERNAME, token, True, True), client.account(token), client.rate_limit(token)]
        said += [repr(client), repr(vars(client)), *map(repr, answers)]
        for call in (lambda: client.account(Secret(BAD_TOKEN)), lambda: client.account(Secret(f"{CANARY}\r\nX: 1"))):
            with pytest.raises((Denied, NotMade)) as failed:
                call()
            said += _said(failed.value, caplog, capsys)
    # Where the words are cut, so that a cut before the strike would leave more than ten characters of the canary.
    cut = ["x" * at + CANARY for at in (175, 180, 185)]
    echoes = [f"Bad token {CANARY}", f"Bearer {CANARY}", *cut, f"{CANARY[:7]}\x07{CANARY[7:]}"]
    for echo in echoes:
        said_in_json = Answer(400, (), json.dumps({"message": echo}).encode(), "Bad Request")
        for given in (said_in_json, Answer(500, (), b"", echo)):
            client, _ = _stand_in(given)
            with pytest.raises(Refused) as refused:
                client.repositories("octo", Secret(CANARY))
            said += [*_said(_below(refused.value), caplog, capsys), refused.value.reason]
            assert refused.value.__cause__ is None and refused.value.__context__ is None
    echoed = _ok([repo("one")], f'<{API}/user/repos/{CANARY}?page=2>; rel="next"')
    noted = Unreachable("connection refused")
    noted.add_note(f"while asking {CANARY}")
    afters = [Answer(404, (), b'{"message": "Not Found"}', "Not Found"), Answer(401, (), b"", "Unauthorized")]
    # The transport's errors and an interrupt, whose frames below the call would hold the link.
    afters += [Unreachable("connection refused"), noted, KeyboardInterrupt(), SystemExit(3)]
    for after in afters:
        client, _ = _stand_in(_ok({"login": "octo", "id": 1}), echoed, after)
        with pytest.raises((Refused, Denied, Unreachable, KeyboardInterrupt, SystemExit)) as failed:
            client.repositories("octo", Secret(CANARY))
        assert getattr(failed.value, "asked", "GET /user/repos") == "GET /user/repos"
        assert type(failed.value) is type(after) or isinstance(after, Answer)
        assert failed.value.__cause__ is None and failed.value.__context__ is None
        below = traceback.extract_tb(failed.value.__traceback__)[1:]
        assert [frame.name for frame in below] == ["repositories", "_held"]
        said += _said(_below(failed.value), caplog, capsys)
    links = [f"https://[{CANARY}]/user/repos", f"https://x@[{CANARY}]/user/repos", f"https://[::1]@{CANARY}/x"]
    for link in [*links, f"{API}/user/repos/{CANARY}\ud800"]:
        client, _ = _stand_in(_ok({"login": "octo", "id": 1}), _ok([repo("one")], f'<{link}?page=2>; rel="next"'))
        with pytest.raises(Unfollowed) as unfollowed:
            client.repositories("octo", Secret(CANARY))
        assert unfollowed.value.__cause__ is None and unfollowed.value.__context__ is None
        said += _said(_below(unfollowed.value), caplog, capsys)
    client, _ = _stand_in(_ok({"login": "octo", "id": 1}), _ok([repo("x", full_name=f"octo/{CANARY}\ud800", size=0)]))
    with pytest.raises(Malformed) as malformed:
        client.repositories("octo", Secret(CANARY))
    said += _said(_below(malformed.value), caplog, capsys)
    said += [caplog.text, *capsys.readouterr()]
    written = tmp_path / "said.txt"
    written.write_text("\n".join(said))
    parts = {CANARY[at : at + 10] for at in range(len(CANARY) - 9)}
    assert searched_for([CANARY, BAD_TOKEN, *parts], written) == []
    assert MARK in written.read_text()
