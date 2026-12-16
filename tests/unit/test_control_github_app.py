"""The kind credentials.mint, lib/claude_vm/control/job/github_app.py, and the GitHub App's two calls of
lib/claude_vm/vendors/github.py (docs/architecture/engine/11-control.md §16.11).

Under the GitHub App opt-in a machine's token is the App installation's, minted for an hour and narrowed to the
machine's repositories: its own list where it has one, else github_projects, and never minted for none. The key holder
signs the App's JWT by the App's key, which the kind's grant may sign with and never get; the job exchanges the JWT for
the token and offers it to gh on that machine by layer 2's github-auth step. A token reaches only the repositories it
was minted for, and a later mint after the list changed reaches the new list alone.

GitHub is tests/molecule/fake_github_api.py with --app, answering as GitHub did in X15; the machine is F30's stand-in
(tests/unit/aw_machine.py), reached through B3's runner; the key holder is stood in, held to the kind's grant.
"""

from __future__ import annotations

import asyncio
import base64
import calendar
import json
import os
import ssl
import threading
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import Machine, filed, machine, ssh_stand_in, target
from harness import FAKES, REPO, _start, _stop
from pki import proxmox_pki
from test_control_github import JOB, _context, _delivered, _events, _given, _opted, _scopes, _signed_in, stood_in
from test_control_github import Keys as Renewing

from claude_vm.control import names
from claude_vm.control.job import github, github_app, main
from claude_vm.control.keys import service, store
from claude_vm.control.service import api, jobs, schedule
from claude_vm.fleet import paths, registry
from claude_vm.guest.layer2 import step
from claude_vm.mcp import confirm
from claude_vm.runs import job as runs
from claude_vm.secret import MARK, Secret
from claude_vm.vendors.github import Denied, GitHub, Refused, narrowed
from claude_vm.vendors.transport import Transport

FAKE = FAKES / "fake_github_api.py"
APP = "424242"
OWNER = "dev"
SPECS = ("alpha", "Zeta", "fresh:fresh", "secret:private", "forked:fork")


@dataclass
class Fake:
    """The fake GitHub with the App installed, at base over TLS; ca, the file of its CA; key, the App's key in PEM."""

    base: str
    ca: Path
    key: str

    def asked(self, path: str, token: str) -> tuple[int, object]:
        """GET path with token, through a context of the fake's CA alone: the status and the JSON."""
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=self.ca)
        with Transport(self.base, context=context, user_agent="test") as reader:
            answer = reader.request("GET", path, headers={"Authorization": ("Bearer ", Secret(token))})
            return answer.status, json.loads(answer.body)

    def reached(self, token: str) -> list[str]:
        """The repositories token reaches, each asked by name: every one the fake serves."""
        every = [spec.split(":")[0] for spec in SPECS]
        return [name for name in every if self.asked(f"repos/{OWNER}/{name}", token)[0] == 200]


def _key() -> tuple[str, bytes]:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()
    )
    public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return private.decode(), public


@pytest.fixture
def fake(tmp_path: Path) -> Iterator[Fake]:
    pki = proxmox_pki(tmp_path / "pki", key_usage=True)
    ca, public = tmp_path / "ca.pem", tmp_path / "app.pub"
    ca.write_text(pki["ca"])
    private, said = _key()
    public.write_bytes(said)
    tls = ("--tls", str(pki["cert"]), str(pki["key"]))
    server, port = _start(FAKE, *tls, "--app", APP, str(public), OWNER, str(tmp_path / "git"), *SPECS)
    try:
        yield Fake(f"https://127.0.0.1:{port}", ca, private)
    finally:
        _stop(server)


class Keys:
    """The key holder, stood in: secret.get and sign.jwt on a dict, held to the mint's grant as the key holder holds
    it, the JWT signed by the key holder's own code; every call kept in asked."""

    def __init__(self, kept: Mapping[str, str]) -> None:
        self.kept = dict(kept)
        self.asked: list[tuple[str, str]] = []
        self.signed: list[str] = []
        self.allowed = service.GRANTS[names.MINT_GITHUB]

    async def ask(self, method: str, params: Mapping[str, object]) -> Mapping[str, object]:
        name = params["name"]
        assert isinstance(name, str)
        self.asked.append((method, name))
        if method in ("secret.get", "sign.jwt") and name in self.allowed.get | self.allowed.sign:
            if name not in self.kept:
                raise api.Refused("secret.unset")
        if method == "secret.get" and name in self.allowed.get:
            return {"value": self.kept[name], "version": 1}
        if method == "sign.jwt" and name in self.allowed.sign:
            issuer = params["issuer"]
            assert isinstance(issuer, str) and service.ISSUER.fullmatch(issuer)
            self.signed.append(service._jwt(Secret(self.kept[name]), issuer, int(time.time())))
            return {"jwt": self.signed[-1]}
        raise api.Refused("grant.refused")

    async def aclose(self) -> None:
        return None


def _jwt(fake: Fake, issuer: str = APP, at: float | None = None) -> Secret:
    return Secret(service._jwt(Secret(fake.key), issuer, int(time.time() if at is None else at)))


def _timed(fake: Fake, iat: float, exp: float) -> Secret:
    """The App's JWT with the times given, signed by its key as the key holder signs one."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    def part(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode()

    head, claims = {"alg": "RS256", "typ": "JWT"}, {"iat": int(iat), "exp": int(exp), "iss": APP}
    body = f"{part(json.dumps(head).encode())}.{part(json.dumps(claims).encode())}"
    key = serialization.load_pem_private_key(fake.key.encode(), None)
    assert isinstance(key, rsa.RSAPrivateKey)
    return Secret(f"{body}.{part(key.sign(body.encode(), padding.PKCS1v15(), hashes.SHA256()))}")


@pytest.fixture
def run_job(home: Path) -> Iterator[runs.Job]:
    made = runs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", None, ["alpha"], {"kind": "terminal"}, True
    )
    yield made
    runs.drop(made)


@pytest.fixture
def alpha(tmp_path: Path, engine_guard) -> Machine:
    root = tmp_path / "machines"
    made = machine(root, "alpha")
    filed(made)
    engine_guard.first_on_path(ssh_stand_in(root, [made]))
    return made


def _machine(run_job: runs.Job, made: Machine, fake: Fake, **over: object) -> step.Context:
    settings = {
        "github_auth": True,
        "github_auth_method": "token",
        "github_login_scopes": (),
        "vm_name": made.name,
        "github_username": OWNER,
        "github_projects": ["secret"],
        "github_projects_api_url": "https://127.0.0.1:9",
        "github_app_api_url": fake.base,
        "tls_ca_file": str(fake.ca),
        "network_proxy": "none",
    }
    settings.update(over)
    return step.Context(run_job, target(made), made.identity, settings, dict(os.environ), threading.Event())


def _reaching(reached: step.Context) -> github_app.Reached:
    async def one(ctx: main.Context) -> step.Context:
        return reached

    return one


def _held(made: Machine) -> str:
    return (made.home / ".config" / "gh" / "fake-token").read_text().strip()


def test_the_fake_mints_as_github_did_in_x15(fake: Fake) -> None:
    """The App's JWT finds its installation and mints a token narrowed to the repositories named, for an hour; a JWT
    of another key, past its life, issued ahead or ending over ten minutes on is refused; a name the installation
    lacks is a 422. The token reaches its
    repositories alone, on the API and on their branches, and /user is no account's; an un-narrowed token, the
    control, reaches the rest."""
    hub, jwt = GitHub(fake.base, tls_ca_file=fake.ca), _jwt(fake)
    with hub:
        installation = hub.installation(OWNER, jwt)
        minted = hub.minted(jwt, installation, ["alpha"])
        with pytest.raises(Refused) as unheld:
            hub.minted(jwt, installation, ["alpha", "nosuch"])
        other = Secret(service._jwt(Secret(_key()[0]), APP, int(time.time())))
        now = time.time()
        ahead, far = _timed(fake, now + 30, now + 300), _timed(fake, now - 60, now + 660)
        for refused in (other, _jwt(fake, at=now - 700), _jwt(fake, issuer="1"), ahead, far):
            with pytest.raises(Denied):
                hub.installation(OWNER, refused)
    assert unheld.value.status == 422
    assert minted.repositories == ("alpha",) and minted.token.reveal().startswith("ghs_")
    life = calendar.timegm(time.strptime(minted.expires, "%Y-%m-%dT%H:%M:%SZ")) - time.time()
    assert github_app.LIFE - 100 < life <= github_app.LIFE + 1
    token = minted.token.reveal()
    assert fake.reached(token) == ["alpha"]
    listed = fake.asked("installation/repositories", token)[1]
    assert isinstance(listed, dict) and [repo["name"] for repo in listed["repositories"]] == ["alpha"]
    assert fake.asked(f"repos/{OWNER}/Zeta/branches", token)[0] == 404
    assert fake.asked(f"repos/{OWNER}/alpha/branches", token)[0] == 200
    assert fake.asked("user", token)[0] == 403
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=fake.ca)
    with Transport(fake.base, context=context, user_agent="test") as minting:
        path = f"app/installations/{installation}/access_tokens"
        whole = minting.request("POST", path, headers={"Authorization": ("Bearer ", jwt)}, json={})
    assert whole.status == 201 and json.loads(whole.body)["repository_selection"] == "all"
    assert fake.reached(json.loads(whole.body)["token"]) == ["alpha", "Zeta", "fresh", "secret", "forked"]


@pytest.mark.anyio
async def test_a_mint_gives_its_machine_a_token_that_reaches_only_its_listed_repositories(
    tmp_path: Path, fake: Fake, alpha: Machine, run_job: runs.Job
) -> None:
    """The App not installed on the account, or a repository its installation lacks, fails naming it, and gh is given
    nothing. The machine's own list wins over github_projects: gh on it takes a token that reaches alpha and Zeta
    alone, minted at the App's API, the key holder asked for the App's ID and a signature, never the key, and the token
    and the JWT struck from the job's words. A mint after the list changed reaches the new list alone."""
    keys = Keys({store.GITHUB_APP_ID: APP, store.GITHUB_APP_KEY: fake.key})
    unminted = (
        ({"github_username": "someoneelse"}, "not installed on someoneelse's account"),
        ({"vm_repos": ["alpha", "nosuch"]}, "does not hold every repository"),
    )
    for over, expected in unminted:
        unheld = _machine(run_job, alpha, fake, **over)
        async with _context(tmp_path, keys, machine=alpha.identity) as ctx:
            with pytest.raises(github.Failed, match=expected):
                await github_app.Mint(opted=_opted(True), machine=_reaching(unheld))(ctx)
    assert not (alpha.home / ".config" / "gh" / "fake-token").exists()
    keys.asked.clear()
    reached = _machine(run_job, alpha, fake, vm_repos=["alpha", "Zeta"])
    ran: list[main.Job] = []
    async with _context(tmp_path, keys, ran, machine=alpha.identity) as ctx:
        assert await github_app.Mint(opted=_opted(True), machine=_reaching(reached))(ctx) == "succeeded"
    first = _held(alpha)
    assert fake.reached(first) == ["alpha", "Zeta"]
    assert keys.asked == [("secret.get", store.GITHUB_APP_ID), ("sign.jwt", store.GITHUB_APP_KEY)]
    assert main._said(f"{first} {keys.signed[-1]}", ran[-1].events.secrets) == f"{MARK} {MARK}"
    said = _events(tmp_path)
    minted = [event["data"] for event in said if event["kind"] == "github.minted"]
    assert minted == [{"repositories": ["alpha", "Zeta"], "expires": minted[0]["expires"]}]
    assert [(event["machine"], event["data"]["outcome"]) for event in said if event["kind"] == "github.delivered"] == [
        (alpha.identity, "took")
    ]
    written = (tmp_path / "jobs" / JOB / jobs.EVENTS).read_text()
    assert first not in written and "ghs_" not in written and "eyJ" not in written
    later = _machine(run_job, alpha, fake, vm_repos=["fresh"])
    async with _context(tmp_path, keys, machine=alpha.identity) as ctx:
        assert await github_app.Mint(opted=_opted(True), machine=_reaching(later))(ctx) == "succeeded"
    assert _held(alpha) != first and fake.reached(_held(alpha)) == ["fresh"]


@pytest.mark.anyio
async def test_under_the_opt_in_the_renewal_leaves_a_minted_machine_its_token_and_offers_it_again_once_off(
    tmp_path: Path, fake: Fake, alpha: Machine, run_job: runs.Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Off, the sign-in gives alpha the login; on, the mint its narrowed token. Under the opt-in, read from the fleet
    alone, a renewal reaching no machine forgets alpha all the same, and the periodic renewal and one asked to deliver
    leave alpha its minted token; off again, the next renewal offers alpha the login's, and a mint that read the
    opt-in on and finds it off before it delivers leaves alpha the login's."""
    hub, renewing = stood_in(tmp_path, monkeypatch), Renewing()
    reached = _machine(run_job, alpha, fake, vm_repos=["alpha"])
    await _signed_in(tmp_path, hub, renewing, [reached])
    login = renewing.kept[store.GITHUB_ACCESS]
    assert _held(alpha) == login
    keys = Keys({store.GITHUB_APP_ID: APP, store.GITHUB_APP_KEY: fake.key})
    async with _context(tmp_path, keys, machine=alpha.identity) as ctx:
        assert await github_app.Mint(opted=_opted(True), machine=_reaching(reached))(ctx) == "succeeded"
    minted, said = _held(alpha), len(_events(tmp_path))
    async with _context(tmp_path, renewing) as ctx:
        assert await github.Renew(gh=str(hub.gh), machines=_given([]), opted=_opted(True))(ctx) == "succeeded"
    assert github.given(renewing.kept[store.GITHUB_DELIVERED], Secret(login)) == frozenset()
    on = github.Renew(gh=str(hub.gh), machines=_given([reached]), scopes=_scopes(()), opted=_opted(True))
    for asked in ({}, {"deliver": True}):
        async with _context(tmp_path, renewing, **asked) as ctx:
            assert await on(ctx) == "succeeded"
    assert _held(alpha) == minted and fake.reached(minted) == ["alpha"]
    assert _delivered(_events(tmp_path)[said:]) == []
    said = len(_events(tmp_path))
    off = github.Renew(gh=str(hub.gh), machines=_given([reached]), scopes=_scopes(()), opted=_opted(False))
    async with _context(tmp_path, renewing) as ctx:
        assert await off(ctx) == "succeeded"
    assert _delivered(_events(tmp_path)[said:]) == [(alpha.identity, "took")] and _held(alpha) == login
    turned, said = [True, False], len(_events(tmp_path))

    async def turning(ctx: main.Context) -> bool:
        return turned.pop(0)

    async with _context(tmp_path, keys, machine=alpha.identity) as ctx:
        with pytest.raises(github.Failed, match="turned off while .* was minted: it is delivered to no machine"):
            await github_app.Mint(opted=turning, machine=_reaching(reached))(ctx)
    assert _held(alpha) == login and _delivered(_events(tmp_path)[said:]) == [] and turned == []


ASKED = (
    ({"machine": "agent-warehouse-1"}, "agent-warehouse-1"),
    ({}, None),
    ({"machine": "agent-warehouse-1", "repos": ["alpha"]}, None),
    ({"machine": "two words"}, None),
)
LISTED = (
    ({"vm_repos": ["a", "b", "a"], "github_projects": ["c"]}, ("a", "b")),
    ({"vm_repos": None, "github_projects": ["c"]}, ("c",)),
    ({"github_projects": ["c"]}, ("c",)),
    ({"vm_repos": [], "github_projects": ["c"]}, "no list of repositories"),
    ({"github_projects": None}, "no list of repositories"),
    ({"github_projects": []}, "no list of repositories"),
    ({"github_projects": "c"}, "a list of names"),
    ({"github_projects": ["dev/c"]}, "with no owner"),
    ({"github_projects": [".."]}, "with no owner"),
    ({"github_projects": ["a", "b"], "github_projects_exclude": ["b"]}, ("a",)),
    ({"vm_repos": ["a", "b"], "github_projects_exclude": ["a"]}, ("b",)),
    ({"github_projects": ["a"], "github_projects_exclude": ["a"]}, "no list of repositories"),
    ({"github_projects": ["a"], "github_projects_exclude": "a"}, "a list of names"),
    ({"github_projects": ["c"], "github_username": ""}, "github_username"),
    ({"github_projects": ["c"], "github_username": "-dev"}, "github_username"),
)


def test_the_kind_its_grant_its_lock_and_what_it_reads() -> None:
    """The job's table holds the kind; its grant gets the App's ID and signs by its key, never gets the key or puts
    anything, and is opened for the machine named; its lock is a mint's own on that machine, never the machine's, and
    its period leaves a live token after two mints missed and a tick late; its argument is the machine alone; the
    repositories are the machine's own list, else github_projects, less the excluded, never none; the App's API is a
    setting of its own no agent may change; the store takes the App's ID and key as GitHub gives them; a mint with no
    machine reached refuses before anything is read."""
    assert main.WORK[names.MINT_GITHUB] is github_app.mint
    assert names.MINT_GITHUB in names.JOB_KINDS
    allowed = service.GRANTS[names.MINT_GITHUB]
    assert (allowed.get, allowed.sign, allowed.put) == ({store.GITHUB_APP_ID}, {store.GITHUB_APP_KEY}, frozenset())
    assert not allowed.export and not allowed.every_host
    assert github_app.grant(names.MINT_GITHUB, {"machine": "agent-warehouse-1"}) == (
        names.MINT_GITHUB,
        "agent-warehouse-1",
    )
    assert github_app.grant(names.RENEW_GITHUB, {}) is None
    locks = github_app.PLAN.locks({"machine": "agent-warehouse-1"})
    assert locks == {github_app.lock("agent-warehouse-1"): jobs.Mode.EXCLUSIVE}
    assert jobs.machine("agent-warehouse-1") not in locks and github.LOCK not in locks
    assert github_app.PERIOD * 2 + schedule.STEP < github_app.LIFE
    app_api = registry.row("github_app_api_url")
    assert app_api.default == github_app.API and not app_api.agent and app_api.name not in confirm.ALLOWED
    for given, expected in ASKED:
        if expected is None:
            with pytest.raises(github.Failed, match="takes machine alone"):
                github_app.asked(given)
        else:
            assert github_app.asked(given) == expected
    for settings, expected in LISTED:
        settings = {"github_username": OWNER, **settings}
        if isinstance(expected, tuple):
            assert github_app.listed("m", settings) == (OWNER, expected)
        else:
            with pytest.raises(github.Failed, match=expected):
                github_app.listed("m", settings)
    pem = _key()[0]
    assert store.rule(store.GITHUB_APP_KEY).allows(pem)
    assert store.rule(store.GITHUB_APP_KEY).allows(pem.replace("RSA PRIVATE", "PRIVATE"))
    assert not store.rule(store.GITHUB_APP_KEY).allows(pem.replace("RSA PRIVATE", "OPENSSH PRIVATE"))
    assert store.rule(store.GITHUB_APP_ID).allows(APP) and not store.rule(store.GITHUB_APP_ID).allows("0")
    with pytest.raises(github.Failed, match="no machine is reached"):
        asyncio.run(github_app.unwired(None))  # type: ignore[arg-type]
    assert names.MINT_GITHUB in github_app.undelivered_said("m")


@pytest.mark.anyio
async def test_nothing_is_signed_or_minted_for_a_machine_off_with_no_list_or_not_the_one_named(tmp_path: Path) -> None:
    """A machine whose github_auth is off is given nothing and said so; one with no list fails naming why; one reached
    that is not the one named fails; with the fleet's opt-in off the mint refuses saying so: in each the key holder is
    asked nothing. With no App kept the mint says what puts it."""
    keys = Keys({store.GITHUB_APP_ID: APP})
    cases = (
        ({"github_auth": False}, "m", "succeeded"),
        ({"github_username": OWNER, "github_projects": []}, "m", "no list of repositories"),
        ({"github_username": OWNER, "github_projects": ["a"]}, "other", "not the one the mint names"),
    )
    for settings, identity, expected in cases:
        reached = SimpleNamespace(machine=identity, settings=settings)
        work = github_app.Mint(opted=_opted(True), machine=_reaching(reached))  # type: ignore[arg-type]
        async with _context(tmp_path, keys, machine="m") as ctx:
            if expected == "succeeded":
                assert await work(ctx) == expected
            else:
                with pytest.raises(github.Failed, match=expected):
                    await work(ctx)
    listed = SimpleNamespace(machine="m", settings={"github_username": OWNER, "github_projects": ["a"]})
    async with _context(tmp_path, keys, machine="m") as ctx:
        with pytest.raises(github.Failed, match=r"opt-in is off \(github_app\).*nothing is minted for m"):
            await github_app.Mint(opted=_opted(False), machine=_reaching(listed))(ctx)  # type: ignore[arg-type]
    assert keys.asked == []
    off = [event for event in _events(tmp_path) if event["kind"] == "github.delivered"]
    assert [(event["machine"], event["data"]["outcome"]) for event in off] == [("m", "off")]
    for kept in ({}, {store.GITHUB_APP_ID: APP}):
        reached = SimpleNamespace(machine="m", settings={"github_username": OWNER, "github_projects": ["a"]})
        async with _context(tmp_path, Keys(kept), machine="m") as ctx:
            with pytest.raises(github.Failed, match="no GitHub App is kept.*github_app_id.*github_app_key"):
                await github_app.Mint(opted=_opted(True), machine=_reaching(reached))(ctx)  # type: ignore[arg-type]


TOKEN = "ghs_" + "a" * 36
ANSWER = {
    "token": TOKEN,
    "expires_at": "2026-12-15T13:00:00Z",
    "repository_selection": "selected",
    "repositories": [{"name": "alpha"}, {"name": "Zeta"}],
}
NARROWED = (
    ({}, ("alpha", "Zeta")),
    ({"repositories": [{"name": "ALPHA"}, {"name": "zeta"}]}, ("ALPHA", "zeta")),
    ({"repository_selection": "all"}, None),
    ({"repositories": [{"name": "alpha"}]}, None),
    ({"repositories": [{"name": "alpha"}, {"name": "Zeta"}, {"name": "secret"}]}, None),
    ({"repositories": [{"name": "alpha"}, {"name": "secret"}]}, None),
    ({"repositories": None}, None),
    ({"token": "two words"}, None),
    ({"expires_at": "in an hour"}, None),
)


def test_an_answer_not_narrowed_to_exactly_the_repositories_asked_is_no_token() -> None:
    """A mint's answer is a token only where its selection is the repositories asked, exactly, in any case: one wider,
    narrower or other, or whole, is refused and its token never kept."""
    for over, expected in NARROWED:
        found = narrowed({**ANSWER, **over}, ("alpha", "Zeta"))
        if expected is None:
            assert found is None, over
        else:
            assert found is not None and found.repositories == expected and found.token.reveal() == TOKEN
    assert narrowed([ANSWER], ("alpha", "Zeta")) is None
